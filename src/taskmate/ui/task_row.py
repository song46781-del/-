"""메인 목록의 한 줄. 상세를 열지 않고도 주요 상태를 바꿀 수 있어야 한다."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core.enums import COLOR_MARKS, STATUS_LABELS, SYNC_LABELS, SyncState
from ..core.models import Task
from ..core.repo import color_of
from ..core.util import fmt_due, human_delta
from .style import palette


class TaskRow(QFrame):
    openDetail = Signal(int)
    completeNext = Signal(int)
    completeTask = Signal(int)
    deferTask = Signal(int)
    uncompleteTask = Signal(int)

    def __init__(self, task: Task, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.task = task
        self.setObjectName("taskRow")
        self._build()

    def _build(self) -> None:
        task = self.task
        color_key = color_of(task)
        colors = palette(color_key)
        icon, color_text = COLOR_MARKS[color_key]

        self.setStyleSheet(
            f"#taskRow {{ background: {colors['bg']}; border-left: 7px solid {colors['bar']};"
            f" border-bottom: 1px solid #e3e3e3; }}"
        )
        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 9, 10, 9)
        outer.setSpacing(10)

        body = QVBoxLayout()
        body.setSpacing(3)

        # 1행: 상태 아이콘 · 기한 · 계좌 · 제목
        head = QHBoxLayout()
        head.setSpacing(8)
        mark = QLabel(f"{icon} {color_text}")
        mark.setStyleSheet(f"color:{colors['fg']};font-weight:800;")
        head.addWidget(mark)

        due_text = fmt_due(task.due_at)
        if task.due_at is not None and task.is_open:
            due_text += f" · {human_delta(task.due_at)}"
        due = QLabel(due_text)
        due.setStyleSheet(f"color:{colors['fg']};font-weight:700;")
        head.addWidget(due)

        if task.account_ref:
            account = QLabel(task.account_ref)
            account.setStyleSheet(
                f"background:{colors['chip']};color:{colors['fg']};border-radius:4px;"
                "padding:1px 8px;font-weight:800;"
            )
            head.addWidget(account)

        title = QLabel(task.title)
        title.setStyleSheet("font-size:13pt;font-weight:700;")
        title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        head.addWidget(title, 1)

        if task.urgent and task.is_open:
            head.addWidget(_chip("🚨 긴급", "#c62828", "#ffffff"))
        if task.high_risk:
            head.addWidget(_chip("⚠ 고위험", "#6a1b9a", "#ffffff"))
        if task.sync_state in (SyncState.PENDING.value, SyncState.FAILED.value):
            head.addWidget(_chip(SYNC_LABELS.get(task.sync_state, ""), "#e0e0e0", "#424242"))
        body.addLayout(head)

        # 2행: 상태 · 남은 후속 단계
        done_count, total = task.step_progress
        remaining = task.remaining_steps
        if remaining:
            names = ", ".join(s.name + ("" if s.required else "(선택)") for s in remaining[:3])
            extra = f" 외 {len(remaining) - 3}건" if len(remaining) > 3 else ""
            step_text = f"남은 단계 {len(remaining)}/{total} · {names}{extra}"
        elif total:
            step_text = f"모든 단계 완료 ({done_count}/{total})"
        else:
            step_text = "후속 단계 없음"
        status = QLabel(f"● {STATUS_LABELS.get(task.status, task.status)}   |   {step_text}")
        status.setStyleSheet("color:#37474f;")
        status.setWordWrap(True)
        body.addWidget(status)

        # 3행: 접수·수정 시각
        stamps = []
        if task.received_at:
            stamps.append(f"접수 {task.received_at:%m/%d %H:%M}")
        if task.updated_at:
            stamps.append(f"수정 {task.updated_at:%m/%d %H:%M}")
        if task.completed_at:
            stamps.append(f"완료 {task.completed_at:%m/%d %H:%M}")
        meta = QLabel(" · ".join(stamps))
        meta.setObjectName("hint")
        meta.setStyleSheet("color:#7a7a7a;font-size:9pt;")
        body.addWidget(meta)

        outer.addLayout(body, 1)

        # 우측 즉시 조작 버튼
        actions = QHBoxLayout()
        actions.setSpacing(6)
        if task.is_open:
            if remaining:
                next_button = QPushButton(f"✓ {remaining[0].name[:10]}")
                next_button.setToolTip(f"다음 단계 완료: {remaining[0].name}")
                next_button.clicked.connect(lambda: self.completeNext.emit(task.id))
                actions.addWidget(next_button)
            complete = QPushButton("완료")
            complete.setObjectName("primary")
            complete.clicked.connect(lambda: self.completeTask.emit(task.id))
            actions.addWidget(complete)
            defer = QPushButton("연기")
            defer.clicked.connect(lambda: self.deferTask.emit(task.id))
            actions.addWidget(defer)
        else:
            restore = QPushButton("완료 취소")
            restore.clicked.connect(lambda: self.uncompleteTask.emit(task.id))
            actions.addWidget(restore)
        detail = QPushButton("상세")
        detail.clicked.connect(lambda: self.openDetail.emit(task.id))
        actions.addWidget(detail)
        outer.addLayout(actions)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self.openDetail.emit(self.task.id)


def _chip(text: str, background: str, foreground: str) -> QLabel:
    chip = QLabel(text)
    chip.setStyleSheet(
        f"background:{background};color:{foreground};border-radius:4px;"
        "padding:1px 8px;font-weight:800;font-size:9pt;"
    )
    return chip
