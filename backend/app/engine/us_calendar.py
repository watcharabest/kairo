from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Explicit observed NYSE holidays for 2026-2028 (zero external dependencies)
_EXPLICIT_NYSE_HOLIDAYS: dict[int, frozenset[date]] = {
    2026: frozenset(
        {
            date(2026, 1, 1),   # New Year's Day
            date(2026, 1, 19),  # MLK Jr. Day
            date(2026, 2, 16),  # Presidents' Day
            date(2026, 4, 3),   # Good Friday
            date(2026, 5, 25),  # Memorial Day
            date(2026, 6, 19),  # Juneteenth
            date(2026, 7, 3),   # Independence Day (observed Fri for Sat Jul 4)
            date(2026, 9, 7),   # Labor Day
            date(2026, 11, 26), # Thanksgiving Day
            date(2026, 12, 25), # Christmas Day
        }
    ),
    2027: frozenset(
        {
            date(2027, 1, 1),   # New Year's Day
            date(2027, 1, 18),  # MLK Jr. Day
            date(2027, 2, 15),  # Presidents' Day
            date(2027, 3, 26),  # Good Friday
            date(2027, 5, 31),  # Memorial Day
            date(2027, 6, 18),  # Juneteenth (observed Fri for Sat Jun 19)
            date(2027, 7, 5),   # Independence Day (observed Mon for Sun Jul 4)
            date(2027, 9, 6),   # Labor Day
            date(2027, 11, 25), # Thanksgiving Day
            date(2027, 12, 24), # Christmas Day (observed Fri for Sat Dec 25)
        }
    ),
    2028: frozenset(
        {
            date(2028, 1, 19),  # placeholder removed below
        }
    ),
}

# Clean 2028 observed NYSE holiday table
_EXPLICIT_NYSE_HOLIDAYS[2028] = frozenset(
    {
        date(2028, 1, 17),  # MLK Jr. Day (Jan 1 falls on Saturday; NYSE observes Rule 7.2)
        date(2028, 2, 21),  # Presidents' Day
        date(2028, 4, 14),  # Good Friday
        date(2028, 5, 29),  # Memorial Day
        date(2028, 6, 19),  # Juneteenth
        date(2028, 7, 4),   # Independence Day
        date(2028, 9, 4),   # Labor Day
        date(2028, 11, 23), # Thanksgiving Day
        date(2028, 12, 25), # Christmas Day
    }
)


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian Easter algorithm (valid for any Gregorian year)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l_val = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_val) // 451
    month = (h + l_val - 7 * m + 114) // 31
    day = ((h + l_val - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed(d: date) -> date:
    """Standard NYSE weekday observance rule (Sat -> Fri, Sun -> Mon)."""
    wd = d.weekday()
    if wd == 5:
        return d - timedelta(days=1)
    if wd == 6:
        return d + timedelta(days=1)
    return d


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return first + timedelta(days=delta + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    delta = (last.weekday() - weekday) % 7
    return last - timedelta(days=delta)


@lru_cache(maxsize=32)
def get_nyse_holidays(year: int) -> frozenset[date]:
    """Return observed NYSE holiday dates for a given year (explicit 2026-2028, algorithmic otherwise)."""
    if year in _EXPLICIT_NYSE_HOLIDAYS:
        return _EXPLICIT_NYSE_HOLIDAYS[year]

    holidays: set[date] = set()
    jan1 = date(year, 1, 1)
    # Per NYSE Rule 7.2, New Year's Day is NOT observed on preceding Dec 31 if Jan 1 is Saturday
    if jan1.weekday() != 5:
        holidays.add(_observed(jan1))
    holidays.add(_nth_weekday_of_month(year, 1, 0, 3))    # MLK Jr. Day (3rd Mon Jan)
    holidays.add(_nth_weekday_of_month(year, 2, 0, 3))    # Presidents' Day (3rd Mon Feb)
    holidays.add(_easter_sunday(year) - timedelta(days=2)) # Good Friday
    holidays.add(_last_weekday_of_month(year, 5, 0))      # Memorial Day (Last Mon May)
    holidays.add(_observed(date(year, 6, 19)))            # Juneteenth
    holidays.add(_observed(date(year, 7, 4)))             # Independence Day
    holidays.add(_nth_weekday_of_month(year, 9, 0, 1))    # Labor Day (1st Mon Sep)
    holidays.add(_nth_weekday_of_month(year, 11, 3, 4))   # Thanksgiving (4th Thu Nov)
    holidays.add(_observed(date(year, 12, 25)))           # Christmas Day
    return frozenset(holidays)


def is_nyse_trading_day(d: date) -> bool:
    """Return True if date d is a regular NYSE trading weekday (not weekend or holiday)."""
    if d.weekday() >= 5:
        return False
    return d not in get_nyse_holidays(d.year)


def add_us_trading_days(start_date: date, trading_days: int = 25) -> date:
    """Advance start_date by exactly `trading_days` NYSE trading sessions."""
    if trading_days <= 0:
        return start_date
    cur = start_date
    remaining = int(trading_days)
    while remaining > 0:
        cur += timedelta(days=1)
        if is_nyse_trading_day(cur):
            remaining -= 1
    return cur


def count_us_trading_days_between(start_date: date, end_date: date) -> int:
    """Count NYSE trading days strictly after start_date up to and including end_date."""
    if end_date <= start_date:
        return 0
    count = 0
    cur = start_date + timedelta(days=1)
    while cur <= end_date:
        if is_nyse_trading_day(cur):
            count += 1
        cur += timedelta(days=1)
    return count


def current_us_eastern_date(now: datetime | None = None) -> date:
    """Return current US Eastern calendar date with safe fallback if tzdata is absent."""
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    try:
        return ref.astimezone(ZoneInfo("America/New_York")).date()
    except ZoneInfoNotFoundError:
        # Safe EST fallback when Windows lacks system tzdata package
        return ref.astimezone(timezone(timedelta(hours=-5))).date()


def is_us_market_hours_utc(now: datetime | None = None) -> bool:
    """Return True during NYSE weekday trading hours (conservative 13:25-21:15 UTC window)."""
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    utc_dt = ref.astimezone(timezone.utc)
    if not is_nyse_trading_day(current_us_eastern_date(utc_dt)):
        return False
    minutes = utc_dt.hour * 60 + utc_dt.minute
    return (13 * 60 + 25) <= minutes <= (21 * 60 + 15)


__all__ = [
    "add_us_trading_days",
    "count_us_trading_days_between",
    "current_us_eastern_date",
    "get_nyse_holidays",
    "is_nyse_trading_day",
    "is_us_market_hours_utc",
]
