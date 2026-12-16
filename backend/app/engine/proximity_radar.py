from __future__ import annotations

from typing import Any

from app.engine.rules.ema_pullback import compute_atr, compute_ema
from app.engine.rules.volatility_squeeze import _bb_stats


def classify_proximity_status(distance_pct: float) -> str:
    abs_dist = abs(float(distance_pct))
    if abs_dist <= 1.0:
        return "AT_ZONE"
    if abs_dist <= 3.5:
        return "APPROACHING"
    return "WATCHING"


def compute_proximity_score(distance_pct: float) -> float:
    abs_dist = abs(float(distance_pct))
    return round(max(5.0, min(100.0, 100.0 - abs_dist * 12.0)), 2)


def _zone_distance_pct(current_price: float, entry_low: float, entry_high: float) -> float:
    if current_price > entry_high and entry_high > 0.0:
        return ((current_price - entry_high) / entry_high) * 100.0
    if current_price < entry_low and entry_low > 0.0:
        return ((current_price - entry_low) / entry_low) * 100.0
    return 0.0


def _zone_distance_atr(
    current_price: float,
    entry_low: float,
    entry_high: float,
    atr14: float,
) -> float:
    if atr14 <= 0.0:
        return 0.0
    if current_price > entry_high:
        return round((current_price - entry_high) / atr14, 3)
    if current_price < entry_low:
        return round((entry_low - current_price) / atr14, 3)
    return 0.0


def _resolve_miss_reason(regime_aligned: bool, status: str) -> str:
    if not regime_aligned:
        return "REGIME_HOLD"
    if status == "AT_ZONE":
        return "NEAR_ENTRY_ZONE"
    if status == "APPROACHING":
        return "APPROACHING_ZONE"
    return "WATCHING_ZONE"


def compute_proximity_candidates(
    universe: dict[str, list[dict[str, Any]]],
    market: str,
    *,
    regime_aligned: bool = True,
    enable_bear_short_playbook: bool = False,
) -> list[dict[str, Any]]:
    """Compute honest proximity radar candidates across all fetched watchlist assets.

    Evaluates both EMA_PULLBACK (distance to EMA20/50 pullback zone) and
    VOLATILITY_SQUEEZE (distance to 20-bar Donchian breakout trigger while in compression).
    """
    market_norm = "CRYPTO" if market.upper().strip() == "CRYPTO" else "US"
    candidates: list[dict[str, Any]] = []

    for raw_sym, candles in universe.items():
        if not candles or len(candles) < 55:
            continue
        symbol = str(raw_sym).upper().strip()
        if not symbol:
            continue

        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        close = closes[-1]
        if close <= 0.0:
            continue

        ema20_series = compute_ema(closes, 20)
        ema50_series = compute_ema(closes, 50)
        atr14 = compute_atr(candles, 14)
        atr20 = compute_atr(candles, 20)
        if not ema20_series or not ema50_series or atr14 is None or atr14 <= 0.0:
            continue

        ema20 = ema20_series[-1]
        ema50 = ema50_series[-1]
        decimals = 4 if close < 10.0 else 2

        per_symbol_options: list[dict[str, Any]] = []

        # Option A: EMA20/50 Pullback proximity (constructive trend)
        if ema20 > ema50 or close >= ema50 * 0.98:
            entry_low = round(max(0.0001, ema20 - 0.3 * atr14), decimals)
            entry_high = round(ema20 + 0.3 * atr14, decimals)
            trigger_price = round(ema20, decimals)
            dist_pct = round(_zone_distance_pct(close, entry_low, entry_high), 2)
            dist_atr = _zone_distance_atr(close, entry_low, entry_high, atr14)
            status = classify_proximity_status(dist_pct)
            per_symbol_options.append(
                {
                    "symbol": symbol,
                    "market": market_norm,
                    "strategy": "EMA_PULLBACK",
                    "side": "LONG",
                    "current_price": round(close, decimals),
                    "entry_zone_low": entry_low,
                    "entry_zone_high": entry_high,
                    "trigger_price": trigger_price,
                    "distance_pct": dist_pct,
                    "distance_atr": dist_atr,
                    "proximity_score": compute_proximity_score(dist_pct),
                    "regime_aligned": bool(regime_aligned),
                    "status": status,
                    "miss_reason": _resolve_miss_reason(bool(regime_aligned), status),
                }
            )

        # Option B: Volatility Squeeze proximity (compression near Donchian20 breakout)
        if len(candles) >= 60 and atr20 is not None and atr20 > 0.0 and close >= ema50 * 0.98:
            n = len(closes)
            bbw_hist: list[float] = []
            for idx in range(max(19, n - 100), n):
                stats = _bb_stats(closes, idx, period=20, num_std=2.0)
                if stats is not None:
                    bbw_hist.append(stats[3])
            latest_stats = _bb_stats(closes, n - 1, period=20, num_std=2.0)
            if bbw_hist and latest_stats is not None:
                sorted_bbw = sorted(bbw_hist)
                p35_idx = max(0, min(len(sorted_bbw) - 1, int(0.35 * (len(sorted_bbw) - 1))))
                bbw_p35 = sorted_bbw[p35_idx]
                _, bb_u, bb_l, bbw_val = latest_stats
                kc_u = ema20 + 1.5 * atr20
                kc_l = ema20 - 1.5 * atr20
                in_compression = bbw_val <= bbw_p35 or (bb_u <= kc_u and bb_l >= kc_l)
                if in_compression:
                    donchian_high_20 = max(highs[-21:-1])
                    trigger_price = round(donchian_high_20, decimals)
                    entry_low = round(max(0.0001, donchian_high_20 - 0.25 * atr14), decimals)
                    entry_high = round(donchian_high_20 + 0.50 * atr14, decimals)
                    dist_pct = round(_zone_distance_pct(close, entry_low, entry_high), 2)
                    dist_atr = _zone_distance_atr(close, entry_low, entry_high, atr14)
                    status = classify_proximity_status(dist_pct)
                    per_symbol_options.append(
                        {
                            "symbol": symbol,
                            "market": market_norm,
                            "strategy": "VOLATILITY_SQUEEZE",
                            "side": "LONG",
                            "current_price": round(close, decimals),
                            "entry_zone_low": entry_low,
                            "entry_zone_high": entry_high,
                            "trigger_price": trigger_price,
                            "distance_pct": dist_pct,
                            "distance_atr": dist_atr,
                            "proximity_score": compute_proximity_score(dist_pct),
                            "regime_aligned": bool(regime_aligned),
                            "status": status,
                            "miss_reason": _resolve_miss_reason(bool(regime_aligned), status),
                        }
                    )

        # Option C: Bear Short Pullback proximity (when macro regime is BEAR and playbook enabled)
        if not regime_aligned and enable_bear_short_playbook:
            if not (ema20 > ema50) and (ema20 < ema50 or close <= ema50 * 1.02):
                entry_low = round(max(0.0001, ema20 - 0.3 * atr14), decimals)
                entry_high = round(ema20 + 0.3 * atr14, decimals)
                trigger_price = round(ema20, decimals)
                dist_pct = round(_zone_distance_pct(close, entry_low, entry_high), 2)
                dist_atr = _zone_distance_atr(close, entry_low, entry_high, atr14)
                status = classify_proximity_status(dist_pct)
                per_symbol_options.append(
                    {
                        "symbol": symbol,
                        "market": market_norm,
                        "strategy": "EMA_PULLBACK_SHORT",
                        "side": "SHORT",
                        "current_price": round(close, decimals),
                        "entry_zone_low": entry_low,
                        "entry_zone_high": entry_high,
                        "trigger_price": trigger_price,
                        "distance_pct": dist_pct,
                        "distance_atr": dist_atr,
                        "proximity_score": compute_proximity_score(dist_pct),
                        "regime_aligned": True,
                        "status": status,
                        "miss_reason": _resolve_miss_reason(True, status),
                    }
                )

        if per_symbol_options:
            per_symbol_options.sort(
                key=lambda item: (
                    not bool(item.get("regime_aligned", True)),
                    abs(float(item["distance_pct"])),
                    -float(item["proximity_score"]),
                )
            )
            candidates.append(per_symbol_options[0])

    return candidates


