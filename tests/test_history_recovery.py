"""이력·복구·안전장치 (요구사항 9·15·18-4·18-5)."""
from datetime import timedelta

from taskmate.core.enums import Status
from taskmate.core.util import now


def test_history_records_lifecycle(repo):
    task_id = repo.create_task("증액", type_key="increase")
    task = repo.get(task_id)
    repo.set_step_done(task.steps[0].id, True)
    repo.update_task(task_id, memo="입금 확인 완료")
    repo.defer(task_id, 1, reason="고객 요청")
    repo.complete_task(task_id, force=True)

    kinds = [h.kind for h in repo.history(task_id)]
    assert "created" in kinds
    assert "step" in kinds
    assert "memo" in kinds
    assert "deferred" in kinds
    assert "completed" in kinds
    assert all(h.at is not None for h in repo.history(task_id))


# ------------------------------------------------------- 시나리오 4 (18항)
def test_uncomplete_restores_previous_status(repo):
    task_id = repo.create_task("만기해지", type_key="maturity_close")
    task = repo.get(task_id)
    repo.set_step_done(task.steps[0].id, True)
    before = repo.get(task_id).status
    assert before == Status.HANDOFF.value

    repo.complete_task(task_id, force=True)
    assert repo.get(task_id).status == Status.DONE.value

    repo.uncomplete_task(task_id)
    restored = repo.get(task_id)
    assert restored.status == before
    assert restored.completed_at is None
    assert restored.is_open


def test_undo_last_action_completion(repo):
    task_id = repo.create_task("수수료 환급", type_key="fee_refund")
    repo.complete_task(task_id, force=True)
    assert repo.can_undo()
    label = repo.undo_last()
    assert "완료" in label
    assert repo.get(task_id).is_open


def test_undo_step_toggle(repo):
    task_id = repo.create_task("증액", type_key="increase")
    step_id = repo.get(task_id).steps[0].id
    repo.set_step_done(step_id, True)
    repo.undo_last()
    assert repo.get(task_id).steps[0].done is False


def test_soft_delete_and_restore(repo):
    task_id = repo.create_task("서류 수취", type_key="documents")
    repo.delete_task(task_id)
    assert repo.get(task_id).deleted_at is not None
    assert task_id not in [t.id for t in repo.open_tasks()]
    assert task_id in [t.id for t in repo.trashed_tasks()]

    repo.restore_task(task_id)
    assert repo.get(task_id).deleted_at is None
    assert task_id in [t.id for t in repo.open_tasks()]


def test_undo_restores_deleted_task(repo):
    task_id = repo.create_task("일반 업무")
    repo.delete_task(task_id)
    repo.undo_last()
    assert repo.get(task_id).deleted_at is None


def test_trash_purge_keeps_recent(repo):
    keep_id = repo.create_task("최근 삭제")
    old_id = repo.create_task("오래된 삭제")
    repo.delete_task(keep_id)
    repo.delete_task(old_id)
    # 31일 전에 삭제한 것으로 조작
    repo.db.execute(
        "UPDATE tasks SET deleted_at = ? WHERE id = ?",
        ((now() - timedelta(days=31)).strftime("%Y-%m-%d %H:%M:%S"), old_id),
    )
    removed = repo.purge_trash(keep_days=30)
    assert removed == 1
    assert repo.get(old_id) is None
    assert repo.get(keep_id) is not None


def test_completed_tasks_are_never_hard_deleted(repo):
    task_id = repo.create_task("완료 보존", type_key="general")
    repo.complete_task(task_id, force=True)
    repo.purge_trash(keep_days=0)
    assert repo.get(task_id) is not None


# ------------------------------------------------------- 시나리오 5 (18항)
def test_open_high_risk_detection(repo):
    repo.create_task("만기해지", account_ref="9250", type_key="maturity_close")
    repo.create_task("일반 문의", type_key="general")
    done_id = repo.create_task("매도", type_key="sell")
    repo.complete_task(done_id, force=True)

    risky = repo.open_high_risk()
    assert [t.title for t in risky] == ["만기해지"]
    assert risky[0].remaining_required, "남은 필수 단계를 경고창에 보여줄 수 있어야 한다"


def test_defer_requires_reason_is_recorded(repo):
    task_id = repo.create_task("중도해지", type_key="early_close")
    repo.defer(task_id, 1, reason="고객 서류 미비")
    task = repo.get(task_id)
    assert task.defer_reason == "고객 서류 미비"
    assert any("고객 서류 미비" in h.detail for h in repo.history(task_id))


def test_cancel_then_restore(repo):
    task_id = repo.create_task("청약철회", type_key="subscription_cancel")
    repo.cancel_task(task_id, "고객 철회 의사 없음")
    assert repo.get(task_id).status == Status.CANCELLED.value
    repo.undo_last()
    assert repo.get(task_id).is_open
