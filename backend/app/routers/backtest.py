from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.engine.backtest import run_backtest
from app.services.market_data import fetch_crypto_candles, fetch_us_candles
from app.services.skill_loader import build_default_skill_registry

router = APIRouter(prefix="/api", tags=["backtest"])


class BacktestRequest(BaseModel):
    symbol: str
    market: Literal["US", "CRYPTO"]
    period: str = "2y"
    use_regime_gate: bool = True
    strategy_id: str = "ema_pullback"


@router.post("/backtest")
def run_backtest_endpoint(body: BacktestRequest) -> dict[str, object]:
    """Run a zero-look-ahead rule-based backtest on live historical candles."""
    symbol = body.symbol.upper().strip()
    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    registry = build_default_skill_registry()
    try:
        skill = registry.get(body.strategy_id)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        if body.market == "US":
            candles = fetch_us_candles(symbol, period=body.period, interval="1d")
            benchmark = (
                fetch_us_candles("SPY", period=body.period, interval="1d")
                if body.use_regime_gate
                else None
            )
        else:
            candles = fetch_crypto_candles(symbol, interval="4h", limit=500)
            benchmark = (
                fetch_crypto_candles("BTCUSDT", interval="1d", limit=365)
                if body.use_regime_gate
                else None
            )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to fetch historical candles for {symbol}: {exc}",
        ) from exc

    if not candles:
        raise HTTPException(
            status_code=404,
            detail=f"No historical candles returned for {symbol}",
        )

    result = run_backtest(
        symbol=symbol,
        market=body.market,
        candles=candles,
        benchmark_candles=benchmark,
        strategy_skill=skill,
    )
    return {
        "status": "ok",
        "period": body.period,
        "use_regime_gate": body.use_regime_gate,
        "bars": len(candles),
        **result,
    }