def _radar_sort_key(item: dict[str, Any]) -> tuple[bool, float, float, float, str]:
    raw_atr = item.get("distance_atr")
    primary_dist = (
        abs(float(raw_atr))
        if raw_atr is not None
        else abs(float(item.get("distance_pct") or 0.0))
    )
    return (
        not bool(item.get("regime_aligned", True)),
        primary_dist,
        abs(float(item.get("distance_pct") or 0.0)),
        -float(item.get("proximity_score") or 0.0),
        str(item.get("symbol") or ""),
    )


def rank_proximity_candidates(
    candidates: list[dict[str, Any]],
    *,
    limit: int = 5,
    balance_markets: bool = False,
) -> list[dict[str, Any]]:
    """Deduplicate by (market, symbol) and rank by regime_aligned DESC, distance_atr ASC."""
    best_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for item in candidates:
        sym = str(item.get("symbol") or "").upper().strip()
        mkt = str(item.get("market") or "US").upper().strip()
        if not sym:
            continue
        key = (mkt, sym)
        existing = best_by_key.get(key)
        if existing is None or _radar_sort_key(item) < _radar_sort_key(existing):
            best_by_key[key] = dict(item)

    ordered = sorted(best_by_key.values(), key=_radar_sort_key)
    max_n = max(0, int(limit))
    if not balance_markets or max_n < 2:
        return ordered[:max_n]

    crypto_rows = [r for r in ordered if str(r.get("market") or "").upper() == "CRYPTO"]
    us_rows = [r for r in ordered if str(r.get("market") or "").upper() != "CRYPTO"]
    if not crypto_rows or not us_rows:
        return ordered[:max_n]

    crypto_cap = min(3, max_n - 1)
    us_cap = max_n - crypto_cap
    selected = crypto_rows[:crypto_cap] + us_rows[:us_cap]
    if len(selected) < max_n:
        selected_keys = {(str(r.get("market")), str(r.get("symbol"))) for r in selected}
        for row in ordered:
            k = (str(row.get("market")), str(row.get("symbol")))
            if k not in selected_keys:
                selected.append(row)
                selected_keys.add(k)
                if len(selected) >= max_n:
                    break
    selected.sort(key=_radar_sort_key)
    return selected[:max_n]
