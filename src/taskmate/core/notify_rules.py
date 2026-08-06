"""알림 대상 판정. 순수 함수로 두어 타이머·트레이 없이 테스트한다."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Task
from .util import fmt_due, human_delta, now

PRE = "pre"
DUE = "due"
OVER1 = "over30"
OVER2 = "over120"
SNOOZE = "snooze"
STALLED = "stalled"
EOD = "eod"

KIND_TITLES = {
    PRE: "기한 임박",
    DUE: "처리기한 도달",
    OVER1: "기한 초과",
    OVER2: "기한 초과 (장시간)",
    SNOOZE: "다시 알림",
    STALLED: "담당자 처리 대기 지속",
    EOD: "퇴근 전 미완료 업무",
}


@dataclass(slots=True)
class NotifyEvent:
    kind: str
    task_id: int | None
    title: str
    body: str
    urgent: bool = False


def due_kinds(task: Task, cfg: dict, ref: datetime | None = None) -> list[str]:
    """이 업무에 대해 지금 발생 조건을 만족한 알림 종류들."""
    ref = ref or now()
    if not task.is_open:
        return []

    if task.snooze_until is not None:
        if ref < task.snooze_until:
            return []          # 스누즈 중에는 모든 알림을 억제한다
        return [SNOOZE]

    kinds: list[str] = []
    if task.due_at is not None:
        pre_min = int(cfg.get("notify_pre_min", 30))
        over1 = int(cfg.get("notify_over1_min", 30))
        over2 = int(cfg.get("notify_over2_min", 120))
        if ref >= task.due_at - timedelta(minutes=pre_min) and ref < task.due_at:
            kinds.append(PRE)
        if ref >= task.due_at:
            kinds.append(DUE)
        if ref >= task.due_at + timedelta(minutes=over1):
            kinds.append(OVER1)
        if ref >= task.due_at + timedelta(minutes=over2):
            kinds.append(OVER2)

    stalled_hours = int(cfg.get("notify_stalled_hours", 24))
    if stalled_hours > 0 and task.status in ("assignee", "external") and task.updated_at:
        if ref >= task.updated_at + timedelta(hours=stalled_hours):
            kinds.append(STALLED)
    return kinds


def build_event(task: Task, kind: str) -> NotifyEvent:
    when = fmt_due(task.due_at)
    remaining = task.remaining_steps
    tail = f"남은 단계 {len(remaining)}: " + ", ".join(s.name for s in remaining[:3]) \
        if remaining else "남은 후속 단계 없음"
    if kind in (DUE, OVER1, OVER2) and task.due_at:
        head = f"{when} · {human_delta(task.due_at)}"
    else:
        head = when
    return NotifyEvent(
        kind=kind,
        task_id=task.id,
        title=f"[{KIND_TITLES[kind]}] {task.label()}",
        body=f"{head}\n{tail}",
        urgent=task.urgent,
    )


def eod_window(cfg: dict, ref: datetime | None = None) -> bool:
    """근무 종료 N분 전 ~ 종료 시각 사이인지."""
    ref = ref or now()
    work_end = str(cfg.get("work_end", "17:30"))
    try:
        hour, minute = (int(p) for p in work_end.split(":")[:2])
    except ValueError:
        hour, minute = 17, 30
    end = ref.replace(hour=hour, minute=minute, second=0, microsecond=0)
    lead = int(cfg.get("notify_eod_min", 30))
    return end - timedelta(minutes=lead) <= ref <= end + timedelta(minutes=5)


def build_eod_event(open_tasks: list[Task], high_risk: list[Task]) -> NotifyEvent:
    lines = [f"미완료 {len(open_tasks)}건"]
    if high_risk:
        names = ", ".join(t.label() for t in high_risk[:3])
        extra = f" 외 {len(high_risk) - 3}건" if len(high_risk) > 3 else ""
        lines.append(f"⚠ 고위험 미완료 {len(high_risk)}건: {names}{extra}")
    return NotifyEvent(
        kind=EOD,
        task_id=None,
        title="[퇴근 전 확인] 미완료 업무가 있습니다",
        body="\n".join(lines),
        urgent=bool(high_risk),
    )
