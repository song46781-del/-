"""날짜·문자열 유틸. 전 계층이 같은 형식을 쓰도록 여기서만 변환한다."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

DT_FMT = "%Y-%m-%d %H:%M:%S"
D_FMT = "%Y-%m-%d"


def now() -> datetime:
    """초 단위까지만 쓰는 로컬 시각. 마이크로초는 저장/비교를 지저분하게 만든다."""
    return datetime.now().replace(microsecond=0)


def today() -> date:
    return date.today()


def fmt_dt(value: datetime | None) -> str | None:
    return None if value is None else value.replace(microsecond=0).strftime(DT_FMT)


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    for fmt in (DT_FMT, "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", D_FMT):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def fmt_d(value: date | None) -> str | None:
    return None if value is None else value.strftime(D_FMT)


def parse_d(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), D_FMT).date()
    except ValueError:
        dt = parse_dt(value)
        return dt.date() if dt else None


def combine(day: date, hhmm: str) -> datetime:
    """'17:30' 같은 문자열과 날짜를 합친다. 형식이 깨져도 앱을 죽이지 않는다."""
    try:
        hour, minute = (int(part) for part in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        hour, minute = 17, 30
    hour = min(max(hour, 0), 23)
    minute = min(max(minute, 0), 59)
    return datetime(day.year, day.month, day.day, hour, minute)


_DIGITS = re.compile(r"\d{5,}")


def mask_account_ref(raw: str | None) -> str:
    """개인정보 보호: 5자리 이상 연속 숫자는 뒤 4자리만 남긴다.

    저장 계층에 들어가기 전 단계에서 호출되므로, 전체 계좌번호는 DB에 도달하지 않는다.
    """
    if not raw:
        return ""
    text = raw.strip()
    return _DIGITS.sub(lambda m: m.group(0)[-4:], text)[:40]


def human_delta(target: datetime, ref: datetime | None = None) -> str:
    """'2시간 초과', '35분 뒤' 처럼 사람이 읽는 상대 시간."""
    ref = ref or now()
    delta = target - ref
    seconds = int(abs(delta.total_seconds()))
    if seconds < 60:
        text = "1분 미만"
    elif seconds < 3600:
        text = f"{seconds // 60}분"
    elif seconds < 86400:
        hours, minutes = divmod(seconds // 60, 60)
        text = f"{hours}시간" if minutes == 0 else f"{hours}시간 {minutes}분"
    else:
        text = f"{seconds // 86400}일"
    return f"{text} 초과" if delta.total_seconds() < 0 else f"{text} 뒤"


def fmt_due(value: datetime | None) -> str:
    if value is None:
        return "기한 없음"
    ref = today()
    if value.date() == ref:
        return f"오늘 {value:%H:%M}"
    if value.date() == ref + timedelta(days=1):
        return f"내일 {value:%H:%M}"
    if value.date() == ref - timedelta(days=1):
        return f"어제 {value:%H:%M}"
    if value.year == ref.year:
        return f"{value:%m/%d %H:%M}"
    return f"{value:%Y/%m/%d %H:%M}"


def week_range(ref: date | None = None) -> tuple[date, date]:
    """월요일 시작 주간 범위."""
    ref = ref or today()
    start = ref - timedelta(days=ref.weekday())
    return start, start + timedelta(days=6)
