from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query

from app.core.config import get_settings
from app.engine.candles import format_chart_candles
from app.services.market_data import fetch_market_candles_cached

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("/candles")
def get_market_candles(
    symbol: str = Query(..., min_length=1, max_length=24),
    market: Literal["US", "CRYPTO"] = Query(default="US"),
    limit: int = Query(default=90, ge=20, le=200),
) -> dict[str, Any]:
    """Return cached OHLCV + EMA20/EMA50 bars formatted for TradingView Lightweight Charts v5."""
    clean_symbol = symbol.upper().strip()
    if not clean_symbol:
        raise HTTPException(status_code=422, detail="symbol must not be empty")
    if market == "CRYPTO" and not get_settings().enable_crypto_market:
        raise HTTPException(
            status_code=410,
            detail="Crypto market is decommissioned in v0.9.0; Kairo is US-equities only.",
        )

    timeframe = "1d" if market == "US" else "4h"
    try:
        raw_candles, cached = fetch_market_candles_cached(clean_symbol, market)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch {market} candles for {clean_symbol}: {exc}",
        ) from exc

    bars = format_chart_candles(raw_candles, limit=limit)
    return {
        "status": "ok",
        "symbol": clean_symbol,
        "market": market,
        "timeframe": timeframe,
        "cached": cached,
        "candles": bars,
    }
