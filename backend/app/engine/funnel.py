from __future__ import annotations

from statistics import median
from typing import Any

from app.engine.rules.ema_pullback import compute_atr, compute_ema, compute_rsi
from app.engine.rules.volatility_squeeze import _bb_stats


def compute_regime_distribution(
    universe: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Compute cross-sectional indicator distribution across loaded scan symbols."""
    above_ema50 = 0
    below_ema50 = 0
    in_squeeze = 0
    rsi_values: list[float] = []

    for candles in universe.values():
        if not candles or len(candles) < 55:
            continue
        closes = [float(c["close"]) for c in candles]
        ema20_s = compute_ema(closes, 20)
        ema50_s = compute_ema(closes, 50)
        rsi14 = compute_rsi(closes, 14)
        atr20 = compute_atr(candles, 20)
        if not ema20_s or not ema50_s:
            continue

        close = closes[-1]
        ema20 = ema20_s[-1]
        ema50 = ema50_s[-1]
        if close >= ema50:
            above_ema50 += 1
        else:
            below_ema50 += 1
        if rsi14 is not None:
            rsi_values.append(rsi14)

        if len(candles) >= 60 and atr20 is not None and atr20 > 0.0:
            n = len(closes)
            latest_bb = _bb_stats(closes, n - 1, period=20, num_std=2.0)
            if latest_bb is not None:
                _, bb_u, bb_l, _ = latest_bb
                kc_u = ema20 + 1.5 * atr20
                kc_l = ema20 - 1.5 * atr20
                if bb_u <= kc_u and bb_l >= kc_l:
                    in_squeeze += 1

    return {
        "above_ema50": above_ema50,
        "below_ema50": below_ema50,
        "in_squeeze": in_squeeze,
        "median_rsi14": round(float(median(rsi_values)), 2) if rsi_values else None,
    }


def diagnose_symbol_near_miss(
    symbol: str,
    market: str,
    candles: list[dict[str, Any]],
    *,
    allow_longs: bool,
    enable_bear_short_playbook: bool = True,
) -> dict[str, Any] | None:
    """Identify the primary failing gate and distance delta for a non-qualifying symbol."""
    if not candles or len(candles) < 55:
        return None
    closes = [float(c["close"]) for c in candles]
    close = closes[-1]
    if close <= 0.0:
        return None

    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    rsi14 = compute_rsi(closes, 14)
    if not ema20_s or not ema50_s or rsi14 is None:
        return None

    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    sym = symbol.upper().strip()

    if allow_longs:
        if close > ema20 > ema50:
            if rsi14 < 42.0:
                return {
                    "symbol": sym,
                    "market": market,
                    "strategy": "EMA_PULLBACK",
                    "failed_gate": "RSI_BAND",
                    "drop_off_bucket": "rsi_out_of_band",
                    "actual": round(rsi14, 2),
                    "threshold": "42.0-65.0",
                    "delta_pct": round(rsi14 - 42.0, 2),
                }
            if rsi14 > 65.0:
                return {
                    "symbol": sym,
                    "market": market,
                    "strategy": "EMA_PULLBACK",
                    "failed_gate": "RSI_BAND",
                    "drop_off_bucket": "rsi_out_of_band",
                    "actual": round(rsi14, 2),
                    "threshold": "42.0-65.0",
                    "delta_pct": round(rsi14 - 65.0, 2),
                }
        ema_gap_pct = round(((close - ema20) / ema20) * 100.0, 2) if ema20 > 0.0 else 0.0
        return {
            "symbol": sym,
            "market": market,
            "strategy": "EMA_PULLBACK",
            "failed_gate": "EMA_TREND",
            "drop_off_bucket": "trend_mismatch_ema",
            "actual": round(close, 4),
            "threshold": f"close>{ema20:.4f}>{ema50:.4f}",
            "delta_pct": ema_gap_pct,
        }

    # BEAR regime
    if enable_bear_short_playbook:
        if close < ema20 < ema50:
            if rsi14 < 35.0:
                return {
                    "symbol": sym,
                    "market": market,
                    "strategy": "EMA_PULLBACK_SHORT",
                    "failed_gate": "RSI_BAND",
                    "drop_off_bucket": "rsi_out_of_band",
                    "actual": round(rsi14, 2),
                    "threshold": "35.0-58.0",
                    "delta_pct": round(rsi14 - 35.0, 2),
                }
            if rsi14 > 58.0:
                return {
                    "symbol": sym,
                    "market": market,
                    "strategy": "EMA_PULLBACK_SHORT",
                    "failed_gate": "RSI_BAND",
                    "drop_off_bucket": "rsi_out_of_band",
                    "actual": round(rsi14, 2),
                    "threshold": "35.0-58.0",
                    "delta_pct": round(rsi14 - 58.0, 2),
                }
        ema_gap_pct = round(((close - ema20) / ema20) * 100.0, 2) if ema20 > 0.0 else 0.0
        return {
            "symbol": sym,
            "market": market,
            "strategy": "EMA_PULLBACK_SHORT",
            "failed_gate": "EMA_TREND",
            "drop_off_bucket": "trend_mismatch_ema",
            "actual": round(close, 4),
            "threshold": f"close<{ema20:.4f}<{ema50:.4f}",
            "delta_pct": ema_gap_pct,
        }

    return {
        "symbol": sym,
        "market": market,
        "strategy": "EMA_PULLBACK",
        "failed_gate": "REGIME_HOLD",
        "drop_off_bucket": "regime_blocked",
        "actual": round(close, 4),
        "threshold": "BULL_REGIME",
        "delta_pct": 0.0,
    }


def build_scan_funnel(
    *,
    regime: str,
    benchmark: str,
    universe_screened: int,
    shortlist_size: int,
    candles_loaded: int,
    fetch_errors: int,
    universe: dict[str, list[dict[str, Any]]],
    stage_counts: dict[str, int],
    drop_off_reasons: dict[str, int],
    near_misses: list[dict[str, Any]],
    top_n_misses: int = 5,
) -> dict[str, Any]:
    """Assemble standardized scan funnel telemetry persisted on kairo_bot_runs.summary['funnel']."""
    ordered_misses = sorted(
        near_misses,
        key=lambda item: (
            0 if item.get("failed_gate") == "RSI_BAND" else 1,
            abs(float(item.get("delta_pct") or 0.0)),
            str(item.get("symbol") or ""),
        ),
    )
    clean_misses = [
        {
            "symbol": str(m.get("symbol") or ""),
            "strategy": str(m.get("strategy") or ""),
            "failed_gate": str(m.get("failed_gate") or ""),
            "actual": m.get("actual"),
            "threshold": str(m.get("threshold") or ""),
            "delta_pct": float(m.get("delta_pct") or 0.0),
        }
        for m in ordered_misses[: max(0, int(top_n_misses))]
    ]
    return {
        "regime": regime,
        "benchmark": benchmark,
        "universe_screened": int(universe_screened),
        "shortlist_size": int(shortlist_size),
        "candles_loaded": int(candles_loaded),
        "fetch_errors": int(fetch_errors),
        "regime_distribution": compute_regime_distribution(universe),
        "stage_counts": {k: int(v) for k, v in stage_counts.items()},
        "drop_off_reasons": {k: int(v) for k, v in drop_off_reasons.items() if int(v) > 0},
        "top_near_misses": clean_misses,
    }


__all__ = [
    "build_scan_funnel",
    "compute_regime_distribution",
    "diagnose_symbol_near_miss",
]
