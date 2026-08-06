"""반복 업무 회차 산출·생성.

미래 전체를 미리 만들지 않는다. 앱 시작 시와 하루 1회 점검에서
`오늘 ~ 오늘+선행일수` 구간에 해당하는 회차만 개별 업무로 만든다.
"""
from __future__ import annotations

from datetime import date, timedelta

from .enums import BUSINESS_DAY_FREQS, Freq
from .holidays import HolidayCalendar, month_end, quarter_bounds
from .models import Rule
from .repo import Repo
from .util import combine, fmt_d, today

#: 회피 정책이 며칠씩 밀 수 있으므로 후보는 구간보다 넓게 뽑는다.
_MARGIN = timedelta(days=14)


def _months_between(start: date, end: date) -> list[date]:
    cursor = date(start.year, start.month, 1)
    months = []
    while cursor <= end:
        months.append(cursor)
        cursor = date(cursor.year + 1, 1, 1) if cursor.month == 12 else \
            date(cursor.year, cursor.month + 1, 1)
    return months


def base_dates(rule: Rule, start: date, end: date, cal: HolidayCalendar) -> list[date]:
    """정책 적용 전 '원래 예정일' 목록."""
    result: list[date] = []
    if rule.freq == Freq.WEEKLY.value:
        try:
            weekday = int(rule.freq_value or 0) % 7
        except ValueError:
            weekday = 0
        cursor = start
        while cursor <= end:
            if cursor.weekday() == weekday:
                result.append(cursor)
            cursor += timedelta(days=1)

    elif rule.freq == Freq.MONTHLY_DAY.value:
        try:
            wanted = max(1, min(31, int(rule.freq_value or 1)))
        except ValueError:
            wanted = 1
        for first in _months_between(start, end):
            last_day = month_end(first).day
            result.append(date(first.year, first.month, min(wanted, last_day)))

    elif rule.freq == Freq.MONTH_END.value:
        for first in _months_between(start, end):
            result.append(month_end(first))

    elif rule.freq in (Freq.QUARTER_FIRST_BD.value, Freq.QUARTER_LAST_BD.value):
        seen: set[date] = set()
        cursor = start
        while cursor <= end:
            q_first, q_last = quarter_bounds(cursor)
            target = (cal.next_business_day(q_first)
                      if rule.freq == Freq.QUARTER_FIRST_BD.value
                      else cal.prev_business_day(q_last))
            if target not in seen:
                seen.add(target)
                result.append(target)
            cursor = q_last + timedelta(days=1)

    elif rule.freq == Freq.YEARLY.value:
        try:
            month, day = (int(p) for p in (rule.freq_value or "01-01").split("-")[:2])
        except ValueError:
            month, day = 1, 1
        for year in range(start.year, end.year + 1):
            try:
                result.append(date(year, month, day))
            except ValueError:  # 2/29 처럼 없는 날짜
                result.append(date(year, month, 28))

    return sorted(set(result))


def scheduled_dates(rule: Rule, start: date, end: date,
                    cal: HolidayCalendar) -> list[tuple[date, date]]:
    """(원래 예정일, 실제 처리일) 목록을 구간 안에서 돌려준다."""
    pairs: list[tuple[date, date]] = []
    for base in base_dates(rule, start - _MARGIN, end + _MARGIN, cal):
        # 분기 첫/마지막 영업일은 정의에 이미 영업일이 포함되어 정책을 덧대지 않는다.
        actual = base if rule.freq in BUSINESS_DAY_FREQS else cal.adjust(base, rule.holiday_policy)
        if start <= actual <= end:
            pairs.append((base, actual))
    return sorted(set(pairs))


def occurrence_key(rule_id: int, base: date) -> str:
    """원래 예정일을 키로 쓴다. 공휴일 정책을 바꿔도 중복 생성되지 않는다."""
    return f"rule:{rule_id}:{fmt_d(base)}"


def generate_for_rule(repo: Repo, cal: HolidayCalendar, rule: Rule,
                      ref: date | None = None) -> list[int]:
    if not rule.active:
        return []
    ref = ref or today()
    horizon = ref + timedelta(days=max(0, rule.lead_days))
    created: list[int] = []
    for base, actual in scheduled_dates(rule, ref, horizon, cal):
        key = occurrence_key(rule.id, base)
        if repo.occurrence_exists(key):
            continue
        memo = rule.memo
        if actual != base:
            memo = (memo + "\n" if memo else "") + \
                f"※ 원래 예정일 {fmt_d(base)} → 영업일 조정 {fmt_d(actual)}"
        task_id = repo.create_task(
            rule.title,
            account_ref=rule.account_ref,
            type_key=rule.type_key,
            urgent=rule.urgent,
            source=rule.source,
            memo=memo,
            due_at=combine(actual, rule.due_time),
            rule_id=rule.id,
            occurrence_key=key,
        )
        repo.add_history(task_id, "created", f"반복 규칙 '{rule.title}' 에서 자동 생성")
        created.append(task_id)
        repo.set_rule_generated(rule.id, actual)
    return created


def generate_due(repo: Repo, cal: HolidayCalendar, ref: date | None = None) -> list[int]:
    created: list[int] = []
    for rule in repo.rules(active_only=True):
        created.extend(generate_for_rule(repo, cal, rule, ref))
    return created


def preview(rule: Rule, cal: HolidayCalendar, count: int = 5,
            ref: date | None = None) -> list[tuple[date, date]]:
    """규칙 편집 화면에서 '다음 회차'를 보여주기 위한 미리보기."""
    ref = ref or today()
    return scheduled_dates(rule, ref, ref + timedelta(days=400), cal)[:count]
