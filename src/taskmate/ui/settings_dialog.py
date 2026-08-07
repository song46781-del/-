"""설정 화면. 업무 유형·단계 템플릿·공휴일까지 모두 여기서 관리한다."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTimeEdit,
    QVBoxLayout, QWidget,
)

from ..core import autostart, backup as backup_mod
from ..core.context import AppContext
from ..core.enums import SOURCE_LABELS, Source
from ..core.notion import NotionClient, NotionError, import_from_notion


class SettingsDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("설정")
        self.setMinimumSize(880, 680)

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_tab(), "일반")
        self.tabs.addTab(self._notify_tab(), "알림")
        self.tabs.addTab(self._types_tab(), "업무 유형·템플릿")
        self.tabs.addTab(self._holiday_tab(), "공휴일")
        self.tabs.addTab(self._notion_tab(), "Notion 연동")
        self.tabs.addTab(self._backup_tab(), "백업·내보내기")
        root.addWidget(self.tabs)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save = QPushButton("저장하고 닫기")
        save.setObjectName("primary")
        save.clicked.connect(self.save_and_close)
        cancel = QPushButton("닫기")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

    # ------------------------------------------------------------------ 일반
    def _general_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        settings = self.ctx.settings

        self.source_combo = QComboBox()
        for source in Source:
            self.source_combo.addItem(SOURCE_LABELS[source], source.value)
        _select(self.source_combo, settings.get("default_source"))
        form.addRow("기본 요청 경로", self.source_combo)

        self.due_combo = QComboBox()
        for key, label in (("today", "오늘"), ("tomorrow", "내일"), ("plus2h", "2시간 뒤")):
            self.due_combo.addItem(label, key)
        _select(self.due_combo, settings.get("default_due"))
        self.due_time = _time_edit(settings.get("default_due_time", "17:30"))
        due_row = QHBoxLayout()
        due_row.addWidget(self.due_combo)
        due_row.addWidget(QLabel("기본 시각"))
        due_row.addWidget(self.due_time)
        due_row.addStretch(1)
        form.addRow("기본 처리기한", _wrap(due_row))

        self.work_start = _time_edit(settings.get("work_start", "08:30"))
        self.work_end = _time_edit(settings.get("work_end", "17:30"))
        work_row = QHBoxLayout()
        work_row.addWidget(self.work_start)
        work_row.addWidget(QLabel("~"))
        work_row.addWidget(self.work_end)
        work_row.addStretch(1)
        form.addRow("근무 시작·종료", _wrap(work_row))

        self.hotkey_edit = QLineEdit(settings.get("hotkey", "Ctrl+Shift+Space"))
        self.hotkey_edit.setMaximumWidth(220)
        form.addRow("빠른 등록 단축키", self.hotkey_edit)

        self.mini_top_check = QCheckBox("미니창을 항상 위에 표시")
        self.mini_top_check.setChecked(settings.get_bool("mini_always_on_top", True))
        form.addRow("", self.mini_top_check)

        self.autostart_check = QCheckBox("Windows 시작 시 자동 실행")
        self.autostart_check.setChecked(autostart.is_enabled())
        self.autostart_check.setEnabled(autostart.supported())
        if not autostart.supported():
            self.autostart_check.setToolTip("Windows 에서만 사용할 수 있습니다.")
        form.addRow("", self.autostart_check)

        self.warn_exit_check = QCheckBox("종료 시 미완료 고위험 업무 경고")
        self.warn_exit_check.setChecked(settings.get_bool("warn_exit_high_risk", True))
        form.addRow("", self.warn_exit_check)

        self.trash_spin = QSpinBox()
        self.trash_spin.setRange(1, 365)
        self.trash_spin.setValue(settings.get_int("trash_keep_days", 30))
        self.trash_spin.setSuffix(" 일")
        form.addRow("휴지통 보관 기간", self.trash_spin)

        self.lead_spin = QSpinBox()
        self.lead_spin.setRange(0, 30)
        self.lead_spin.setValue(settings.get_int("recurrence_lead_days", 3))
        self.lead_spin.setSuffix(" 일 전")
        form.addRow("반복 업무 기본 선행 생성", self.lead_spin)
        return page

    # ------------------------------------------------------------------ 알림
    def _notify_tab(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        settings = self.ctx.settings

        self.notify_check = QCheckBox("알림 사용")
        self.notify_check.setChecked(settings.get_bool("notify_enabled", True))
        form.addRow("", self.notify_check)

        self.pre_spin = _minute_spin(settings.get_int("notify_pre_min", 30))
        form.addRow("기한 전 알림", self.pre_spin)
        self.over1_spin = _minute_spin(settings.get_int("notify_over1_min", 30))
        form.addRow("기한 초과 1차 알림", self.over1_spin)
        self.over2_spin = _minute_spin(settings.get_int("notify_over2_min", 120))
        form.addRow("기한 초과 2차 알림", self.over2_spin)
        self.eod_spin = _minute_spin(settings.get_int("notify_eod_min", 30))
        form.addRow("퇴근 전 알림", self.eod_spin)

        self.stalled_spin = QSpinBox()
        self.stalled_spin.setRange(0, 240)
        self.stalled_spin.setSuffix(" 시간 (0=사용 안 함)")
        self.stalled_spin.setValue(settings.get_int("notify_stalled_hours", 24))
        form.addRow("담당자 처리 대기 지속 알림", self.stalled_spin)

        self.popup_check = QCheckBox("알림 시 액션 팝업 표시 (완료·30분 뒤·내일로·상세)")
        self.popup_check.setChecked(settings.get_bool("popup_on_notify", True))
        form.addRow("", self.popup_check)

        self.sound_edit = QLineEdit(settings.get("urgent_sound", "system"))
        sound_row = QHBoxLayout()
        sound_row.addWidget(self.sound_edit, 1)
        browse = QPushButton("WAV 선택")
        browse.clicked.connect(self._pick_sound)
        none_button = QPushButton("소리 없음")
        none_button.clicked.connect(lambda: self.sound_edit.setText("none"))
        system_button = QPushButton("기본음")
        system_button.clicked.connect(lambda: self.sound_edit.setText("system"))
        for widget in (browse, system_button, none_button):
            sound_row.addWidget(widget)
        form.addRow("긴급 업무 알림음", _wrap(sound_row))

        note = QLabel("알림은 30초마다 점검하며, 같은 업무의 같은 종류 알림은 한 번만 울립니다.\n"
                      "처리기한을 바꾸거나 연기하면 알림 기록이 초기화됩니다.")
        note.setObjectName("hint")
        form.addRow("", note)
        return page

    def _pick_sound(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "알림음 선택", "", "WAV 파일 (*.wav)")
        if path:
            self.sound_edit.setText(path)

    # ---------------------------------------------------- 업무 유형·템플릿
    def _types_tab(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)

        left = QVBoxLayout()
        left.addWidget(QLabel("업무 유형"))
        self.type_list = QListWidget()
        self.type_list.currentItemChanged.connect(self._load_template)
        left.addWidget(self.type_list, 1)
        type_buttons = QHBoxLayout()
        add = QPushButton("추가")
        add.clicked.connect(self._add_type)
        edit = QPushButton("수정")
        edit.clicked.connect(self._edit_type)
        remove = QPushButton("비활성화")
        remove.clicked.connect(self._disable_type)
        for widget in (add, edit, remove):
            type_buttons.addWidget(widget)
        left.addLayout(type_buttons)
        layout.addLayout(left, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel("이 유형을 고르면 자동 생성될 후속 단계"))
        self.step_table = QTableWidget(0, 2)
        self.step_table.setHorizontalHeaderLabels(["단계 이름", "필수"])
        self.step_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.step_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        right.addWidget(self.step_table, 1)
        step_buttons = QHBoxLayout()
        for text, handler in (("단계 추가", self._add_step_row), ("선택 삭제", self._remove_step_row),
                              ("위로", lambda: self._move_step(-1)), ("아래로", lambda: self._move_step(1)),
                              ("템플릿 저장", self._save_template)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            step_buttons.addWidget(button)
        right.addLayout(step_buttons)
        hint = QLabel("‘필수’ 단계가 남아 있으면 완료 처리가 막히고 경고창이 뜹니다.")
        hint.setObjectName("hint")
        right.addWidget(hint)
        layout.addLayout(right, 2)

        self._reload_types()
        return page

    def _reload_types(self) -> None:
        self.type_list.clear()
        for item in self.ctx.repo.task_types(active_only=False):
            entry = QListWidgetItem(
                f"{item['label']}{'  ⚠고위험' if item['high_risk'] else ''}"
                f"{'  (비활성)' if not item['active'] else ''}"
            )
            entry.setData(Qt.UserRole, item["key"])
            self.type_list.addItem(entry)
        if self.type_list.count():
            self.type_list.setCurrentRow(0)

    def _current_type_key(self) -> str | None:
        item = self.type_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _load_template(self) -> None:
        type_key = self._current_type_key()
        if type_key is None:
            return
        steps = self.ctx.repo.templates_for(type_key)
        self.step_table.setRowCount(len(steps))
        for row, (name, required) in enumerate(steps):
            self.step_table.setItem(row, 0, QTableWidgetItem(name))
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check.setCheckState(Qt.Checked if required else Qt.Unchecked)
            self.step_table.setItem(row, 1, check)

    def _add_type(self) -> None:
        label, ok = QInputDialog.getText(self, "업무 유형 추가", "표시 이름:")
        if not ok or not label.strip():
            return
        key, ok = QInputDialog.getText(self, "업무 유형 추가",
                                       "내부 키(영문/숫자, 비우면 자동 생성):")
        if not ok:
            return
        key = (key.strip() or f"custom_{abs(hash(label)) % 100000}").lower()
        high_risk = QMessageBox.question(
            self, "고위험 업무", "이 유형을 고위험 업무로 분류할까요?\n"
            "(종료·퇴근 경고, 연기 사유 필수, 강제 완료 시 추가 확인)",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes
        self.ctx.repo.save_task_type(key, label.strip(), high_risk)
        self._reload_types()

    def _edit_type(self) -> None:
        key = self._current_type_key()
        if key is None:
            return
        current = next((t for t in self.ctx.repo.task_types(active_only=False)
                        if t["key"] == key), None)
        if current is None:
            return
        label, ok = QInputDialog.getText(self, "업무 유형 수정", "표시 이름:", text=current["label"])
        if not ok or not label.strip():
            return
        high_risk = QMessageBox.question(
            self, "고위험 업무", "고위험 업무로 분류할까요?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes if current["high_risk"] else QMessageBox.No,
        ) == QMessageBox.Yes
        self.ctx.repo.save_task_type(key, label.strip(), high_risk, active=True)
        self._reload_types()

    def _disable_type(self) -> None:
        key = self._current_type_key()
        if key is None:
            return
        self.ctx.repo.delete_task_type(key)
        self._reload_types()

    def _add_step_row(self) -> None:
        row = self.step_table.rowCount()
        self.step_table.insertRow(row)
        self.step_table.setItem(row, 0, QTableWidgetItem("새 단계"))
        check = QTableWidgetItem()
        check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
        check.setCheckState(Qt.Checked)
        self.step_table.setItem(row, 1, check)
        self.step_table.editItem(self.step_table.item(row, 0))

    def _remove_step_row(self) -> None:
        row = self.step_table.currentRow()
        if row >= 0:
            self.step_table.removeRow(row)

    def _move_step(self, delta: int) -> None:
        row = self.step_table.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < self.step_table.rowCount()):
            return
        for column in range(2):
            a = self.step_table.takeItem(row, column)
            b = self.step_table.takeItem(target, column)
            self.step_table.setItem(row, column, b)
            self.step_table.setItem(target, column, a)
        self.step_table.setCurrentCell(target, 0)

    def _save_template(self) -> None:
        type_key = self._current_type_key()
        if type_key is None:
            return
        steps = []
        for row in range(self.step_table.rowCount()):
            name_item = self.step_table.item(row, 0)
            check_item = self.step_table.item(row, 1)
            name = (name_item.text() if name_item else "").strip()
            if name:
                steps.append((name, bool(check_item and check_item.checkState() == Qt.Checked)))
        self.ctx.repo.set_templates(type_key, steps)
        QMessageBox.information(self, "저장", f"'{type_key}' 템플릿을 저장했습니다.")

    # ------------------------------------------------------------------ 공휴일
    def _holiday_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        note = QLabel(
            "인터넷 연결 없이 동작하도록 공휴일은 프로그램 안에 내장되어 있습니다(2026~2027).\n"
            "음력 명절 등 확정 발표와 다를 수 있으니 직접 확인·수정해 주세요."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.holiday_table = QTableWidget(0, 3)
        self.holiday_table.setHorizontalHeaderLabels(["날짜", "이름", "출처"])
        self.holiday_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.holiday_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.holiday_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        layout.addWidget(self.holiday_table, 1)

        buttons = QHBoxLayout()
        for text, handler in (("추가", self._add_holiday), ("삭제", self._remove_holiday),
                              ("CSV 가져오기", self._import_holidays)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._reload_holidays()
        return page

    def _reload_holidays(self) -> None:
        rows = self.ctx.calendar.list_all()
        self.holiday_table.setRowCount(len(rows))
        for row, (day, name, source) in enumerate(rows):
            for column, text in enumerate((day, name, "내장" if source == "builtin" else "직접 등록")):
                self.holiday_table.setItem(row, column, QTableWidgetItem(text))

    def _add_holiday(self) -> None:
        day, ok = QInputDialog.getText(self, "공휴일 추가", "날짜 (YYYY-MM-DD):")
        if not ok or not day.strip():
            return
        name, ok = QInputDialog.getText(self, "공휴일 추가", "이름:")
        if not ok:
            return
        self.ctx.calendar.add(day.strip(), name.strip() or "휴일")
        self._reload_holidays()

    def _remove_holiday(self) -> None:
        row = self.holiday_table.currentRow()
        if row < 0:
            return
        self.ctx.calendar.remove(self.holiday_table.item(row, 0).text())
        self._reload_holidays()

    def _import_holidays(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "공휴일 CSV", "", "CSV (*.csv)")
        if not path:
            return
        added = 0
        try:
            import csv
            with open(path, newline="", encoding="utf-8-sig") as fh:
                for row in csv.reader(fh):
                    if len(row) >= 1 and row[0].strip().count("-") == 2:
                        self.ctx.calendar.add(row[0].strip(),
                                              row[1].strip() if len(row) > 1 else "휴일")
                        added += 1
        except Exception as exc:
            QMessageBox.warning(self, "가져오기 실패", str(exc))
            return
        self._reload_holidays()
        QMessageBox.information(self, "완료", f"{added}건을 반영했습니다.")

    # ------------------------------------------------------------------ Notion
    def _notion_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()
        settings = self.ctx.settings

        self.notion_check = QCheckBox("Notion 연동 사용 (선택 기능)")
        self.notion_check.setChecked(settings.get_bool("notion_enabled"))
        form.addRow("", self.notion_check)

        self.token_edit = QLineEdit(settings.get("notion_token"))
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("secret_… 또는 ntn_…")
        form.addRow("API 토큰", self.token_edit)

        self.db_edit = QLineEdit(settings.get("notion_db_id"))
        self.db_edit.setPlaceholderText("데이터베이스 ID (URL 의 32자리)")
        form.addRow("데이터베이스 ID", self.db_edit)

        self.auto_sync_check = QCheckBox("자동 동기화 (변경 시 백그라운드 전송)")
        self.auto_sync_check.setChecked(settings.get_bool("notion_auto_sync", True))
        form.addRow("", self.auto_sync_check)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        test = QPushButton("연결 확인")
        test.clicked.connect(self._test_notion)
        queue = QPushButton("모든 업무를 동기화 대기로")
        queue.clicked.connect(self._queue_all)
        import_button = QPushButton("Notion에서 가져오기 (1회 이행)")
        import_button.clicked.connect(self._import_notion)
        for widget in (test, queue, import_button):
            buttons.addWidget(widget)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.notion_result = QLabel()
        self.notion_result.setWordWrap(True)
        self.notion_result.setObjectName("hint")
        layout.addWidget(self.notion_result)

        guide = QGroupBox("필요한 Notion 데이터베이스 속성")
        guide_layout = QVBoxLayout(guide)
        guide_layout.addWidget(QLabel(
            "업무명(제목) · 계좌 식별번호(텍스트) · 업무 유형(선택) · 요청 경로(선택) ·\n"
            "긴급 여부(선택) · 처리기한(날짜) · 상태(선택) · 후속 단계(텍스트) ·\n"
            "메모(텍스트) · 등록일(날짜) · 완료일(날짜) · 로컬 업무 ID(숫자)\n\n"
            "동기화 방향은 로컬 → Notion 단방향입니다. 실패해도 로컬 데이터는 유지되며,\n"
            "'동기화 대기'로 표시되고 메인 화면의 [Notion 동기화] 버튼으로 재시도합니다."
        ))
        layout.addWidget(guide)
        layout.addStretch(1)
        return page

    def _client(self) -> NotionClient:
        return NotionClient(self.token_edit.text(), self.db_edit.text())

    def _test_notion(self) -> None:
        try:
            self.notion_result.setText(self._client().test())
            self.notion_result.setStyleSheet("color:#1b5e20;")
        except NotionError as exc:
            self.notion_result.setText(f"연결 실패: {exc}")
            self.notion_result.setStyleSheet("color:#c62828;")

    def _queue_all(self) -> None:
        self.ctx.repo.enable_sync_for_all()
        QMessageBox.information(self, "완료", "모든 업무를 동기화 대기 상태로 표시했습니다.")

    def _import_notion(self) -> None:
        client = self._client()
        if not client.configured:
            QMessageBox.warning(self, "설정 필요", "토큰과 데이터베이스 ID 를 입력해 주세요.")
            return
        answer = QMessageBox.question(
            self, "Notion에서 가져오기",
            "Notion 데이터베이스의 항목을 로컬로 가져옵니다.\n"
            "가져오기 전에 현재 데이터를 백업합니다. 계속할까요?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.ctx.backup("preimport")
            count, errors = import_from_notion(self.ctx.repo, client)
        except Exception as exc:
            QMessageBox.warning(self, "가져오기 실패", str(exc))
            return
        QMessageBox.information(
            self, "가져오기 완료",
            f"{count}건을 가져왔습니다." + (f"\n실패 {len(errors)}건" if errors else ""),
        )

    # ------------------------------------------------------------------ 백업
    def _backup_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        form = QFormLayout()

        self.backup_dir_edit = QLineEdit(str(self.ctx.backup_dir))
        pick = QPushButton("폴더 선택")
        pick.clicked.connect(self._pick_backup_dir)
        dir_row = QHBoxLayout()
        dir_row.addWidget(self.backup_dir_edit, 1)
        dir_row.addWidget(pick)
        form.addRow("백업 폴더", _wrap(dir_row))

        self.keep_spin = QSpinBox()
        self.keep_spin.setRange(1, 200)
        self.keep_spin.setValue(self.ctx.settings.get_int("backup_keep", 30))
        self.keep_spin.setSuffix(" 개 유지")
        form.addRow("백업 보관 수", self.keep_spin)
        layout.addLayout(form)

        note = QLabel("프로그램 종료 시 1회, 하루 1회 자동 백업합니다. "
                      "복원 시에는 현재 DB 를 먼저 안전 사본으로 남깁니다.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.backup_list = QListWidget()
        layout.addWidget(self.backup_list, 1)

        buttons = QHBoxLayout()
        for text, handler in (("지금 백업", self._backup_now), ("선택 백업으로 복원", self._restore),
                              ("CSV 내보내기", self._export_csv), ("CSV 가져오기", self._import_csv),
                              ("목록 새로고침", self._reload_backups)):
            button = QPushButton(text)
            button.clicked.connect(handler)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self._reload_backups()
        return page

    def _pick_backup_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "백업 폴더 선택", self.backup_dir_edit.text())
        if path:
            self.backup_dir_edit.setText(path)

    def _reload_backups(self) -> None:
        self.backup_list.clear()
        try:
            entries = backup_mod.list_backups(Path(self.backup_dir_edit.text()))
        except OSError:
            entries = []
        for path, moment, size in entries:
            item = QListWidgetItem(f"{moment:%Y-%m-%d %H:%M:%S}   {path.name}   "
                                   f"{size / 1024:.0f} KB")
            item.setData(Qt.UserRole, str(path))
            self.backup_list.addItem(item)
        if not entries:
            self.backup_list.addItem("백업 파일이 없습니다.")

    def _backup_now(self) -> None:
        self.ctx.settings.set("backup_dir", self.backup_dir_edit.text().strip())
        self.ctx.settings.set("backup_keep", self.keep_spin.value())
        try:
            path = self.ctx.backup("manual")
        except Exception as exc:
            QMessageBox.warning(self, "백업 실패", str(exc))
            return
        self._reload_backups()
        QMessageBox.information(self, "백업 완료", f"저장 위치:\n{path}")

    def _restore(self) -> None:
        item = self.backup_list.currentItem()
        target = item.data(Qt.UserRole) if item else None
        if not target:
            QMessageBox.information(self, "선택 필요", "복원할 백업 파일을 선택해 주세요.")
            return
        answer = QMessageBox.warning(
            self, "백업 복원",
            "선택한 백업으로 되돌립니다.\n현재 데이터는 안전 사본으로 남고, "
            "복원을 마치면 프로그램을 다시 시작해야 합니다.\n계속할까요?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        from .. import paths
        try:
            self.ctx.db.close()
            safety = backup_mod.restore_backup(paths.DB_PATH, Path(target))
        except Exception as exc:
            QMessageBox.critical(self, "복원 실패", str(exc))
            return
        QMessageBox.information(
            self, "복원 완료",
            f"복원했습니다.\n이전 데이터 사본: {safety}\n\n프로그램을 종료합니다. 다시 실행해 주세요.",
        )
        from PySide6.QtWidgets import QApplication
        QApplication.quit()

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "CSV 내보내기", "taskmate_export.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            count = backup_mod.export_csv(self.ctx.repo, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "내보내기 실패", str(exc))
            return
        QMessageBox.information(self, "완료", f"{count}건을 내보냈습니다.")

    def _import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "CSV 가져오기", "", "CSV (*.csv)")
        if not path:
            return
        try:
            self.ctx.backup("preimport")
            count, errors = backup_mod.import_csv(self.ctx.repo, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "가져오기 실패", str(exc))
            return
        message = f"{count}건을 가져왔습니다."
        if errors:
            message += "\n\n건너뛴 행:\n" + "\n".join(errors[:10])
        QMessageBox.information(self, "가져오기 완료", message)

    # ------------------------------------------------------------------ 저장
    def save_and_close(self) -> None:
        settings = self.ctx.settings
        settings.set_many({
            "default_source": self.source_combo.currentData(),
            "default_due": self.due_combo.currentData(),
            "default_due_time": _time_text(self.due_time),
            "work_start": _time_text(self.work_start),
            "work_end": _time_text(self.work_end),
            "hotkey": self.hotkey_edit.text().strip() or "Ctrl+Shift+Space",
            "mini_always_on_top": self.mini_top_check.isChecked(),
            "warn_exit_high_risk": self.warn_exit_check.isChecked(),
            "trash_keep_days": self.trash_spin.value(),
            "recurrence_lead_days": self.lead_spin.value(),
            "notify_enabled": self.notify_check.isChecked(),
            "notify_pre_min": self.pre_spin.value(),
            "notify_over1_min": self.over1_spin.value(),
            "notify_over2_min": self.over2_spin.value(),
            "notify_eod_min": self.eod_spin.value(),
            "notify_stalled_hours": self.stalled_spin.value(),
            "popup_on_notify": self.popup_check.isChecked(),
            "urgent_sound": self.sound_edit.text().strip() or "system",
            "notion_enabled": self.notion_check.isChecked(),
            "notion_token": self.token_edit.text().strip(),
            "notion_db_id": self.db_edit.text().strip(),
            "notion_auto_sync": self.auto_sync_check.isChecked(),
            "backup_dir": self.backup_dir_edit.text().strip(),
            "backup_keep": self.keep_spin.value(),
            "autostart": self.autostart_check.isChecked(),
        })
        if autostart.supported():
            ok, message = autostart.set_enabled(self.autostart_check.isChecked())
            if not ok:
                QMessageBox.warning(self, "자동 실행 설정 실패", message)
        if self.notion_check.isChecked():
            self.ctx.repo.enable_sync_for_all()
        self.accept()


# ------------------------------------------------------------------ 헬퍼
def _wrap(layout) -> QWidget:
    widget = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    widget.setLayout(layout)
    return widget


def _select(combo: QComboBox, value) -> None:
    index = combo.findData(value)
    if index >= 0:
        combo.setCurrentIndex(index)


def _time_edit(text: str) -> QTimeEdit:
    try:
        hour, minute = (int(p) for p in text.split(":")[:2])
    except ValueError:
        hour, minute = 17, 30
    edit = QTimeEdit(QTime(hour, minute))
    edit.setDisplayFormat("HH:mm")
    edit.setMaximumWidth(110)
    return edit


def _time_text(edit: QTimeEdit) -> str:
    value = edit.time()
    return f"{value.hour():02d}:{value.minute():02d}"


def _minute_spin(value: int) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, 1440)
    spin.setSuffix(" 분")
    spin.setValue(value)
    return spin
