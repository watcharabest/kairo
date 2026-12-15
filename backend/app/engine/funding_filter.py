from __future__ import annotations

import logging
import math
import threading
import time
from typing import Literal

import httpx
from pydantic import BaseModel

logger = logging.getLogger(__name__)

BINANCE_PREMIUM_INDEX_URL = "https://fapi.binance.com/fapi/v1/premiumIndex"
_FUNDING_CACHE_TTL_SECONDS = 15.0 * 60.0

_FUNDING_CACHE_LOCK = threading.Lock()
_FUNDING_CACHE: tuple[float, dict[str, float]] | None = None


class FundingFilterDecision(BaseModel):
    symbol: str
    side: Literal["LONG", "SHORT"]
    action: Literal["PASS", "BLOCK_CROWDED_LONG", "BLOCK_CROWDED_SHORT"]
    funding_rate: float | None = None
    threshold: float | None = None
    reason: str


def clear_funding_cache() -> None:
    """Clear the in-memory Binance funding rate cache (useful for tests)."""
    global _FUNDING_CACHE
    with _FUNDING_CACHE_LOCK:
        _FUNDING_CACHE = None


def fetch_binance_funding_rates(
    timeout_sec: float = 8.0,
    *,
    force_refresh: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, float]:
    """Fetch bulk Binance Futures perpetual funding rates in 1 HTTP call with 15m TTL cache."""
    global _FUNDING_CACHE
    now_mono = time.monotonic()

    if not force_refresh and transport is None:
        with _FUNDING_CACHE_LOCK:
            if (
                _FUNDING_CACHE is not None
                and (now_mono - _FUNDING_CACHE[0]) <= _FUNDING_CACHE_TTL_SECONDS
            ):
                return dict(_FUNDING_CACHE[1])

    rates: dict[str, float] = {}
    try:
        with httpx.Client(timeout=timeout_sec, transport=transport) as client:
            resp = client.get(BINANCE_PREMIUM_INDEX_URL)
            resp.raise_for_status()
            payload = resp.json()
        if isinstance(payload, list):
            for item in payload:
                if not isinstance(item, dict):
                    continue
                sym = str(item.get("symbol") or "").strip().upper()
                if not sym.endswith("USDT"):
                    continue
                try:
                    rate = float(item["lastFundingRate"])
                except (KeyError, TypeError, ValueError):
                    continue
                if math.isfinite(rate):
                    rates[sym] = rate
    except Exception as exc:
        logger.warning("Binance funding rate fetch failed (%s); returning empty map.", exc)
        return {}

    if transport is None and rates:
        with _FUNDING_CACHE_LOCK:
            _FUNDING_CACHE = (time.monotonic(), dict(rates))
    return rates


def evaluate_funding_filter(
    symbol: str,
    side: Literal["LONG", "SHORT"],
    funding_rates: dict[str, float],
    *,
    crowded_long_threshold: float = 0.0005,
    crowded_short_threshold: float = -0.0005,
) -> FundingFilterDecision:
    """Block overcrowded LONGs or SHORTs based on Binance perpetual funding rate."""
    sym = symbol.upper().strip()
    rate = funding_rates.get(sym)
    if rate is None or not math.isfinite(rate):
        return FundingFilterDecision(
            symbol=sym,
            side=side,
            action="PASS",
            funding_rate=None,
            threshold=None,
            reason=f"{sym}: funding rate unavailable; passing {side}.",
        )

    if side == "LONG" and rate >= crowded_long_threshold:
        return FundingFilterDecision(
            symbol=sym,
            side=side,
            action="BLOCK_CROWDED_LONG",
            funding_rate=rate,
            threshold=crowded_long_threshold,
            reason=(
                f"{sym}: crowded LONG funding {rate * 100:.4f}% >= "
                f"{crowded_long_threshold * 100:.4f}%."
            ),
        )

    if side == "SHORT" and rate <= crowded_short_threshold:
        return FundingFilterDecision(
            symbol=sym,
            side=side,
            action="BLOCK_CROWDED_SHORT",
            funding_rate=rate,
            threshold=crowded_short_threshold,
            reason=(
                f"{sym}: crowded SHORT funding {rate * 100:.4f}% <= "
                f"{crowded_short_threshold * 100:.4f}%."
            ),
        )

    return FundingFilterDecision(
        symbol=sym,
        side=side,
        action="PASS",
        funding_rate=rate,
        threshold=crowded_long_threshold if side == "LONG" else crowded_short_threshold,
        reason=f"{sym}: neutral funding {rate * 100:.4f}% for {side}.",
    )
