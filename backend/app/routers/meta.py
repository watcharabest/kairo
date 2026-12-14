from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.engine.meta_labeling import (
    MetaLabelingModel,
    build_meta_dataset,
    build_pooled_meta_dataset,
    generate_synthetic_meta_candles,
)
from app.services.market_data import (
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    fetch_crypto_candles,
    fetch_us_candles,
)

router = APIRouter(prefix="/api/meta", tags=["meta-labeling"])


class MetaEvalRequest(BaseModel):
    symbol: str = "SYNTH"
    symbols: list[str] | None = None
    pooled: bool = False
    asset_class: Literal["US_EQUITY", "US", "CRYPTO"] = "US_EQUITY"
    period: str = "2y"
    threshold: float = Field(default=0.55, ge=0.05, le=0.95)
    demo_mode: bool = True


@router.post("/evaluate")
def evaluate_meta_model(body: MetaEvalRequest) -> dict[str, object]:
    """Run strict purged temporal walk-forward LightGBM meta-labeling evaluation."""
    if body.demo_mode:
        if body.pooled:
            universe = {
                "SYNTH_A": generate_synthetic_meta_candles(n_cycles=24, base_price=100.0),
                "SYNTH_B": generate_synthetic_meta_candles(n_cycles=24, base_price=420.0),
            }
            samples = build_pooled_meta_dataset(universe, market="US")
            symbol = "POOLED_SYNTH"
            market = "US"
            bars = sum(len(c) for c in universe.values())
        else:
            candles = generate_synthetic_meta_candles()
            symbol = "SYNTH"
            market = "US"
            bars = len(candles)
            samples = build_meta_dataset(candles, symbol=symbol, market=market)
    elif body.pooled or (body.symbols and len(body.symbols) > 1):
        market = "CRYPTO" if body.asset_class == "CRYPTO" else "US"
        raw_symbols = body.symbols or (
            DEFAULT_CRYPTO_WATCHLIST if market == "CRYPTO" else DEFAULT_US_WATCHLIST
        )
        watchlist = [s.upper().strip() for s in raw_symbols if s.strip()]
        if not watchlist:
            raise HTTPException(status_code=400, detail="At least one symbol is required")
        universe: dict[str, list[dict[str, object]]] = {}
        for sym in watchlist:
            try:
                c = (
                    fetch_crypto_candles(sym, interval="4h", limit=1000)
                    if market == "CRYPTO"
                    else fetch_us_candles(sym, period=body.period, interval="1d")
                )
                if c:
                    universe[sym] = c
            except Exception:
                continue
        if not universe:
            raise HTTPException(
                status_code=404,
                detail="No historical candles returned for pooled universe",
            )
        samples = build_pooled_meta_dataset(universe, market=market)
        symbol = ",".join(universe.keys())
        bars = sum(len(c) for c in universe.values())
    else:
        symbol = body.symbol.upper().strip()
        if not symbol:
            raise HTTPException(status_code=400, detail="Symbol is required")
        market = "CRYPTO" if body.asset_class == "CRYPTO" else "US"
        try:
            candles = (
                fetch_crypto_candles(symbol, interval="4h", limit=1000)
                if market == "CRYPTO"
                else fetch_us_candles(symbol, period=body.period, interval="1d")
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
        bars = len(candles)
        samples = build_meta_dataset(candles, symbol=symbol, market=market)

    model = MetaLabelingModel(threshold=body.threshold)
    report = model.fit_and_evaluate(samples, threshold=body.threshold)
    return {
        "status": "ok",
        "symbol": symbol,
        "market": market,
        "demo_mode": body.demo_mode,
        "bars": bars,
        **report.model_dump(),
    }
