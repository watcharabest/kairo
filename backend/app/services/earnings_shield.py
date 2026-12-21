from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
import logging
from typing import Any, Callable, Sequence

import httpx
import yfinance as yf

from app.engine.us_calendar import add_us_trading_days, current_us_eastern_date
from app.services.finnhub_client import get_bulk_upcoming_earnings

logger = logging.getLogger(__name__)


def _parse_date_candidate(raw: Any) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def fetch_yfinance_upcoming_earnings(
    symbol: str,
    *,
    as_of_date: date | None = None,
) -> dict[str, Any] | None:
    """Fetch nearest upcoming earnings date for a US symbol via yfinance Ticker.calendar."""
    clean_symbol = str(symbol or "").upper().strip()
    if not clean_symbol:
        return None
    ref_date = as_of_date or current_us_eastern_date(datetime.now(timezone.utc))
    try:
        cal = yf.Ticker(clean_symbol).calendar
        if not isinstance(cal, dict):
            return None
        raw_dates = cal.get("Earnings Date")
        if not raw_dates:
            return None
        if not isinstance(raw_dates, (list, tuple)):
            raw_dates = [raw_dates]
        parsed: list[date] = []
        for item in raw_dates:
            d_val = _parse_date_candidate(item)
            if d_val is not None and d_val >= ref_date:
                parsed.append(d_val)
        if not parsed:
            return None
        nearest = min(parsed)
        return {
            "symbol": clean_symbol,
            "date": nearest.isoformat(),
            "hour": None,
            "eps_estimate": None,
            "source": "yfinance_calendar",
        }
    except Exception as exc:
        logger.debug("yfinance calendar earnings lookup failed for %s: %s", clean_symbol, exc)
        return None


def fetch_us_desk_earnings_map(
    symbols: Sequence[str],
    *,
    as_of_date: date | None = None,
    window_trading_days: int = 5,
    enable_yfinance_fallback: bool = True,
    max_workers: int = 4,
    api_key: str | None = None,
    transport: httpx.BaseTransport | None = None,
    bulk_fetcher: Callable[..., tuple[dict[str, dict[str, Any]], bool]] | None = None,
    yf_fetcher: Callable[..., dict[str, Any] | None] | None = None,
) -> tuple[dict[str, dict[str, Any]], str]:
    """Fetch upcoming earnings map via 1-call Finnhub Bulk + bounded yfinance fallback.

    Returns (earnings_by_symbol, source_tag) where source_tag is one of:
    'finnhub_bulk', 'finnhub_plus_yfinance', 'yfinance_fallback', or 'unavailable'.
    """
    clean_symbols = list(dict.fromkeys(str(s or "").upper().strip() for s in symbols if str(s or "").strip()))
    if not clean_symbols:
        return {}, "unavailable"

    ref_date = as_of_date or current_us_eastern_date(datetime.now(timezone.utc))
    clamped_window = max(1, int(window_trading_days))
    window_end = add_us_trading_days(ref_date, clamped_window)
    lookahead_days = max(14, (window_end - ref_date).days + 3)

    merged: dict[str, dict[str, Any]] = {}
    bulk_fn = bulk_fetcher or get_bulk_upcoming_earnings
    bulk_map, bulk_ok = bulk_fn(
        lookahead_days=lookahead_days,
        api_key=api_key,
        as_of_date=ref_date,
        transport=transport,
    )
    if bulk_ok and bulk_map:
        for sym in clean_symbols:
            entry = bulk_map.get(sym)
            if isinstance(entry, dict) and entry.get("date"):
                merged[sym] = {**entry, "source": str(entry.get("source") or "finnhub_bulk")}

    missing = [sym for sym in clean_symbols if sym not in merged]
    yf_used = False
    yf_hits = 0

    if enable_yfinance_fallback and missing:
        yf_fn = yf_fetcher or fetch_yfinance_upcoming_earnings
        yf_used = True
        workers = max(1, min(int(max_workers), len(missing)))
        if workers == 1:
            for sym in missing:
                row = yf_fn(sym, as_of_date=ref_date)
                if isinstance(row, dict) and row.get("date"):
                    merged[sym] = {**row, "source": str(row.get("source") or "yfinance_calendar")}
                    yf_hits += 1
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {pool.submit(yf_fn, sym, as_of_date=ref_date): sym for sym in missing}
                for fut in as_completed(futs):
                    sym = futs[fut]
                    try:
                        row = fut.result()
                    except Exception:
                        row = None
                    if isinstance(row, dict) and row.get("date"):
                        merged[sym] = {**row, "source": str(row.get("source") or "yfinance_calendar")}
                        yf_hits += 1

    if bulk_ok and (not yf_used or yf_hits == 0):
        return merged, "finnhub_bulk"
    if bulk_ok and yf_hits > 0:
        return merged, "finnhub_plus_yfinance"
    if not bulk_ok and (yf_hits > 0 or yf_used):
        return merged, "yfinance_fallback" if yf_hits > 0 else "unavailable"
    return merged, "unavailable"


__all__ = [
    "fetch_us_desk_earnings_map",
    "fetch_yfinance_upcoming_earnings",
]
