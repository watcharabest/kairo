from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from pydantic import BaseModel

EarningsBlackoutStatus = Literal[
    "BLACKOUT_BLOCK",
    "CLEAR",
    "NO_SCHEDULED_EARNINGS",
]


class EarningsBlackoutResult(BaseModel):
    is_blackout: bool
    status: EarningsBlackoutStatus
    days_until_earnings: int | None = None
    next_earnings_date: str | None = None
    blackout_days: int = 5
    formula: str
    summary: str


def _coerce_date(value: str | date | datetime | None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def evaluate_earnings_blackout(
    next_earnings_date: str | date | datetime | None,
    as_of_date: str | date | datetime | None = None,
    blackout_days: int = 5,
) -> EarningsBlackoutResult:
    """Pure deterministic check: block new US entries within [0, blackout_days] of earnings."""
    window = max(0, int(blackout_days))
    formula = f"days_until_earnings > {window} (or no upcoming earnings)"

    earnings_dt = _coerce_date(next_earnings_date)
    if earnings_dt is None:
        return EarningsBlackoutResult(
            is_blackout=False,
            status="NO_SCHEDULED_EARNINGS",
            days_until_earnings=None,
            next_earnings_date=None,
            blackout_days=window,
            formula=formula,
            summary="No upcoming earnings scheduled within lookahead window.",
        )

    ref_dt = _coerce_date(as_of_date) or datetime.now(timezone.utc).date()
    days_until = (earnings_dt - ref_dt).days
    norm_earnings = earnings_dt.isoformat()

    if days_until < 0:
        return EarningsBlackoutResult(
            is_blackout=False,
            status="NO_SCHEDULED_EARNINGS",
            days_until_earnings=None,
            next_earnings_date=None,
            blackout_days=window,
            formula=formula,
            summary=f"Most recent earnings date {norm_earnings} has already passed; no upcoming blackout.",
        )

    if 0 <= days_until <= window:
        return EarningsBlackoutResult(
            is_blackout=True,
            status="BLACKOUT_BLOCK",
            days_until_earnings=days_until,
            next_earnings_date=norm_earnings,
            blackout_days=window,
            formula=formula,
            summary=(
                f"Earnings blackout triggered: earnings on {norm_earnings} in "
                f"{days_until} day(s) (<= {window}d threshold)."
            ),
        )

    return EarningsBlackoutResult(
        is_blackout=False,
        status="CLEAR",
        days_until_earnings=days_until,
        next_earnings_date=norm_earnings,
        blackout_days=window,
        formula=formula,
        summary=(
            f"Earnings window clear: next earnings on {norm_earnings} in "
            f"{days_until} day(s) (> {window}d threshold)."
        ),
    )
