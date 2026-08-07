"""빠른 등록창. 목표는 '제목 입력 → Enter' 두 동작으로 끝나는 것."""
from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate, Qt, QTime, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTimeEdit, QVBoxLayout, QWidget,
)

from ..core.context import AppContext
from ..core.enums import SOURCE_LABELS, Source
from ..core.util import combine, mask_account_ref, now, today


class QuickAddDialog(QDialog):
    saved = Signal(int)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("빠른 등록")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setMinimumWidth(560)
        self._build()
        self._apply_defaults()

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(8)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("업무 제목 (예: 9250 만기해지 전량매도)  — 이것만 써도 저장됩니다")
        self.title_edit.setMinimumHeight(38)
        root.addLayout(_row("제목(&T)", self.title_edit, self.title_edit))

        self.account_edit = QLineEdit()
        self.account_edit.setPlaceholderText("끝 4자리 또는 식별번호")
        self.account_edit.setMaximumWidth(200)
        self.account_hint = QLabel("5자리 이상 숫자는 끝 4자리만 저장됩니다")
        self.account_hint.setObjectName("hint")
        self.account_edit.textChanged.connect(self._refresh_account_hint)
        account_box = QWidget()
        account_layout = QHBoxLayout(account_box)
        account_layout.setContentsMargins(0, 0, 0, 0)
        account_layout.addWidget(self.account_edit)
        account_layout.addWidget(self.account_hint, 1)
        root.addLayout(_row("계좌(&A)", account_box, self.account_edit))

        self.type_combo = QComboBox()
        for item in self.ctx.repo.task_types():
            suffix = "  ⚠고위험" if item["high_risk"] else ""
            self.type_combo.addItem(f"{item['label']}{suffix}", item["key"])
        self.type_combo.currentIndexChanged.connect(self._refresh_preview)
        root.addLayout(_row("유형(&Y)", self.type_combo, self.type_combo))

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.time_edit = QTimeEdit()
        self.time_edit.setDisplayFormat("HH:mm")
        due_box = QWidget()
        due_layout = QHBoxLayout(due_box)
        due_layout.setContentsMargins(0, 0, 0, 0)
        due_layout.addWidget(self.date_edit)
        due_layout.addWidget(self.time_edit)
        for text, days in (("오늘", 0), ("내일", 1), ("+3일", 3)):
            button = QPushButton(text)
            button.setMaximumWidth(70)
            button.clicked.connect(lambda _=False, d=days: self._set_due_days(d))
            due_layout.addWidget(button)
        plus_hour = QPushButton("+1시간")
        plus_hour.setMaximumWidth(80)
        plus_hour.clicked.connect(self._add_hour)
        due_layout.addWidget(plus_hour)
        due_layout.addStretch(1)
        root.addLayout(_row("기한(&D)", due_box, self.date_edit))

        self.urgent_check = QCheckBox("긴급 (Alt+U)")
        self.source_combo = QComboBox()
        for source in Source:
            self.source_combo.addItem(SOURCE_LABELS[source], source.value)
        flag_box = QWidget()
        flag_layout = QHBoxLayout(flag_box)
        flag_layout.setContentsMargins(0, 0, 0, 0)
        flag_layout.addWidget(self.urgent_check)
        flag_layout.addSpacing(16)
        flag_layout.addWidget(QLabel("요청 경로(&P)"))
        flag_layout.addWidget(self.source_combo)
        flag_layout.addStretch(1)
        root.addLayout(_row("긴급(&U)", flag_box, self.urgent_check))

        self.memo_edit = QLineEdit()
        self.memo_edit.setPlaceholderText("간단한 메모 (선택)")
        root.addLayout(_row("메모(&M)", self.memo_edit, self.memo_edit))

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        root.addWidget(line)

        self.preview_label = QLabel()
        self.preview_label.setObjectName("hint")
        self.preview_label.setWordWrap(True)
        root.addWidget(self.preview_label)

        buttons = QHBoxLayout()
        self.status_label = QLabel("Enter 저장 · Esc 닫기 · Tab 다음 항목")
        self.status_label.setObjectName("hint")
        buttons.addWidget(self.status_label, 1)
        cancel = QPushButton("닫기")
        cancel.clicked.connect(self.reject)
        save = QPushButton("저장 (Enter)")
        save.setObjectName("primary")
        save.setDefault(True)
        save.clicked.connect(self.save)
        self.keep_open_check = QCheckBox("계속 등록")
        self.keep_open_check.setToolTip("저장 후 창을 닫지 않고 다음 업무를 이어서 등록합니다.")
        buttons.addWidget(self.keep_open_check)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        QShortcut(QKeySequence("Alt+U"), self, activated=self.urgent_check.toggle)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.save)
        QShortcut(QKeySequence("Esc"), self, activated=self.reject)
        # 유형·경로를 방향키만으로 바꿀 수 있도록 Alt+↑/↓ 를 전역으로 연결한다.
        QShortcut(QKeySequence("Alt+Down"), self,
                  activated=lambda: self._cycle_type(1))
        QShortcut(QKeySequence("Alt+Up"), self,
                  activated=lambda: self._cycle_type(-1))

    # ------------------------------------------------------------- 기본값
    def _apply_defaults(self) -> None:
        settings = self.ctx.settings
        default_source = settings.get("default_source", "phone")
        index = self.source_combo.findData(default_source)
        if index >= 0:
            self.source_combo.setCurrentIndex(index)

        base = today()
        mode = settings.get("default_due", "today")
        if mode == "tomorrow":
            base = base + timedelta(days=1)
        due_time = settings.get("default_due_time", "17:30")
        self.date_edit.setDate(QDate(base.year, base.month, base.day))
        hour, minute = (int(p) for p in due_time.split(":")[:2])
        if mode == "plus2h":
            moment = now() + timedelta(hours=2)
            self.date_edit.setDate(QDate(moment.year, moment.month, moment.day))
            hour, minute = moment.hour, moment.minute
        self.time_edit.setTime(QTime(hour, minute))

        general = self.type_combo.findData("general")
        if general >= 0:
            self.type_combo.setCurrentIndex(general)
        self._refresh_preview()
        self.title_edit.setFocus()

    def _set_due_days(self, days: int) -> None:
        target = today() + timedelta(days=days)
        self.date_edit.setDate(QDate(target.year, target.month, target.day))

    def _add_hour(self) -> None:
        moment = now() + timedelta(hours=1)
        self.date_edit.setDate(QDate(moment.year, moment.month, moment.day))
        self.time_edit.setTime(QTime(moment.hour, moment.minute))

    def _refresh_account_hint(self, text: str) -> None:
        masked = mask_account_ref(text)
        if masked != text.strip():
            self.account_hint.setText(f"⚠ 저장될 값: {masked}  (전체 번호는 저장하지 않습니다)")
        else:
            self.account_hint.setText("5자리 이상 숫자는 끝 4자리만 저장됩니다")

    def _cycle_type(self, step: int) -> None:
        count = self.type_combo.count()
        if count:
            self.type_combo.setCurrentIndex((self.type_combo.currentIndex() + step) % count)

    def _refresh_preview(self) -> None:
        type_key = self.type_combo.currentData() or "general"
        steps = self.ctx.repo.templates_for(type_key)
        if not steps:
            self.preview_label.setText("자동 생성될 후속 단계: 없음 (상세화면에서 추가할 수 있습니다)")
            return
        listed = "   ".join(
            f"{i}. {name}{'' if required else '(선택)'}"
            for i, (name, required) in enumerate(steps, start=1)
        )
        self.preview_label.setText(f"자동 생성될 후속 단계 {len(steps)}개 →  {listed}")

    # ------------------------------------------------------------------ 저장
    def save(self) -> None:
        title = self.title_edit.text().strip()
        if not title:
            self.status_label.setText("제목을 입력해 주세요.")
            self.status_label.setObjectName("warn")
            self.status_label.setStyleSheet("color:#c62828;font-weight:700;")
            self.title_edit.setFocus()
            return

        date_value = self.date_edit.date()
        time_value = self.time_edit.time()
        due_at = combine(
            date(date_value.year(), date_value.month(), date_value.day()),
            f"{time_value.hour():02d}:{time_value.minute():02d}",
        )
        sync = self.ctx.settings.get_bool("notion_enabled")
        task_id = self.ctx.repo.create_task(
            title,
            account_ref=self.account_edit.text(),
            type_key=self.type_combo.currentData() or "general",
            urgent=self.urgent_check.isChecked(),
            source=self.source_combo.currentData() or "phone",
            memo=self.memo_edit.text().strip(),
            due_at=due_at,
            sync_pending=sync,
        )
        self.saved.emit(task_id)

        if self.keep_open_check.isChecked():
            self.title_edit.clear()
            self.account_edit.clear()
            self.memo_edit.clear()
            self.urgent_check.setChecked(False)
            self.status_label.setStyleSheet("")
            self.status_label.setText(f"'{title}' 저장됨 · 이어서 등록하세요")
            self.title_edit.setFocus()
        else:
            self.accept()

    def prefill(self, text: str) -> None:
        self.title_edit.setText(text)
        self.title_edit.selectAll()


def _row(label_text: str, widget: QWidget, buddy: QWidget) -> QHBoxLayout:
    layout = QHBoxLayout()
    label = QLabel(label_text)
    label.setMinimumWidth(70)
    label.setBuddy(buddy)
    layout.addWidget(label)
    layout.addWidget(widget, 1)
    return layout
