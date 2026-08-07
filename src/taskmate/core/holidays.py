"""영업일 계산. 주말 + 공휴일 테이블만 보며, 외부 네트워크를 쓰지 않는다."""
from __future__ import annotations

from datetime import date, timedelta

from .db import Database
from .util import fmt_d, parse_d


class HolidayCalendar:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._dates: set[date] = set()
        self.reload()

    def reload(self) -> None:
        self._dates = {
            d for d in (parse_d(r["date"]) for r in self.db.query("SELECT date FROM holidays"))
            if d is not None
        }

    # -- 조회 ---------------------------------------------------------------
    def is_holiday(self, day: date) -> bool:
        return day in self._dates

    def is_weekend(self, day: date) -> bool:
        return day.weekday() >= 5

    def is_business_day(self, day: date) -> bool:
        return not self.is_weekend(day) and not self.is_holiday(day)

    def next_business_day(self, day: date, include_self: bool = True) -> date:
        cursor = day if include_self else day + timedelta(days=1)
        for _ in range(400):
            if self.is_business_day(cursor):
                return cursor
            cursor += timedelta(days=1)
        return cursor

    def prev_business_day(self, day: date, include_self: bool = True) -> date:
        cursor = day if include_self else day - timedelta(days=1)
        for _ in range(400):
            if self.is_business_day(cursor):
                return cursor
            cursor -= timedelta(days=1)
        return cursor

    def adjust(self, day: date, policy: str) -> date:
        """공휴일 회피 정책 적용. 'keep' 이면 그대로 둔다."""
        if self.is_business_day(day):
            return day
        if policy == "next":
            return self.next_business_day(day)
        if policy == "prev":
            return self.prev_business_day(day)
        return day

    # -- 관리 ---------------------------------------------------------------
    def list_all(self, year: int | None = None) -> list[tuple[str, str, str]]:
        if year is None:
            rows = self.db.query("SELECT date, name, source FROM holidays ORDER BY date")
        else:
            rows = self.db.query(
                "SELECT date, name, source FROM holidays WHERE date LIKE ? ORDER BY date",
                (f"{year}-%",),
            )
        return [(r["date"], r["name"], r["source"]) for r in rows]

    def add(self, day: date | str, name: str) -> None:
        key = day if isinstance(day, str) else fmt_d(day)
        self.db.execute(
            "INSERT INTO holidays(date, name, source) VALUES(?,?,'user') "
            "ON CONFLICT(date) DO UPDATE SET name = excluded.name",
            (key, name),
        )
        self.reload()

    def remove(self, day: date | str) -> None:
        key = day if isinstance(day, str) else fmt_d(day)
        self.db.execute("DELETE FROM holidays WHERE date = ?", (key,))
        self.reload()


def quarter_bounds(day: date) -> tuple[date, date]:
    """해당 날짜가 속한 분기의 첫날·마지막날."""
    quarter = (day.month - 1) // 3
    first_month = quarter * 3 + 1
    first = date(day.year, first_month, 1)
    last_month = first_month + 2
    last = _month_end(date(day.year, last_month, 1))
    return first, last


def _month_end(day: date) -> date:
    if day.month == 12:
        return date(day.year, 12, 31)
    return date(day.year, day.month + 1, 1) - timedelta(days=1)


def month_end(day: date) -> date:
    return _month_end(day)
