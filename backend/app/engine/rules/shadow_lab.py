from __future__ import annotations

from typing import Any, Literal

from app.engine.funding_filter import evaluate_funding_filter
from app.engine.rules.ema_pullback import compute_atr, compute_ema, compute_rsi
from app.engine.rules.volatility_squeeze import _bb_stats


def evaluate_lab_crypto_mr_4h(
    symbol: str,
    market: str,
    candles: list[dict[str, Any]],
    *,
    regime: str = "BULL",
    funding_rates: dict[str, float] | None = None,
    crowded_long_threshold: float = 0.0005,
    crowded_short_threshold: float = -0.0005,
) -> dict[str, Any] | None:
    """SHADOW_LAB Sleeve 1: Crypto 4H Bollinger/RSI Mean-Reversion (BULL-only, strictly causal).

    - Restricted to BULL regime (12M replay: BULL PF 1.181 / +0.099R vs BEAR -0.190R, SIDEWAY -0.425R).
    - LONG if RSI(14) <= 32.0 AND close <= BB_lower(20, 2.0) (unless crowded long funding)
    - SHORT if RSI(14) >= 68.0 AND close >= BB_upper(20, 2.0) (unless crowded short funding)
    - SL = 1.2 * ATR14, TP = 1.5R, TIME_STOP = 24h
    """
    if str(regime).upper().strip() != "BULL":
        return None
    market_norm = market.upper().strip()
    if market_norm != "CRYPTO" or len(candles) < 55:
        return None

    closes = [float(c["close"]) for c in candles]
    close = closes[-1]
    if close <= 0.0:
        return None

    rsi14 = compute_rsi(closes, 14)
    atr14 = compute_atr(candles, 14)
    bb_stats = _bb_stats(closes, len(closes) - 1, period=20, num_std=2.0)
    ema20_s = compute_ema(closes, 20)
    if rsi14 is None or atr14 is None or atr14 <= 0.0 or bb_stats is None or not ema20_s:
        return None

    _, bb_upper, bb_lower, bbw = bb_stats
    ema20 = ema20_s[-1]
    sym = symbol.upper().strip()
    rates = funding_rates or {}

    side: Literal["LONG", "SHORT"] | None = None
    if rsi14 <= 32.0 and close <= bb_lower:
        f_dec = evaluate_funding_filter(
            sym,
            "LONG",
            rates,
            crowded_long_threshold=crowded_long_threshold,
            crowded_short_threshold=crowded_short_threshold,
        )
        if f_dec.action == "BLOCK_CROWDED_LONG":
            return None
        side = "LONG"
    elif rsi14 >= 68.0 and close >= bb_upper:
        f_dec = evaluate_funding_filter(
            sym,
            "SHORT",
            rates,
            crowded_long_threshold=crowded_long_threshold,
            crowded_short_threshold=crowded_short_threshold,
        )
        if f_dec.action == "BLOCK_CROWDED_SHORT":
            return None
        side = "SHORT"
    else:
        return None

    decimals = 4 if close < 10.0 else 2
    entry = round(close, decimals)
    if side == "LONG":
        stop_loss = round(entry - 1.2 * atr14, decimals)
        risk = entry - stop_loss
        if stop_loss <= 0.0 or risk <= 0.0:
            return None
        target_price = round(entry + 1.5 * risk, decimals)
    else:
        stop_loss = round(entry + 1.2 * atr14, decimals)
        risk = stop_loss - entry
        if risk <= 0.0:
            return None
        target_price = round(entry - 1.5 * risk, decimals)
        if target_price <= 0.0:
            return None

    return {
        "symbol": sym,
        "market": "CRYPTO",
        "side": side,
        "sleeve_code": "LAB_CRYPTO_MR_4H",
        "strategy": "LAB_CRYPTO_MR_4H",
        "strategy_name": "Lab Crypto 4H Mean Reversion",
        "entry_low": entry,
        "entry_high": entry,
        "trigger_price": entry,
        "stop_loss": stop_loss,
        "target_price": target_price,
        "rr_ratio": 1.5,
        "max_hold_hours": 24.0,
        "indicators": {
            "close": entry,
            "ema20": round(ema20, decimals),
            "rsi14": round(rsi14, 2),
            "atr14": round(atr14, decimals),
            "bb_upper": round(bb_upper, decimals),
            "bb_lower": round(bb_lower, decimals),
            "bbw": round(bbw, 6),
        },
    }


