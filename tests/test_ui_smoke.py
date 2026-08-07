"""오프스크린 UI 스모크 테스트.

실제 클릭을 흉내내어 '창이 뜨는지'가 아니라 '동작이 데이터를 바꾸는지'를 본다.
"""
import os
from datetime import timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from taskmate.core.context import AppContext  # noqa: E402
from taskmate.core.util import now  # noqa: E402
from taskmate.ui.main_window import MainWindow  # noqa: E402
from taskmate.ui.mini_window import MAX_ITEMS, MiniWindow  # noqa: E402
from taskmate.ui.quick_add import QuickAddDialog  # noqa: E402
from taskmate.ui.task_detail import TaskDetailDialog  # noqa: E402
from taskmate.ui.task_row import TaskRow  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKMATE_HOME", str(tmp_path))
    context = AppContext(tmp_path / "test.db")
    # 종료 경고는 모달 대화상자라 헤드리스 테스트를 멈춘다. 전용 테스트에서만 켠다.
    context.settings.set("warn_exit_high_risk", False)
    yield context
    context.close()


def test_quick_add_saves_with_title_only(qapp, ctx):
    dialog = QuickAddDialog(ctx)
    dialog.title_edit.setText("9250 만기해지 전량매도")
    dialog.save()
    tasks = ctx.repo.open_tasks()
    assert len(tasks) == 1
    assert tasks[0].title == "9250 만기해지 전량매도"
    dialog.deleteLater()


def test_quick_add_shows_template_preview(qapp, ctx):
    dialog = QuickAddDialog(ctx)
    index = dialog.type_combo.findData("maturity_close")
    dialog.type_combo.setCurrentIndex(index)
    assert "고객 의사 확인" in dialog.preview_label.text()
    assert "5개" in dialog.preview_label.text()
    dialog.deleteLater()


def test_quick_add_masks_account_live(qapp, ctx):
    dialog = QuickAddDialog(ctx)
    dialog.account_edit.setText("110123456789")
    assert "6789" in dialog.account_hint.text()
    dialog.title_edit.setText("계좌 마스킹 확인")
    dialog.save()
    assert ctx.repo.open_tasks()[0].account_ref == "6789"
    dialog.deleteLater()


def test_quick_add_rejects_empty_title(qapp, ctx):
    dialog = QuickAddDialog(ctx)
    dialog.save()
    assert ctx.repo.open_tasks() == []
    assert "제목" in dialog.status_label.text()
    dialog.deleteLater()


def test_main_window_counters_and_rows(qapp, ctx):
    ref = now()
    ctx.repo.create_task("지난 업무", due_at=ref - timedelta(hours=2))
    ctx.repo.create_task("긴급 업무", urgent=True, due_at=ref + timedelta(days=2))
    window = MainWindow(ctx)
    window.set_filter("open")
    assert window.stat_widgets["overdue"].text() == "1"
    assert window.stat_widgets["urgent"].text() == "1"
    assert window.list_widget.count() == 2
    first_row = window.list_widget.itemWidget(window.list_widget.item(0))
    assert isinstance(first_row, TaskRow)
    assert first_row.task.title == "지난 업무"
    window.close()


def test_main_window_filter_and_search(qapp, ctx):
    ref = now()
    ctx.repo.create_task("만기해지", account_ref="9250", type_key="maturity_close",
                         due_at=ref + timedelta(days=1))
    ctx.repo.create_task("일반 문의", due_at=ref + timedelta(days=1))
    window = MainWindow(ctx)
    window.set_filter("tomorrow")
    assert window.list_widget.count() == 2
    window.search_edit.setText("9250")
    window.refresh()
    assert window.list_widget.count() == 1
    window.close()


def test_row_next_step_button_updates_data(qapp, ctx):
    task_id = ctx.repo.create_task("증액", type_key="increase")
    window = MainWindow(ctx)
    window.set_filter("open")
    window.complete_next_step(task_id)
    assert ctx.repo.get(task_id).steps[0].done is True
    window.close()


def test_complete_blocked_from_main_list(qapp, ctx, monkeypatch):
    """필수 단계가 남으면 경고를 거치지 않는 한 완료되지 않는다."""
    task_id = ctx.repo.create_task("만기해지", type_key="maturity_close")
    window = MainWindow(ctx)
    monkeypatch.setattr("taskmate.ui.main_window.confirm_force_complete",
                        lambda *args, **kwargs: False)
    window.complete_task(task_id)
    assert ctx.repo.get(task_id).is_open is True

    monkeypatch.setattr("taskmate.ui.main_window.confirm_force_complete",
                        lambda *args, **kwargs: True)
    window.complete_task(task_id)
    assert ctx.repo.get(task_id).is_done is True
    window.close()


