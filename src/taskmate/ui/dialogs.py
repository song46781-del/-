"""안전장치 대화상자. 고위험 업무는 여기서 한 번 더 붙잡는다."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QInputDialog, QLabel, QMessageBox, QVBoxLayout, QWidget,
)

from ..core.models import Task


def confirm_force_complete(parent: QWidget, task: Task, blockers: list[str]) -> bool:
    """필수 단계가 남은 채 완료하려 할 때의 경고. 고위험이면 확인 체크까지 요구한다."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("필수 후속 단계가 남아 있습니다")
    dialog.setMinimumWidth(460)
    layout = QVBoxLayout(dialog)

    head = QLabel(f"<b>{task.label()}</b>")
    head.setWordWrap(True)
    layout.addWidget(head)

    listed = "<br>".join(f"&nbsp;&nbsp;☐ {name}" for name in blockers)
    body = QLabel(
        f"아직 처리되지 않은 필수 단계가 <b>{len(blockers)}건</b> 있습니다.<br>{listed}"
    )
    body.setWordWrap(True)
    layout.addWidget(body)

    warn = QLabel(
        "고위험 업무입니다. 완료 기준은 메모 작성이 아니라 <b>실제 전달·처리 확인</b>입니다."
        if task.high_risk else
        "그래도 완료로 처리하시겠습니까?"
    )
    warn.setWordWrap(True)
    warn.setStyleSheet("color:#c62828;font-weight:700;" if task.high_risk else "")
    layout.addWidget(warn)

    acknowledge: QCheckBox | None = None
    if task.high_risk:
        acknowledge = QCheckBox("남은 단계를 실제로 확인했고, 완료로 처리합니다.")
        layout.addWidget(acknowledge)

    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("강제 완료")
    buttons.button(QDialogButtonBox.Cancel).setText("취소 (권장)")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)

    if acknowledge is not None:
        ok_button = buttons.button(QDialogButtonBox.Ok)
        ok_button.setEnabled(False)
        acknowledge.toggled.connect(ok_button.setEnabled)

    return dialog.exec() == QDialog.Accepted


def ask_defer_reason(parent: QWidget, task: Task) -> str | None:
    """고위험 업무를 미룰 때는 사유를 반드시 남긴다. 취소하면 None."""
    while True:
        text, ok = QInputDialog.getText(
            parent, "연기 사유 입력",
            f"고위험 업무입니다.\n'{task.label()}' 을(를) 미루는 사유를 입력해 주세요.",
        )
        if not ok:
            return None
        if text.strip():
            return text.strip()
        QMessageBox.warning(parent, "사유 필요", "연기 사유는 반드시 입력해야 합니다.")


def confirm_exit_with_high_risk(parent: QWidget, tasks: list[Task]) -> bool:
    """종료 시 미완료 고위험 업무 경고. 업무명과 남은 단계를 함께 보여준다."""
    lines = []
    for task in tasks[:10]:
        remaining = task.remaining_required or task.remaining_steps
        names = ", ".join(s.name for s in remaining[:4]) or "남은 단계 없음"
        lines.append(f"&nbsp;&nbsp;• <b>{task.label()}</b><br>&nbsp;&nbsp;&nbsp;&nbsp;└ {names}")
    more = f"<br>&nbsp;&nbsp;… 외 {len(tasks) - 10}건" if len(tasks) > 10 else ""

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("미완료 고위험 업무 확인")
    box.setText(f"<b>미완료 고위험 업무가 {len(tasks)}건 있습니다.</b>")
    box.setInformativeText("<br>".join(lines) + more)
    exit_button = box.addButton("그래도 종료", QMessageBox.DestructiveRole)
    stay_button = box.addButton("계속 작업 (권장)", QMessageBox.AcceptRole)
    box.setDefaultButton(stay_button)
    box.exec()
    return box.clickedButton() is exit_button