def evaluate_lab_bear_breakdown(
    symbol: str,
    market: str,
    candles: list[dict[str, Any]],
    *,
    regime: str,
    funding_rates: dict[str, float] | None = None,
    crowded_short_threshold: float = -0.0005,
) -> dict[str, Any] | None:
    """SHADOW_LAB Sleeve 3: BEAR-only Volatility Squeeze Donchian-20 Downside Breakdown.

    - Compression: BBW(20, 2.0) <= p25 of trailing 100 bars OR BB inside KC in [t-3..t]
    - Breakdown: close < min(low[-21:-1]) AND close < EMA50 AND volume >= 1.2x SMA20
    - SL = 1.5 * ATR14, TP = 1.8R, TIME_STOP = 36h (CRYPTO) / 96h (US)
    """
    if str(regime).upper().strip() != "BEAR":
        return None
    market_norm = market.upper().strip()
    if market_norm not in ("US", "CRYPTO") or len(candles) < 60:
        return None

    closes = [float(c["close"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    volumes = [float(c.get("volume", 0.0)) for c in candles]
    close = closes[-1]
    if close <= 0.0:
        return None

    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    atr14 = compute_atr(candles, 14)
    atr20 = compute_atr(candles, 20)
    if not ema20_s or not ema50_s or atr14 is None or atr20 is None or atr14 <= 0.0 or atr20 <= 0.0:
        return None

    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    if close >= ema50:
        return None

    donchian_low_20 = min(lows[-21:-1])
    if close >= donchian_low_20:
        return None

    prior_vols = volumes[-21:-1]
    vol_sma20 = sum(prior_vols) / len(prior_vols) if prior_vols else 0.0
    if vol_sma20 <= 0.0 or volumes[-1] < 1.2 * vol_sma20:
        return None
    vol_ratio = volumes[-1] / vol_sma20

    n = len(closes)
    bbw_history: list[float] = []
    for idx in range(max(19, n - 100), n):
        stats = _bb_stats(closes, idx, period=20, num_std=2.0)
        if stats is not None:
            bbw_history.append(stats[3])
    if len(bbw_history) < 10:
        return None

    sorted_bbw = sorted(bbw_history)
    p25_idx = max(0, min(len(sorted_bbw) - 1, int(0.25 * (len(sorted_bbw) - 1))))
    bbw_p25 = sorted_bbw[p25_idx]

    kc_upper = ema20 + 1.5 * atr20
    kc_lower = ema20 - 1.5 * atr20
    squeeze_detected = False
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

    sym = symbol.upper().strip()
    if market_norm == "CRYPTO" and funding_rates:
        f_dec = evaluate_funding_filter(
            sym,
            "SHORT",
            funding_rates,
            crowded_short_threshold=crowded_short_threshold,
        )
        if f_dec.action == "BLOCK_CROWDED_SHORT":
            return None

    decimals = 4 if close < 10.0 else 2
    entry = round(close, decimals)
    stop_loss = round(entry + 1.5 * atr14, decimals)
    risk = stop_loss - entry
    if risk <= 0.0:
        return None
    target_price = round(entry - 1.8 * risk, decimals)
    if target_price <= 0.0:
        return None

    return {
        "symbol": sym,
        "market": market_norm,
        "side": "SHORT",
        "sleeve_code": "LAB_BEAR_BREAKDOWN",
        "strategy": "LAB_BEAR_BREAKDOWN",
        "strategy_name": "Lab Bear Squeeze Breakdown",
        "entry_low": entry,
        "entry_high": entry,
        "trigger_price": round(donchian_low_20, decimals),
        "stop_loss": stop_loss,
        "target_price": target_price,
        "rr_ratio": 1.8,
        "max_hold_hours": 36.0 if market_norm == "CRYPTO" else 96.0,
        "indicators": {
            "close": entry,
            "ema20": round(ema20, decimals),
            "ema50": round(ema50, decimals),
            "atr14": round(atr14, decimals),
            "donchian_low_20": round(donchian_low_20, decimals),
            "vol_ratio_20": round(vol_ratio, 2),
        },
    }


def evaluate_lab_near_miss(
    radar_candidates: list[dict[str, Any]],
    universe: dict[str, list[dict[str, Any]]],
    *,
    market: str,
    regime: str,
    exclude_symbols: set[str] | None = None,
    limit: int = 2,
) -> list[dict[str, Any]]:
    """SHADOW_LAB Sleeve 2: Counterfactual Near-Miss paper setups from Proximity Radar.

    Selects Top 1-2 radar rows with abs(distance_pct) <= 1.5% that failed only one soft gate
    (REGIME_HOLD counter-trend OR RSI within 5 pts of the V0_BASELINE band).
    SL = 1.3 * ATR14, TP = 1.5R, TIME_STOP = 24h (CRYPTO) / 72h (US).
    """
    market_norm = "CRYPTO" if market.upper().strip() == "CRYPTO" else "US"
    if market_norm == "CRYPTO":
        # Pruned in v0.8.2: 12M replay showed Crypto 4H near-miss PF 0.652 (-279.61R, n=1283)
        return []
    excluded = {s.upper().strip() for s in (exclude_symbols or set())}
    plans: list[dict[str, Any]] = []

    ordered = sorted(
        [
            r
            for r in radar_candidates
            if str(r.get("market") or "").upper().strip() == market_norm
        ],
        key=lambda r: (abs(float(r.get("distance_pct") or 99.0)), str(r.get("symbol") or "")),
    )

    for row in ordered:
        if len(plans) >= max(0, int(limit)):
            break
        sym = str(row.get("symbol") or "").upper().strip()
        if not sym or sym in excluded:
            continue
        dist_pct = abs(float(row.get("distance_pct") or 99.0))
        if dist_pct > 1.5:
            continue

        candles = universe.get(sym)
        if not candles or len(candles) < 55:
            continue
        closes = [float(c["close"]) for c in candles]
        close = closes[-1]
        if close <= 0.0:
            continue
        rsi14 = compute_rsi(closes, 14)
        atr14 = compute_atr(candles, 14)
        if rsi14 is None or atr14 is None or atr14 <= 0.0:
            continue

        strategy = str(row.get("strategy") or "EMA_PULLBACK")
        side: Literal["LONG", "SHORT"] = (
            "SHORT"
            if (str(row.get("side") or "").upper() == "SHORT" or strategy == "EMA_PULLBACK_SHORT")
            else "LONG"
        )
        regime_aligned = bool(row.get("regime_aligned", True))

        failed_soft_gate: str | None = None
        if not regime_aligned:
            failed_soft_gate = "REGIME_HOLD"
        elif side == "LONG" and ((37.0 <= rsi14 < 42.0) or (65.0 < rsi14 <= 70.0)):
            failed_soft_gate = "RSI_NEAR_MISS"
        elif side == "SHORT" and ((30.0 <= rsi14 < 35.0) or (58.0 < rsi14 <= 63.0)):
            failed_soft_gate = "RSI_NEAR_MISS"
        else:
            continue

        decimals = 4 if close < 10.0 else 2
        entry = round(close, decimals)
        if side == "LONG":
            stop_loss = round(entry - 1.3 * atr14, decimals)
            risk = entry - stop_loss
            if stop_loss <= 0.0 or risk <= 0.0:
                continue
            target_price = round(entry + 1.5 * risk, decimals)
        else:
            stop_loss = round(entry + 1.3 * atr14, decimals)
            risk = stop_loss - entry
            if risk <= 0.0:
                continue
            target_price = round(entry - 1.5 * risk, decimals)
            if target_price <= 0.0:
                continue

        plans.append(
            {
                "symbol": sym,
                "market": market_norm,
                "side": side,
                "sleeve_code": "LAB_NEAR_MISS",
                "strategy": "LAB_NEAR_MISS",
                "strategy_name": "Lab Near-Miss Counterfactual",
                "entry_low": entry,
                "entry_high": entry,
                "trigger_price": entry,
                "stop_loss": stop_loss,
                "target_price": target_price,
                "rr_ratio": 1.5,
                "max_hold_hours": 24.0 if market_norm == "CRYPTO" else 72.0,
                "failed_soft_gate": failed_soft_gate,
                "regime_aligned": regime_aligned,
                "indicators": {
                    "close": entry,
                    "rsi14": round(rsi14, 2),
                    "atr14": round(atr14, decimals),
                    "distance_pct": round(dist_pct, 2),
                },
            }
        )

    return plans


def collect_shadow_lab_candidates(
    universe: dict[str, list[dict[str, Any]]],
    *,
    market: str,
    regime: str,
    radar_candidates: list[dict[str, Any]],
    funding_rates: dict[str, float] | None = None,
    exclude_symbols: set[str] | None = None,
    watchlist_symbols: set[str] | None = None,
    crowded_long_threshold: float = 0.0005,
    crowded_short_threshold: float = -0.0005,
) -> list[dict[str, Any]]:
    """Collect and deduplicate all 3 SHADOW_LAB sleeves (priority: Breakdown > MR > Near-Miss)."""
    if str(market).upper().strip() == "CRYPTO":
        return []
    excluded = {s.upper().strip() for s in (exclude_symbols or set())}
    allowed_syms = (
        {s.upper().strip() for s in watchlist_symbols}
        if watchlist_symbols is not None
        else None
    )

    by_symbol: dict[str, dict[str, Any]] = {}

    for sym, candles in universe.items():
        s_up = sym.upper().strip()
        if s_up in excluded:
            continue
        if allowed_syms is not None and s_up not in allowed_syms:
            continue

        bd = evaluate_lab_bear_breakdown(
            s_up,
            market,
            candles,
            regime=regime,
            funding_rates=funding_rates,
            crowded_short_threshold=crowded_short_threshold,
        )
        if bd is not None:
            by_symbol[s_up] = bd
            continue

        mr = evaluate_lab_crypto_mr_4h(
            s_up,
            market,
            candles,
            regime=regime,
            funding_rates=funding_rates,
            crowded_long_threshold=crowded_long_threshold,
            crowded_short_threshold=crowded_short_threshold,
        )
        if mr is not None:
            by_symbol[s_up] = mr

    near_misses = evaluate_lab_near_miss(
        radar_candidates,
        universe,
        market=market,
        regime=regime,
        exclude_symbols=excluded | set(by_symbol.keys()),
        limit=2,
    )
    for nm in near_misses:
        sym = nm["symbol"]
        if allowed_syms is not None and sym not in allowed_syms:
            continue
        if sym not in by_symbol:
            by_symbol[sym] = nm

    priority = {"LAB_BEAR_BREAKDOWN": 0, "LAB_CRYPTO_MR_4H": 1, "LAB_NEAR_MISS": 2}
    return sorted(
        by_symbol.values(),
        key=lambda p: (priority.get(str(p.get("sleeve_code")), 9), str(p.get("symbol"))),
    )


__all__ = [
    "collect_shadow_lab_candidates",
    "evaluate_lab_bear_breakdown",
    "evaluate_lab_crypto_mr_4h",
    "evaluate_lab_near_miss",
]
