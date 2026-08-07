"""알림 판정·백업/CSV·Notion 오프라인 동작 (요구사항 7·11·12·18-3)."""
from datetime import timedelta

from taskmate.core import backup, notify_rules as nr
from taskmate.core.enums import SyncState
from taskmate.core.notion import NotionClient, NotionError, sync_pending
from taskmate.core.util import now


# ------------------------------------------------------------------ 알림
def cfg(**over):
    base = {"notify_pre_min": 30, "notify_over1_min": 30, "notify_over2_min": 120,
            "notify_stalled_hours": 24, "work_end": "17:30", "notify_eod_min": 30}
    base.update(over)
    return base


def test_pre_notification_window(repo):
    ref = now()
    task = repo.get(repo.create_task("a", due_at=ref + timedelta(minutes=20)))
    assert nr.PRE in nr.due_kinds(task, cfg(), ref)
    assert nr.DUE not in nr.due_kinds(task, cfg(), ref)


def test_no_pre_notification_when_far(repo):
    ref = now()
    task = repo.get(repo.create_task("a", due_at=ref + timedelta(hours=3)))
    assert nr.due_kinds(task, cfg(), ref) == []


def test_due_and_overdue_stages(repo):
    ref = now()
    task = repo.get(repo.create_task("a", due_at=ref - timedelta(minutes=125)))
    kinds = nr.due_kinds(task, cfg(), ref)
    assert kinds == [nr.DUE, nr.OVER1, nr.OVER2]


def test_snooze_suppresses_then_fires(repo):
    ref = now()
    task_id = repo.create_task("a", due_at=ref - timedelta(hours=1))
    repo.snooze(task_id, 30)
    task = repo.get(task_id)
    assert nr.due_kinds(task, cfg(), ref) == []
    assert nr.due_kinds(task, cfg(), ref + timedelta(minutes=31)) == [nr.SNOOZE]


def test_stalled_assignee_notification(repo):
    ref = now()
    task_id = repo.create_task("담당자 확인", type_key="assignee_check")
    repo.db.execute(
        "UPDATE tasks SET updated_at = ? WHERE id = ?",
        ((ref - timedelta(hours=30)).strftime("%Y-%m-%d %H:%M:%S"), task_id),
    )
    assert nr.STALLED in nr.due_kinds(repo.get(task_id), cfg(), ref)


def test_completed_task_never_notifies(repo):
    ref = now()
    task_id = repo.create_task("a", due_at=ref - timedelta(hours=5))
    repo.complete_task(task_id, force=True)
    assert nr.due_kinds(repo.get(task_id), cfg(), ref) == []


def test_notification_is_sent_once(repo):
    task_id = repo.create_task("a", due_at=now() - timedelta(minutes=5))
    assert repo.notification_sent(task_id, nr.DUE) is False
    repo.mark_notified(task_id, nr.DUE)
    assert repo.notification_sent(task_id, nr.DUE) is True
    repo.defer(task_id, 1)
    assert repo.notification_sent(task_id, nr.DUE) is False, "연기하면 알림이 초기화된다"


def test_event_body_lists_remaining_steps(repo):
    task = repo.get(repo.create_task("만기해지", account_ref="9250",
                                     type_key="maturity_close",
                                     due_at=now() - timedelta(minutes=1)))
    event = nr.build_event(task, nr.DUE)
    assert "9250" in event.title
    assert "남은 단계 5" in event.body


def test_eod_window(repo):
    ref = now().replace(hour=17, minute=10, second=0, microsecond=0)
    assert nr.eod_window(cfg(), ref) is True
    assert nr.eod_window(cfg(), ref.replace(hour=14)) is False


def test_eod_event_highlights_high_risk(repo):
    risky = repo.get(repo.create_task("만기해지", account_ref="9250",
                                      type_key="maturity_close"))
    event = nr.build_eod_event([risky], [risky])
    assert "고위험 미완료 1건" in event.body
    assert event.urgent is True


# ------------------------------------------------------------------ 백업/CSV
def test_backup_creates_file_and_prunes(db, tmp_path):
    for _ in range(4):
        backup.backup_db(db, tmp_path, tag="test", keep=2)
    files = list(tmp_path.glob("taskmate_*.db"))
    assert 1 <= len(files) <= 2


