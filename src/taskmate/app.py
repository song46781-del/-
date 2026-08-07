"""애플리케이션 진입점. 창·알림·전역 단축키를 엮는다."""
from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import QSharedMemory, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMessageBox

from . import paths
from .core.context import AppContext
from .ui.hotkey import GlobalHotkey
from .ui.icons import app_icon
from .ui.main_window import MainWindow
from .ui.notifier import Notifier
from .ui.style import APP_QSS

AUTO_SYNC_INTERVAL_MS = 5 * 60 * 1000


def _install_excepthook() -> None:
    """예기치 못한 예외로 조용히 죽지 않도록 로그를 남기고 사용자에게 알린다."""
    def hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            paths.ensure_dirs()
            with open(paths.LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except OSError:
            pass
        print(text, file=sys.stderr)
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None, "오류가 발생했습니다",
                f"작업은 저장되어 있습니다. 아래 내용을 확인해 주세요.\n\n{exc}\n\n"
                f"자세한 기록: {paths.LOG_PATH}",
            )
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv
    QApplication.setAttribute(Qt.AA_DontShowIconsInMenus, False)
    app = QApplication(argv)
    app.setApplicationName(paths.APP_TITLE)
    app.setOrganizationName(paths.APP_NAME)
    app.setWindowIcon(app_icon())
    app.setStyleSheet(APP_QSS)
    app.setQuitOnLastWindowClosed(False)   # 미니창·트레이만 남아도 계속 동작
    _install_excepthook()

    # 중복 실행 방지 — 두 개가 켜지면 알림이 두 번 울린다.
    lock = QSharedMemory("TaskMate_SingleInstance")
    if not lock.create(1):
        QMessageBox.information(None, "이미 실행 중",
                                "업무 요청 관리가 이미 실행 중입니다.\n트레이 아이콘을 확인해 주세요.")
        return 0

    ctx = AppContext()
    report = ctx.startup_tasks()

    window = MainWindow(ctx)
    notifier = Notifier(ctx)
    window.notifier = notifier
    notifier.openTask.connect(lambda task_id: (window.show_normal(), window.open_detail(task_id)))
    notifier.taskChanged.connect(window.refresh)
    notifier.showMain.connect(window.show_normal)
    notifier.start()

    hotkey = GlobalHotkey(ctx.settings.get("hotkey", "Ctrl+Shift+Space"), window)
    hotkey.activated.connect(window.open_quick_add)
    if not hotkey.register(app):
        # 전역 등록이 안 되면 앱이 활성일 때만 동작하는 단축키로 낮춘다.
        QShortcut(QKeySequence(ctx.settings.get("hotkey", "Ctrl+Shift+Space")), window,
                  activated=window.open_quick_add, context=Qt.ApplicationShortcut)
        QTimer.singleShot(1500, lambda: window.statusBar().showMessage(hotkey.last_error, 12000))

    window.show()
    if ctx.settings.get_bool("mini_visible"):
        window.toggle_mini()

    if report["generated"]:
        QTimer.singleShot(800, lambda: window.statusBar().showMessage(
            f"반복 업무 {len(report['generated'])}건을 생성했습니다.", 8000))
    for error in report["errors"]:
        print(error, file=sys.stderr)

    if ctx.settings.get_bool("notion_enabled") and ctx.settings.get_bool("notion_auto_sync", True):
        sync_timer = QTimer(window)
        sync_timer.setInterval(AUTO_SYNC_INTERVAL_MS)
        sync_timer.timeout.connect(window.sync_now)
        sync_timer.start()
        QTimer.singleShot(10_000, window.sync_now)

    # 하루가 바뀌면 반복 업무 생성·휴지통 정리를 다시 돌린다.
    daily = QTimer(window)
    daily.setInterval(60 * 60 * 1000)
    daily.timeout.connect(lambda: (ctx.startup_tasks(), window.refresh()))
    daily.start()

    try:
        return app.exec()
    finally:
        hotkey.unregister(app)
        ctx.close()
        lock.detach()


if __name__ == "__main__":
    raise SystemExit(main())
