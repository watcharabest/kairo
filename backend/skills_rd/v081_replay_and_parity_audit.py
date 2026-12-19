from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Literal

import httpx

# Ensure backend/ is on sys.path
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.gap_guardrail import evaluate_gap_guardrail  # noqa: E402
from app.engine.position_sizer import (  # noqa: E402
    apply_execution_costs,
    calculate_position_size,
)
from app.engine.proximity_radar import compute_proximity_candidates  # noqa: E402
from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.engine.rules.ema_pullback import (  # noqa: E402
    evaluate_ema_pullback,
    evaluate_ema_pullback_short,
)
from app.engine.rules.shadow_lab import (  # noqa: E402
    evaluate_lab_bear_breakdown,
    evaluate_lab_crypto_mr_4h,
    evaluate_lab_near_miss,
)
from app.services.market_data import (  # noqa: E402
    BINANCE_KLINES_URL,
    DEFAULT_CRYPTO_WATCHLIST,
    DEFAULT_US_WATCHLIST,
    _normalize_candles,
    fetch_crypto_candles,
    fetch_us_candles_batch,
)
from app.services.settlement import (  # noqa: E402
    _parse_iso_ts,
    evaluate_position_settlement,
)
from scripts.walk_forward_backtest import (  # noqa: E402
    classify_diagnostic_exit_reason,
    compute_trade_excursions,
    find_realistic_entry_fill,
)

CACHE_PATH = Path(__file__).resolve().parent / "output" / "ohlcv_cache_v081.json"
RESULTS_PATH = Path(__file__).resolve().parent / "output" / "v081_replay_audit_results.json"