def test_csv_roundtrip(repo, tmp_path):
    repo.create_task("만기해지·전량매도", account_ref="9250", type_key="maturity_close",
                     urgent=True, memo="전액 출금")
    path = tmp_path / "out.csv"
    assert backup.export_csv(repo, path) == 1

    imported, errors = backup.import_csv(repo, path)
    assert imported == 1 and errors == []
    copies = repo.list_tasks("all", search="만기해지")
    assert len(copies) == 2
    assert copies[0].account_ref == "9250"
    assert len(copies[0].steps) == 5


def test_csv_import_skips_bad_rows(repo, tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("title,due_at\n,2026-01-01 10:00\n정상 업무,2026-01-01 10:00\n",
                    encoding="utf-8")
    imported, errors = backup.import_csv(repo, path)
    assert imported == 1
    assert len(errors) == 1


def test_restore_keeps_safety_copy(db, tmp_path):
    src = tmp_path / "taskmate.db"
    src.write_bytes(b"original")
    snapshot = tmp_path / "taskmate_2026_auto.db"
    snapshot.write_bytes(b"backup")
    safety = backup.restore_backup(src, snapshot)
    assert src.read_bytes() == b"backup"
    assert safety.read_bytes() == b"original"


# ------------------------------------------------- 시나리오 3 (18항) Notion
class _OfflineClient(NotionClient):
    def __init__(self):
        super().__init__("secret_token", "db123")

    def push(self, task):
        raise NotionError("네트워크 오류: [Errno -3] Temporary failure in name resolution")


class _OnlineClient(NotionClient):
    def __init__(self):
        super().__init__("secret_token", "db123")
        self.pushed = []

    def push(self, task):
        self.pushed.append(task.id)
        return f"page-{task.id}"


def test_local_work_continues_when_notion_fails(repo):
    task_id = repo.create_task("만기해지", account_ref="9250",
                               type_key="maturity_close", sync_pending=True)
    result = sync_pending(repo, _OfflineClient())
    assert result.failed == 1 and result.ok == 0

    task = repo.get(task_id)
    assert task.sync_state == SyncState.FAILED.value
    assert task.title == "만기해지", "로컬 데이터는 그대로 유지된다"

    repo.update_task(task_id, memo="오프라인 중에도 수정 가능")
    assert repo.get(task_id).memo == "오프라인 중에도 수정 가능"


def test_retry_after_recovery(repo):
    task_id = repo.create_task("만기해지", type_key="maturity_close", sync_pending=True)
    sync_pending(repo, _OfflineClient())
    assert repo.get(task_id).sync_state == SyncState.FAILED.value

    online = _OnlineClient()
    result = sync_pending(repo, online)
    assert result.ok == 1 and result.failed == 0
    task = repo.get(task_id)
    assert task.sync_state == SyncState.SYNCED.value
    assert task.notion_page_id == f"page-{task_id}"


def test_no_duplicate_page_on_resync(repo):
    task_id = repo.create_task("증액", type_key="increase", sync_pending=True)
    online = _OnlineClient()
    sync_pending(repo, online)
    repo.update_task(task_id, memo="변경")   # 다시 pending 이 된다
    sync_pending(repo, online)
    assert repo.get(task_id).notion_page_id == f"page-{task_id}"
    assert online.pushed == [task_id, task_id]


def test_sync_disabled_tasks_are_not_queued(repo):
    repo.create_task("연동 안 함", type_key="general")     # sync_pending=False
    assert repo.pending_sync() == []


def test_notion_properties_mapping(repo):
    task_id = repo.create_task("만기해지", account_ref="9250", type_key="maturity_close",
                               urgent=True, memo="메모", due_at=now())
    props = NotionClient("t", "d").properties_for(repo.get(task_id))
    assert props["업무명"]["title"][0]["text"]["content"] == "만기해지"
    assert props["계좌 식별번호"]["rich_text"][0]["text"]["content"] == "9250"
    assert props["긴급 여부"]["select"]["name"] == "긴급"
    assert props["로컬 업무 ID"]["number"] == task_id
    assert "☐ 고객 의사 확인" in props["후속 단계"]["rich_text"][0]["text"]["content"]


def test_counters_include_sync_backlog(repo):
    repo.create_task("a", sync_pending=True)
    assert repo.counters()["sync_pending"] == 1
