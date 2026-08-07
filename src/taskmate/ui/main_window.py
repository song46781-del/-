"""오늘의 업무 대시보드. 열자마자 오늘 처리할 일이 보이는 것이 유일한 목표다."""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QStatusBar, QVBoxLayout, QWidget,
)

from ..core.context import AppContext
from ..core.notion import sync_pending
from ..core.util import now
from .dialogs import ask_defer_reason, confirm_exit_with_high_risk, confirm_force_complete
from .icons import app_icon
from .quick_add import QuickAddDialog
from .style import STAT_QSS_TEMPLATE, palette
from .task_detail import TaskDetailDialog

STAT_CARDS = [
    ("today", "오늘 할 일", "orange"),
    ("urgent", "긴급 업무", "red"),
    ("overdue", "기한 초과", "red"),
    ("waiting", "담당자 회신 대기", "yellow"),
    ("system_entry", "전산 입력 대기", "blue"),
]

FILTERS = [
    ("today", "오늘"), ("overdue", "기한 초과"), ("urgent", "긴급"),
    ("tomorrow", "내일"), ("week", "이번 주"), ("system_entry", "전산 입력"),
    ("handoff", "전달 대기"), ("waiting", "회신 대기"), ("high_risk", "고위험"),
    ("open", "전체 미완료"), ("done", "완료"), ("trash", "휴지통"),
]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.filter_key = "today"
        self.mini_window = None
        self.notifier = None
        self._sync_thread: QThread | None = None
        self._force_quit = False

        self.setWindowTitle("업무 요청 관리")
        self.setWindowIcon(app_icon())
        self.resize(1120, 800)
        self._build()
        self._install_shortcuts()
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 10)
        root.setSpacing(10)

        root.addLayout(self._build_toolbar())
        root.addLayout(self._build_stats())
        root.addLayout(self._build_filters())
        root.addLayout(self._build_search())

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.SingleSelection)
        self.list_widget.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        root.addWidget(self.list_widget, 1)

        self.setStatusBar(QStatusBar())
        self.empty_label = QLabel()
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet("color:#6d6d6d;font-size:12pt;padding:40px;")
        root.addWidget(self.empty_label)
        self.empty_label.hide()

    def _build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        title = QLabel("업무 요청 관리")
        title.setObjectName("h1")
        bar.addWidget(title)
        bar.addStretch(1)

        quick = QPushButton("＋ 빠른 등록  (Ctrl+Shift+Space)")
        quick.setObjectName("primary")
        quick.clicked.connect(self.open_quick_add)
        bar.addWidget(quick)

        self.undo_button = QPushButton("실행 취소 (Ctrl+Z)")
        self.undo_button.clicked.connect(self.undo)
        bar.addWidget(self.undo_button)

        self.sync_button = QPushButton("Notion 동기화")
        self.sync_button.clicked.connect(self.sync_now)
        bar.addWidget(self.sync_button)

        for text, handler in (
            ("미니창", self.toggle_mini),
            ("반복 업무", self.open_recurring),
            ("이력·휴지통", self.open_history),
            ("설정", self.open_settings),
        ):
            button = QPushButton(text)
            button.clicked.connect(handler)
            bar.addWidget(button)
        return bar

    def _build_stats(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(10)
        self.stat_widgets: dict[str, QLabel] = {}
        for key, label, color_key in STAT_CARDS:
            card = QFrame()
            card.setObjectName("statCard")
            card.setCursor(Qt.PointingHandCursor)
            card.setStyleSheet(STAT_QSS_TEMPLATE.format(**palette(color_key)))
            card.setMinimumHeight(92)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(10, 8, 10, 8)
            card_layout.setSpacing(0)
            value = QLabel("0")
            value.setObjectName("statValue")
            value.setAlignment(Qt.AlignCenter)
            name = QLabel(label)
            name.setObjectName("statLabel")
            name.setAlignment(Qt.AlignCenter)
            card_layout.addWidget(value)
            card_layout.addWidget(name)
            card.mousePressEvent = lambda _event, k=key: self.set_filter(_stat_filter(k))
            self.stat_widgets[key] = value
            layout.addWidget(card)
        return layout

    def _build_filters(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(6)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        for key, label in FILTERS:
            button = QPushButton(label)
            button.setObjectName("filter")
            button.setCheckable(True)
            button.setChecked(key == self.filter_key)
            button.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.filter_group.addButton(button)
            layout.addWidget(button)
            if key == self.filter_key:
                self._checked_button = button
        layout.addStretch(1)
        return layout

    def _build_search(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("🔍 계좌·고객·제목·메모·단계 검색 (Ctrl+F)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda: self._debounce.start(220))
        layout.addWidget(self.search_edit, 1)

        self.type_filter = QComboBox()
        self.type_filter.addItem("모든 업무 유형", "")
        for item in self.ctx.repo.task_types():
            self.type_filter.addItem(item["label"], item["key"])
        self.type_filter.currentIndexChanged.connect(self.refresh)
        layout.addWidget(self.type_filter)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self.refresh)
        return layout

    def _install_shortcuts(self) -> None:
        pairs = [
            ("Ctrl+N", self.open_quick_add),
            ("Ctrl+Shift+Space", self.open_quick_add),
            ("F5", self.refresh),
            ("Ctrl+Z", self.undo),
            ("Ctrl+F", lambda: self.search_edit.setFocus()),
            ("Ctrl+M", self.toggle_mini),
            ("Ctrl+,", self.open_settings),
        ]
        for sequence, handler in pairs:
            QShortcut(QKeySequence(sequence), self, activated=handler)
        QShortcut(QKeySequence("Return"), self.list_widget, activated=self._open_selected)
        QShortcut(QKeySequence("Space"), self.list_widget, activated=self._complete_selected_step)

    # ------------------------------------------------------------------ 갱신
    def set_filter(self, key: str) -> None:
        self.filter_key = key
        for button in self.filter_group.buttons():
            button.setChecked(button.text() == dict(FILTERS).get(key, ""))
        self.refresh()

    def refresh(self) -> None:
        ref = now()
        counts = self.ctx.repo.counters(ref)
        for key, label in self.stat_widgets.items():
            label.setText(str(counts.get(key, 0)))

        tasks = self.ctx.repo.list_tasks(
            self.filter_key, self.search_edit.text(), self.type_filter.currentData() or "", ref
        )
        self.list_widget.setUpdatesEnabled(False)
        self.list_widget.clear()
        for task in tasks:
            from .task_row import TaskRow
            row = TaskRow(task)
            row.openDetail.connect(self.open_detail)
            row.completeNext.connect(self.complete_next_step)
            row.completeTask.connect(self.complete_task)
            row.deferTask.connect(self.defer_task)
            row.uncompleteTask.connect(self.uncomplete_task)
            item = QListWidgetItem(self.list_widget)
            item.setData(Qt.UserRole, task.id)
            item.setSizeHint(row.sizeHint())
            self.list_widget.addItem(item)
            self.list_widget.setItemWidget(item, row)
        self.list_widget.setUpdatesEnabled(True)

        self.empty_label.setVisible(not tasks)
        self.list_widget.setVisible(bool(tasks))
        self.empty_label.setText(
            "처리할 업무가 없습니다 👍\nCtrl+Shift+Space 로 새 업무를 등록할 수 있습니다."
            if self.filter_key in ("today", "open") else "조건에 맞는 업무가 없습니다."
        )

        self.undo_button.setEnabled(self.ctx.repo.can_undo())
        self.undo_button.setToolTip(
            f"되돌리기: {self.ctx.repo.undo_label()}" if self.ctx.repo.can_undo() else "되돌릴 동작 없음"
        )
        pending = counts.get("sync_pending", 0)
        enabled = self.ctx.settings.get_bool("notion_enabled")
        self.sync_button.setVisible(enabled)
        self.sync_button.setText(f"Notion 동기화 ({pending})" if pending else "Notion 동기화")

        self.statusBar().showMessage(
            f"미완료 {len(self.ctx.repo.open_tasks())}건 · 표시 {len(tasks)}건 · "
            f"마지막 갱신 {ref:%H:%M:%S}"
        )
        if self.mini_window is not None and self.mini_window.isVisible():
            self.mini_window.refresh()
        if self.notifier is not None:
            self.notifier.refresh_badge()

    # ------------------------------------------------------------------ 동작
    def open_quick_add(self) -> None:
        dialog = QuickAddDialog(self.ctx, self)
        dialog.saved.connect(lambda _id: self.refresh())
        self.show_normal()
        dialog.exec()
        self.refresh()

    def open_detail(self, task_id: int) -> None:
        dialog = TaskDetailDialog(self.ctx, task_id, self)
        dialog.changed.connect(self.refresh)
        dialog.exec()
        self.refresh()

    def complete_next_step(self, task_id: int) -> None:
        name = self.ctx.repo.complete_next_step(task_id)
        if name:
            self.statusBar().showMessage(f"단계 완료: {name}", 4000)
        self.refresh()

    def complete_task(self, task_id: int) -> None:
        ok, blockers = self.ctx.repo.complete_task(task_id)
        if not ok:
            task = self.ctx.repo.get(task_id)
            if task is None or not confirm_force_complete(self, task, blockers):
                return
            self.ctx.repo.complete_task(task_id, force=True)
        self.refresh()

    def uncomplete_task(self, task_id: int) -> None:
        self.ctx.repo.uncomplete_task(task_id)
        self.refresh()

    def defer_task(self, task_id: int) -> None:
        task = self.ctx.repo.get(task_id)
        if task is None:
            return
        reason = ""
        if task.high_risk:
            reason = ask_defer_reason(self, task)
            if reason is None:
                return
        self.ctx.repo.defer(task_id, 1, reason or "")
        self.refresh()

    def undo(self) -> None:
        if not self.ctx.repo.can_undo():
            self.statusBar().showMessage("되돌릴 동작이 없습니다.", 3000)
            return
        label = self.ctx.repo.undo_last()
        self.statusBar().showMessage(f"되돌림: {label}", 4000)
        self.refresh()

    def _selected_task_id(self) -> int | None:
        item = self.list_widget.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _open_selected(self) -> None:
        task_id = self._selected_task_id()
        if task_id:
            self.open_detail(task_id)

    def _complete_selected_step(self) -> None:
        task_id = self._selected_task_id()
        if task_id:
            self.complete_next_step(task_id)

    # ------------------------------------------------------------------ 창
    def toggle_mini(self) -> None:
        from .mini_window import MiniWindow
        if self.mini_window is None:
            self.mini_window = MiniWindow(self.ctx)
            self.mini_window.openDetail.connect(self._mini_open)
            self.mini_window.openMain.connect(self.show_normal)
        if self.mini_window.isVisible():
            self.mini_window.hide()
            self.ctx.settings.set("mini_visible", False)
        else:
            self.mini_window.refresh()
            self.mini_window.place_default()
            self.mini_window.show()
            self.ctx.settings.set("mini_visible", True)

    def _mini_open(self, task_id: int) -> None:
        self.show_normal()
        self.open_detail(task_id)

    def show_normal(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_recurring(self) -> None:
        from .recurring_dialog import RecurringDialog
        dialog = RecurringDialog(self.ctx, self)
        dialog.exec()
        self.refresh()

    def open_history(self) -> None:
        from .history_dialog import HistoryDialog
        dialog = HistoryDialog(self.ctx, self)
        dialog.openTask.connect(self.open_detail)
        dialog.exec()
        self.refresh()

    def open_settings(self) -> None:
        from .settings_dialog import SettingsDialog
        dialog = SettingsDialog(self.ctx, self)
        dialog.exec()
        self._reload_type_filter()
        if self.mini_window is not None:
            self.mini_window.apply_always_on_top(
                self.ctx.settings.get_bool("mini_always_on_top", True)
            )
        self.refresh()

    def _reload_type_filter(self) -> None:
        current = self.type_filter.currentData()
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("모든 업무 유형", "")
        for item in self.ctx.repo.task_types():
            self.type_filter.addItem(item["label"], item["key"])
        index = self.type_filter.findData(current)
        self.type_filter.setCurrentIndex(max(0, index))
        self.type_filter.blockSignals(False)

    # ------------------------------------------------------------------ 동기화
    def sync_now(self) -> None:
        client = self.ctx.notion_client()
        if client is None:
            QMessageBox.information(
                self, "Notion 연동",
                "설정 › Notion 탭에서 연동을 켜고 토큰·데이터베이스 ID 를 입력해 주세요.",
            )
            return
        if self._sync_thread is not None:
            return
        self.sync_button.setEnabled(False)
        self.sync_button.setText("동기화 중…")

        self._sync_thread = QThread(self)
        worker = _SyncWorker(self.ctx, client)
        worker.moveToThread(self._sync_thread)
        self._sync_thread.started.connect(worker.run)
        worker.finished.connect(self._on_sync_done)
        worker.finished.connect(self._sync_thread.quit)
        worker.finished.connect(worker.deleteLater)
        self._sync_thread.finished.connect(self._sync_thread.deleteLater)
        self._worker = worker
        self._sync_thread.start()

    def _on_sync_done(self, ok: int, failed: int, errors: list) -> None:
        self._sync_thread = None
        self.sync_button.setEnabled(True)
        message = f"Notion 동기화: 성공 {ok}건, 실패 {failed}건"
        self.statusBar().showMessage(message, 6000)
        if failed:
            QMessageBox.warning(
                self, "동기화 실패",
                message + "\n\n로컬 데이터는 그대로 유지됩니다. 인터넷 복구 후 다시 시도하세요.\n\n"
                + "\n".join(errors[:5]),
            )
        self.refresh()

    # ------------------------------------------------------------------ 종료
    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._force_quit and self.ctx.settings.get_bool("warn_exit_high_risk", True):
            risky = self.ctx.repo.open_high_risk()
            if risky and not confirm_exit_with_high_risk(self, risky):
                event.ignore()
                return
        try:
            self.ctx.backup("exit")
        except Exception as exc:
            print(f"종료 백업 실패: {exc}")
        if self.mini_window is not None:
            self.mini_window.close()
        if self.notifier is not None:
            self.notifier.stop()
        event.accept()
        QApplication.quit()


class _SyncWorker(QObject):
    finished = Signal(int, int, list)

    def __init__(self, ctx: AppContext, client) -> None:
        super().__init__()
        self.ctx = ctx
        self.client = client

    def run(self) -> None:
        try:
            result = sync_pending(self.ctx.repo, self.client)
            self.finished.emit(result.ok, result.failed, result.errors)
        except Exception as exc:   # 동기화 실패가 앱을 죽이지 않게 한다
            self.finished.emit(0, 0, [str(exc)])


def _stat_filter(key: str) -> str:
    return {"today": "today", "urgent": "urgent", "overdue": "overdue",
            "waiting": "waiting", "system_entry": "system_entry"}.get(key, "today")
