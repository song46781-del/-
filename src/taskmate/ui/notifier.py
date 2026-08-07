"""알림 스케줄러 + 트레이 + 액션 팝업.

Windows 토스트에는 버튼을 붙이기 어렵고 클릭 대상도 불안정하다.
그래서 트레이 풍선으로 '알리고', 버튼 4개(완료/30분 뒤/내일로/상세)는
작은 팝업 창으로 제공한다. 팝업은 설정에서 끌 수 있다.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QSystemTrayIcon, QVBoxLayout,
)

from ..core import notify_rules as nr
from ..core.context import AppContext
from ..core.util import fmt_dt, now
from .icons import badge_icon

CHECK_INTERVAL_MS = 30_000
#: 같은 시점에 여러 조건이 걸리면 더 급한 것 하나만 알린다.
KIND_PRIORITY = [nr.OVER2, nr.OVER1, nr.DUE, nr.SNOOZE, nr.STALLED, nr.PRE]


class Notifier(QObject):
    openTask = Signal(int)
    taskChanged = Signal()
    showMain = Signal()

    def __init__(self, ctx: AppContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.popups: list[QDialog] = []
        self.tray = QSystemTrayIcon(badge_icon(0), self)
        self.tray.setToolTip("업무 요청 관리")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.messageClicked.connect(self._on_message_clicked)
        self._last_message_task: int | None = None

        self.timer = QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL_MS)
        self.timer.timeout.connect(self.check)

    def start(self) -> None:
        self.tray.show()
        self.timer.start()
        QTimer.singleShot(2000, self.check)

    def stop(self) -> None:
        self.timer.stop()
        self.tray.hide()

    # ------------------------------------------------------------------ 검사
    def check(self) -> None:
        if not self.ctx.settings.get_bool("notify_enabled", True):
            self.refresh_badge()
            return
        cfg = self.ctx.settings.as_dict()
        ref = now()
        repo = self.ctx.repo

        for task in repo.open_tasks():
            kinds = nr.due_kinds(task, cfg, ref)
            if not kinds:
                continue
            pending = [k for k in KIND_PRIORITY if k in kinds and not repo.notification_sent(task.id, k)]
            if not pending:
                continue
            kind = pending[0]
            repo.mark_notified(task.id, kind)
            if kind == nr.SNOOZE:
                repo.db.execute("UPDATE tasks SET snooze_until = NULL WHERE id = ?", (task.id,))
                repo.db.execute(
                    "DELETE FROM task_notifications WHERE task_id = ? AND kind = ?",
                    (task.id, nr.SNOOZE),
                )
            self.emit_event(nr.build_event(task, kind))

        self._check_eod(cfg, ref)
        self.refresh_badge()

    def _check_eod(self, cfg: dict, ref) -> None:
        if not nr.eod_window(cfg, ref):
            return
        stamp = self.ctx.db.get_meta("last_eod_notify") or ""
        if stamp[:10] == fmt_dt(ref)[:10]:
            return
        open_tasks = self.ctx.repo.open_tasks()
        if not open_tasks:
            return
        self.ctx.db.set_meta("last_eod_notify", fmt_dt(ref))
        high_risk = [t for t in open_tasks if t.high_risk]
        self.emit_event(nr.build_eod_event(open_tasks, high_risk))

    # ------------------------------------------------------------------ 표시
    def emit_event(self, event: nr.NotifyEvent) -> None:
        self._last_message_task = event.task_id
        icon = QSystemTrayIcon.Critical if event.urgent else QSystemTrayIcon.Information
        if self.tray.isSystemTrayAvailable():
            self.tray.showMessage(event.title, event.body, icon, 12000)
        self._play_sound(event.urgent)
        if self.ctx.settings.get_bool("popup_on_notify", True):
            self._show_popup(event)

    def _play_sound(self, urgent: bool) -> None:
        setting = self.ctx.settings.get("urgent_sound", "system")
        if setting == "none":
            return
        if urgent and sys.platform.startswith("win"):
            try:
                import winsound
                path = Path(setting)
                if setting not in ("system", "none") and path.exists():
                    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
                else:
                    winsound.MessageBeep(winsound.MB_ICONHAND)
                return
            except Exception:
                pass
        QApplication.beep()

    def _show_popup(self, event: nr.NotifyEvent) -> None:
        popup = NotifyPopup(self.ctx, event, self)
        popup.destroyed.connect(lambda: self._forget(popup))
        self.popups.append(popup)
        popup.place(len(self.popups) - 1)
        popup.show()

    def _forget(self, popup) -> None:
        if popup in self.popups:
            self.popups.remove(popup)

    # ------------------------------------------------------------------ 트레이
    def refresh_badge(self) -> None:
        counts = self.ctx.repo.counters()
        overdue, urgent = counts["overdue"], counts["urgent"]
        self.tray.setIcon(badge_icon(counts["today"], urgent=bool(overdue or urgent)))
        self.tray.setToolTip(
            f"업무 요청 관리\n오늘 할 일 {counts['today']} · 긴급 {urgent} · 기한 초과 {overdue}"
        )

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.showMain.emit()

    def _on_message_clicked(self) -> None:
        if self._last_message_task:
            self.openTask.emit(self._last_message_task)
        else:
            self.showMain.emit()


class NotifyPopup(QDialog):
    """알림 액션 4종. 상세화면을 열지 않고 즉시 처리하기 위한 창."""

    def __init__(self, ctx: AppContext, event: nr.NotifyEvent, notifier: Notifier) -> None:
        super().__init__(None)
        self.ctx = ctx
        self.event = event
        self.notifier = notifier
        self.setWindowTitle("업무 알림")
        self.setWindowFlags(Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setFixedWidth(380)
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        title = QLabel(self.event.title)
        title.setWordWrap(True)
        title.setStyleSheet(
            "font-size:12pt;font-weight:800;" + ("color:#c62828;" if self.event.urgent else "")
        )
        layout.addWidget(title)
        body = QLabel(self.event.body)
        body.setWordWrap(True)
        layout.addWidget(body)

        buttons = QHBoxLayout()
        if self.event.task_id:
            complete = QPushButton("완료")
            complete.setObjectName("primary")
            complete.clicked.connect(self._complete)
            snooze = QPushButton("30분 뒤")
            snooze.clicked.connect(self._snooze)
            defer = QPushButton("내일로")
            defer.clicked.connect(self._defer)
            detail = QPushButton("상세보기")
            detail.clicked.connect(self._detail)
            for widget in (complete, snooze, defer, detail):
                buttons.addWidget(widget)
        else:
            open_main = QPushButton("업무 목록 열기")
            open_main.setObjectName("primary")
            open_main.clicked.connect(self._open_main)
            close = QPushButton("닫기")
            close.clicked.connect(self.close)
            buttons.addWidget(open_main)
            buttons.addWidget(close)
        layout.addLayout(buttons)

    def place(self, index: int) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.adjustSize()
        self.move(area.right() - self.width() - 24,
                  area.bottom() - self.height() - 24 - index * (self.height() + 10))

    # -- 액션 ---------------------------------------------------------------
    def _complete(self) -> None:
        from .dialogs import confirm_force_complete
        task = self.ctx.repo.get(self.event.task_id)
        if task is None:
            self.close()
            return
        ok, blockers = self.ctx.repo.complete_task(task.id)
        if not ok:
            if not confirm_force_complete(self, task, blockers):
                return
            self.ctx.repo.complete_task(task.id, force=True)
        self.notifier.taskChanged.emit()
        self.close()

    def _snooze(self) -> None:
        self.ctx.repo.snooze(self.event.task_id, 30)
        self.notifier.taskChanged.emit()
        self.close()

    def _defer(self) -> None:
        from .dialogs import ask_defer_reason
        task = self.ctx.repo.get(self.event.task_id)
        reason = ""
        if task is not None and task.high_risk:
            reason = ask_defer_reason(self, task)
            if reason is None:
                return
        self.ctx.repo.defer(self.event.task_id, 1, reason or "")
        self.notifier.taskChanged.emit()
        self.close()

    def _detail(self) -> None:
        self.notifier.openTask.emit(self.event.task_id)
        self.close()

    def _open_main(self) -> None:
        self.notifier.showMain.emit()
        self.close()
