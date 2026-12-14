from __future__ import annotations

import math
from typing import Any

from app.engine.rules.ema_pullback import compute_atr, compute_ema


def _bb_stats(closes: list[float], end_idx: int, period: int = 20, num_std: float = 2.0) -> tuple[float, float, float, float] | None:
    """Return (sma, upper, lower, bbw) at bar end_idx (strictly causal)."""
    if end_idx + 1 < period:
        return None
    window = closes[end_idx + 1 - period : end_idx + 1]
    sma = sum(window) / period
    if sma <= 0.0:
        return None
    var = sum((x - sma) ** 2 for x in window) / period
    std = math.sqrt(var)
    upper = sma + num_std * std
    lower = sma - num_std * std
    bbw = (upper - lower) / sma
    return sma, upper, lower, bbw


def evaluate_volatility_squeeze(
    symbol: str,
    market: str,
    candles: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Deterministic Strategy B: Volatility Squeeze + Donchian 20-bar Breakout.

    Strictly causal (<= t):
      1. Compression: BBW(20, 2.0) <= 25th percentile of trailing 100 bars
         OR Bollinger Bands inside Keltner Channel (EMA20 +/- 1.5 * ATR20)
         within the recent 4 bars [t-3..t].
      2. Breakout: Close > max(high[-21:-1]) (20-bar Donchian High)
         AND Close > EMA50.
      3. Volume confirmation: Volume >= 1.2 * SMA20(prior 20-bar volume).
    """
    market_norm = market.upper().strip()
    if market_norm not in ("US", "CRYPTO"):
        return None
    if len(candles) < 60:
        return None

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    volumes = [float(c.get("volume", 0.0)) for c in candles]

    ema20_series = compute_ema(closes, 20)
    ema50_series = compute_ema(closes, 50)
    atr14 = compute_atr(candles, 14)
    atr20 = compute_atr(candles, 20)
    if not ema20_series or not ema50_series or atr14 is None or atr20 is None or atr14 <= 0.0 or atr20 <= 0.0:
        return None

    close = closes[-1]
    ema20 = ema20_series[-1]
    ema50 = ema50_series[-1]
    if close <= ema50:
        return None

    # Strictly causal 20-bar Donchian High excluding current bar t
    donchian_high_20 = max(highs[-21:-1])
    if close <= donchian_high_20:
        return None

    # Volume confirmation against prior 20 bars
    prior_vols = volumes[-21:-1]
    vol_sma20 = sum(prior_vols) / len(prior_vols) if prior_vols else 0.0
    if vol_sma20 <= 0.0 or volumes[-1] < 1.2 * vol_sma20:
        return None
    vol_ratio = volumes[-1] / vol_sma20

    # Compute trailing BBW history (up to 100 bars)
    n = len(closes)
    bbw_history: list[float] = []
    start_idx = max(19, n - 100)
    for idx in range(start_idx, n):
        stats = _bb_stats(closes, idx, period=20, num_std=2.0)
        if stats is not None:
            bbw_history.append(stats[3])

    if len(bbw_history) < 10:
        return None

    sorted_bbw = sorted(bbw_history)
    p25_idx = max(0, min(len(sorted_bbw) - 1, int(0.25 * (len(sorted_bbw) - 1))))
    bbw_p25 = sorted_bbw[p25_idx]

    # Check squeeze in recent 4 bars [t-3..t]
    kc_upper = ema20 + 1.5 * atr20
    kc_lower = ema20 - 1.5 * atr20
    squeeze_detected = False
    latest_bbw = bbw_history[-1]
    for offset in range(min(4, n - 19)):
        idx = n - 1 - offset
        stats = _bb_stats(closes, idx, period=20, num_std=2.0)
        if stats is None:
            continue
        _, bb_u, bb_l, bbw_val = stats
        if bbw_val <= bbw_p25 or (bb_u <= kc_upper and bb_l >= kc_lower):
            squeeze_detected = True
            break

    if not squeeze_detected:
        return None

    decimals = 4 if close < 10.0 else 2
    trigger_price = round(donchian_high_20, decimals)
    entry_low = round(max(0.0001, donchian_high_20 - 0.25 * atr14), decimals)
    entry_high = round(donchian_high_20 + 0.50 * atr14, decimals)

    base_stop = min(lows[-10:]) - 0.50 * atr14
    atr_stop = entry_low - 1.50 * atr14
    noise_floor_stop = entry_low - 0.75 * atr14
    raw_stop = min(noise_floor_stop, max(base_stop, atr_stop))
    if raw_stop <= 0.0:
        raw_stop = atr_stop
    stop_loss = round(raw_stop, decimals)

    risk = entry_high - stop_loss
    if risk <= 0.0 or stop_loss <= 0.0:
        return None

    target_price = round(entry_high + 2.5 * risk, decimals)
    rr_ratio = round((target_price - entry_high) / risk, 2)

    vol_bonus = min(8.0, max(0.0, (vol_ratio - 1.2) * 5.0))
    squeeze_bonus = min(6.0, max(0.0, (bbw_p25 / max(latest_bbw, 1e-6)) * 4.0))
    trend_bonus = min(6.0, max(0.0, ((close - ema50) / ema50) * 100.0))
    win_prob = round(min(78.0, max(55.0, 58.0 + vol_bonus + squeeze_bonus + trend_bonus)), 2)

    catalyst_summary = (
        f"Volatility squeeze breakout: Close {close:.{decimals}f} > Donchian20 {trigger_price:.{decimals}f}, "
        f"Vol {vol_ratio:.2f}x SMA20, BBW {latest_bbw:.4f}."
    )

    return {
        "symbol": symbol.upper().strip(),
        "market": market_norm,
        "strategy": "VOLATILITY_SQUEEZE",
        "strategy_name": "Volatility Squeeze Breakout",
        "trigger_price": trigger_price,
        "win_prob": win_prob,
        "entry_low": entry_low,
        "entry_high": entry_high,
        "stop_loss": stop_loss,
        "target_price": target_price,
        "rr_ratio": rr_ratio,
        "catalyst_summary": catalyst_summary,
        "indicators": {
            "close": round(close, decimals),
            "ema20": round(ema20, decimals),
            "ema50": round(ema50, decimals),
            "atr14": round(atr14, decimals),
            "donchian_high_20": trigger_price,
            "bbw": round(latest_bbw, 6),
            "vol_ratio_20": round(vol_ratio, 2),
        },
    }
