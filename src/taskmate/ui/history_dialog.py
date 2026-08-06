"""완료 업무 이력 · 휴지통 · 변경 이력 조회."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout, QWidget,
)

from ..core.context import AppContext
from ..core.enums import STATUS_LABELS
from ..core.util import fmt_dt


class HistoryDialog(QDialog):
    openTask = Signal(int)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("완료 업무 이력 · 휴지통")
        self.setMinimumSize(940, 640)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.done_tab = _TaskTable(ctx, "done", self)
        self.trash_tab = _TaskTable(ctx, "trash", self)
        self.tabs.addTab(self.done_tab, "완료·취소 이력")
        self.tabs.addTab(self.trash_tab, "휴지통 (30일 보관)")
        root.addWidget(self.tabs)

        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        root.addLayout(bottom)

        for tab in (self.done_tab, self.trash_tab):
            tab.openTask.connect(self.openTask.emit)


class _TaskTable(QWidget):
    openTask = Signal(int)
    COLUMNS = ["기한", "계좌", "제목", "유형", "상태", "완료·삭제 시각", "단계"]

    def __init__(self, ctx: AppContext, mode: str, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.mode = mode

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍 검색 (계좌·제목·메모)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.reload)
        top.addWidget(self.search, 1)

        if mode == "done":
            action = QPushButton("완료 취소 (선택 항목)")
            action.clicked.connect(self._uncomplete)
        else:
            action = QPushButton("복원 (선택 항목)")
            action.clicked.connect(self._restore)
        top.addWidget(action)
        detail_button = QPushButton("상세 열기")
        detail_button.clicked.connect(self._open_detail)
        top.addWidget(detail_button)
        root.addLayout(top)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.itemSelectionChanged.connect(self._show_history)
        self.table.doubleClicked.connect(self._open_detail)
        root.addWidget(self.table, 2)

        root.addWidget(QLabel("변경 이력"))
        self.history_view = QTextEdit()
        self.history_view.setReadOnly(True)
        self.history_view.setMaximumHeight(180)
        root.addWidget(self.history_view, 1)

        self.reload()

    def reload(self) -> None:
        tasks = self.ctx.repo.list_tasks(self.mode, self.search.text())
        self.table.setRowCount(len(tasks))
        for row, task in enumerate(tasks):
            done_count, total = task.step_progress
            closed_at = task.deleted_at if self.mode == "trash" else (
                task.completed_at or task.cancelled_at
            )
            values = [
                fmt_dt(task.due_at) or "-",
                task.account_ref or "-",
                task.title,
                task.type_label or task.type_key,
                STATUS_LABELS.get(task.status, task.status),
                fmt_dt(closed_at) or "-",
                f"{done_count}/{total}",
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, task.id)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.history_view.clear()

    def _selected_id(self) -> int | None:
        items = self.table.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def _show_history(self) -> None:
        task_id = self._selected_id()
        if task_id is None:
            return
        entries = self.ctx.repo.history(task_id)
        self.history_view.setPlainText(
            "\n".join(f"{e.at:%Y-%m-%d %H:%M}  [{e.kind}]  {e.detail}" for e in entries)
            or "이력이 없습니다."
        )

    def _uncomplete(self) -> None:
        task_id = self._selected_id()
        if task_id is None:
            QMessageBox.information(self, "선택 필요", "항목을 선택해 주세요.")
            return
        self.ctx.repo.uncomplete_task(task_id)
        self.reload()
        QMessageBox.information(self, "복원", "완료를 취소하고 이전 상태로 되돌렸습니다.")

    def _restore(self) -> None:
        task_id = self._selected_id()
        if task_id is None:
            QMessageBox.information(self, "선택 필요", "항목을 선택해 주세요.")
            return
        self.ctx.repo.restore_task(task_id)
        self.reload()

    def _open_detail(self) -> None:
        task_id = self._selected_id()
        if task_id is not None:
            self.openTask.emit(task_id)
