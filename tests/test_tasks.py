"""업무 생성·상태·완료 검증 (요구사항 3·4·18-1)."""
from datetime import datetime, timedelta

from taskmate.core.enums import Bucket, Color, Status
from taskmate.core.repo import bucket_of, color_of, derive_status
from taskmate.core.util import mask_account_ref, now


def test_quick_add_title_only(repo):
    """제목 한 줄만으로 저장되어야 한다."""
    task_id = repo.create_task("9250 만기해지 전량매도")
    task = repo.get(task_id)
    assert task.title == "9250 만기해지 전량매도"
    assert task.status == Status.RECEIVED.value
    assert task.urgent is False
    assert task.source == "phone"


def test_account_number_is_masked_before_storage():
    """전체 계좌번호는 저장 계층에 도달하지 않는다."""
    assert mask_account_ref("123-45-6789012") == "123-45-9012"
    assert mask_account_ref("9250") == "9250"
    assert mask_account_ref("계좌 1234567890 만기") == "계좌 7890 만기"


def test_masking_applied_on_create(repo):
    task_id = repo.create_task("만기해지", account_ref="110123456789")
    assert repo.get(task_id).account_ref == "6789"


def test_template_applied_on_type(repo):
    task_id = repo.create_task("만기해지·전량매도", type_key="maturity_close")
    task = repo.get(task_id)
    assert [s.name for s in task.steps][:2] == ["고객 의사 확인", "매도 요청 전달"]
    assert all(s.required for s in task.steps)


def test_status_derives_from_first_open_step(repo):
    task_id = repo.create_task("만기해지", type_key="maturity_close")
    task = repo.get(task_id)
    # 첫 단계가 '고객 의사 확인' → 외부 회신 대기
    assert task.status == Status.EXTERNAL.value

    repo.set_step_done(task.steps[0].id, True)
    assert repo.get(task_id).status == Status.HANDOFF.value  # 매도 요청 전달

    repo.set_step_done(task.steps[1].id, True)
    assert repo.get(task_id).status == Status.ASSIGNEE.value  # 매도 체결 확인


def test_manual_status_is_not_overwritten(repo):
    task_id = repo.create_task("증액", type_key="increase")
    repo.set_status(task_id, Status.SYSTEM_ENTRY.value, manual=True)
    task = repo.get(task_id)
    repo.set_step_done(task.steps[0].id, True)
    assert repo.get(task_id).status == Status.SYSTEM_ENTRY.value


def test_derive_status_without_steps():
    assert derive_status([]) == Status.RECEIVED.value


# ------------------------------------------------------- 시나리오 1 (18항)
def test_scenario_1_cannot_complete_before_handoff(repo):
    task_id = repo.create_task(
        "만기해지·전량매도", account_ref="9250", type_key="maturity_close", urgent=True
    )
    ok, blockers = repo.complete_task(task_id)
    assert ok is False
    assert "매도 요청 전달" in blockers

    task = repo.get(task_id)
    repo.set_step_done(task.steps[0].id, True)   # 고객 의사 확인
    repo.set_step_done(task.steps[1].id, True)   # 매도 요청 전달
    ok, blockers = repo.complete_task(task_id)
    assert ok is False, "체결 확인이 남았으므로 여전히 완료 불가"
    assert "전체 매도 체결 확인" in blockers

    for step in repo.get(task_id).remaining_steps:
        repo.set_step_done(step.id, True)
    ok, blockers = repo.complete_task(task_id)
    assert ok is True and blockers == []
    assert repo.get(task_id).status == Status.DONE.value


def test_force_complete_records_reason_in_history(repo):
    task_id = repo.create_task("중도해지", type_key="early_close")
    ok, _ = repo.complete_task(task_id, force=True)
    assert ok
    details = [h.detail for h in repo.history(task_id)]
    assert any("강제 완료" in d for d in details)


def test_complete_next_step_shortcut(repo):
    task_id = repo.create_task("증액", type_key="increase")
    assert repo.complete_next_step(task_id) == "입금 확인"
    assert repo.complete_next_step(task_id) == "증액 정보 전산 입력"


