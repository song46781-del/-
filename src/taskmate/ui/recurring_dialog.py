"""반복 업무 관리. 규칙을 만들면 '예정일이 가까워졌을 때' 개별 업무가 생성된다."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QTimeEdit, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QTime

from ..core.context import AppContext
from ..core.enums import FREQ_LABELS, HOLIDAY_POLICY_LABELS, WEEKDAY_LABELS, Freq
from ..core.recurrence import generate_for_rule, preview
from ..core.util import fmt_d

COLUMNS = ["사용", "업무명", "반복", "기준", "시각", "공휴일", "선행", "다음 예정"]


class RecurringDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.current_id: int | None = None
        self.setWindowTitle("반복 업무 관리")
        self.setMinimumSize(880, 640)
        self._build()
        self.reload()

    def _build(self) -> None:
        root = QVBoxLayout(self)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._load_selected)
        root.addWidget(self.table, 1)

        editor = QGroupBox("규칙 편집")
        form = QFormLayout(editor)

        self.title_edit = QLineEdit()
        form.addRow("업무명", self.title_edit)

        self.type_combo = QComboBox()
        for item in self.ctx.repo.task_types():
            self.type_combo.addItem(item["label"], item["key"])
        self.account_edit = QLineEdit()
        self.account_edit.setMaximumWidth(160)
        row = QHBoxLayout()
        row.addWidget(self.type_combo, 1)
        row.addWidget(QLabel("계좌·식별번호"))
        row.addWidget(self.account_edit)
        form.addRow("업무 유형", _wrap(row))

        self.freq_combo = QComboBox()
        for freq in Freq:
            self.freq_combo.addItem(FREQ_LABELS[freq], freq.value)
        self.freq_combo.currentIndexChanged.connect(self._refresh_value_widget)
        form.addRow("반복 방식", self.freq_combo)

        self.weekday_combo = QComboBox()
        for index, name in enumerate(WEEKDAY_LABELS):
            self.weekday_combo.addItem(f"{name}요일", str(index))
        self.day_spin = QSpinBox()
        self.day_spin.setRange(1, 31)
        self.date_edit = QLineEdit("01-01")
        self.date_edit.setMaximumWidth(90)
        self.value_hint = QLabel()
        self.value_hint.setObjectName("hint")
        value_row = QHBoxLayout()
        for widget in (self.weekday_combo, self.day_spin, self.date_edit, self.value_hint):
            value_row.addWidget(widget)
        value_row.addStretch(1)
        form.addRow("기준 값", _wrap(value_row))

        self.time_edit = QTimeEdit(QTime(17, 30))
        self.time_edit.setDisplayFormat("HH:mm")
        self.policy_combo = QComboBox()
        for key, label in HOLIDAY_POLICY_LABELS.items():
            self.policy_combo.addItem(label, key)
        self.lead_spin = QSpinBox()
        self.lead_spin.setRange(0, 30)
        self.lead_spin.setValue(3)
        self.lead_spin.setSuffix(" 일 전 생성")
        self.urgent_check = QCheckBox("긴급")
        self.active_check = QCheckBox("사용")
        self.active_check.setChecked(True)
        options = QHBoxLayout()
        for widget in (self.time_edit, self.policy_combo, self.lead_spin,
                       self.urgent_check, self.active_check):
            options.addWidget(widget)
        options.addStretch(1)
        form.addRow("처리기한·옵션", _wrap(options))

        self.memo_edit = QLineEdit()
        form.addRow("메모", self.memo_edit)

        self.preview_label = QLabel()
        self.preview_label.setObjectName("hint")
        self.preview_label.setWordWrap(True)
        form.addRow("다음 회차", self.preview_label)
        root.addWidget(editor)

        buttons = QHBoxLayout()
        new_button = QPushButton("새 규칙")
        new_button.clicked.connect(self.clear_form)
        save_button = QPushButton("저장")
        save_button.setObjectName("primary")
        save_button.clicked.connect(self.save)
        preview_button = QPushButton("미리보기 갱신")
        preview_button.clicked.connect(self._refresh_preview)
        generate_button = QPushButton("지금 생성")
        generate_button.setToolTip("선행 생성일수 안에 들어온 회차를 즉시 업무로 만듭니다.")
        generate_button.clicked.connect(self.generate_now)
        delete_button = QPushButton("삭제")
        delete_button.setObjectName("danger")
        delete_button.clicked.connect(self.delete)
        close_button = QPushButton("닫기")
        close_button.clicked.connect(self.accept)
        for widget in (new_button, save_button, preview_button, generate_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        buttons.addWidget(delete_button)
        buttons.addWidget(close_button)
        root.addLayout(buttons)

        self._refresh_value_widget()

    # ------------------------------------------------------------------ 목록
    def reload(self) -> None:
        rules = self.ctx.repo.rules()
        self.table.setRowCount(len(rules))
        for row, rule in enumerate(rules):
            upcoming = preview(rule, self.ctx.calendar, count=1)
            next_text = ""
            if upcoming:
                base, actual = upcoming[0]
                next_text = fmt_d(actual) + (f" (원래 {fmt_d(base)})" if base != actual else "")
            values = [
                "✔" if rule.active else "—",
                rule.title,
                FREQ_LABELS.get(rule.freq, rule.freq),
                _value_text(rule),
                rule.due_time,
                HOLIDAY_POLICY_LABELS.get(rule.holiday_policy, rule.holiday_policy),
                f"{rule.lead_days}일",
                next_text,
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, rule.id)
                self.table.setItem(row, column, item)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

    def _load_selected(self) -> None:
        items = self.table.selectedItems()
        if not items:
            return
        rule = self.ctx.repo.get_rule(items[0].data(Qt.UserRole))
        if rule is None:
            return
        self.current_id = rule.id
        self.title_edit.setText(rule.title)
        _select(self.type_combo, rule.type_key)
        self.account_edit.setText(rule.account_ref)
        _select(self.freq_combo, rule.freq)
        self._refresh_value_widget()
        if rule.freq == Freq.WEEKLY.value:
            _select(self.weekday_combo, rule.freq_value or "0")
        elif rule.freq == Freq.MONTHLY_DAY.value:
            self.day_spin.setValue(int(rule.freq_value or 1))
        elif rule.freq == Freq.YEARLY.value:
            self.date_edit.setText(rule.freq_value or "01-01")
        hour, minute = (int(p) for p in rule.due_time.split(":")[:2])
        self.time_edit.setTime(QTime(hour, minute))
        _select(self.policy_combo, rule.holiday_policy)
        self.lead_spin.setValue(rule.lead_days)
        self.urgent_check.setChecked(rule.urgent)
        self.active_check.setChecked(rule.active)
        self.memo_edit.setText(rule.memo)
        self._refresh_preview()

    def clear_form(self) -> None:
        self.current_id = None
        self.title_edit.clear()
        self.account_edit.clear()
        self.memo_edit.clear()
        self.urgent_check.setChecked(False)
        self.active_check.setChecked(True)
        self.lead_spin.setValue(3)
        self.preview_label.clear()
        self.table.clearSelection()
        self.title_edit.setFocus()

    # ------------------------------------------------------------------ 편집
    def _refresh_value_widget(self) -> None:
        freq = self.freq_combo.currentData()
        self.weekday_combo.setVisible(freq == Freq.WEEKLY.value)
        self.day_spin.setVisible(freq == Freq.MONTHLY_DAY.value)
        self.date_edit.setVisible(freq == Freq.YEARLY.value)
        hints = {
            Freq.MONTH_END.value: "매월 마지막 날 기준",
            Freq.QUARTER_FIRST_BD.value: "분기 첫 영업일 — 공휴일 정책을 따로 적용하지 않습니다",
            Freq.QUARTER_LAST_BD.value: "분기 마지막 영업일 — 공휴일 정책을 따로 적용하지 않습니다",
            Freq.YEARLY.value: "MM-DD 형식",
        }
        self.value_hint.setText(hints.get(freq, ""))

    def _form_values(self) -> dict:
        freq = self.freq_combo.currentData()
        value = None
        if freq == Freq.WEEKLY.value:
            value = self.weekday_combo.currentData()
        elif freq == Freq.MONTHLY_DAY.value:
            value = str(self.day_spin.value())
        elif freq == Freq.YEARLY.value:
            value = self.date_edit.text().strip()
        time_value = self.time_edit.time()
        return dict(
            title=self.title_edit.text().strip(),
            type_key=self.type_combo.currentData(),
            account_ref=self.account_edit.text(),
            memo=self.memo_edit.text(),
            urgent=self.urgent_check.isChecked(),
            source="recurring",
            freq=freq,
            freq_value=value,
            due_time=f"{time_value.hour():02d}:{time_value.minute():02d}",
            holiday_policy=self.policy_combo.currentData(),
            lead_days=self.lead_spin.value(),
            active=self.active_check.isChecked(),
        )

    def save(self) -> None:
        values = self._form_values()
        if not values["title"]:
            QMessageBox.warning(self, "입력 필요", "업무명을 입력해 주세요.")
            return
        self.current_id = self.ctx.repo.save_rule(self.current_id, **values)
        self.reload()
        self._refresh_preview()

    def delete(self) -> None:
        if self.current_id is None:
            return
        answer = QMessageBox.question(
            self, "규칙 삭제",
            "규칙을 삭제합니다. 이미 생성된 업무는 그대로 남습니다.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.ctx.repo.delete_rule(self.current_id)
        self.clear_form()
        self.reload()

    def generate_now(self) -> None:
        if self.current_id is None:
            QMessageBox.information(self, "규칙 선택", "먼저 규칙을 선택하거나 저장해 주세요.")
            return
        rule = self.ctx.repo.get_rule(self.current_id)
        created = generate_for_rule(self.ctx.repo, self.ctx.calendar, rule)
        QMessageBox.information(
            self, "생성 완료",
            f"{len(created)}건을 생성했습니다." if created
            else "지금 생성할 회차가 없습니다.\n(선행 생성일수 안에 예정일이 없거나 이미 생성됨)",
        )

    def _refresh_preview(self) -> None:
        values = self._form_values()
        if not values["title"]:
            values["title"] = "(미리보기)"
        from ..core.models import Rule
        rule = Rule(id=self.current_id or 0, last_generated=None, created_at="", **values)
        pairs = preview(rule, self.ctx.calendar, count=5)
        self.preview_label.setText(
            "  |  ".join(
                fmt_d(actual) + (f" (원래 {fmt_d(base)})" if base != actual else "")
                for base, actual in pairs
            ) or "예정된 회차가 없습니다."
        )


def _value_text(rule) -> str:
    if rule.freq == Freq.WEEKLY.value:
        try:
            return WEEKDAY_LABELS[int(rule.freq_value or 0)] + "요일"
        except (ValueError, IndexError):
            return "-"
    if rule.freq == Freq.MONTHLY_DAY.value:
        return f"{rule.freq_value}일"
    if rule.freq == Freq.YEARLY.value:
        return rule.freq_value or "-"
    return "-"


def _wrap(layout) -> QWidget:
    widget = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    widget.setLayout(layout)
    return widget


def _select(combo: QComboBox, value) -> None:
    index = combo.findData(value)
    if index >= 0:
        combo.setCurrentIndex(index)
