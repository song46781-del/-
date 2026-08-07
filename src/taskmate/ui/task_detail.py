"""업무 상세화면. 후속 단계·이력·완료 검증이 모두 여기서 이뤄진다."""
from __future__ import annotations

from datetime import date

from PySide6.QtCore import QDate, Qt, QTime, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTextEdit, QTimeEdit, QVBoxLayout,
    QWidget,
)

from ..core.context import AppContext
from ..core.enums import SOURCE_LABELS, STATUS_LABELS, STATUS_ORDER, SYNC_LABELS, Source
from ..core.util import combine, fmt_dt
from .dialogs import confirm_force_complete, ask_defer_reason


class TaskDetailDialog(QDialog):
    changed = Signal()

    def __init__(self, ctx: AppContext, task_id: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.task_id = task_id
        self.setMinimumSize(720, 660)
        self._build()
        self.reload()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        root = QVBoxLayout(self)

        self.header = QLabel()
        self.header.setObjectName("h1")
        self.header.setWordWrap(True)
        root.addWidget(self.header)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        self.title_edit = QLineEdit()
        form.addRow("제목", self.title_edit)

        self.account_edit = QLineEdit()
        self.account_edit.setMaximumWidth(180)
        self.customer_edit = QLineEdit()
        self.customer_edit.setPlaceholderText("고객 별칭 권장 (실명·주민번호 입력 금지)")
        ident = QHBoxLayout()
        ident.addWidget(self.account_edit)
        ident.addWidget(QLabel("고객"))
        ident.addWidget(self.customer_edit, 1)
        form.addRow("계좌·식별번호", _wrap(ident))

        self.type_combo = QComboBox()
        for item in self.ctx.repo.task_types():
            self.type_combo.addItem(item["label"] + ("  ⚠고위험" if item["high_risk"] else ""),
                                    item["key"])
        self.apply_template_button = QPushButton("이 유형의 단계 추가")
        self.apply_template_button.clicked.connect(self._apply_template)
        type_row = QHBoxLayout()
        type_row.addWidget(self.type_combo, 1)
        type_row.addWidget(self.apply_template_button)
        form.addRow("업무 유형", _wrap(type_row))

        self.source_combo = QComboBox()
        for source in Source:
            self.source_combo.addItem(SOURCE_LABELS[source], source.value)
        self.urgent_check = QCheckBox("긴급")
        source_row = QHBoxLayout()
        source_row.addWidget(self.source_combo)
        source_row.addSpacing(12)
        source_row.addWidget(self.urgent_check)
        source_row.addStretch(1)
        form.addRow("요청 경로", _wrap(source_row))

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm")
        due_row = QHBoxLayout()
        due_row.addWidget(self.date_edit)
        due_row.addWidget(self.time_edit)
        due_row.addStretch(1)
        form.addRow("처리기한", _wrap(due_row))

        self.status_combo = QComboBox()
        self.status_combo.addItem("자동 (후속 단계 기준)", "")
        for status in STATUS_ORDER:
            self.status_combo.addItem(STATUS_LABELS[status], status.value)
        form.addRow("상태", self.status_combo)

        self.memo_edit = QTextEdit()
        self.memo_edit.setMinimumHeight(80)
        form.addRow("메모", self.memo_edit)
        root.addLayout(form)

        # -- 후속 단계
        steps_box = QGroupBox("후속 단계")
        steps_layout = QVBoxLayout(steps_box)
        self.steps_container = QVBoxLayout()
        self.steps_container.setSpacing(2)
        steps_layout.addLayout(self.steps_container)
        add_row = QHBoxLayout()
        self.new_step_edit = QLineEdit()
        self.new_step_edit.setPlaceholderText("추가할 단계 이름")
        self.new_step_edit.returnPressed.connect(self._add_step)
        self.new_step_required = QCheckBox("필수")
        self.new_step_required.setChecked(True)
        add_button = QPushButton("단계 추가")
        add_button.clicked.connect(self._add_step)
        add_row.addWidget(self.new_step_edit, 1)
        add_row.addWidget(self.new_step_required)
        add_row.addWidget(add_button)
        steps_layout.addLayout(add_row)
        root.addWidget(steps_box)

        # -- 이력
        history_box = QGroupBox("변경 이력")
        history_layout = QVBoxLayout(history_box)
        self.history_label = QLabel()
        self.history_label.setWordWrap(True)
        self.history_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(130)
        scroll.setWidget(self.history_label)
        history_layout.addWidget(scroll)
        self.sync_label = QLabel()
        self.sync_label.setObjectName("hint")
        history_layout.addWidget(self.sync_label)
        root.addWidget(history_box)

        # -- 버튼
        buttons = QHBoxLayout()
        self.save_button = QPushButton("저장 (Ctrl+S)")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save)
        self.complete_button = QPushButton("완료 처리")
        self.complete_button.clicked.connect(self.complete)
        self.defer_button = QPushButton("내일로 연기")
        self.defer_button.clicked.connect(self.defer)
        self.cancel_button = QPushButton("업무 취소")
        self.cancel_button.setObjectName("danger")
        self.cancel_button.clicked.connect(self.cancel_task)
        self.delete_button = QPushButton("삭제(휴지통)")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self.delete_task)
        close_button = QPushButton("닫기")
        close_button.clicked.connect(self.accept)
        for widget in (self.save_button, self.complete_button, self.defer_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        for widget in (self.cancel_button, self.delete_button, close_button):
            buttons.addWidget(widget)
        root.addLayout(buttons)

        self.save_button.setShortcut("Ctrl+S")

    # ------------------------------------------------------------------ 로드
    def reload(self) -> None:
        task = self.ctx.repo.get(self.task_id)
        if task is None:
            QMessageBox.warning(self, "업무 없음", "업무를 찾을 수 없습니다.")
            self.reject()
            return
        self.task = task

        badges = []
        if task.urgent:
            badges.append("🚨 긴급")
        if task.high_risk:
            badges.append("⚠ 고위험")
        if not task.is_open:
            badges.append(STATUS_LABELS.get(task.status, task.status))
        self.setWindowTitle(f"업무 상세 · {task.title}")
        self.header.setText(
            f"{('[' + task.account_ref + '] ') if task.account_ref else ''}{task.title}"
            + (f"    {' · '.join(badges)}" if badges else "")
        )

        self.title_edit.setText(task.title)
        self.account_edit.setText(task.account_ref)
        self.customer_edit.setText(task.customer_alias)
        _select_data(self.type_combo, task.type_key)
        _select_data(self.source_combo, task.source)
        self.urgent_check.setChecked(task.urgent)
        due = task.due_at
        if due:
            self.date_edit.setDate(QDate(due.year, due.month, due.day))
            self.time_edit.setTime(QTime(due.hour, due.minute))
        _select_data(self.status_combo, task.status if task.status_manual else "")
        self.memo_edit.setPlainText(task.memo)

        self._render_steps()
        self._render_history()

        editable = task.deleted_at is None
        for widget in (self.complete_button, self.defer_button, self.cancel_button):
            widget.setEnabled(editable and task.is_open)
        self.complete_button.setText(
            "완료 처리" if task.is_open else "완료 취소"
        )
        if not task.is_open:
            self.complete_button.setEnabled(editable)

    def _render_steps(self) -> None:
        while self.steps_container.count():
            item = self.steps_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                _clear_layout(item.layout())

        if not self.task.steps:
            empty = QLabel("등록된 후속 단계가 없습니다. 아래에서 추가하세요.")
            empty.setObjectName("hint")
            self.steps_container.addWidget(empty)
            return

        for step in self.task.steps:
            row = QHBoxLayout()
            check = QCheckBox(step.name + ("" if step.required else "  (선택)"))
            check.setChecked(step.done)
            check.setStyleSheet(
                "font-weight:700;color:#9e9e9e;text-decoration:line-through;" if step.done
                else ("font-weight:700;" if step.required else "color:#616161;")
            )
            check.toggled.connect(lambda checked, sid=step.id: self._toggle_step(sid, checked))
            row.addWidget(check, 1)
            stamp = QLabel(f"{step.done_at:%m/%d %H:%M}" if step.done_at else "")
            stamp.setObjectName("hint")
            row.addWidget(stamp)
            required_mark = QLabel("필수" if step.required else "선택")
            required_mark.setStyleSheet(
                "color:#c62828;font-weight:700;" if step.required else "color:#9e9e9e;"
            )
            row.addWidget(required_mark)
            remove = QPushButton("삭제")
            remove.setMaximumWidth(60)
            remove.clicked.connect(lambda _=False, sid=step.id: self._remove_step(sid))
            row.addWidget(remove)
            self.steps_container.addLayout(row)

    def _render_history(self) -> None:
        entries = self.ctx.repo.history(self.task_id)
        lines = [f"{e.at:%m/%d %H:%M}  {e.detail}" for e in reversed(entries)]
        self.history_label.setText("\n".join(lines) or "이력이 없습니다.")
        state = SYNC_LABELS.get(self.task.sync_state, self.task.sync_state)
        detail = f" (마지막 오류: {self.task.sync_error})" if self.task.sync_error else ""
        page = f" · 페이지 {self.task.notion_page_id[:8]}…" if self.task.notion_page_id else ""
        self.sync_label.setText(f"Notion 동기화: {state}{page}{detail}")

    # ------------------------------------------------------------------ 동작
    def _toggle_step(self, step_id: int, done: bool) -> None:
        self.ctx.repo.set_step_done(step_id, done)
        self.changed.emit()
        self.reload()

    def _add_step(self) -> None:
        name = self.new_step_edit.text().strip()
        if not name:
            return
        self.ctx.repo.add_step(self.task_id, name, self.new_step_required.isChecked())
        self.new_step_edit.clear()
        self.changed.emit()
        self.reload()

    def _remove_step(self, step_id: int) -> None:
        self.ctx.repo.remove_step(step_id)
        self.changed.emit()
        self.reload()

    def _apply_template(self) -> None:
        type_key = self.type_combo.currentData()
        self.ctx.repo.apply_template_to(self.task_id, type_key)
        self.changed.emit()
        self.reload()

    def save(self) -> None:
        date_value = self.date_edit.date()
        time_value = self.time_edit.time()
        due_at = combine(
            date(date_value.year(), date_value.month(), date_value.day()),
            f"{time_value.hour():02d}:{time_value.minute():02d}",
        )
        status_data = self.status_combo.currentData()
        fields = dict(
            title=self.title_edit.text().strip() or self.task.title,
            account_ref=self.account_edit.text(),
            customer_alias=self.customer_edit.text(),
            type_key=self.type_combo.currentData(),
            source=self.source_combo.currentData(),
            urgent=self.urgent_check.isChecked(),
            due_at=fmt_dt(due_at),
            memo=self.memo_edit.toPlainText(),
        )
        if status_data:
            fields["status"] = status_data
            fields["status_manual"] = True
        else:
            fields["status_manual"] = False
        self.ctx.repo.update_task(self.task_id, **fields)
        self.changed.emit()
        self.reload()

    def complete(self) -> None:
        if not self.task.is_open:
            self.ctx.repo.uncomplete_task(self.task_id)
            self.changed.emit()
            self.reload()
            return
        ok, blockers = self.ctx.repo.complete_task(self.task_id)
        if not ok:
            if not confirm_force_complete(self, self.task, blockers):
                return
            self.ctx.repo.complete_task(self.task_id, force=True, complete_steps=False)
        self.changed.emit()
        self.reload()

    def defer(self) -> None:
        reason = ""
        if self.task.high_risk:
            reason = ask_defer_reason(self, self.task)
            if reason is None:
                return
        self.ctx.repo.defer(self.task_id, 1, reason or "")
        self.changed.emit()
        self.reload()

    def cancel_task(self) -> None:
        reason, ok = QInputDialog.getText(self, "업무 취소", "취소 사유(선택):")
        if not ok:
            return
        self.ctx.repo.cancel_task(self.task_id, reason.strip())
        self.changed.emit()
        self.reload()

    def delete_task(self) -> None:
        answer = QMessageBox.question(
            self, "휴지통으로 이동",
            f"'{self.task.title}' 을(를) 휴지통으로 옮깁니다.\n"
            "30일 안에는 언제든 복원할 수 있습니다.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.ctx.repo.delete_task(self.task_id)
        self.changed.emit()
        self.accept()


# ------------------------------------------------------------------ 헬퍼
def _wrap(layout) -> QWidget:
    widget = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    widget.setLayout(layout)
    return widget


def _select_data(combo: QComboBox, value) -> None:
    index = combo.findData(value)
    combo.setCurrentIndex(index if index >= 0 else 0)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())