def fetch_binance_klines_paginated(
    symbol: str,
    *,
    interval: str = "4h",
    target_bars: int = 2400,
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Paginate Binance Public REST /api/v3/klines backwards using endTime."""
    sym = symbol.upper().strip()
    all_rows: list[dict[str, Any]] = []
    end_time_ms: int | None = None
    pages = max(1, math.ceil(target_bars / 1000))

    with httpx.Client(timeout=timeout) as client:
        for _ in range(pages):
            params: dict[str, Any] = {
                "symbol": sym,
                "interval": interval,
                "limit": 1000,
            }
            if end_time_ms is not None:
                params["endTime"] = end_time_ms
            resp = client.get(BINANCE_KLINES_URL, params=params)
            resp.raise_for_status()
            raw = resp.json()
            if not isinstance(raw, list) or not raw:
                break

            page_rows: list[dict[str, Any]] = []
            oldest_open_ms: int | None = None
            for kline in raw:
                if not isinstance(kline, (list, tuple)) or len(kline) < 6:
                    continue
                try:
                    open_ms = int(kline[0])
                    ts = datetime.fromtimestamp(open_ms / 1000.0, tz=timezone.utc).isoformat()
                except (TypeError, ValueError, OSError):
                    continue
                if oldest_open_ms is None or open_ms < oldest_open_ms:
                    oldest_open_ms = open_ms
                page_rows.append(
                    {
                        "timestamp": ts,
                        "open": kline[1],
                        "high": kline[2],
                        "low": kline[3],
                        "close": kline[4],
                        "volume": kline[5],
                    }
                )
            all_rows.extend(page_rows)
            if len(raw) < 1000 or oldest_open_ms is None:
                break
            end_time_ms = oldest_open_ms - 1
            time.sleep(0.08)

    return _normalize_candles(all_rows)


def load_or_fetch_data(*, refresh: bool = False) -> dict[str, Any]:
    if CACHE_PATH.exists() and not refresh:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))

    us_syms = list(dict.fromkeys(list(DEFAULT_US_WATCHLIST) + ["SPY", "CNC"]))
    print(f"[DATA] Fetching {len(us_syms)} US 1D symbols (period=18mo) via yfinance...")
    us_data, us_errs, us_sec = fetch_us_candles_batch(us_syms, period="18mo", interval="1d")
    print(f"[DATA] US fetched {len(us_data)}/{len(us_syms)} in {us_sec:.1f}s (errors={len(us_errs)})")

    crypto_syms = list(DEFAULT_CRYPTO_WATCHLIST)
    print(f"[DATA] Fetching {len(crypto_syms)} Crypto 4H symbols (~12mo+warmup) via Binance REST...")
    crypto_4h: dict[str, list[dict[str, Any]]] = {}
    crypto_errs: dict[str, str] = {}

    def _fetch_one_4h(sym: str) -> tuple[str, list[dict[str, Any]], str | None]:
        try:
            rows = fetch_binance_klines_paginated(sym, interval="4h", target_bars=2500)
            if not rows:
                return sym, [], "empty"
            return sym, rows, None
        except Exception as exc:
            return sym, [], str(exc)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for sym, rows, err in pool.map(_fetch_one_4h, crypto_syms):
            if err is not None:
                crypto_errs[sym] = err
            else:
                crypto_4h[sym] = rows

    print(f"[DATA] Crypto 4H fetched {len(crypto_4h)}/{len(crypto_syms)} (errors={len(crypto_errs)})")
    btc_1d = fetch_crypto_candles("BTCUSDT", interval="1d", limit=550)
    print(f"[DATA] BTCUSDT 1D fetched {len(btc_1d)} bars")

    payload = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "us_1d": us_data,
        "us_errors": us_errs,
        "crypto_4h": crypto_4h,
        "crypto_errors": crypto_errs,
        "btc_1d": btc_1d,
    }
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def classify_diagnostic_regime(regime_info: dict[str, Any]) -> str:
    ema30 = regime_info.get("ema30")
    ema90 = regime_info.get("ema90")
    if ema30 is None or ema90 is None or float(ema90) <= 0.0:
        return "BEAR"
    spread = (float(ema30) - float(ema90)) / float(ema90)
    if spread > 0.015:
        return "BULL"
    if spread < -0.015:
        return "BEAR"
    return "SIDEWAY"


def build_benchmark_regime_lookup(
    market: Literal["US", "CRYPTO"],
    bench_candles: list[dict[str, Any]],
) -> list[tuple[str, bool, str, dict[str, Any]]]:
    """Precompute strictly causal benchmark regime for each benchmark bar timestamp."""
    out: list[tuple[str, bool, str, dict[str, Any]]] = []
    for idx in range(len(bench_candles)):
        ts = str(bench_candles[idx].get("timestamp") or "")
        info = evaluate_macro_regime(market, bench_candles[: idx + 1])
        allow_longs = bool(info.get("allow_longs"))
        diag_reg = classify_diagnostic_regime(info)
        out.append((ts, allow_longs, diag_reg, info))
    return out


def lookup_causal_regime(
    ts: str,
    bench_lookup: list[tuple[str, bool, str, dict[str, Any]]],
    ptr: int,
) -> tuple[int, bool, str, dict[str, Any]]:
    """Advance pointer to latest benchmark bar with timestamp <= ts."""
    n = len(bench_lookup)
    while ptr + 1 < n and bench_lookup[ptr + 1][0] <= ts:
        ptr += 1
    if n == 0:
        return ptr, False, "BEAR", {"regime": "BEAR", "allow_longs": False}
    _, allow_longs, diag_reg, info = bench_lookup[ptr]
    return ptr, allow_longs, diag_reg, info


def simulate_position(
    *,
    sleeve: str,
    symbol: str,
    market: Literal["US", "CRYPTO"],
    side: Literal["LONG", "SHORT"],
    regime_diag: str,
    regime_binary: str,
    entry_idx: int,
    raw_entry: float,
    sl: float,
    tp: float,
    candles: list[dict[str, Any]],
    breakeven_r_multiple: float | None,
    max_hold_hours: float,
    risk_pct: float = 0.01,
    starting_equity: float = 10_000.0,
) -> tuple[dict[str, Any] | None, int]:
    """Strictly causal bar-by-bar simulation using production evaluate_position_settlement."""
    sizing = calculate_position_size(
        equity=starting_equity,
        entry_price=raw_entry,
        stop_loss=sl,
        risk_pct=risk_pct,
        max_position_pct=0.20,
        asset_class=market,
    )
    qty = float(sizing.get("quantity") or 0.0)
    if qty <= 0.0:
        return None, entry_idx

    entry_costs = apply_execution_costs(
        price=raw_entry,
        side="BUY" if side == "LONG" else "SELL",
        asset_class=market,
        quantity=qty,
    )
    fill_entry = float(entry_costs["fill_price"])
    entry_fee = float(entry_costs["fee_usd"])
    entry_slip = float(entry_costs["slippage_usd"])

    initial_risk_dist = (sl - fill_entry) if side == "SHORT" else (fill_entry - sl)
    if initial_risk_dist <= 0.0:
        return None, entry_idx
    initial_risk_usd = round(initial_risk_dist * qty, 6)

    entry_ts = str(candles[entry_idx].get("timestamp") or "")
    active_sl = float(sl)
    be_armed = False
    settled = False
    exit_idx = len(candles) - 1
    exit_ts = str(candles[exit_idx].get("timestamp") or "")
    exit_price = float(candles[exit_idx]["close"])
    net_pnl = 0.0
    exit_fee = 0.0
    exit_slip = 0.0
    raw_exit_reason = "END_OF_DATA"
    diag_reason = "END_OF_DATA"

    for k in range(entry_idx + 1, len(candles)):
        bar = candles[k]
        bar_dt = _parse_iso_ts(str(bar.get("timestamp") or ""))
        decision = evaluate_position_settlement(
            entry_price=fill_entry,
            stop_loss=active_sl,
            target_price=tp,
            quantity=qty,
            candles=[bar],
            opened_at=entry_ts,
            asset_class=market,
            initial_stop_loss=sl,
            entry_fee_usd=entry_fee,
            breakeven_armed=be_armed,
            max_hold_hours=max_hold_hours,
            now=bar_dt,
            apply_costs=True,
            side=side,
            breakeven_r_multiple=breakeven_r_multiple,
        )
        if decision.breakeven_triggered and decision.new_stop_loss is not None:
            active_sl = float(decision.new_stop_loss)
            be_armed = True
        if decision.should_settle and decision.realized_pnl is not None:
            exit_idx = k
            exit_ts = str(decision.trigger_timestamp or bar.get("timestamp") or "")
            exit_price = float(decision.exit_price or 0.0)
            net_pnl = float(decision.realized_pnl)
            exit_fee = float(decision.exit_fee_usd)
            exit_slip = float(decision.slippage_usd)
            raw_exit_reason = str(decision.exit_reason or "END_OF_DATA")
            diag_reason = classify_diagnostic_exit_reason(decision.exit_reason, be_armed)
            settled = True
            break

    if not settled:
        # Exclude unsettled END_OF_DATA tail from closed trade metrics? Close at last bar for completeness
        final_bar = candles[-1]
        raw_exit = float(final_bar["close"])
        ex_costs = apply_execution_costs(
            price=raw_exit,
            side="BUY" if side == "SHORT" else "SELL",
            asset_class=market,
            quantity=qty,
        )
        exit_price = float(ex_costs["fill_price"])
        exit_fee = float(ex_costs["fee_usd"])
        exit_slip = float(ex_costs["slippage_usd"])
        gross = (fill_entry - exit_price) * qty if side == "SHORT" else (exit_price - fill_entry) * qty
        net_pnl = round(gross - entry_fee - exit_fee, 4)

    realized_r = round(net_pnl / initial_risk_usd, 4) if initial_risk_usd > 0.0 else 0.0
    mfe_r, mae_r, bars_held = compute_trade_excursions(
        entry_price=fill_entry,
        initial_stop_loss=sl,
        side=side,
        candles=candles[entry_idx + 1 : exit_idx + 1],
        trigger_timestamp=exit_ts,
    )
    stop_dist_pct = abs(fill_entry - sl) / fill_entry if fill_entry > 0.0 else 0.0

    rec = {
        "sleeve": sleeve,
        "symbol": symbol,
        "market": market,
        "side": side,
        "regime": regime_diag,
        "regime_binary": regime_binary,
        "entry_ts": entry_ts,
        "exit_ts": exit_ts,
        "raw_entry": round(raw_entry, 6),
        "fill_entry": round(fill_entry, 6),
        "sl": round(sl, 6),
        "tp": round(tp, 6),
        "exit_price": round(exit_price, 6),
        "stop_dist_pct": round(stop_dist_pct, 6),
        "qty": qty,
        "realized_pnl": round(net_pnl, 4),
        "realized_r": realized_r,
        "mfe_r": mfe_r,
        "mae_r": mae_r,
        "bars_held": bars_held,
        "exit_reason": raw_exit_reason,
        "diag_reason": diag_reason,
        "breakeven_armed": be_armed,
        "settled": settled,
    }
    return rec, exit_idx


def replay_single_symbol_sleeves(
    *,
    market: Literal["US", "CRYPTO"],
    universe: dict[str, list[dict[str, Any]]],
    bench_lookup: list[tuple[str, bool, str, dict[str, Any]]],
    window_start_iso: str,
) -> dict[str, list[dict[str, Any]]]:
    """Replay EMA_PULLBACK, EMA_PULLBACK_SHORT (V0 + LIVE_PROXY), LAB_CRYPTO_MR_4H, LAB_BEAR_BREAKDOWN."""
    results: dict[str, list[dict[str, Any]]] = {
        "EMA_PULLBACK": [],
        "EMA_PULLBACK_SHORT_V0": [],
        "EMA_PULLBACK_SHORT_LIVE_PROXY": [],
        "LAB_CRYPTO_MR_4H": [],
        "LAB_BEAR_BREAKDOWN": [],
    }
    core_hold = 72.0 if market == "CRYPTO" else 168.0
    bd_hold = 36.0 if market == "CRYPTO" else 96.0

    for sym, candles in sorted(universe.items()):
        if len(candles) < 70:
            continue

        # Precompute regime index per bar
        bar_regimes: list[tuple[bool, str, str]] = []
        ptr = 0
        for bar in candles:
            ts = str(bar.get("timestamp") or "")
            ptr, allow_longs, diag_reg, info = lookup_causal_regime(ts, bench_lookup, ptr)
            bar_regimes.append((allow_longs, diag_reg, str(info.get("regime") or "BEAR")))

        # 1. EMA_PULLBACK (LONG, V0_BASELINE)
        t = 55
        while t < len(candles) - 2:
            ts = str(candles[t].get("timestamp") or "")
            if ts < window_start_iso:
                t += 1
                continue
            allow_longs, diag_reg, bin_reg = bar_regimes[t]
            if not allow_longs:
                t += 1
                continue
            plan = evaluate_ema_pullback(sym, market, candles[max(0, t - 199) : t + 1])
            if plan is None:
                t += 1
                continue
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            fill = find_realistic_entry_fill(
                signal_idx=t,
                side="LONG",
                entry_low=float(plan["entry_low"]),
                entry_high=float(plan["entry_high"]),
                stop_loss=sl,
                candles=candles,
            )
            if fill is None:
                t += 1
                continue
            entry_idx, raw_entry = fill
            rec, exit_idx = simulate_position(
                sleeve="EMA_PULLBACK",
                symbol=sym,
                market=market,
                side="LONG",
                regime_diag=diag_reg,
                regime_binary=bin_reg,
                entry_idx=entry_idx,
                raw_entry=raw_entry,
                sl=sl,
                tp=tp,
                candles=candles,
                breakeven_r_multiple=1.0,
                max_hold_hours=core_hold,
                risk_pct=0.01,
            )
            if rec is not None and rec["settled"]:
                results["EMA_PULLBACK"].append(rec)
            t = max(t + 1, exit_idx + 1)

        # 2a. EMA_PULLBACK_SHORT (V0_BASELINE realistic fill)
        t = 55
        while t < len(candles) - 2:
            ts = str(candles[t].get("timestamp") or "")
            if ts < window_start_iso:
                t += 1
                continue
            allow_longs, diag_reg, bin_reg = bar_regimes[t]
            if allow_longs:
                t += 1
                continue
            plan = evaluate_ema_pullback_short(sym, market, candles[max(0, t - 199) : t + 1])
            if plan is None:
                t += 1
                continue
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            fill = find_realistic_entry_fill(
                signal_idx=t,
                side="SHORT",
                entry_low=float(plan["entry_low"]),
                entry_high=float(plan["entry_high"]),
                stop_loss=sl,
                candles=candles,
            )
            if fill is None:
                t += 1
                continue
            entry_idx, raw_entry = fill
            rec, exit_idx = simulate_position(
                sleeve="EMA_PULLBACK_SHORT_V0",
                symbol=sym,
                market=market,
                side="SHORT",
                regime_diag=diag_reg,
                regime_binary=bin_reg,
                entry_idx=entry_idx,
                raw_entry=raw_entry,
                sl=sl,
                tp=tp,
                candles=candles,
                breakeven_r_multiple=1.0,
                max_hold_hours=core_hold,
                risk_pct=0.005,
            )
            if rec is not None and rec["settled"]:
                results["EMA_PULLBACK_SHORT_V0"].append(rec)
            t = max(t + 1, exit_idx + 1)

        # 2b. EMA_PULLBACK_SHORT (LIVE_V081_PROXY: immediate fill at trigger_price if gap != INVALIDATED_GAP)
        t = 55
        while t < len(candles) - 2:
            ts = str(candles[t].get("timestamp") or "")
            if ts < window_start_iso:
                t += 1
                continue
            allow_longs, diag_reg, bin_reg = bar_regimes[t]
            if allow_longs:
                t += 1
                continue
            plan = evaluate_ema_pullback_short(sym, market, candles[max(0, t - 199) : t + 1])
            if plan is None:
                t += 1
                continue
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            close_t = float(candles[t]["close"])
            atr_val = float((plan.get("indicators") or {}).get("atr14") or 0.0) or None
            gap_res = evaluate_gap_guardrail(
                planned_entry=float(plan["entry_low"]),
                stop_loss=sl,
                target_price=tp,
                live_price=close_t,
                market=market,
                atr=atr_val,
                prev_close=close_t,
                side="SHORT",
            )
            if gap_res.status == "INVALIDATED_GAP":
                t += 1
                continue
            # Live shadow_ledger.py:124 fills immediately at trigger_price (entry_low) on bar t
            raw_entry = float(plan["trigger_price"])
            rec, exit_idx = simulate_position(
                sleeve="EMA_PULLBACK_SHORT_LIVE_PROXY",
                symbol=sym,
                market=market,
                side="SHORT",
                regime_diag=diag_reg,
                regime_binary=bin_reg,
                entry_idx=t,
                raw_entry=raw_entry,
                sl=sl,
                tp=tp,
                candles=candles,
                breakeven_r_multiple=1.0,
                max_hold_hours=core_hold,
                risk_pct=0.005,
            )
            if rec is not None and rec["settled"]:
                rec["gap_status"] = gap_res.status
                results["EMA_PULLBACK_SHORT_LIVE_PROXY"].append(rec)
            t = max(t + 1, exit_idx + 1)

        # 3. LAB_CRYPTO_MR_4H (Crypto 4H only, all regimes)
        if market == "CRYPTO":
            t = 55
            while t < len(candles) - 2:
                ts = str(candles[t].get("timestamp") or "")
                if ts < window_start_iso:
                    t += 1
                    continue
                _, diag_reg, bin_reg = bar_regimes[t]
                plan = evaluate_lab_crypto_mr_4h(sym, "CRYPTO", candles[max(0, t - 199) : t + 1])
                if plan is None:
                    t += 1
                    continue
                side_mr: Literal["LONG", "SHORT"] = "SHORT" if plan["side"] == "SHORT" else "LONG"
                sl = float(plan["stop_loss"])
                tp = float(plan["target_price"])
                next_open = float(candles[t + 1]["open"])
                if (side_mr == "LONG" and next_open <= sl) or (side_mr == "SHORT" and next_open >= sl):
                    t += 1
                    continue
                rec, exit_idx = simulate_position(
                    sleeve="LAB_CRYPTO_MR_4H",
                    symbol=sym,
                    market="CRYPTO",
                    side=side_mr,
                    regime_diag=diag_reg,
                    regime_binary=bin_reg,
                    entry_idx=t + 1,
                    raw_entry=next_open,
                    sl=sl,
                    tp=tp,
                    candles=candles,
                    breakeven_r_multiple=None,
                    max_hold_hours=24.0,
                    risk_pct=0.005,
                )
                if rec is not None and rec["settled"]:
                    results["LAB_CRYPTO_MR_4H"].append(rec)
                t = max(t + 1, exit_idx + 1)

        # 4. LAB_BEAR_BREAKDOWN (US 1D & Crypto 4H, BEAR only)
        t = 60
        while t < len(candles) - 2:
            ts = str(candles[t].get("timestamp") or "")
            if ts < window_start_iso:
                t += 1
                continue
            allow_longs, diag_reg, bin_reg = bar_regimes[t]
            if allow_longs:
                t += 1
                continue
            plan = evaluate_lab_bear_breakdown(sym, market, candles[max(0, t - 199) : t + 1], regime="BEAR")
            if plan is None:
                t += 1
                continue
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            next_open = float(candles[t + 1]["open"])
            if next_open >= sl:
                t += 1
                continue
            rec, exit_idx = simulate_position(
                sleeve="LAB_BEAR_BREAKDOWN",
                symbol=sym,
                market=market,
                side="SHORT",
                regime_diag=diag_reg,
                regime_binary=bin_reg,
                entry_idx=t + 1,
                raw_entry=next_open,
                sl=sl,
                tp=tp,
                candles=candles,
                breakeven_r_multiple=None,
                max_hold_hours=bd_hold,
                risk_pct=0.005,
            )
            if rec is not None and rec["settled"]:
                results["LAB_BEAR_BREAKDOWN"].append(rec)
            t = max(t + 1, exit_idx + 1)

    return results


def replay_lab_near_miss(
    *,
    market: Literal["US", "CRYPTO"],
    universe: dict[str, list[dict[str, Any]]],
    bench_lookup: list[tuple[str, bool, str, dict[str, Any]]],
    window_start_iso: str,
) -> list[dict[str, Any]]:
    """Synchronized cross-sectional replay of LAB_NEAR_MISS (top 2 per bar)."""
    # Build timestamp -> index map per symbol
    ts_to_idx: dict[str, dict[str, int]] = {}
    all_ts_set: set[str] = set()
    for sym, candles in universe.items():
        m: dict[str, int] = {}
        for i, c in enumerate(candles):
            ts = str(c.get("timestamp") or "")
            m[ts] = i
            if ts >= window_start_iso:
                all_ts_set.add(ts)
        ts_to_idx[sym] = m

    sorted_ts = sorted(all_ts_set)
    # Track busy_until_ts per symbol so max 1 open per symbol
    busy_until: dict[str, str] = {}
    trades: list[dict[str, Any]] = []
    nm_hold = 24.0 if market == "CRYPTO" else 72.0
    ptr = 0

    for ts in sorted_ts:
        ptr, allow_longs, diag_reg, info = lookup_causal_regime(ts, bench_lookup, ptr)
        bin_reg = str(info.get("regime") or "BEAR")

        # Build causal slice universe at timestamp ts
        slice_uni: dict[str, list[dict[str, Any]]] = {}
        for sym, candles in universe.items():
            idx = ts_to_idx[sym].get(ts)
            if idx is None or idx < 55 or idx >= len(candles) - 2:
                continue
            if sym in busy_until and ts <= busy_until[sym]:
                continue
            slice_uni[sym] = candles[max(0, idx - 199) : idx + 1]

        if not slice_uni:
            continue

        radar = compute_proximity_candidates(
            slice_uni,
            market,
            regime_aligned=allow_longs,
            enable_bear_short_playbook=True,
        )
        plans = evaluate_lab_near_miss(
            radar,
            slice_uni,
            market=market,
            regime=bin_reg,
            limit=2,
        )
        for plan in plans:
            sym = str(plan["symbol"])
            idx = ts_to_idx[sym][ts]
            candles = universe[sym]
            side_nm: Literal["LONG", "SHORT"] = "SHORT" if plan["side"] == "SHORT" else "LONG"
            sl = float(plan["stop_loss"])
            tp = float(plan["target_price"])
            next_open = float(candles[idx + 1]["open"])
            if (side_nm == "LONG" and next_open <= sl) or (side_nm == "SHORT" and next_open >= sl):
                continue
            rec, exit_idx = simulate_position(
                sleeve="LAB_NEAR_MISS",
                symbol=sym,
                market=market,
                side=side_nm,
                regime_diag=diag_reg,
                regime_binary=bin_reg,
                entry_idx=idx + 1,
                raw_entry=next_open,
                sl=sl,
                tp=tp,
                candles=candles,
                breakeven_r_multiple=None,
                max_hold_hours=nm_hold,
                risk_pct=0.005,
            )
            if rec is not None and rec["settled"]:
                rec["failed_soft_gate"] = plan.get("failed_soft_gate")
                trades.append(rec)
                busy_until[sym] = str(candles[exit_idx].get("timestamp") or ts)

    return trades


def compute_metrics(trades: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {
            "trades": 0,
            "wins": 0,
            "losses": 0,
            "be": 0,
            "wr_excl_be_pct": 0.0,
            "pf": 0.0,
            "net_r": 0.0,
            "exp_r": 0.0,
            "avg_mfe_r": 0.0,
            "avg_mae_r": 0.0,
            "max_dd_r": 0.0,
            "worst_sl_cluster": 0,
            "worst_sl_cluster_ts": "",
            "low_conf": True,
        }

    wins = [t for t in trades if float(t["realized_r"]) > 0.05]
    be = [t for t in trades if -0.05 <= float(t["realized_r"]) <= 0.05]
    losses = [t for t in trades if float(t["realized_r"]) < -0.05]

    denom_wl = len(wins) + len(losses)
    wr_excl_be = round((len(wins) / denom_wl) * 100.0, 2) if denom_wl > 0 else 0.0

    pos_r = sum(float(t["realized_r"]) for t in trades if float(t["realized_r"]) > 0.0)
    neg_r = abs(sum(float(t["realized_r"]) for t in trades if float(t["realized_r"]) < 0.0))
    pf = round(pos_r / neg_r, 3) if neg_r > 0.0 else (round(pos_r, 3) if pos_r > 0.0 else 0.0)

    net_r = round(sum(float(t["realized_r"]) for t in trades), 3)
    exp_r = round(net_r / n, 4)
    avg_mfe = round(sum(float(t["mfe_r"]) for t in trades) / n, 3)
    avg_mae = round(sum(float(t["mae_r"]) for t in trades) / n, 3)

    # MaxDD in R ordered by exit_ts
    ordered = sorted(trades, key=lambda x: (str(x.get("exit_ts") or ""), str(x.get("symbol") or "")))
    cum_r = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    for t in ordered:
        cum_r += float(t["realized_r"])
        if cum_r > peak_r:
            peak_r = cum_r
        dd = peak_r - cum_r
        if dd > max_dd_r:
            max_dd_r = dd

    # Worst simultaneous SL cluster (same exit bar timestamp for true SL losses)
    sl_counts: Counter[str] = Counter()
    for t in trades:
        if t.get("diag_reason") == "SL":
            key = str(t.get("exit_ts") or "")[:19]
            if key:
                sl_counts[key] += 1
    if sl_counts:
        worst_ts, worst_cnt = sl_counts.most_common(1)[0]
    else:
        worst_ts, worst_cnt = "", 0

    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "be": len(be),
        "wr_excl_be_pct": wr_excl_be,
        "pf": pf,
        "net_r": net_r,
        "exp_r": exp_r,
        "avg_mfe_r": avg_mfe,
        "avg_mae_r": avg_mae,
        "max_dd_r": round(max_dd_r, 3),
        "worst_sl_cluster": worst_cnt,
        "worst_sl_cluster_ts": worst_ts,
        "low_conf": n < 30,
    }


def run_dime_fee_stress_test(us_long_trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Simulate Dime! $1.18 round-trip commission ($0.55 + $0.04 VAT per leg) on US Long trades."""
    scenarios = [
        ("BASELINE_0_FEE", 0.0, 0.0),
        ("DIME_USD_1000", 1000.0, 1.18),
        ("DIME_USD_500", 500.0, 1.18),
        ("DIME_USD_184", 184.0, 1.18),
    ]
    n = len(us_long_trades)
    gross_exp_r = round(sum(float(t["realized_r"]) for t in us_long_trades) / n, 4) if n > 0 else 0.0

    rows: list[dict[str, Any]] = []
    for label, pos_usd, rt_fee in scenarios:
        net_rs: list[float] = []
        fee_rs: list[float] = []
        for t in us_long_trades:
            gross_r = float(t["realized_r"])
            stop_pct = float(t["stop_dist_pct"])
            if rt_fee > 0.0 and pos_usd > 0.0 and stop_pct > 0.0:
                risk_usd = pos_usd * stop_pct
                f_r = rt_fee / risk_usd
            else:
                f_r = 0.0
            fee_rs.append(f_r)
            net_rs.append(gross_r - f_r)

        pos_sum = sum(r for r in net_rs if r > 0.0)
        neg_sum = abs(sum(r for r in net_rs if r < 0.0))
        net_pf = round(pos_sum / neg_sum, 3) if neg_sum > 0.0 else (round(pos_sum, 3) if pos_sum > 0.0 else 0.0)
        avg_fee_r = round(sum(fee_rs) / n, 4) if n > 0 else 0.0
        fee_pct = round((rt_fee / pos_usd) * 100.0, 3) if pos_usd > 0.0 else 0.0
        net_exp_r = round(sum(net_rs) / n, 4) if n > 0 else 0.0
        net_tot_r = round(sum(net_rs), 3)

        rows.append(
            {
                "scenario": label,
                "position_usd": pos_usd,
                "rt_fee_usd": rt_fee,
                "trades": n,
                "gross_exp_r": gross_exp_r,
                "avg_fee_drag_r": avg_fee_r,
                "fee_drag_pct": fee_pct,
                "net_pf": net_pf,
                "net_exp_r": net_exp_r,
                "net_total_r": net_tot_r,
            }
        )
    return rows


def print_metrics_table(title: str, rows: list[tuple[str, dict[str, Any]]]) -> None:
    print(f"\n=== {title} ===")
    hdr = (
        f"{'Group':<34} | {'N':>4} | {'W/L/BE':>11} | {'WR(xBE)':>7} | {'PF':>6} | "
        f"{'NetR':>8} | {'ExpR':>7} | {'MFE':>5} | {'MAE':>5} | {'MaxDD':>6} | {'SLClust':>7}"
    )
    print(hdr)
    print("-" * len(hdr))
    for label, m in rows:
        flag = "*" if m["low_conf"] else " "
        wlb = f"{m['wins']}/{m['losses']}/{m['be']}"
        print(
            f"{label:<34} | {m['trades']:>3}{flag} | {wlb:>11} | {m['wr_excl_be_pct']:>6.1f}% | "
            f"{m['pf']:>6.3f} | {m['net_r']:>+8.2f} | {m['exp_r']:>+7.3f} | "
            f"{m['avg_mfe_r']:>5.2f} | {m['avg_mae_r']:>5.2f} | {m['max_dd_r']:>6.2f} | {m['worst_sl_cluster']:>7}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo v0.8.1 Read-Only Replay & Parity Audit")
    parser.add_argument("--refresh-cache", action="store_true")
    args = parser.parse_args()

    data = load_or_fetch_data(refresh=args.refresh_cache)
    us_all: dict[str, list[dict[str, Any]]] = data["us_1d"]
    crypto_4h: dict[str, list[dict[str, Any]]] = data["crypto_4h"]
    btc_1d: list[dict[str, Any]] = data["btc_1d"]
    spy_1d: list[dict[str, Any]] = us_all.get("SPY", [])
    cnc_1d: list[dict[str, Any]] = us_all.get("CNC", [])

    # Step 1: Verify CNC Dec 12-19, 2026 daily candles
    print("\n=== CNC DEC 2026 DAILY CANDLES (BE AUDIT) ===")
    for bar in cnc_1d[-10:]:
        print(
            f"  {bar['timestamp']} | O={bar['open']:.2f} H={bar['high']:.2f} "
            f"L={bar['low']:.2f} C={bar['close']:.2f}"
        )

    us_uni = {k: v for k, v in us_all.items() if k in DEFAULT_US_WATCHLIST}
    us_bench_lookup = build_benchmark_regime_lookup("US", spy_1d)
    crypto_bench_lookup = build_benchmark_regime_lookup("CRYPTO", btc_1d)

    window_start_iso = "2025-12-19T00:00:00+00:00"
    q4_start_iso = "2026-10-01T00:00:00+00:00"

    # Benchmark BEAR dates in Q4 2026
    spy_bear_dates = [ts[:10] for ts, allow, _, _ in us_bench_lookup if ts >= q4_start_iso and not allow]
    btc_bear_dates = [ts[:10] for ts, allow, _, _ in crypto_bench_lookup if ts >= q4_start_iso and not allow]
    print(f"\n[REGIME] SPY Q4 2026 BEAR days: {len(spy_bear_dates)} (first={spy_bear_dates[0] if spy_bear_dates else 'NONE'}, last={spy_bear_dates[-1] if spy_bear_dates else 'NONE'})")
    print(f"[REGIME] BTC Q4 2026 BEAR days: {len(btc_bear_dates)} (first={btc_bear_dates[0] if btc_bear_dates else 'NONE'}, last={btc_bear_dates[-1] if btc_bear_dates else 'NONE'})")

    us_res = replay_single_symbol_sleeves(
        market="US",
        universe=us_uni,
        bench_lookup=us_bench_lookup,
        window_start_iso=window_start_iso,
    )
    crypto_res = replay_single_symbol_sleeves(
        market="CRYPTO",
        universe=crypto_4h,
        bench_lookup=crypto_bench_lookup,
        window_start_iso=window_start_iso,
    )
    us_nm = replay_lab_near_miss(
        market="US",
        universe=us_uni,
        bench_lookup=us_bench_lookup,
        window_start_iso=window_start_iso,
    )
    crypto_nm = replay_lab_near_miss(
        market="CRYPTO",
        universe=crypto_4h,
        bench_lookup=crypto_bench_lookup,
        window_start_iso=window_start_iso,
    )

    all_sleeves: dict[str, list[dict[str, Any]]] = {
        "EMA_PULLBACK": us_res["EMA_PULLBACK"] + crypto_res["EMA_PULLBACK"],
        "EMA_PULLBACK_SHORT_V0": us_res["EMA_PULLBACK_SHORT_V0"] + crypto_res["EMA_PULLBACK_SHORT_V0"],
        "EMA_PULLBACK_SHORT_LIVE_PROXY": us_res["EMA_PULLBACK_SHORT_LIVE_PROXY"] + crypto_res["EMA_PULLBACK_SHORT_LIVE_PROXY"],
        "LAB_CRYPTO_MR_4H": crypto_res["LAB_CRYPTO_MR_4H"],
        "LAB_BEAR_BREAKDOWN": us_res["LAB_BEAR_BREAKDOWN"] + crypto_res["LAB_BEAR_BREAKDOWN"],
        "LAB_NEAR_MISS": us_nm + crypto_nm,
    }

    # Summary by sleeve (12M)
    sleeve_rows = [(name, compute_metrics(tr)) for name, tr in all_sleeves.items()]
    print_metrics_table("12M REPLAY BY SLEEVE (2025-12-19 to 2026-12-19, * = n < 30)", sleeve_rows)

    # Breakdown by sleeve x market
    mkt_rows: list[tuple[str, dict[str, Any]]] = []
    for name, tr in all_sleeves.items():
        for mkt in ("US", "CRYPTO"):
            sub = [t for t in tr if t["market"] == mkt]
            if sub or (name != "LAB_CRYPTO_MR_4H" or mkt == "CRYPTO"):
                mkt_rows.append((f"{name} [{mkt}]", compute_metrics(sub)))
    print_metrics_table("12M REPLAY BY SLEEVE x MARKET", mkt_rows)

    # Breakdown by sleeve x regime
    reg_rows: list[tuple[str, dict[str, Any]]] = []
    for name, tr in all_sleeves.items():
        for reg in ("BULL", "SIDEWAY", "BEAR"):
            sub = [t for t in tr if t["regime"] == reg]
            if sub:
                reg_rows.append((f"{name} [{reg}]", compute_metrics(sub)))
    print_metrics_table("12M REPLAY BY SLEEVE x DIAGNOSTIC REGIME", reg_rows)

    # Isolated Q4 2026 window
    q4_rows: list[tuple[str, dict[str, Any]]] = []
    for name, tr in all_sleeves.items():
        sub = [t for t in tr if str(t["entry_ts"]) >= q4_start_iso]
        q4_rows.append((f"{name} [Q4-2026]", compute_metrics(sub)))
    print_metrics_table("ISOLATED Q4 2026 WINDOW (2026-10-01 to 2026-12-19)", q4_rows)

    # US Long Dime! Fee Stress Test
    dime_rows = run_dime_fee_stress_test(us_res["EMA_PULLBACK"])
    print("\n=== US LONG-ONLY DIME! SMALL-ACCOUNT FEE STRESS TEST ($1.18 RT) ===")
    dhdr = (
        f"{'Scenario':<16} | {'Pos($)':>7} | {'Fee($)':>6} | {'N':>4} | {'GrossExpR':>9} | "
        f"{'FeeDragR':>8} | {'FeeDrag%':>8} | {'NetPF':>6} | {'NetExpR':>8} | {'NetTotR':>8}"
    )
    print(dhdr)
    print("-" * len(dhdr))
    for r in dime_rows:
        print(
            f"{r['scenario']:<16} | {r['position_usd']:>7.0f} | {r['rt_fee_usd']:>6.2f} | "
            f"{r['trades']:>4} | {r['gross_exp_r']:>+9.4f} | {r['avg_fee_drag_r']:>8.4f} | "
            f"{r['fee_drag_pct']:>7.3f}% | {r['net_pf']:>6.3f} | {r['net_exp_r']:>+8.4f} | {r['net_total_r']:>+8.2f}"
        )

    out_payload = {
        "window_start": window_start_iso,
        "q4_start": q4_start_iso,
        "us_symbols_loaded": sorted(us_uni.keys()),
        "crypto_symbols_loaded": sorted(crypto_4h.keys()),
        "cnc_recent_bars": cnc_1d[-10:],
        "spy_q4_bear_days": len(spy_bear_dates),
        "btc_q4_bear_days": len(btc_bear_dates),
        "by_sleeve_12m": {k: v for k, v in sleeve_rows},
        "by_sleeve_market_12m": {k: v for k, v in mkt_rows},
        "by_sleeve_regime_12m": {k: v for k, v in reg_rows},
        "by_sleeve_q4_2026": {k: v for k, v in q4_rows},
        "dime_fee_stress_test": dime_rows,
    }
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(out_payload, indent=2), encoding="utf-8")
    print(f"\n[DONE] Saved full audit results to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
