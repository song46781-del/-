"""도메인 모델. sqlite3.Row 를 그대로 UI 로 넘기지 않기 위한 얇은 계층."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .enums import CLOSED_STATUSES, Status
from .util import parse_dt


@dataclass(slots=True)
class Step:
    id: int
    task_id: int
    name: str
    required: bool
    done: bool
    done_at: datetime | None
    sort_order: int

    @classmethod
    def from_row(cls, row) -> "Step":
        return cls(
            id=row["id"],
            task_id=row["task_id"],
            name=row["name"],
            required=bool(row["required"]),
            done=bool(row["done"]),
            done_at=parse_dt(row["done_at"]),
            sort_order=row["sort_order"],
        )


@dataclass(slots=True)
class Task:
    id: int
    title: str
    account_ref: str
    customer_alias: str
    type_key: str
    status: str
    status_manual: bool
    urgent: bool
    source: str
    memo: str
    due_at: datetime | None
    received_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None
    completed_at: datetime | None
    cancelled_at: datetime | None
    deleted_at: datetime | None
    rule_id: int | None
    occurrence_key: str | None
    notion_page_id: str | None
    sync_state: str
    sync_error: str | None
    snooze_until: datetime | None
    defer_reason: str | None
    type_label: str = ""
    high_risk: bool = False
    steps: list[Step] = field(default_factory=list)

    @classmethod
    def from_row(cls, row, steps: list[Step] | None = None) -> "Task":
        keys = row.keys()
        return cls(
            id=row["id"],
            title=row["title"],
            account_ref=row["account_ref"],
            customer_alias=row["customer_alias"],
            type_key=row["type_key"],
            status=row["status"],
            status_manual=bool(row["status_manual"]),
            urgent=bool(row["urgent"]),
            source=row["source"],
            memo=row["memo"],
            due_at=parse_dt(row["due_at"]),
            received_at=parse_dt(row["received_at"]),
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
            completed_at=parse_dt(row["completed_at"]),
            cancelled_at=parse_dt(row["cancelled_at"]),
            deleted_at=parse_dt(row["deleted_at"]),
            rule_id=row["rule_id"],
            occurrence_key=row["occurrence_key"],
            notion_page_id=row["notion_page_id"],
            sync_state=row["sync_state"],
            sync_error=row["sync_error"],
            snooze_until=parse_dt(row["snooze_until"]),
            defer_reason=row["defer_reason"],
            type_label=row["type_label"] if "type_label" in keys and row["type_label"] else "",
            high_risk=bool(row["high_risk"]) if "high_risk" in keys and row["high_risk"] else False,
            steps=steps or [],
        )

    # -- 파생 속성 ----------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self.status not in CLOSED_STATUSES and self.deleted_at is None

    @property
    def is_done(self) -> bool:
        return self.status == Status.DONE.value

    @property
    def remaining_steps(self) -> list[Step]:
        return [s for s in self.steps if not s.done]

    @property
    def remaining_required(self) -> list[Step]:
        return [s for s in self.steps if not s.done and s.required]

    @property
    def next_step(self) -> Step | None:
        remaining = self.remaining_steps
        return remaining[0] if remaining else None

    @property
    def step_progress(self) -> tuple[int, int]:
        return sum(1 for s in self.steps if s.done), len(self.steps)

    def is_overdue(self, ref: datetime | None = None) -> bool:
        if not self.is_open or self.due_at is None:
            return False
        from .util import now as _now
        return self.due_at < (ref or _now())

    def label(self) -> str:
        """목록·알림에서 쓰는 짧은 표기."""
        return f"[{self.account_ref}] {self.title}" if self.account_ref else self.title


@dataclass(slots=True)
class Rule:
    id: int
    title: str
    type_key: str
    account_ref: str
    memo: str
    urgent: bool
    source: str
    freq: str
    freq_value: str | None
    due_time: str
    holiday_policy: str
    lead_days: int
    active: bool
    last_generated: str | None
    created_at: str

    @classmethod
    def from_row(cls, row) -> "Rule":
        return cls(
            id=row["id"],
            title=row["title"],
            type_key=row["type_key"],
            account_ref=row["account_ref"],
            memo=row["memo"],
            urgent=bool(row["urgent"]),
            source=row["source"],
            freq=row["freq"],
            freq_value=row["freq_value"],
            due_time=row["due_time"],
            holiday_policy=row["holiday_policy"],
            lead_days=row["lead_days"],
            active=bool(row["active"]),
            last_generated=row["last_generated"],
            created_at=row["created_at"],
        )


@dataclass(slots=True)
class HistoryEntry:
    id: int
    task_id: int
    at: datetime | None
    kind: str
    detail: str
    old_value: str | None
    new_value: str | None

    @classmethod
    def from_row(cls, row) -> "HistoryEntry":
        return cls(
            id=row["id"],
            task_id=row["task_id"],
            at=parse_dt(row["at"]),
            kind=row["kind"],
            detail=row["detail"],
            old_value=row["old_value"],
            new_value=row["new_value"],
        )
