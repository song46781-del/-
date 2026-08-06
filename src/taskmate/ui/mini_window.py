"""항상 위에 떠 있는 '오늘의 미완료' 미니창. 종이 메모지를 대체하는 것이 목적이다."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from ..core.context import AppContext
from ..core.enums import COLOR_MARKS
from ..core.repo import color_of, sort_key
from ..core.util import now
from .style import MINI_QSS, palette

MAX_ITEMS = 7


class MiniWindow(QWidget):
    openDetail = Signal(int)
    openMain = Signal()
    closed = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(None)
        self.ctx = ctx
        self.setWindowTitle("오늘의 미완료 업무")
        self.setObjectName("miniRoot")
        self.setStyleSheet(MINI_QSS)
        self.setFixedWidth(320)
        self.setWindowFlag(Qt.Tool, True)
        self._drag_origin: QPoint | None = None
        self._build()
        self.apply_always_on_top(ctx.settings.get_bool("mini_always_on_top", True))

    def _build(self) -> None:
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(10, 8, 10, 10)
        self.root.setSpacing(4)

        head = QHBoxLayout()
        self.title_label = QLabel("오늘 미완료")
        self.title_label.setObjectName("miniTitle")
        head.addWidget(self.title_label, 1)
        main_button = QPushButton("본창")
        main_button.setMaximumWidth(52)
        main_button.clicked.connect(self.openMain.emit)
        head.addWidget(main_button)
        close_button = QPushButton("✕")
        close_button.setMaximumWidth(34)
        close_button.clicked.connect(self.hide)
        head.addWidget(close_button)
        self.root.addLayout(head)

        self.items_layout = QVBoxLayout()
        self.items_layout.setSpacing(2)
        self.root.addLayout(self.items_layout)

        self.more_label = QLabel()
        self.more_label.setObjectName("miniMore")
        self.root.addWidget(self.more_label)

    # ------------------------------------------------------------------ 갱신
    def refresh(self) -> None:
        while self.items_layout.count():
            item = self.items_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        ref = now()
        tasks = sorted(self.ctx.repo.today_open(ref), key=lambda t: sort_key(t, ref))
        self.title_label.setText(f"오늘 미완료 ({len(tasks)})")

        for task in tasks[:MAX_ITEMS]:
            self.items_layout.addWidget(_MiniRow(task, self.openDetail))
        rest = len(tasks) - MAX_ITEMS
        self.more_label.setText(f"… 외 {rest}건" if rest > 0 else "")
        self.more_label.setVisible(rest > 0)
        if not tasks:
            empty = QLabel("오늘 처리할 미완료 업무가 없습니다 👍")
            empty.setStyleSheet("color:#6d6d6d;padding:6px 2px;")
            self.items_layout.addWidget(empty)
        self.adjustSize()

    def apply_always_on_top(self, enabled: bool) -> None:
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, enabled)
        if visible:
            self.show()

    def place_default(self) -> None:
        """오른쪽 위 구석에 붙인다. 시야에서 벗어나지 않는 위치."""
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(area.right() - self.width() - 20, area.top() + 60)

    # 프레임 없는 느낌을 위해 드래그 이동을 지원한다.
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_origin is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_origin)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_origin = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.closed.emit()
        super().closeEvent(event)


class _MiniRow(QWidget):
    def __init__(self, task, signal) -> None:
        super().__init__()
        self.task = task
        self.signal = signal
        colors = palette(color_of(task))
        icon, _ = COLOR_MARKS[color_of(task)]
        self.setStyleSheet(
            f"background:{colors['bg']};border-left:5px solid {colors['bar']};border-radius:4px;"
        )
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 4, 6, 4)
        layout.setSpacing(0)

        head = QLabel(f"{icon} {task.label()}")
        head.setStyleSheet(f"font-weight:800;color:{colors['fg']};")
        head.setWordWrap(True)
        layout.addWidget(head)

        remaining = task.remaining_steps
        text = (f"남은 {len(remaining)} · {remaining[0].name}" if remaining
                else "남은 단계 없음")
        if task.due_at:
            text = f"{task.due_at:%H:%M} · {text}"
        sub = QLabel(text)
        sub.setStyleSheet("color:#5f5f5f;font-size:9pt;")
        layout.addWidget(sub)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.signal.emit(self.task.id)
        event.accept()
