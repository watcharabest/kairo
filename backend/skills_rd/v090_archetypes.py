from __future__ import annotations

from typing import Any, Literal

from app.engine.regime_gate import evaluate_macro_regime
from app.engine.rules.ema_pullback import (
    compute_atr,
    compute_ema,
    compute_rsi,
    evaluate_ema_pullback,
)

Market = Literal["US", "CRYPTO"]

ARCHETYPE_NAMES: tuple[str, ...] = (
    "V0_BASELINE",
    "A1_RS_PULLBACK",
    "A2_VCP_BREAKOUT",
    "A3_MTF_MOMENTUM_CASH",
)

SUB_FACTOR_KEYS: tuple[str, ...] = (
    "sub_rs",
    "sub_trend",
    "sub_vol_eff",
    "sub_timing",
    "sub_volume_regime",
)


def compute_sma(values: list[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def compute_roc(closes: list[float], period: int) -> float | None:
    if period <= 0 or len(closes) <= period:
        return None
    base = closes[-1 - period]
    if base <= 0.0:
        return None
    return (closes[-1] - base) / base


def compute_atr_ratio(candles: list[dict[str, Any]], short_p: int = 14, long_p: int = 50) -> float | None:
    atr_s = compute_atr(candles, short_p)
    atr_l = compute_atr(candles, long_p)
    if atr_s is None or atr_l is None or atr_l <= 0.0:
        return None
    return atr_s / atr_l


def build_benchmark_context(
    market: Market,
    bench_candles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Precompute strictly causal daily benchmark context for every benchmark bar."""
    contexts: list[dict[str, Any]] = []
    closes: list[float] = []
    for idx, bar in enumerate(bench_candles):
        c = float(bar["close"])
        closes.append(c)
        ts = str(bar.get("timestamp") or "")[:10]
        reg_info = evaluate_macro_regime(market, bench_candles[: idx + 1])
        ema20_s = compute_ema(closes, 20)
        ema50_s = compute_ema(closes, 50)
        roc20 = compute_roc(closes, 20)
        roc60 = compute_roc(closes, 60)
        ema30 = reg_info.get("ema30")
        ema90 = reg_info.get("ema90")
        spread_30_90 = (
            (float(ema30) - float(ema90)) / float(ema90)
            if ema30 is not None and ema90 is not None and float(ema90) > 0.0
            else -0.05
        )
        contexts.append(
            {
                "date": ts,
                "close": c,
                "allow_longs": bool(reg_info.get("allow_longs")),
                "ema20": ema20_s[-1] if ema20_s else None,
                "ema50": ema50_s[-1] if ema50_s else None,
                "spread_30_90": spread_30_90,
                "roc20": roc20 if roc20 is not None else 0.0,
                "roc60": roc60 if roc60 is not None else 0.0,
            }
        )
    return contexts


def lookup_benchmark_ctx(
    date_str: str,
    bench_contexts: list[dict[str, Any]],
    ptr: int,
) -> tuple[int, dict[str, Any]]:
    """Advance pointer to latest benchmark bar with date <= date_str."""
    n = len(bench_contexts)
    while ptr + 1 < n and bench_contexts[ptr + 1]["date"] <= date_str:
        ptr += 1
    if n == 0:
        return ptr, {
            "date": "",
            "close": 0.0,
            "allow_longs": False,
            "ema20": None,
            "ema50": None,
            "spread_30_90": -0.05,
            "roc20": 0.0,
            "roc60": 0.0,
        }
    return ptr, bench_contexts[ptr]


def score_conviction(
    *,
    market: Market,
    close: float,
    ema20: float,
    ema50: float,
    ema50_slope_pct: float,
    rsi14: float,
    atr14: float,
    rs_20: float,
    rs_60: float,
    vol_ratio: float,
    bench_spread_30_90: float,
) -> tuple[float, dict[str, float]]:
    """Compute transparent 0-100 causal Conviction Score with 5 auditable sub-factors."""
    # 1. Relative Strength (0-25): outperformance vs SPY/BTC over 20D & 60D
    rs_blend = 0.6 * rs_20 + 0.4 * rs_60
    sub_rs = max(0.0, min(25.0, 10.0 + rs_blend * 100.0))

    # 2. Trend Quality (0-20): EMA20/EMA50 separation + rising EMA50 slope
    ema_spread_pct = ((ema20 - ema50) / ema50) * 100.0 if ema50 > 0.0 else 0.0
    sub_trend = max(0.0, min(12.0, ema_spread_pct * 1.5)) + max(0.0, min(8.0, ema50_slope_pct * 2.0))

    # 3. Volatility / Fee-Efficiency (0-20): ATR% large enough to dwarf $1.18 fee without blow-off
    atr_pct = (atr14 / close) * 100.0 if close > 0.0 else 0.0
    if market == "US":
        # Sweet spot: 2.2% to 5.5% daily ATR
        if atr_pct < 1.2:
            sub_vol_eff = 2.0
        elif atr_pct < 2.2:
            sub_vol_eff = 2.0 + ((atr_pct - 1.2) / 1.0) * 10.0
        elif atr_pct <= 5.5:
            sub_vol_eff = 12.0 + ((atr_pct - 2.2) / 3.3) * 8.0
        else:
            sub_vol_eff = max(8.0, 20.0 - (atr_pct - 5.5) * 2.5)
    else:
        # Crypto sweet spot: 4.0% to 9.5% daily ATR
        if atr_pct < 2.0:
            sub_vol_eff = 4.0
        elif atr_pct < 4.0:
            sub_vol_eff = 4.0 + ((atr_pct - 2.0) / 2.0) * 8.0
        elif atr_pct <= 9.5:
            sub_vol_eff = 12.0 + ((atr_pct - 4.0) / 5.5) * 8.0
        else:
            sub_vol_eff = max(8.0, 20.0 - (atr_pct - 9.5) * 1.5)

    # 4. Timing / Non-Chasing Quality (0-20): proximity to EMA20 + RSI in healthy zone
    dist_atr = (close - ema20) / atr14 if atr14 > 0.0 else 0.0
    prox_pts = max(0.0, min(10.0, 10.0 - abs(dist_atr - 0.4) * 4.0))
    rsi_pts = max(0.0, min(10.0, 10.0 - abs(rsi14 - 56.0) * 0.45))
    sub_timing = prox_pts + rsi_pts

    # 5. Volume & Macro Regime Confirmation (0-15)
    vol_pts = max(0.0, min(8.0, (vol_ratio - 0.7) * 8.0))
    reg_pts = max(0.0, min(7.0, bench_spread_30_90 * 140.0))
    sub_volume_regime = vol_pts + reg_pts

    sub_factors = {
        "sub_rs": round(sub_rs, 2),
        "sub_trend": round(sub_trend, 2),
        "sub_vol_eff": round(sub_vol_eff, 2),
        "sub_timing": round(sub_timing, 2),
        "sub_volume_regime": round(sub_volume_regime, 2),
    }
    total = round(max(0.0, min(100.0, sum(sub_factors.values()))), 2)
    return total, sub_factors


def evaluate_archetype(
    *,
    archetype: str,
    symbol: str,
    market: Market,
    candles: list[dict[str, Any]],
    bench_ctx: dict[str, Any],
) -> dict[str, Any] | None:
    """Evaluate one strictly causal bar-close Spot LONG candidate."""
    if len(candles) < 65:
        return None

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    volumes = [float(c.get("volume") or 0.0) for c in candles]

    close = closes[-1]
    if close <= 0.0:
        return None
    signal_ts = str(candles[-1].get("timestamp") or "")

    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)
    if not ema20_s or len(ema50_s) < 11 or rsi14 is None or atr14 is None or atr14 <= 0.0:
        return None

    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    ema50_prev10 = ema50_s[-11]
    ema50_slope_pct = ((ema50 - ema50_prev10) / ema50_prev10) * 100.0 if ema50_prev10 > 0.0 else 0.0

    roc10 = compute_roc(closes, 10)
    roc20 = compute_roc(closes, 20)
    roc60 = compute_roc(closes, 60)
    if roc10 is None or roc20 is None or roc60 is None:
        return None

    rs_20 = roc20 - float(bench_ctx.get("roc20") or 0.0)
    rs_60 = roc60 - float(bench_ctx.get("roc60") or 0.0)

    vol_sma20 = compute_sma(volumes[:-1], 20) if len(volumes) > 21 else compute_sma(volumes, 20)
    vol_ratio = (volumes[-1] / vol_sma20) if (vol_sma20 is not None and vol_sma20 > 0.0) else 1.0

    allow_longs = bool(bench_ctx.get("allow_longs"))
    bench_close = float(bench_ctx.get("close") or 0.0)
    bench_ema20 = bench_ctx.get("ema20")
    bench_ema50 = bench_ctx.get("ema50")
    bench_spread = float(bench_ctx.get("spread_30_90") or 0.0)

    conv_score, sub_factors = score_conviction(
        market=market,
        close=close,
        ema20=ema20,
        ema50=ema50,
        ema50_slope_pct=ema50_slope_pct,
        rsi14=rsi14,
        atr14=atr14,
        rs_20=rs_20,
        rs_60=rs_60,
        vol_ratio=vol_ratio,
        bench_spread_30_90=bench_spread,
    )

    if archetype == "V0_BASELINE":
        if not allow_longs:
            return None
        plan = evaluate_ema_pullback(symbol, market, candles[-200:])
        if plan is None:
            return None
        sl = float(plan["stop_loss"])
        tp = float(plan["target_price"])
        stop_dist_pct = abs(close - sl) / close
        return {
            "symbol": symbol,
            "market": market,
            "archetype": archetype,
            "signal_ts": signal_ts,
            "ref_close": close,
            "sl": sl,
            "tp": tp,
            "entry_low": float(plan["entry_low"]),
            "entry_high": float(plan["entry_high"]),
            "atr14": atr14,
            "atr_pct": (atr14 / close) * 100.0,
            "stop_dist_pct": stop_dist_pct,
            "conviction_score": float(plan["win_prob"]),
            "alt_conviction_score": conv_score,
            "sub_factors": sub_factors,
        }

    # Regime Cash Gate shared baseline for A1 & A2: EMA30 > EMA90 AND bench_close > bench_EMA50
    if archetype == "A1_RS_PULLBACK":
        if not allow_longs or bench_ema50 is None or bench_close <= float(bench_ema50):
            return None
        if not (close > ema50 and ema20 > ema50 and ema50 > ema50_prev10):
            return None
        if not (rs_20 > 0.0 or rs_60 > 0.0):
            return None
        if not (40.0 <= rsi14 <= 62.0):
            return None
        dist_atr = (close - ema20) / atr14
        if not (-0.5 <= dist_atr <= 1.1):
            return None
        sl = close - 2.0 * atr14
        tp = close + 4.4 * atr14

    elif archetype == "A2_VCP_BREAKOUT":
        if not allow_longs or bench_ema50 is None or bench_close <= float(bench_ema50):
            return None
        if not (close > ema20 > ema50):
            return None
        if rs_60 <= 0.0:
            return None
        prior_high_20 = max(highs[-21:-1])
        atr_ratio = compute_atr_ratio(candles, 14, 50)
        range_10 = max(highs[-10:]) - min(lows[-10:])
        range_30 = max(highs[-30:]) - min(lows[-30:])
        contracting = (
            (atr_ratio is not None and atr_ratio < 0.95)
            or (range_30 > 0.0 and (range_10 / range_30) < 0.85)
        )
        breakout = close > prior_high_20
        tight_near_high = (close >= 0.99 * prior_high_20) and contracting
        if not (breakout or tight_near_high):
            return None
        if vol_ratio < 1.10:
            return None
        sl = close - 2.0 * atr14
        tp = close + 4.5 * atr14

    elif archetype == "A3_MTF_MOMENTUM_CASH":
        # Strict Fast Regime Cash Gate: EMA30 > EMA90 AND bench_close > bench_EMA20
        if not allow_longs or bench_ema20 is None or bench_close <= float(bench_ema20):
            return None
        if not (close > ema20 > ema50):
            return None
        if not (roc60 > 0.0 and roc20 > 0.0 and roc10 > 0.0):
            return None
        if not (rs_20 > 0.0 and rs_60 > 0.0):
            return None
        if not (50.0 <= rsi14 <= 72.0):
            return None
        if ((close - ema20) / atr14) > 2.2:
            return None
        sl = close - 2.2 * atr14
        tp = close + 4.4 * atr14

    else:
        raise ValueError(f"Unknown archetype: {archetype}")

    if sl <= 0.0 or sl >= close or tp <= close:
        return None

    return {
        "symbol": symbol,
        "market": market,
        "archetype": archetype,
        "signal_ts": signal_ts,
        "ref_close": close,
        "sl": sl,
        "tp": tp,
        "atr14": atr14,
        "atr_pct": (atr14 / close) * 100.0,
        "stop_dist_pct": (close - sl) / close,
        "conviction_score": conv_score,
        "sub_factors": sub_factors,
    }