# ------------------------------------------------------------- 정렬·색상
def _task(repo, **kwargs):
    return repo.get(repo.create_task(kwargs.pop("title", "t"), **kwargs))


def test_bucket_priority(repo):
    ref = now()
    overdue = _task(repo, title="지남", due_at=ref - timedelta(hours=2))
    urgent = _task(repo, title="긴급", urgent=True, due_at=ref + timedelta(days=5))
    today_task = _task(repo, title="오늘", due_at=ref + timedelta(hours=2))
    tomorrow = _task(repo, title="내일", due_at=ref + timedelta(days=1))
    later = _task(repo, title="나중", due_at=ref + timedelta(days=9))

    assert bucket_of(overdue, ref) == Bucket.OVERDUE
    assert bucket_of(urgent, ref) == Bucket.URGENT
    assert bucket_of(today_task, ref) == Bucket.TODAY
    assert bucket_of(tomorrow, ref) == Bucket.TOMORROW
    assert bucket_of(later, ref) == Bucket.SCHEDULED


def test_overdue_urgent_goes_to_overdue_bucket(repo):
    ref = now()
    task = _task(repo, title="지난 긴급", urgent=True, due_at=ref - timedelta(minutes=1))
    assert bucket_of(task, ref) == Bucket.OVERDUE


def test_list_sorted_overdue_first(repo):
    ref = now()
    _task(repo, title="나중", due_at=ref + timedelta(days=3))
    _task(repo, title="지남", due_at=ref - timedelta(hours=1))
    _task(repo, title="긴급", urgent=True, due_at=ref + timedelta(days=3))
    titles = [t.title for t in repo.list_tasks("all", ref=ref)]
    assert titles[:3] == ["지남", "긴급", "나중"]


def test_colors(repo):
    ref = datetime(2026, 8, 6, 10, 0)
    assert color_of(_task(repo, title="a", due_at=ref - timedelta(days=1)), ref) == Color.RED
    assert color_of(_task(repo, title="b", urgent=True, due_at=ref + timedelta(days=3)),
                    ref) == Color.RED
    assert color_of(_task(repo, title="c", due_at=ref + timedelta(hours=3)), ref) == Color.ORANGE
    waiting = _task(repo, title="d", type_key="assignee_check", due_at=ref + timedelta(days=3))
    assert color_of(waiting, ref) == Color.YELLOW
    entry = _task(repo, title="e", type_key="system_entry", due_at=ref + timedelta(days=3))
    assert color_of(entry, ref) == Color.BLUE


def test_counters(repo):
    ref = now()
    _task(repo, title="지남", due_at=ref - timedelta(hours=3))
    _task(repo, title="오늘", due_at=ref + timedelta(minutes=30))
    _task(repo, title="긴급", urgent=True, due_at=ref + timedelta(days=2))
    _task(repo, title="전산", type_key="system_entry", due_at=ref + timedelta(days=2))
    counts = repo.counters(ref)
    assert counts["overdue"] == 1
    assert counts["urgent"] == 1
    assert counts["today"] == 2      # 기한 초과 + 오늘 마감
    assert counts["system_entry"] == 1


def test_search_matches_account_memo_and_steps(repo):
    repo.create_task("만기해지", account_ref="9250", memo="전액 출금 요청",
                     type_key="maturity_close")
    assert len(repo.list_tasks("all", search="9250")) == 1
    assert len(repo.list_tasks("all", search="전액")) == 1
    assert len(repo.list_tasks("all", search="출금 일정")) == 1   # 단계명 검색
    assert len(repo.list_tasks("all", search="없는말")) == 0


def test_filter_keys(repo):
    ref = now()
    _task(repo, title="지남", due_at=ref - timedelta(hours=1))
    _task(repo, title="내일", due_at=ref + timedelta(days=1))
    assert [t.title for t in repo.list_tasks("overdue", ref=ref)] == ["지남"]
    assert [t.title for t in repo.list_tasks("tomorrow", ref=ref)] == ["내일"]
