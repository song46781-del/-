"""반복 업무·영업일 계산 (요구사항 8·18-2)."""
from datetime import date

from taskmate.core.enums import Freq
from taskmate.core.models import Rule
from taskmate.core.recurrence import generate_due, generate_for_rule, occurrence_key, scheduled_dates
from taskmate.core.util import fmt_d


def make_rule(repo, **kwargs) -> Rule:
    defaults = dict(
        title="월말 수수료 검증", type_key="monthly", account_ref="", memo="",
        urgent=False, source="recurring", freq=Freq.MONTH_END.value, freq_value=None,
        due_time="17:30", holiday_policy="prev", lead_days=3, active=True,
    )
    defaults.update(kwargs)
    return repo.get_rule(repo.save_rule(None, **defaults))


def test_month_end_moves_to_prev_business_day(repo, cal):
    """2026-05-31 은 일요일 → 직전 영업일 2026-05-29(금)."""
    rule = make_rule(repo, freq=Freq.MONTH_END.value, holiday_policy="prev")
    pairs = scheduled_dates(rule, date(2026, 5, 1), date(2026, 6, 5), cal)
    assert (date(2026, 5, 31), date(2026, 5, 29)) in pairs


def test_month_end_next_policy(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTH_END.value, holiday_policy="next")
    pairs = scheduled_dates(rule, date(2026, 5, 1), date(2026, 6, 5), cal)
    assert (date(2026, 5, 31), date(2026, 6, 1)) in pairs


def test_month_end_keep_policy(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTH_END.value, holiday_policy="keep")
    pairs = scheduled_dates(rule, date(2026, 5, 1), date(2026, 6, 5), cal)
    assert (date(2026, 5, 31), date(2026, 5, 31)) in pairs


def test_holiday_table_is_respected(repo, cal):
    """2026-08-15(광복절, 토) + 08-17(대체공휴일) → 다음 영업일은 8/18."""
    rule = make_rule(repo, freq=Freq.MONTHLY_DAY.value, freq_value="15",
                     holiday_policy="next")
    pairs = scheduled_dates(rule, date(2026, 8, 1), date(2026, 8, 31), cal)
    assert (date(2026, 8, 15), date(2026, 8, 18)) in pairs


def test_weekly_rule(repo, cal):
    rule = make_rule(repo, freq=Freq.WEEKLY.value, freq_value="0")  # 월요일
    pairs = scheduled_dates(rule, date(2026, 3, 1), date(2026, 3, 31), cal)
    # 2026-03-02 는 삼일절 대체공휴일 → 직전 영업일 2026-02-27(금)로 이동하며 구간 밖
    actual = {a for _, a in pairs}
    assert date(2026, 3, 9) in actual
    assert date(2026, 3, 2) not in actual


def test_quarter_first_business_day(repo, cal):
    """2026 4분기 첫날 10/1(목)은 영업일 → 그대로."""
    rule = make_rule(repo, freq=Freq.QUARTER_FIRST_BD.value)
    pairs = scheduled_dates(rule, date(2026, 10, 1), date(2026, 10, 10), cal)
    assert pairs == [(date(2026, 10, 1), date(2026, 10, 1))]


def test_quarter_first_business_day_skips_holiday(repo, cal):
    """2027 1분기 첫날 1/1 은 신정 → 1/4(월)."""
    rule = make_rule(repo, freq=Freq.QUARTER_FIRST_BD.value)
    pairs = scheduled_dates(rule, date(2027, 1, 1), date(2027, 1, 10), cal)
    assert pairs == [(date(2027, 1, 4), date(2027, 1, 4))]


def test_quarter_last_business_day(repo, cal):
    """2026 2분기 마지막날 6/30(화)은 영업일."""
    rule = make_rule(repo, freq=Freq.QUARTER_LAST_BD.value)
    pairs = scheduled_dates(rule, date(2026, 6, 25), date(2026, 7, 1), cal)
    assert pairs == [(date(2026, 6, 30), date(2026, 6, 30))]


def test_yearly_rule(repo, cal):
    rule = make_rule(repo, freq=Freq.YEARLY.value, freq_value="03-15", holiday_policy="next")
    pairs = scheduled_dates(rule, date(2026, 3, 1), date(2026, 3, 31), cal)
    assert pairs == [(date(2026, 3, 15), date(2026, 3, 16))]  # 3/15 는 일요일


def test_monthly_day_clamped_to_month_end(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTHLY_DAY.value, freq_value="31",
                     holiday_policy="keep")
    pairs = scheduled_dates(rule, date(2026, 2, 1), date(2026, 2, 28), cal)
    assert pairs == [(date(2026, 2, 28), date(2026, 2, 28))]


# ------------------------------------------------------------------ 생성
def test_generation_is_idempotent(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTHLY_DAY.value, freq_value="10",
                     lead_days=5, holiday_policy="keep")
    ref = date(2026, 3, 6)
    first = generate_for_rule(repo, cal, rule, ref)
    second = generate_for_rule(repo, cal, repo.get_rule(rule.id), ref)
    assert len(first) == 1
    assert second == [], "같은 회차를 두 번 만들면 안 된다"
    assert repo.occurrence_exists(occurrence_key(rule.id, date(2026, 3, 10)))


def test_generation_respects_lead_days(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTHLY_DAY.value, freq_value="20",
                     lead_days=3, holiday_policy="keep")
    assert generate_for_rule(repo, cal, rule, date(2026, 3, 1)) == []
    assert len(generate_for_rule(repo, cal, rule, date(2026, 3, 18))) == 1


def test_generated_task_has_due_and_memo_note(repo, cal):
    rule = make_rule(repo, title="월말 수수료 검증", freq=Freq.MONTH_END.value,
                     holiday_policy="prev", lead_days=10)
    created = generate_for_rule(repo, cal, rule, date(2026, 5, 25))
    task = repo.get(created[0])
    assert fmt_d(task.due_at.date()) == "2026-05-29"
    assert "영업일 조정" in task.memo
    assert task.rule_id == rule.id


def test_inactive_rule_is_skipped(repo, cal):
    rule = make_rule(repo, freq=Freq.MONTH_END.value, active=False, lead_days=40)
    assert generate_for_rule(repo, cal, rule, date(2026, 5, 1)) == []
    assert generate_due(repo, cal, date(2026, 5, 1)) == []


def test_business_day_helpers(cal):
    assert cal.is_business_day(date(2026, 8, 14)) is True     # 금요일
    assert cal.is_business_day(date(2026, 8, 15)) is False    # 광복절(토)
    assert cal.is_business_day(date(2026, 8, 17)) is False    # 대체공휴일
    assert cal.next_business_day(date(2026, 8, 15)) == date(2026, 8, 18)
    assert cal.prev_business_day(date(2026, 8, 15)) == date(2026, 8, 14)


def test_user_can_manage_holidays_offline(db, cal):
    cal.add("2026-04-10", "회사 창립일")
    assert cal.is_business_day(date(2026, 4, 10)) is False
    cal.remove("2026-04-10")
    assert cal.is_business_day(date(2026, 4, 10)) is True
