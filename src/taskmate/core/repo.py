"""업무 규칙의 중심. UI 없이 전부 테스트 가능하도록 순수 파이썬으로 유지한다."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Iterable

from .db import Database
from .enums import (
    CLOSED_STATUSES, OPEN_STATUSES, Bucket, Color, STATUS_LABELS, Status, SyncState,
)
from .models import HistoryEntry, Rule, Step, Task
from .util import combine, fmt_d, fmt_dt, mask_account_ref, now, today, week_range

#: 미완료 단계 이름에서 현재 상태를 추정한다. 위에서부터 먼저 걸리는 것이 이긴다.
STEP_STATUS_HINTS: list[tuple[str, str]] = [
    ("전산", Status.SYSTEM_ENTRY.value),
    ("입력", Status.SYSTEM_ENTRY.value),
    ("메신저", Status.HANDOFF.value),
    ("단톡", Status.HANDOFF.value),
    ("전달", Status.HANDOFF.value),
    ("기안", Status.HANDOFF.value),
    ("요청", Status.HANDOFF.value),
    ("고객", Status.EXTERNAL.value),
    ("회신", Status.EXTERNAL.value),
    ("서류", Status.EXTERNAL.value),
    ("체결", Status.ASSIGNEE.value),
    ("출금", Status.ASSIGNEE.value),
    ("지급", Status.ASSIGNEE.value),
    ("환급", Status.ASSIGNEE.value),
    ("확인", Status.ASSIGNEE.value),
]

TASK_SELECT = """
SELECT t.*, tt.label AS type_label, tt.high_risk AS high_risk
FROM tasks t LEFT JOIN task_types tt ON tt.key = t.type_key
"""


class TaskMateError(Exception):
    pass


@dataclass
class UndoEntry:
    label: str
    action: Callable[[], None]


def status_for_step(name: str) -> str:
    for keyword, status in STEP_STATUS_HINTS:
        if keyword in name:
            return status
    return Status.RECEIVED.value


def derive_status(steps: Iterable[Step]) -> str:
    """미완료 단계 중 가장 앞선 것으로 상태를 정한다. 단계가 없으면 '접수'."""
    remaining = sorted((s for s in steps if not s.done), key=lambda s: (s.sort_order, s.id))
    if not remaining:
        return Status.RECEIVED.value
    return status_for_step(remaining[0].name)


def bucket_of(task: Task, ref: datetime | None = None) -> int:
    ref = ref or now()
    if not task.is_open:
        return Bucket.CLOSED
    if task.due_at is not None and task.due_at < ref:
        return Bucket.OVERDUE
    if task.urgent:
        return Bucket.URGENT
    if task.due_at is not None:
        if task.due_at.date() == ref.date():
            return Bucket.TODAY
        if task.due_at.date() == ref.date() + timedelta(days=1):
            return Bucket.TOMORROW
    if task.status in (Status.ASSIGNEE.value, Status.EXTERNAL.value,
                       Status.HANDOFF.value, Status.SYSTEM_ENTRY.value):
        return Bucket.WAITING
    return Bucket.SCHEDULED


def color_of(task: Task, ref: datetime | None = None) -> str:
    ref = ref or now()
    if not task.is_open:
        return Color.GRAY
    if (task.due_at is not None and task.due_at < ref) or task.urgent:
        return Color.RED
    if task.due_at is not None and task.due_at.date() == ref.date():
        return Color.ORANGE
    if task.status in (Status.ASSIGNEE.value, Status.EXTERNAL.value):
        return Color.YELLOW
    if task.status == Status.SYSTEM_ENTRY.value:
        return Color.BLUE
    return Color.NEUTRAL


def sort_key(task: Task, ref: datetime | None = None):
    ref = ref or now()
    far = datetime(2999, 12, 31)
    return (
        bucket_of(task, ref),
        0 if task.urgent else 1,
        task.due_at or far,
        -(task.id or 0) if not task.is_open else (task.id or 0),
    )


class Repo:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._undo: list[UndoEntry] = []

    # ------------------------------------------------------------------ 유형
    def task_types(self, active_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM task_types"
        if active_only:
            sql += " WHERE active = 1"
        sql += " ORDER BY sort_order, id"
        return [dict(r) for r in self.db.query(sql)]

    def type_label(self, key: str) -> str:
        row = self.db.query_one("SELECT label FROM task_types WHERE key = ?", (key,))
        return row["label"] if row else key

    def is_high_risk(self, key: str) -> bool:
        row = self.db.query_one("SELECT high_risk FROM task_types WHERE key = ?", (key,))
        return bool(row["high_risk"]) if row else False

    def save_task_type(self, key: str, label: str, high_risk: bool, active: bool = True,
                       sort_order: int | None = None) -> None:
        if sort_order is None:
            sort_order = int(self.db.scalar("SELECT COALESCE(MAX(sort_order),0)+1 FROM task_types"))
        self.db.execute(
            "INSERT INTO task_types(key, label, high_risk, active, sort_order) VALUES(?,?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET label=excluded.label, high_risk=excluded.high_risk, "
            "active=excluded.active",
            (key, label, int(high_risk), int(active), sort_order),
        )

    def delete_task_type(self, key: str) -> None:
        """실제 삭제 대신 비활성화한다. 과거 업무의 유형 표시가 깨지지 않게 하기 위함."""
        self.db.execute("UPDATE task_types SET active = 0 WHERE key = ?", (key,))

    # -------------------------------------------------------------- 단계 템플릿
    def templates_for(self, type_key: str) -> list[tuple[str, bool]]:
        rows = self.db.query(
            "SELECT name, required FROM step_templates WHERE type_key = ? ORDER BY sort_order, id",
            (type_key,),
        )
        return [(r["name"], bool(r["required"])) for r in rows]

    def set_templates(self, type_key: str, steps: list[tuple[str, bool]]) -> None:
        self.db.execute("DELETE FROM step_templates WHERE type_key = ?", (type_key,))
        self.db.executemany(
            "INSERT INTO step_templates(type_key, name, required, sort_order) VALUES(?,?,?,?)",
            [(type_key, name, int(required), i) for i, (name, required) in enumerate(steps)],
        )

    # ------------------------------------------------------------------ 조회
    def _load_steps(self, task_ids: list[int]) -> dict[int, list[Step]]:
        if not task_ids:
            return {}
        marks = ",".join("?" * len(task_ids))
        rows = self.db.query(
            f"SELECT * FROM task_steps WHERE task_id IN ({marks}) ORDER BY task_id, sort_order, id",
            tuple(task_ids),
        )
        result: dict[int, list[Step]] = {}
        for row in rows:
            result.setdefault(row["task_id"], []).append(Step.from_row(row))
        return result

    def _fetch(self, where: str, params: tuple = (), limit: int | None = None) -> list[Task]:
        sql = f"{TASK_SELECT} WHERE {where} ORDER BY t.id DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        rows = self.db.query(sql, params)
        steps = self._load_steps([r["id"] for r in rows])
        return [Task.from_row(r, steps.get(r["id"], [])) for r in rows]

    def get(self, task_id: int) -> Task | None:
        rows = self._fetch("t.id = ?", (task_id,))
        return rows[0] if rows else None

    def open_tasks(self) -> list[Task]:
        marks = ",".join("?" * len(OPEN_STATUSES))
        return self._fetch(f"t.deleted_at IS NULL AND t.status IN ({marks})", OPEN_STATUSES)

    def closed_tasks(self, limit: int = 500) -> list[Task]:
        return self._fetch(
            "t.deleted_at IS NULL AND t.status IN (?,?)", CLOSED_STATUSES, limit=limit
        )

    def trashed_tasks(self) -> list[Task]:
        return self._fetch("t.deleted_at IS NOT NULL", ())

    def open_high_risk(self) -> list[Task]:
        return [t for t in self.open_tasks() if t.high_risk]

    def today_open(self, ref: datetime | None = None) -> list[Task]:
        ref = ref or now()
        return [
            t for t in self.open_tasks()
            if t.due_at is None or t.due_at.date() <= ref.date()
        ]

    # ------------------------------------------------------------------ 필터
    def list_tasks(self, filter_key: str = "all", search: str = "",
                   type_key: str = "", ref: datetime | None = None) -> list[Task]:
        ref = ref or now()
        if filter_key == "trash":
            tasks = self.trashed_tasks()
        elif filter_key == "done":
            tasks = self.closed_tasks()
        elif filter_key == "all":
            tasks = self.open_tasks() + self.closed_tasks(limit=100)
        else:
            tasks = self.open_tasks()

        tasks = [t for t in tasks if _matches_filter(t, filter_key, ref)]
        if type_key:
            tasks = [t for t in tasks if t.type_key == type_key]
        if search:
            tasks = [t for t in tasks if _matches_search(t, search)]
        tasks.sort(key=lambda t: sort_key(t, ref))
        return tasks

    def counters(self, ref: datetime | None = None) -> dict[str, int]:
        """상단 지표. '오늘 할 일'은 기한 초과를 포함한다(오늘 실제로 처리해야 할 양)."""
        ref = ref or now()
        open_tasks = self.open_tasks()
        return {
            "today": sum(1 for t in open_tasks
                         if t.due_at is None or t.due_at.date() <= ref.date()),
            "urgent": sum(1 for t in open_tasks if t.urgent),
            "overdue": sum(1 for t in open_tasks if t.due_at is not None and t.due_at < ref),
            "waiting": sum(1 for t in open_tasks
                           if t.status in (Status.ASSIGNEE.value, Status.EXTERNAL.value)),
            "system_entry": sum(1 for t in open_tasks if t.status == Status.SYSTEM_ENTRY.value),
            "sync_pending": self.db.scalar(
                "SELECT COUNT(*) FROM tasks WHERE deleted_at IS NULL AND sync_state IN (?,?)",
                (SyncState.PENDING.value, SyncState.FAILED.value),
            ),
        }

    # ------------------------------------------------------------------ 생성
    def create_task(self, title: str, *, account_ref: str = "", customer_alias: str = "",
                    type_key: str = "general", urgent: bool = False, source: str = "phone",
                    memo: str = "", due_at: datetime | None = None,
                    steps: list[tuple[str, bool]] | None = None,
                    apply_template: bool = True, rule_id: int | None = None,
                    occurrence_key: str | None = None,
                    sync_pending: bool = False) -> int:
        title = (title or "").strip()
        if not title:
            raise TaskMateError("업무 제목은 비울 수 없습니다.")
        stamp = fmt_dt(now())
        cur = self.db.execute(
            "INSERT INTO tasks(title, account_ref, customer_alias, type_key, status, urgent, "
            "source, memo, due_at, received_at, created_at, updated_at, rule_id, occurrence_key, "
            "sync_state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                title, mask_account_ref(account_ref), (customer_alias or "").strip()[:60],
                type_key, Status.RECEIVED.value, int(urgent), source, memo or "",
                fmt_dt(due_at), stamp, stamp, stamp, rule_id, occurrence_key,
                SyncState.PENDING.value if sync_pending else SyncState.NONE.value,
            ),
        )
        task_id = int(cur.lastrowid)

        if steps is None and apply_template:
            steps = self.templates_for(type_key)
        for order, (name, required) in enumerate(steps or []):
            self.db.execute(
                "INSERT INTO task_steps(task_id, name, required, sort_order) VALUES(?,?,?,?)",
                (task_id, name, int(required), order),
            )
        self.add_history(task_id, "created", f"등록: {title}")
        self._refresh_status(task_id)
        self._push_undo(f"'{title}' 등록", lambda: self.delete_task(task_id, record_undo=False))
        return task_id

    # ------------------------------------------------------------------ 수정
    def update_task(self, task_id: int, **fields) -> None:
        """허용된 컬럼만 갱신하고 변경분을 이력에 남긴다."""
        allowed = {
            "title", "account_ref", "customer_alias", "type_key", "urgent",
            "source", "memo", "due_at", "status", "status_manual",
        }
        before = self.get(task_id)
        if before is None:
            raise TaskMateError("업무를 찾을 수 없습니다.")

        sets, params, changes = [], [], []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "account_ref":
                value = mask_account_ref(value)
            if key == "due_at":
                value = fmt_dt(value) if isinstance(value, datetime) else value
            if key in ("urgent", "status_manual"):
                value = int(bool(value))
            old = getattr(before, key)
            old_norm = fmt_dt(old) if isinstance(old, datetime) else (
                int(old) if isinstance(old, bool) else old
            )
            if str(old_norm or "") == str(value or ""):
                continue
            sets.append(f"{key} = ?")
            params.append(value)
            changes.append((key, old_norm, value))

        if not sets:
            return
        sets.append("updated_at = ?")
        params.append(fmt_dt(now()))
        params.append(task_id)
        self.db.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", tuple(params))

        for key, old, new in changes:
            kind = {"due_at": "due", "status": "status", "memo": "memo"}.get(key, "field")
            self.add_history(task_id, kind, _change_text(key, old, new), str(old or ""), str(new or ""))
        self.mark_sync_pending(task_id)
        if "status" not in fields:
            self._refresh_status(task_id)

    def set_status(self, task_id: int, status: str, manual: bool = True) -> None:
        self.update_task(task_id, status=status, status_manual=manual)

    def apply_template_to(self, task_id: int, type_key: str, replace: bool = False) -> None:
        """유형 변경 시 단계 재구성. 이미 완료한 단계는 보존한다."""
        existing = {s.name for s in (self.get(task_id).steps if self.get(task_id) else [])}
        if replace:
            self.db.execute("DELETE FROM task_steps WHERE task_id = ? AND done = 0", (task_id,))
            existing = {s.name for s in (self.get(task_id).steps if self.get(task_id) else [])}
        base = int(self.db.scalar(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM task_steps WHERE task_id = ?", (task_id,)
        ))
        for offset, (name, required) in enumerate(self.templates_for(type_key)):
            if name in existing:
                continue
            self.db.execute(
                "INSERT INTO task_steps(task_id, name, required, sort_order) VALUES(?,?,?,?)",
                (task_id, name, int(required), base + offset),
            )
        self._refresh_status(task_id)

    # ------------------------------------------------------------------ 단계
    def add_step(self, task_id: int, name: str, required: bool = True) -> int:
        order = int(self.db.scalar(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM task_steps WHERE task_id = ?", (task_id,)
        ))
        cur = self.db.execute(
            "INSERT INTO task_steps(task_id, name, required, sort_order) VALUES(?,?,?,?)",
            (task_id, name.strip(), int(required), order),
        )
        self.add_history(task_id, "step", f"단계 추가: {name}")
        self._refresh_status(task_id)
        return int(cur.lastrowid)

    def remove_step(self, step_id: int) -> None:
        row = self.db.query_one("SELECT task_id, name FROM task_steps WHERE id = ?", (step_id,))
        if not row:
            return
        self.db.execute("DELETE FROM task_steps WHERE id = ?", (step_id,))
        self.add_history(row["task_id"], "step", f"단계 삭제: {row['name']}")
        self._refresh_status(row["task_id"])

    def set_step_done(self, step_id: int, done: bool = True) -> None:
        row = self.db.query_one("SELECT * FROM task_steps WHERE id = ?", (step_id,))
        if not row:
            return
        task_id = row["task_id"]
        self.db.execute(
            "UPDATE task_steps SET done = ?, done_at = ? WHERE id = ?",
            (int(done), fmt_dt(now()) if done else None, step_id),
        )
        self.add_history(
            task_id, "step",
            f"단계 {'완료' if done else '완료 취소'}: {row['name']}",
            "1" if not done else "0", "1" if done else "0",
        )
        self._touch(task_id)
        self.mark_sync_pending(task_id)
        self._refresh_status(task_id)
        self._push_undo(
            f"단계 {'완료' if done else '완료 취소'}: {row['name']}",
            lambda: self.set_step_done(step_id, not done),
        )

    def complete_next_step(self, task_id: int) -> str | None:
        """목록에서 상세를 열지 않고 다음 단계를 처리하기 위한 단축 동작."""
        task = self.get(task_id)
        if task is None:
            return None
        step = task.next_step
        if step is None:
            return None
        self.set_step_done(step.id, True)
        return step.name

    # ------------------------------------------------------------- 완료·취소
    def completion_blockers(self, task_id: int) -> list[str]:
        task = self.get(task_id)
        if task is None:
            return []
        return [s.name for s in task.remaining_required]

    def complete_task(self, task_id: int, force: bool = False,
                      complete_steps: bool = False) -> tuple[bool, list[str]]:
        """필수 단계가 남아 있으면 (False, 남은단계) 를 돌려주고 완료하지 않는다."""
        blockers = self.completion_blockers(task_id)
        if blockers and not force:
            return False, blockers

        before = self.get(task_id)
        if before is None:
            raise TaskMateError("업무를 찾을 수 없습니다.")
        prev_status, prev_manual = before.status, before.status_manual

        if complete_steps:
            for step in before.remaining_steps:
                self.db.execute(
                    "UPDATE task_steps SET done = 1, done_at = ? WHERE id = ?",
                    (fmt_dt(now()), step.id),
                )
        stamp = fmt_dt(now())
        self.db.execute(
            "UPDATE tasks SET status = ?, status_manual = 1, completed_at = ?, updated_at = ?, "
            "snooze_until = NULL WHERE id = ?",
            (Status.DONE.value, stamp, stamp, task_id),
        )
        detail = "완료 처리" + (f" (미완료 필수 단계 {len(blockers)}건 강제 완료)" if blockers else "")
        self.add_history(task_id, "completed", detail)
        self.mark_sync_pending(task_id)
        self._push_undo(
            f"'{before.title}' 완료",
            lambda: self.uncomplete_task(task_id, prev_status, prev_manual, record_undo=False),
        )
        return True, []

    def uncomplete_task(self, task_id: int, restore_status: str | None = None,
                        restore_manual: bool | None = None, record_undo: bool = True) -> None:
        """완료 취소. 이전 상태를 모르면 단계 기준으로 다시 계산한다."""
        task = self.get(task_id)
        if task is None:
            return
        if restore_status is None:
            restore_status = self._history_prev_status(task_id) or derive_status(task.steps)
            restore_manual = False
        self.db.execute(
            "UPDATE tasks SET status = ?, status_manual = ?, completed_at = NULL, "
            "cancelled_at = NULL, updated_at = ? WHERE id = ?",
            (restore_status, int(bool(restore_manual)), fmt_dt(now()), task_id),
        )
        self.add_history(task_id, "uncompleted",
                         f"완료 취소 → {STATUS_LABELS.get(restore_status, restore_status)}")
        self.clear_notifications(task_id)
        self.mark_sync_pending(task_id)
        if record_undo:
            self._push_undo(f"'{task.title}' 완료 취소",
                            lambda: self.complete_task(task_id, force=True))

    def cancel_task(self, task_id: int, reason: str = "") -> None:
        task = self.get(task_id)
        if task is None:
            return
        prev_status, prev_manual = task.status, task.status_manual
        stamp = fmt_dt(now())
        self.db.execute(
            "UPDATE tasks SET status = ?, status_manual = 1, cancelled_at = ?, updated_at = ? "
            "WHERE id = ?",
            (Status.CANCELLED.value, stamp, stamp, task_id),
        )
        self.add_history(task_id, "cancelled", f"취소{': ' + reason if reason else ''}")
        self.mark_sync_pending(task_id)
        self._push_undo(
            f"'{task.title}' 취소",
            lambda: self.uncomplete_task(task_id, prev_status, prev_manual, record_undo=False),
        )

    # ------------------------------------------------------------- 삭제·복구
    def delete_task(self, task_id: int, record_undo: bool = True) -> None:
        """휴지통으로 이동(소프트 삭제). 완료 이력은 절대 물리 삭제하지 않는다."""
        task = self.get(task_id)
        if task is None:
            return
        self.db.execute(
            "UPDATE tasks SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (fmt_dt(now()), fmt_dt(now()), task_id),
        )
        self.add_history(task_id, "deleted", "휴지통으로 이동")
        if record_undo:
            self._push_undo(f"'{task.title}' 삭제", lambda: self.restore_task(task_id))

    def restore_task(self, task_id: int) -> None:
        self.db.execute(
            "UPDATE tasks SET deleted_at = NULL, updated_at = ? WHERE id = ?",
            (fmt_dt(now()), task_id),
        )
        self.add_history(task_id, "restored", "휴지통에서 복원")

    def purge_trash(self, keep_days: int = 30) -> int:
        """보관 기간이 지난 휴지통 항목만 물리 삭제한다."""
        cutoff = fmt_dt(now() - timedelta(days=keep_days))
        cur = self.db.execute(
            "DELETE FROM tasks WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
        )
        return cur.rowcount or 0

    # ------------------------------------------------------------- 연기·스누즈
    def defer(self, task_id: int, days: int = 1, reason: str = "") -> None:
        task = self.get(task_id)
        if task is None:
            return
        base = task.due_at or combine(today(), "17:30")
        new_due = base + timedelta(days=days)
        self.db.execute(
            "UPDATE tasks SET due_at = ?, updated_at = ?, defer_reason = ?, snooze_until = NULL "
            "WHERE id = ?",
            (fmt_dt(new_due), fmt_dt(now()), reason or task.defer_reason, task_id),
        )
        self.add_history(
            task_id, "deferred",
            f"{days}일 연기 → {new_due:%Y-%m-%d %H:%M}" + (f" (사유: {reason})" if reason else ""),
            fmt_dt(task.due_at), fmt_dt(new_due),
        )
        self.clear_notifications(task_id)
        self.mark_sync_pending(task_id)
        old_due = task.due_at
        self._push_undo(
            f"'{task.title}' 연기",
            lambda: self.update_task(task_id, due_at=fmt_dt(old_due)),
        )

    def snooze(self, task_id: int, minutes: int = 30) -> None:
        until = now() + timedelta(minutes=minutes)
        self.db.execute("UPDATE tasks SET snooze_until = ? WHERE id = ?", (fmt_dt(until), task_id))
        self.db.execute(
            "DELETE FROM task_notifications WHERE task_id = ? AND kind = 'snooze'", (task_id,)
        )
        self.add_history(task_id, "field", f"{minutes}분 뒤 다시 알림")

    # ------------------------------------------------------------------ 이력
    def add_history(self, task_id: int, kind: str, detail: str,
                    old_value: str | None = None, new_value: str | None = None) -> None:
        self.db.execute(
            "INSERT INTO task_history(task_id, at, kind, detail, old_value, new_value) "
            "VALUES(?,?,?,?,?,?)",
            (task_id, fmt_dt(now()), kind, detail, old_value, new_value),
        )

    def history(self, task_id: int) -> list[HistoryEntry]:
        rows = self.db.query(
            "SELECT * FROM task_history WHERE task_id = ? ORDER BY id", (task_id,)
        )
        return [HistoryEntry.from_row(r) for r in rows]

    def _history_prev_status(self, task_id: int) -> str | None:
        row = self.db.query_one(
            "SELECT old_value FROM task_history WHERE task_id = ? AND kind = 'status' "
            "AND new_value = ? ORDER BY id DESC LIMIT 1",
            (task_id, Status.DONE.value),
        )
        return row["old_value"] if row and row["old_value"] else None

    # ------------------------------------------------------------------ 실행취소
    def _push_undo(self, label: str, action: Callable[[], None]) -> None:
        self._undo.append(UndoEntry(label, action))
        del self._undo[:-20]

    def can_undo(self) -> bool:
        return bool(self._undo)

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def undo_last(self) -> str:
        if not self._undo:
            return ""
        entry = self._undo.pop()
        entry.action()
        # 되돌리기 자체가 새 undo 를 만들지 않도록 마지막 항목을 제거한다.
        if self._undo and self._undo[-1].label != entry.label:
            self._undo.pop()
        return entry.label

    # ------------------------------------------------------------------ 알림
    def notification_sent(self, task_id: int, kind: str) -> bool:
        return self.db.query_one(
            "SELECT 1 FROM task_notifications WHERE task_id = ? AND kind = ?", (task_id, kind)
        ) is not None

    def mark_notified(self, task_id: int, kind: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO task_notifications(task_id, kind, sent_at) VALUES(?,?,?)",
            (task_id, kind, fmt_dt(now())),
        )

    def clear_notifications(self, task_id: int) -> None:
        self.db.execute("DELETE FROM task_notifications WHERE task_id = ?", (task_id,))

    # ------------------------------------------------------------------ 동기화
    def mark_sync_pending(self, task_id: int) -> None:
        self.db.execute(
            "UPDATE tasks SET sync_state = ? WHERE id = ? AND sync_state <> ?",
            (SyncState.PENDING.value, task_id, SyncState.NONE.value),
        )

    def enable_sync_for_all(self) -> None:
        self.db.execute(
            "UPDATE tasks SET sync_state = ? WHERE sync_state = ?",
            (SyncState.PENDING.value, SyncState.NONE.value),
        )

    def pending_sync(self, limit: int = 50) -> list[Task]:
        return self._fetch(
            "t.deleted_at IS NULL AND t.sync_state IN (?,?)",
            (SyncState.PENDING.value, SyncState.FAILED.value),
            limit=limit,
        )

    def set_sync_result(self, task_id: int, ok: bool, page_id: str | None = None,
                        error: str | None = None) -> None:
        self.db.execute(
            "UPDATE tasks SET sync_state = ?, notion_page_id = COALESCE(?, notion_page_id), "
            "sync_error = ?, synced_at = ? WHERE id = ?",
            (
                SyncState.SYNCED.value if ok else SyncState.FAILED.value,
                page_id, None if ok else (error or "")[:400],
                fmt_dt(now()) if ok else None, task_id,
            ),
        )

    # ------------------------------------------------------------------ 내부
    def _touch(self, task_id: int) -> None:
        self.db.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (fmt_dt(now()), task_id))

    def _refresh_status(self, task_id: int) -> None:
        """단계 상태로부터 업무 상태를 다시 계산한다(수동 고정·종료 상태는 건드리지 않음)."""
        task = self.get(task_id)
        if task is None or task.status_manual or task.status in CLOSED_STATUSES:
            return
        new_status = derive_status(task.steps)
        if new_status == task.status:
            return
        self.db.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, fmt_dt(now()), task_id),
        )
        self.add_history(
            task_id, "status",
            f"상태 자동 변경: {STATUS_LABELS.get(task.status, task.status)} → "
            f"{STATUS_LABELS.get(new_status, new_status)}",
            task.status, new_status,
        )
        self.mark_sync_pending(task_id)

    # ------------------------------------------------------------------ 규칙
    def rules(self, active_only: bool = False) -> list[Rule]:
        sql = "SELECT * FROM recurring_rules"
        if active_only:
            sql += " WHERE active = 1"
        sql += " ORDER BY id"
        return [Rule.from_row(r) for r in self.db.query(sql)]

    def get_rule(self, rule_id: int) -> Rule | None:
        row = self.db.query_one("SELECT * FROM recurring_rules WHERE id = ?", (rule_id,))
        return Rule.from_row(row) if row else None

    def save_rule(self, rule_id: int | None, **fields) -> int:
        columns = ["title", "type_key", "account_ref", "memo", "urgent", "source", "freq",
                   "freq_value", "due_time", "holiday_policy", "lead_days", "active"]
        values = {c: fields.get(c) for c in columns}
        values["urgent"] = int(bool(values.get("urgent")))
        values["active"] = int(bool(values.get("active", True)))
        values["account_ref"] = mask_account_ref(values.get("account_ref") or "")
        values["memo"] = values.get("memo") or ""
        values["source"] = values.get("source") or "recurring"
        values["lead_days"] = int(values.get("lead_days") or 3)
        values["due_time"] = values.get("due_time") or "17:30"
        values["holiday_policy"] = values.get("holiday_policy") or "prev"

        if rule_id:
            sets = ", ".join(f"{c} = ?" for c in columns)
            self.db.execute(f"UPDATE recurring_rules SET {sets} WHERE id = ?",
                            tuple(values[c] for c in columns) + (rule_id,))
            return rule_id
        marks = ",".join("?" * (len(columns) + 1))
        cur = self.db.execute(
            f"INSERT INTO recurring_rules({', '.join(columns)}, created_at) VALUES({marks})",
            tuple(values[c] for c in columns) + (fmt_dt(now()),),
        )
        return int(cur.lastrowid)

    def delete_rule(self, rule_id: int) -> None:
        self.db.execute("DELETE FROM recurring_rules WHERE id = ?", (rule_id,))

    def set_rule_generated(self, rule_id: int, day: date) -> None:
        self.db.execute(
            "UPDATE recurring_rules SET last_generated = ? WHERE id = ?", (fmt_d(day), rule_id)
        )

    def occurrence_exists(self, key: str) -> bool:
        return self.db.query_one("SELECT 1 FROM tasks WHERE occurrence_key = ?", (key,)) is not None


# ---------------------------------------------------------------- 헬퍼 함수
def _matches_filter(task: Task, filter_key: str, ref: datetime) -> bool:
    if filter_key in ("all", "trash"):
        return True
    if filter_key == "done":
        return not task.is_open
    if not task.is_open:
        return False
    if filter_key == "today":
        return task.due_at is None or task.due_at.date() <= ref.date()
    if filter_key == "tomorrow":
        return task.due_at is not None and task.due_at.date() == ref.date() + timedelta(days=1)
    if filter_key == "week":
        start, end = week_range(ref.date())
        return task.due_at is not None and start <= task.due_at.date() <= end
    if filter_key == "overdue":
        return task.due_at is not None and task.due_at < ref
    if filter_key == "urgent":
        return task.urgent
    if filter_key == "system_entry":
        return task.status == Status.SYSTEM_ENTRY.value
    if filter_key == "handoff":
        return task.status == Status.HANDOFF.value
    if filter_key == "waiting":
        return task.status in (Status.ASSIGNEE.value, Status.EXTERNAL.value)
    if filter_key == "high_risk":
        return task.high_risk
    if filter_key == "open":
        return True
    return True


def _matches_search(task: Task, search: str) -> bool:
    needle = search.strip().lower()
    if not needle:
        return True
    haystack = " ".join([
        task.title, task.account_ref, task.customer_alias, task.memo,
        task.type_label or task.type_key,
        " ".join(s.name for s in task.steps),
    ]).lower()
    return all(part in haystack for part in needle.split())


_FIELD_LABELS = {
    "title": "제목", "account_ref": "계좌·식별번호", "customer_alias": "고객",
    "type_key": "업무 유형", "urgent": "긴급", "source": "요청 경로",
    "memo": "메모", "due_at": "처리기한", "status": "상태", "status_manual": "상태 고정",
}


def _change_text(key: str, old, new) -> str:
    label = _FIELD_LABELS.get(key, key)
    if key == "status":
        return (f"상태 변경: {STATUS_LABELS.get(str(old), old)} → "
                f"{STATUS_LABELS.get(str(new), new)}")
    if key == "memo":
        return "메모 변경"
    if key == "urgent":
        return f"긴급 {'설정' if str(new) == '1' else '해제'}"
    return f"{label} 변경: {old or '없음'} → {new or '없음'}"
