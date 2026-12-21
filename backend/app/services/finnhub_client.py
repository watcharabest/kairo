from __future__ import annotations

from collections import deque
from datetime import date, datetime, timedelta, timezone
import logging
import math
import threading
import time
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

FINNHUB_BASE_URL = "https://finnhub.io/api/v1"
FINNHUB_TIMEOUT_SECONDS = 5.0
FINNHUB_RATE_LIMIT_MAX_CALLS = 45
FINNHUB_RATE_LIMIT_WINDOW_SECONDS = 60.0

QUOTE_CACHE_TTL_SECONDS = 45.0
EARNINGS_CACHE_TTL_SECONDS = 6.0 * 3600.0  # 6 hours
NEWS_CACHE_TTL_SECONDS = 30.0 * 60.0  # 30 minutes

_CACHE_LOCK = threading.Lock()
_QUOTE_CACHE: dict[str, tuple[float, float | None]] = {}
_EARNINGS_CACHE: dict[tuple[str, int], tuple[float, dict[str, Any] | None]] = {}
_BULK_EARNINGS_CACHE: dict[tuple[str, int], tuple[float, dict[str, dict[str, Any]]]] = {}
_NEWS_CACHE: dict[tuple[str, int, int], tuple[float, list[dict[str, Any]]]] = {}

_WARN_LOCK = threading.Lock()
_WARNED_KEYS: set[str] = set()


class _FinnhubRateLimiter:
    """Thread-safe sliding-window rate limiter protecting Finnhub's 60 req/min free tier."""

    def __init__(
        self,
        max_calls: int = FINNHUB_RATE_LIMIT_MAX_CALLS,
        window_seconds: float = FINNHUB_RATE_LIMIT_WINDOW_SECONDS,
    ) -> None:
        self.max_calls = max(1, int(max_calls))
        self.window_seconds = max(1.0, float(window_seconds))
        self._lock = threading.Lock()
        self._timestamps: deque[float] = deque()

    def try_acquire(self, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else float(now)
        cutoff = current - self.window_seconds
        with self._lock:
            while self._timestamps and self._timestamps[0] <= cutoff:
                self._timestamps.popleft()
            if len(self._timestamps) >= self.max_calls:
                return False
            self._timestamps.append(current)
            return True

    def reset(self) -> None:
        with self._lock:
            self._timestamps.clear()

    def stats(self, now: float | None = None) -> dict[str, int | float]:
        current = time.monotonic() if now is None else float(now)
        cutoff = current - self.window_seconds
        with self._lock:
            while self._timestamps and self._timestamps[0] <= cutoff:
                self._timestamps.popleft()
            used = len(self._timestamps)
        return {
            "max_calls": self.max_calls,
            "window_seconds": self.window_seconds,
            "used": used,
            "remaining": max(0, self.max_calls - used),
        }


_RATE_LIMITER = _FinnhubRateLimiter()


def reset_finnhub_rate_limiter() -> None:
    """Reset the Finnhub sliding-window rate limiter (for tests)."""
    _RATE_LIMITER.reset()


def get_finnhub_rate_limiter_stats() -> dict[str, int | float]:
    """Return current Finnhub rate limiter usage stats."""
    return _RATE_LIMITER.stats()


def _warn_once(key: str, message: str, *args: Any) -> None:
    with _WARN_LOCK:
        if key in _WARNED_KEYS:
            return
        _WARNED_KEYS.add(key)
    logger.warning(message, *args)


def clear_finnhub_caches() -> None:
    """Clear all in-memory Finnhub TTL caches, rate limiter, and warning state (for tests)."""
    with _CACHE_LOCK:
        _QUOTE_CACHE.clear()
        _EARNINGS_CACHE.clear()
        _BULK_EARNINGS_CACHE.clear()
        _NEWS_CACHE.clear()
    with _WARN_LOCK:
        _WARNED_KEYS.clear()
    reset_finnhub_rate_limiter()


def _resolve_api_key(api_key: str | None = None) -> str:
    if api_key is not None:
        return api_key.strip()
    return get_settings().finnhub_api_key.strip()


def is_finnhub_configured(api_key: str | None = None) -> bool:
    """Return True when FINNHUB_API_KEY is present and non-empty."""
    return bool(_resolve_api_key(api_key))


def _positive_finite_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) and val > 0.0 else None


