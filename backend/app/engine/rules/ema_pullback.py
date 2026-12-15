from __future__ import annotations

from typing import Any


def compute_ema(values: list[float], period: int) -> list[float]:
    """Compute standard exponential moving average seeded with an SMA."""
    if period <= 0 or len(values) < period:
        return []
    k = 2.0 / (period + 1)
    sma = sum(values[:period]) / period
    emas: list[float] = [sma]
    for price in values[period:]:
        emas.append((price - emas[-1]) * k + emas[-1])
    return emas


def compute_rsi(closes: list[float], period: int = 14) -> float | None:
    """Compute Wilder's smoothed RSI(period) for the latest bar."""
    if period <= 0 or len(closes) <= period:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0.0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def compute_atr(candles: list[dict[str, float]], period: int = 14) -> float | None:
    """Compute Wilder's smoothed ATR(period) for the latest bar."""
    if period <= 0 or len(candles) <= period:
        return None
    true_ranges: list[float] = []
    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        prev_close = float(candles[i - 1]["close"])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(tr)

    if len(true_ranges) < period:
        return None

    atr = sum(true_ranges[:period]) / period
    for tr in true_ranges[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def evaluate_ema_pullback(
    symbol: str,
    market: str,
    candles: list[dict[str, float]],
) -> dict[str, Any] | None:
    """Deterministic Phase-1 rule-based EMA20/50 pullback setup evaluator.

    Trend filter:
      - close > EMA20 > EMA50
      - RSI(14) between 42.0 and 65.0 (healthy pullback in an uptrend)
    """
    market_norm = market.upper().strip()
    if market_norm not in ("US", "CRYPTO"):
        return None
    if len(candles) < 55:
        return None

    closes = [float(c["close"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    ema20_series = compute_ema(closes, 20)
    ema50_series = compute_ema(closes, 50)
    if not ema20_series or not ema50_series:
        return None

    close = closes[-1]
    ema20 = ema20_series[-1]
    ema50 = ema50_series[-1]
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)

    if rsi14 is None or atr14 is None or atr14 <= 0.0:
        return None

    # Trend & pullback filter
    if not (close > ema20 > ema50):
        return None
    if not (42.0 <= rsi14 <= 65.0):
        return None

    decimals = 4 if close < 10.0 else 2
    entry_low = round(ema20 - 0.3 * atr14, decimals)
    entry_high = round(ema20 + 0.3 * atr14, decimals)

    swing_low = min(lows[-10:])
    atr_stop = entry_low - 1.5 * atr14
    raw_stop = min(swing_low, atr_stop) if swing_low < entry_low else atr_stop
    stop_loss = round(raw_stop, decimals)

    risk = entry_high - stop_loss
    if risk <= 0.0:
        return None

    target_price = round(entry_high + 2.5 * risk, decimals)
    rr_ratio = round((target_price - entry_high) / risk, 2)

    # Deterministic rule-based win_prob score in [55.0, 78.0]
    trend_spread_pct = ((ema20 - ema50) / ema50) * 100.0
    trend_bonus = min(8.0, max(0.0, trend_spread_pct * 2.0))
    rsi_bonus = max(0.0, 6.0 - abs(rsi14 - 52.0) * 0.4)
    pullback_dist_atr = abs(close - ema20) / atr14
    proximity_bonus = max(0.0, 6.0 - pullback_dist_atr * 2.0)
    win_prob = round(min(78.0, max(55.0, 58.0 + trend_bonus + rsi_bonus + proximity_bonus)), 2)

    catalyst_summary = (
        f"Uptrend pullback: Close {close:.{decimals}f} > EMA20 {ema20:.{decimals}f} "
        f"> EMA50 {ema50:.{decimals}f}, RSI(14) {rsi14:.1f}, ATR(14) {atr14:.{decimals}f}."
    )

    return {
        "symbol": symbol.upper().strip(),
        "market": market_norm,
        "strategy": "EMA_PULLBACK",
        "strategy_name": "EMA20/50 Pullback",
        "trigger_price": entry_high,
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
            "rsi14": round(rsi14, 2),
            "atr14": round(atr14, decimals),
        },
    }


def evaluate_ema_pullback_short(
    symbol: str,
    market: str,
    candles: list[dict[str, float]],
) -> dict[str, Any] | None:
    """Conservative Bear-regime SHORT EMA20/50 pullback setup evaluator.

    Trend filter:
      - close < EMA20 < EMA50
      - RSI(14) between 35.0 and 58.0 (healthy bounce into resistance in a downtrend)
    """
    market_norm = market.upper().strip()
    if market_norm not in ("US", "CRYPTO"):
        return None
    if len(candles) < 55:
        return None

    closes = [float(c["close"]) for c in candles]
    highs = [float(c["high"]) for c in candles]

    ema20_series = compute_ema(closes, 20)
    ema50_series = compute_ema(closes, 50)
    if not ema20_series or not ema50_series:
        return None

    close = closes[-1]
    ema20 = ema20_series[-1]
    ema50 = ema50_series[-1]
    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)

    if rsi14 is None or atr14 is None or atr14 <= 0.0:
        return None

    if not (close < ema20 < ema50):
        return None
    if not (35.0 <= rsi14 <= 58.0):
        return None

    decimals = 4 if close < 10.0 else 2
    entry_low = round(ema20 - 0.3 * atr14, decimals)
    entry_high = round(ema20 + 0.3 * atr14, decimals)

    swing_high = max(highs[-10:])
    atr_stop = entry_high + 1.5 * atr14
    raw_stop = max(swing_high, atr_stop) if swing_high > entry_high else atr_stop
    stop_loss = round(raw_stop, decimals)

    risk = stop_loss - entry_low
    if risk <= 0.0:
        return None

    target_price = round(entry_low - 2.0 * risk, decimals)
    if target_price <= 0.0:
        return None
    rr_ratio = round((entry_low - target_price) / risk, 2)
    if rr_ratio < 1.5:
        return None

    trend_spread_pct = ((ema50 - ema20) / ema50) * 100.0
    trend_bonus = min(8.0, max(0.0, trend_spread_pct * 2.0))
    rsi_bonus = max(0.0, 6.0 - abs(rsi14 - 48.0) * 0.4)
    pullback_dist_atr = abs(close - ema20) / atr14
    proximity_bonus = max(0.0, 6.0 - pullback_dist_atr * 2.0)
    win_prob = round(min(76.0, max(54.0, 56.0 + trend_bonus + rsi_bonus + proximity_bonus)), 2)

    catalyst_summary = (
        f"Bear pullback short: Close {close:.{decimals}f} < EMA20 {ema20:.{decimals}f} "
        f"< EMA50 {ema50:.{decimals}f}, RSI(14) {rsi14:.1f}, ATR(14) {atr14:.{decimals}f}."
    )

    return {
        "symbol": symbol.upper().strip(),
        "market": market_norm,
        "side": "SHORT",
        "strategy": "EMA_PULLBACK_SHORT",
        "strategy_name": "EMA20/50 Bear Pullback Short",
        "trigger_price": entry_low,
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
            "rsi14": round(rsi14, 2),
            "atr14": round(atr14, decimals),
        },
    }