def test_defer_high_risk_requires_reason(qapp, ctx, monkeypatch):
    task_id = ctx.repo.create_task("중도해지", type_key="early_close",
                                   due_at=now() + timedelta(hours=1))
    before = ctx.repo.get(task_id).due_at
    window = MainWindow(ctx)

    monkeypatch.setattr("taskmate.ui.main_window.ask_defer_reason", lambda *a, **k: None)
    window.defer_task(task_id)
    assert ctx.repo.get(task_id).due_at == before, "사유를 취소하면 연기되지 않는다"

    monkeypatch.setattr("taskmate.ui.main_window.ask_defer_reason", lambda *a, **k: "서류 미비")
    window.defer_task(task_id)
    assert ctx.repo.get(task_id).due_at == before + timedelta(days=1)
    assert ctx.repo.get(task_id).defer_reason == "서류 미비"
    window.close()


def test_undo_button_state(qapp, ctx):
    window = MainWindow(ctx)
    assert window.undo_button.isEnabled() is False
    ctx.repo.create_task("되돌리기 대상")
    window.refresh()
    assert window.undo_button.isEnabled() is True
    window.undo()
    assert ctx.repo.open_tasks() == []
    window.close()


def test_task_detail_step_toggle_and_save(qapp, ctx):
    task_id = ctx.repo.create_task("증액", type_key="increase")
    dialog = TaskDetailDialog(ctx, task_id)
    step_id = ctx.repo.get(task_id).steps[0].id
    dialog._toggle_step(step_id, True)
    assert ctx.repo.get(task_id).steps[0].done is True

    dialog.title_edit.setText("증액 500만원")
    dialog.memo_edit.setPlainText("입금 확인함")
    dialog.save()
    task = ctx.repo.get(task_id)
    assert task.title == "증액 500만원"
    assert task.memo == "입금 확인함"
    dialog.deleteLater()


def test_task_detail_add_and_remove_step(qapp, ctx):
    task_id = ctx.repo.create_task("일반 업무")
    dialog = TaskDetailDialog(ctx, task_id)
    dialog.new_step_edit.setText("과장님 보고")
    dialog._add_step()
    assert [s.name for s in ctx.repo.get(task_id).steps] == ["과장님 보고"]
    dialog._remove_step(ctx.repo.get(task_id).steps[0].id)
    assert ctx.repo.get(task_id).steps == []
    dialog.deleteLater()


def test_mini_window_caps_at_seven(qapp, ctx):
    for index in range(10):
        ctx.repo.create_task(f"업무 {index}", due_at=now())
    mini = MiniWindow(ctx)
    mini.refresh()
    assert mini.items_layout.count() == MAX_ITEMS
    assert "외 3건" in mini.more_label.text()
    mini.close()


def test_mini_window_empty_state(qapp, ctx):
    mini = MiniWindow(ctx)
    mini.refresh()
    assert mini.more_label.text() == ""
    assert "없습니다" in mini.items_layout.itemAt(0).widget().text()
    mini.close()


def test_exit_warning_shown_for_high_risk(qapp, ctx, monkeypatch):
    ctx.settings.set("warn_exit_high_risk", True)
    ctx.repo.create_task("만기해지", account_ref="9250", type_key="maturity_close")
    window = MainWindow(ctx)
    seen = {}

    def fake_confirm(parent, tasks):
        seen["tasks"] = tasks
        return False   # '계속 작업' 선택

    monkeypatch.setattr("taskmate.ui.main_window.confirm_exit_with_high_risk", fake_confirm)

    class _Event:
        def __init__(self):
            self.ignored = False

        def ignore(self):
            self.ignored = True

        def accept(self):
            pass

    event = _Event()
    window.closeEvent(event)
    assert event.ignored is True
    assert [t.title for t in seen["tasks"]] == ["만기해지"]
    window._force_quit = True
    window.close()


def test_notifier_fires_once_per_kind(qapp, ctx, monkeypatch):
    from taskmate.ui.notifier import Notifier

    ctx.settings.set("popup_on_notify", False)
    task_id = ctx.repo.create_task("기한 지난 업무", due_at=now() - timedelta(minutes=5))
    notifier = Notifier(ctx)
    events = []
    monkeypatch.setattr(notifier, "emit_event", lambda event: events.append(event))

    notifier.check()
    notifier.check()
    assert len(events) == 1
    assert events[0].task_id == task_id
    assert "처리기한 도달" in events[0].title
    notifier.stop()
