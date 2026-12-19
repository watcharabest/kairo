from __future__ import annotations

from typing import Any, Literal

from app.engine.rules.ema_pullback import (
    compute_atr,
    compute_ema,
    compute_rsi,
    evaluate_ema_pullback,
)
from skills_rd.v090_archetypes import (
    compute_atr_ratio,
    compute_roc,
    compute_sma,
    evaluate_archetype as evaluate_wave1_archetype,
)

Market = Literal["US", "CRYPTO"]

V2_SUB_FACTOR_KEYS: tuple[str, ...] = (
    "v2_regime_vol",
    "v2_pullback_loc",
    "v2_trend_struct",
    "v2_vol_discipline",
    "v2_mod_rs",
)

WAVE1B_ARCHETYPES: tuple[str, ...] = (
    "V0_BASELINE",
    "A3_WAVE1_REF",
    "B1_REGIME_PULLBACK",
    "B2_DRYUP_RETEST",
    "B3_LEADER_DIP_SWING",
)

DIME_MIN_SHARE_PRICE_USD = 6.67


def score_conviction_v2(
    *,
    market: Market,
    close: float,
    ema20: float,
    ema50: float,
    ema50_slope_pct: float,
    rsi14: float,
    atr14: float,
    rs_20: float,
    vol_ratio: float,
    bench_spread_30_90: float,
    bench_above_ema20: bool,
    bench_roc20: float,
) -> tuple[float, dict[str, float]]:
    """Conviction Ranker v2 (0-100): anchored on regime/volume + pullback discipline.

    Strips out Wave 1's anti-predictive high-RS / blow-off ATR chasing.
    """
    # 1. Regime Tailwind & Healthy Volume Participation (0-30)
    reg_spread_pts = max(0.0, min(10.0, bench_spread_30_90 * 180.0))
    reg_fast_pts = 4.0 if bench_above_ema20 else 0.0
    reg_mom_pts = max(0.0, min(4.0, (bench_roc20 + 0.01) * 60.0))
    # Volume sweet spot: 0.95 to 2.2 (penalize dry illiquid < 0.6 and blow-off climax > 3.5)
    if 0.95 <= vol_ratio <= 2.2:
        vol_pts = 12.0
    elif vol_ratio < 0.95:
        vol_pts = max(2.0, 12.0 - (0.95 - vol_ratio) * 18.0)
    elif vol_ratio <= 3.5:
        vol_pts = max(5.0, 12.0 - (vol_ratio - 2.2) * 5.0)
    else:
        vol_pts = 2.0
    v2_regime_vol = reg_spread_pts + reg_fast_pts + reg_mom_pts + vol_pts

    # 2. Controlled Pullback / Entry Location Quality (0-25)
    dist_atr = (close - ema20) / atr14 if atr14 > 0.0 else 0.0
    if 0.0 <= dist_atr <= 0.6:
        loc_pts = 14.0
    elif -0.5 <= dist_atr < 0.0:
        loc_pts = max(6.0, 14.0 - abs(dist_atr) * 12.0)
    elif dist_atr <= 1.5:
        loc_pts = max(4.0, 14.0 - (dist_atr - 0.6) * 10.0)
    else:
        loc_pts = max(0.0, 4.0 - (dist_atr - 1.5) * 4.0)

    if 46.0 <= rsi14 <= 60.0:
        rsi_pts = 11.0
    elif 40.0 <= rsi14 < 46.0:
        rsi_pts = max(4.0, 11.0 - (46.0 - rsi14) * 1.1)
    elif rsi14 <= 68.0:
        rsi_pts = max(2.0, 11.0 - (rsi14 - 60.0) * 1.1)
    else:
        rsi_pts = 0.0
    v2_pullback_loc = loc_pts + rsi_pts

    # 3. Smooth Trend Structure (0-20): reward steady trend, penalize parabolic extension
    ema_spread_pct = ((ema20 - ema50) / ema50) * 100.0 if ema50 > 0.0 else 0.0
    if market == "CRYPTO":
        if 2.0 <= ema_spread_pct <= 10.0:
            spread_pts = 12.0
        elif 0.0 < ema_spread_pct < 2.0:
            spread_pts = 4.0 + ema_spread_pct * 4.0
        elif ema_spread_pct <= 25.0:
            spread_pts = max(3.0, 12.0 - (ema_spread_pct - 10.0) * 0.6)
        else:
            spread_pts = 1.0
    else:
        if 1.5 <= ema_spread_pct <= 7.0:
            spread_pts = 12.0
        elif 0.0 < ema_spread_pct < 1.5:
            spread_pts = 4.0 + ema_spread_pct * 5.3
        elif ema_spread_pct <= 12.0:
            spread_pts = max(3.0, 12.0 - (ema_spread_pct - 7.0) * 1.8)
        else:
            spread_pts = 1.0
    slope_pts = max(0.0, min(8.0, ema50_slope_pct * 2.2))
    v2_trend_struct = spread_pts + slope_pts

    # 4. Volatility Discipline (0-15): penalize blow-off ATR% and dead low-ATR names
    atr_pct = (atr14 / close) * 100.0 if close > 0.0 else 0.0
    if market == "CRYPTO":
        if 3.0 <= atr_pct <= 6.5:
            v2_vol_discipline = 15.0
        elif 2.0 <= atr_pct < 3.0:
            v2_vol_discipline = 8.0 + (atr_pct - 2.0) * 7.0
        elif atr_pct < 2.0:
            v2_vol_discipline = 4.0
        elif atr_pct <= 8.0:
            v2_vol_discipline = max(6.0, 15.0 - (atr_pct - 6.5) * 6.0)
        else:
            v2_vol_discipline = max(1.0, 6.0 - (atr_pct - 8.0) * 1.5)
    else:
        if 1.5 <= atr_pct <= 3.5:
            v2_vol_discipline = 15.0
        elif 1.2 <= atr_pct < 1.5:
            v2_vol_discipline = 9.0 + (atr_pct - 1.2) * 20.0
        elif atr_pct < 1.2:
            v2_vol_discipline = 3.0
        elif atr_pct <= 5.0:
            v2_vol_discipline = max(5.0, 15.0 - (atr_pct - 3.5) * 6.5)
        else:
            v2_vol_discipline = 1.0

    # 5. Moderate Relative Strength (0-10): anti-chasing cap on parabolic RS
    if market == "CRYPTO":
        if 0.01 <= rs_20 <= 0.15:
            v2_mod_rs = 10.0
        elif -0.05 <= rs_20 < 0.01:
            v2_mod_rs = 5.0
        elif rs_20 > 0.25:
            v2_mod_rs = 1.0
        elif rs_20 > 0.15:
            v2_mod_rs = max(2.0, 10.0 - (rs_20 - 0.15) * 80.0)
        else:
            v2_mod_rs = 2.0
    else:
        if 0.01 <= rs_20 <= 0.08:
            v2_mod_rs = 10.0
        elif -0.03 <= rs_20 < 0.01:
            v2_mod_rs = 5.0
        elif rs_20 > 0.12:
            v2_mod_rs = 1.0
        elif rs_20 > 0.08:
            v2_mod_rs = max(2.0, 10.0 - (rs_20 - 0.08) * 200.0)
        else:
            v2_mod_rs = 2.0

    sub = {
        "v2_regime_vol": round(v2_regime_vol, 2),
        "v2_pullback_loc": round(v2_pullback_loc, 2),
        "v2_trend_struct": round(v2_trend_struct, 2),
        "v2_vol_discipline": round(v2_vol_discipline, 2),
        "v2_mod_rs": round(v2_mod_rs, 2),
    }
    total = round(max(0.0, min(100.0, sum(sub.values()))), 2)
    return total, sub