def _finite_float_or_none(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _parse_iso_date(raw: Any) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _request_json(
    endpoint: str,
    params: dict[str, Any],
    *,
    api_key: str,
    timeout: float = FINNHUB_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> Any:
    if not _RATE_LIMITER.try_acquire():
        _warn_once(
            "rate_limit_guard",
            "Finnhub client rate limit guard (%s req/%ss) reached; skipping uncached call cleanly.",
            _RATE_LIMITER.max_calls,
            int(_RATE_LIMITER.window_seconds),
        )
        return None
    clamped_timeout = max(0.5, min(float(timeout), FINNHUB_TIMEOUT_SECONDS))
    query = {**params, "token": api_key}
    url = f"{FINNHUB_BASE_URL}/{endpoint.lstrip('/')}"
    try:
        with httpx.Client(timeout=clamped_timeout, transport=transport) as client:
            resp = client.get(url, params=query)
        if resp.status_code != 200:
            _warn_once(
                f"http:{endpoint}:{resp.status_code}",
                "Finnhub %s returned HTTP %s; falling back cleanly.",
                endpoint,
                resp.status_code,
            )
            return None
        return resp.json()
    except Exception as exc:
        _warn_once(
            f"err:{endpoint}:{type(exc).__name__}",
            "Finnhub %s request failed (%s); falling back cleanly.",
            endpoint,
            exc,
        )
        return None


def get_us_quote(
    symbol: str,
    *,
    api_key: str | None = None,
    timeout: float = FINNHUB_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> float | None:
    """Fetch latest US equity quote via Finnhub /quote (field 'c' > 0), cached for 45s."""
    clean_symbol = str(symbol or "").upper().strip()
    if not clean_symbol:
        return None

    key = _resolve_api_key(api_key)
    if not key:
        _warn_once(
            "missing_api_key",
            "FINNHUB_API_KEY is not configured; Finnhub quotes, earnings, and news disabled.",
        )
        return None

    now_mono = time.monotonic()
    with _CACHE_LOCK:
        cached = _QUOTE_CACHE.get(clean_symbol)
        if cached is not None and (now_mono - cached[0]) <= QUOTE_CACHE_TTL_SECONDS:
            return cached[1]

    payload = _request_json(
        "quote",
        {"symbol": clean_symbol},
        api_key=key,
        timeout=timeout,
        transport=transport,
    )
    price = (
        _positive_finite_float(payload.get("c"))
        if isinstance(payload, dict)
        else None
    )

    with _CACHE_LOCK:
        _QUOTE_CACHE[clean_symbol] = (time.monotonic(), price)
    return price


def get_upcoming_earnings(
    symbol: str,
    lookahead_days: int = 14,
    *,
    api_key: str | None = None,
    as_of_date: date | None = None,
    timeout: float = FINNHUB_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any] | None:
    """Fetch nearest upcoming earnings entry for a US ticker via Finnhub (cached 6h)."""
    clean_symbol = str(symbol or "").upper().strip()
    if not clean_symbol:
        return None

    key = _resolve_api_key(api_key)
    if not key:
        _warn_once(
            "missing_api_key",
            "FINNHUB_API_KEY is not configured; Finnhub quotes, earnings, and news disabled.",
        )
        return None

    clamped_days = max(1, min(90, int(lookahead_days)))
    cache_key = (clean_symbol, clamped_days)
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        cached = _EARNINGS_CACHE.get(cache_key)
        if cached is not None and (now_mono - cached[0]) <= EARNINGS_CACHE_TTL_SECONDS:
            return dict(cached[1]) if cached[1] is not None else None

    today = as_of_date or datetime.now(timezone.utc).date()
    end_date = today + timedelta(days=clamped_days)
    payload = _request_json(
        "calendar/earnings",
        {
            "symbol": clean_symbol,
            "from": today.isoformat(),
            "to": end_date.isoformat(),
        },
        api_key=key,
        timeout=timeout,
        transport=transport,
    )

    nearest: dict[str, Any] | None = None
    if isinstance(payload, dict):
        calendar = payload.get("earningsCalendar")
        if isinstance(calendar, list):
            candidates: list[tuple[date, dict[str, Any]]] = []
            for item in calendar:
                if not isinstance(item, dict):
                    continue
                item_sym = str(item.get("symbol") or "").upper().strip()
                if item_sym and item_sym != clean_symbol:
                    continue
                parsed_date = _parse_iso_date(item.get("date"))
                if parsed_date is None or parsed_date < today:
                    continue
                raw_hour = str(item.get("hour") or "").strip().lower()
                hour_val = raw_hour if raw_hour in ("bmo", "amc", "dmh") else (raw_hour or None)
                candidates.append(
                    (
                        parsed_date,
                        {
                            "symbol": clean_symbol,
                            "date": parsed_date.isoformat(),
                            "hour": hour_val,
                            "eps_estimate": _finite_float_or_none(item.get("epsEstimate")),
                        },
                    )
                )
            if candidates:
                candidates.sort(key=lambda pair: pair[0])
                nearest = candidates[0][1]

    with _CACHE_LOCK:
        _EARNINGS_CACHE[cache_key] = (
            time.monotonic(),
            dict(nearest) if nearest is not None else None,
        )
    return dict(nearest) if nearest is not None else None


def get_bulk_upcoming_earnings(
    lookahead_days: int = 14,
    *,
    api_key: str | None = None,
    as_of_date: date | None = None,
    timeout: float = FINNHUB_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> tuple[dict[str, dict[str, Any]], bool]:
    """Fetch upcoming US earnings calendar across all tickers in 1 HTTP call (cached 6h).

    Returns (earliest_by_symbol, fetch_ok). Never raises on errors or missing key.
    """
    key = _resolve_api_key(api_key)
    if not key:
        _warn_once(
            "missing_api_key",
            "FINNHUB_API_KEY is not configured; Finnhub quotes, earnings, and news disabled.",
        )
        return {}, False

    today = as_of_date or datetime.now(timezone.utc).date()
    clamped_days = max(1, min(60, int(lookahead_days)))
    cache_key = (today.isoformat(), clamped_days)
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        cached = _BULK_EARNINGS_CACHE.get(cache_key)
        if cached is not None and (now_mono - cached[0]) <= EARNINGS_CACHE_TTL_SECONDS:
            return {sym: dict(val) for sym, val in cached[1].items()}, True

    end_date = today + timedelta(days=clamped_days)
    payload = _request_json(
        "calendar/earnings",
        {
            "from": today.isoformat(),
            "to": end_date.isoformat(),
        },
        api_key=key,
        timeout=timeout,
        transport=transport,
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("earningsCalendar"), list):
        return {}, False

    by_symbol: dict[str, dict[str, Any]] = {}
    for item in payload["earningsCalendar"]:
        if not isinstance(item, dict):
            continue
        sym = str(item.get("symbol") or "").upper().strip()
        if not sym:
            continue
        parsed_date = _parse_iso_date(item.get("date"))
        if parsed_date is None or parsed_date < today:
            continue
        raw_hour = str(item.get("hour") or "").strip().lower()
        hour_val = raw_hour if raw_hour in ("bmo", "amc", "dmh") else (raw_hour or None)
        existing = by_symbol.get(sym)
        if existing is None or parsed_date.isoformat() < str(existing["date"]):
            by_symbol[sym] = {
                "symbol": sym,
                "date": parsed_date.isoformat(),
                "hour": hour_val,
                "eps_estimate": _finite_float_or_none(item.get("epsEstimate")),
                "source": "finnhub_bulk",
            }

    with _CACHE_LOCK:
        _BULK_EARNINGS_CACHE[cache_key] = (
            time.monotonic(),
            {sym: dict(val) for sym, val in by_symbol.items()},
        )
    return by_symbol, True


def get_company_news(
    symbol: str,
    lookback_days: int = 7,
    limit: int = 3,
    *,
    api_key: str | None = None,
    as_of_date: date | None = None,
    timeout: float = FINNHUB_TIMEOUT_SECONDS,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Fetch recent company news headlines via Finnhub /company-news (cached 30m)."""
    clean_symbol = str(symbol or "").upper().strip()
    if not clean_symbol:
        return []

    key = _resolve_api_key(api_key)
    if not key:
        _warn_once(
            "missing_api_key",
            "FINNHUB_API_KEY is not configured; Finnhub quotes, earnings, and news disabled.",
        )
        return []

    clamped_days = max(1, min(30, int(lookback_days)))
    clamped_limit = max(1, min(10, int(limit)))
    cache_key = (clean_symbol, clamped_days, clamped_limit)
    now_mono = time.monotonic()
    with _CACHE_LOCK:
        cached = _NEWS_CACHE.get(cache_key)
        if cached is not None and (now_mono - cached[0]) <= NEWS_CACHE_TTL_SECONDS:
            return [dict(item) for item in cached[1]]

    today = as_of_date or datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=clamped_days)
    payload = _request_json(
        "company-news",
        {
            "symbol": clean_symbol,
            "from": start_date.isoformat(),
            "to": today.isoformat(),
        },
        api_key=key,
        timeout=timeout,
        transport=transport,
    )

    items: list[tuple[int, dict[str, Any]]] = []
    if isinstance(payload, list):
        for raw in payload:
            if not isinstance(raw, dict):
                continue
            headline = str(raw.get("headline") or "").strip()
            if not headline:
                continue
            source = str(raw.get("source") or "").strip() or "Finnhub"
            url = str(raw.get("url") or "").strip()
            ts_raw = raw.get("datetime")
            ts_int = 0
            dt_utc: str | None = None
            try:
                if ts_raw is not None:
                    ts_int = int(ts_raw)
                    if ts_int > 0:
                        dt_utc = datetime.fromtimestamp(
                            ts_int, tz=timezone.utc
                        ).isoformat()
            except (TypeError, ValueError, OSError):
                ts_int = 0
                dt_utc = None

            items.append(
                (
                    ts_int,
                    {
                        "headline": headline[:240],
                        "source": source[:80],
                        "datetime_utc": dt_utc,
                        "url": url,
                    },
                )
            )

    items.sort(key=lambda pair: pair[0], reverse=True)
    result = [entry for _, entry in items[:clamped_limit]]

    with _CACHE_LOCK:
        _NEWS_CACHE[cache_key] = (time.monotonic(), [dict(x) for x in result])
    return result
