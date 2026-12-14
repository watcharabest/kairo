from __future__ import annotations

from typing import Any, Literal

from app.engine.rules.ema_pullback import compute_ema


def evaluate_macro_regime(
    market: Literal["US", "CRYPTO"],
    benchmark_candles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate macro trend regime using benchmark daily EMA30 vs EMA90.

    - US benchmark: SPY (1d)
    - CRYPTO benchmark: BTCUSDT (1d)
    - BULL (allow_longs=True) when EMA30 > EMA90; BEAR otherwise.
    """
    market_norm = market.upper().strip()
    benchmark = "SPY" if market_norm == "US" else "BTCUSDT"

    closes = [float(c["close"]) for c in benchmark_candles if c.get("close") is not None]
    last_close = round(closes[-1], 2) if closes else None
    if len(closes) < 90:
        return {
            "benchmark": benchmark,
            "regime": "BEAR",
            "close": last_close,
            "ema30": None,
            "ema90": None,
            "allow_longs": False,
        }

    ema30_series = compute_ema(closes, 30)
    ema90_series = compute_ema(closes, 90)
    if not ema30_series or not ema90_series:
        return {
            "benchmark": benchmark,
            "regime": "BEAR",
            "close": last_close,
            "ema30": None,
            "ema90": None,
            "allow_longs": False,
        }

    ema30 = round(ema30_series[-1], 2)
    ema90 = round(ema90_series[-1], 2)
    allow_longs = ema30 > ema90

    return {
        "benchmark": benchmark,
        "regime": "BULL" if allow_longs else "BEAR",
        "close": last_close,
        "ema30": ema30,
        "ema90": ema90,
        "allow_longs": allow_longs,
    }