def evaluate_v090b_archetype(
    *,
    archetype: str,
    symbol: str,
    market: Market,
    candles: list[dict[str, Any]],
    bench_ctx: dict[str, Any],
    tp_r_mult_override: float | None = None,
    price_filter_counter: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    """Strictly causal Wave 1b candidate evaluator enforcing US price >= $6.67."""
    if len(candles) < 65:
        return None

    closes = [float(c["close"]) for c in candles]
    opens = [float(c["open"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    volumes = [float(c.get("volume") or 0.0) for c in candles]

    close = closes[-1]
    if close <= 0.0:
        return None

    # Dime! Smart Commission $0-minimum eligibility filter (US price >= $6.67)
    if market == "US" and close < DIME_MIN_SHARE_PRICE_USD:
        if price_filter_counter is not None:
            price_filter_counter["filtered_below_667"] = price_filter_counter.get("filtered_below_667", 0) + 1
        return None

    if archetype == "A3_WAVE1_REF":
        return evaluate_wave1_archetype(
            archetype="A3_MTF_MOMENTUM_CASH",
            symbol=symbol,
            market=market,
            candles=candles,
            bench_ctx=bench_ctx,
        )

    ema10_s = compute_ema(closes, 10)
    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)
    if not ema10_s or not ema20_s or len(ema50_s) < 11 or rsi14 is None or atr14 is None or atr14 <= 0.0:
        return None

    ema10 = ema10_s[-1]
    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    ema50_prev10 = ema50_s[-11]
    ema50_slope_pct = ((ema50 - ema50_prev10) / ema50_prev10) * 100.0 if ema50_prev10 > 0.0 else 0.0

    roc5 = compute_roc(closes, 5)
    roc20 = compute_roc(closes, 20)
    roc60 = compute_roc(closes, 60)
    if roc5 is None or roc20 is None or roc60 is None:
        return None

    bench_close = float(bench_ctx.get("close") or 0.0)
    bench_ema20 = bench_ctx.get("ema20")
    bench_ema50 = bench_ctx.get("ema50")
    bench_roc20 = float(bench_ctx.get("roc20") or 0.0)
    bench_roc60 = float(bench_ctx.get("roc60") or 0.0)
    bench_spread = float(bench_ctx.get("spread_30_90") or 0.0)
    allow_longs = bool(bench_ctx.get("allow_longs"))
    bench_above_ema20 = bench_ema20 is not None and bench_close > float(bench_ema20)
    bench_above_ema50 = bench_ema50 is not None and bench_close > float(bench_ema50)
    bench_ema20_gt_50 = bench_ema20 is not None and bench_ema50 is not None and float(bench_ema20) > float(bench_ema50)

    rs_20 = roc20 - bench_roc20
    rs_60 = roc60 - bench_roc60

    vol_sma20 = compute_sma(volumes[:-1], 20) if len(volumes) > 21 else compute_sma(volumes, 20)
    vol_ratio = (volumes[-1] / vol_sma20) if (vol_sma20 is not None and vol_sma20 > 0.0) else 1.0

    atr_pct = (atr14 / close) * 100.0
    score_v2, sub_v2 = score_conviction_v2(
        market=market,
        close=close,
        ema20=ema20,
        ema50=ema50,
        ema50_slope_pct=ema50_slope_pct,
        rsi14=rsi14,
        atr14=atr14,
        rs_20=rs_20,
        vol_ratio=vol_ratio,
        bench_spread_30_90=bench_spread,
        bench_above_ema20=bench_above_ema20,
        bench_roc20=bench_roc20,
    )
    signal_ts = str(candles[-1].get("timestamp") or "")

    if archetype == "V0_BASELINE":
        if not allow_longs:
            return None
        plan = evaluate_ema_pullback(symbol, market, candles[-200:])
        if plan is None:
            return None
        sl = float(plan["stop_loss"])
        tp = float(plan["target_price"])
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
            "atr_pct": atr_pct,
            "stop_dist_pct": abs(close - sl) / close,
            "conviction_score": float(plan["win_prob"]),
            "sub_factors": sub_v2,
        }

    max_roc20 = 0.35 if market == "CRYPTO" else 0.18
    max_atr_pct = 8.5 if market == "CRYPTO" else 5.0
    dist_atr = (close - ema20) / atr14

    if archetype == "B1_REGIME_PULLBACK":
        if not (allow_longs and bench_above_ema20 and bench_ema20_gt_50):
            return None
        if not (close > ema50 and ema20 > ema50 and ema50 > ema50_prev10):
            return None
        if not (42.0 <= rsi14 <= 60.0):
            return None
        if not (-0.4 <= dist_atr <= 0.85):
            return None
        if close < closes[-2]:
            return None
        if roc20 > max_roc20 or atr_pct > max_atr_pct:
            return None
        sl_mult = 1.75
        tp_r = tp_r_mult_override if tp_r_mult_override is not None else 2.0

    elif archetype == "B2_DRYUP_RETEST":
        if not (allow_longs and bench_above_ema20):
            return None
        if not (close > ema20 > ema50 and ema50 > ema50_prev10):
            return None
        atr_ratio = compute_atr_ratio(candles, 14, 50)
        range_5 = max(highs[-5:]) - min(lows[-5:])
        range_20 = max(highs[-20:]) - min(lows[-20:])
        contracting = (
            (atr_ratio is not None and atr_ratio <= 0.92)
            or (range_20 > 0.0 and (range_5 / range_20) < 0.70)
        )
        if not contracting:
            return None
        prior_high_5 = max(highs[-6:-1])
        if not (close > opens[-1] and (close > prior_high_5 or close > ema10)):
            return None
        if not (48.0 <= rsi14 <= 66.0):
            return None
        if roc20 > max_roc20 or atr_pct > max_atr_pct:
            return None
        sl_mult = 1.80
        tp_r = tp_r_mult_override if tp_r_mult_override is not None else 2.0

    elif archetype == "B3_LEADER_DIP_SWING":
        if not (allow_longs and bench_above_ema50 and bench_roc20 > -0.02):
            return None
        if not (close > ema50 and ema20 > ema50):
            return None
        if not (roc60 > 0.0 and rs_60 > 0.0):
            return None
        if not (roc5 <= 0.02 and -0.3 <= dist_atr <= 1.0 and lows[-1] > ema50):
            return None
        if close <= opens[-1]:
            return None
        if atr_pct > max_atr_pct:
            return None
        sl_mult = 2.00
        tp_r = tp_r_mult_override if tp_r_mult_override is not None else 2.0

    else:
        raise ValueError(f"Unknown Wave 1b archetype: {archetype}")

    risk_dist = sl_mult * atr14
    sl = close - risk_dist
    tp = close + (tp_r * risk_dist)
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
        "atr_pct": atr_pct,
        "stop_dist_pct": risk_dist / close,
        "conviction_score": score_v2,
        "sub_factors": sub_v2,
    }
