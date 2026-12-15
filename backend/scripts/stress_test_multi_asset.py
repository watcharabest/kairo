from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Literal

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.position_sizer import (  # noqa: E402
    apply_execution_costs,
    calculate_position_size,
)
from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.engine.rules.ema_pullback import (  # noqa: E402
    compute_atr,
    compute_ema,
    evaluate_ema_pullback,
    evaluate_ema_pullback_short,
)
from scripts.calibrate_long_entry import compute_adx  # noqa: E402
from scripts.walk_forward_backtest import (  # noqa: E402
    AblationVariant,
    _compute_group_metrics,
    _compute_portfolio_equity_stats,
    _download_yfinance_candles,
    build_diagnostic_report,
    find_realistic_entry_fill,
    simulate_trade_with_variant,
)

DEFAULT_US_SYMBOLS: tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "META",
    "AMD",
    "SPY",
    "QQQ",
    "IWM",
    "JPM",
    "XOM",
    "CAT",
    "KO",
)

DEFAULT_CRYPTO_SYMBOLS: tuple[str, ...] = (
    "BTC-USD",
    "ETH-USD",
    "SOL-USD",
    "BNB-USD",
    "XRP-USD",
    "AVAX-USD",
)

StressVariantId = Literal[
    "V0_BASELINE",
    "V1_H1_A3",
    "V2_H1_A3_TPFIX",
    "V3_DONCHIAN_A3",
    "V3_DONCHIAN_A4",
    "V4_COIL_BO_A3",
    "V4_COIL_BO_A4",
]

STRESS_VARIANTS: tuple[tuple[StressVariantId, AblationVariant], ...] = (
    ("V0_BASELINE", "A0_BASELINE"),
    ("V1_H1_A3", "A3_PARTIAL_1R"),
    ("V2_H1_A3_TPFIX", "A3_PARTIAL_1R"),
    ("V3_DONCHIAN_A3", "A3_PARTIAL_1R"),
    ("V3_DONCHIAN_A4", "A4_TRAIL_1R"),
    ("V4_COIL_BO_A3", "A3_PARTIAL_1R"),
    ("V4_COIL_BO_A4", "A4_TRAIL_1R"),
)


def _evaluate_long_variant(
    *,
    stress_id: StressVariantId,
    sym: str,
    market: str,
    t: int,
    candles: list[dict[str, Any]],
) -> tuple[int, float, float, float] | None:
    """Return (entry_idx, raw_entry, sl, tp) for a LONG stress-test variant, or None."""
    history = candles[: t + 1]
    if len(history) < 55 or t + 1 >= len(candles) - 1:
        return None

    closes = [float(c["close"]) for c in history]
    highs = [float(c["high"]) for c in history]
    lows = [float(c["low"]) for c in history]
    close = closes[-1]
    decimals = 4 if close < 10.0 else 2

    if stress_id == "V0_BASELINE":
        plan = evaluate_ema_pullback(sym, market, history)
        if plan is None:
            return None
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
            return None
        return fill[0], fill[1], sl, tp

    ema20_s = compute_ema(closes, 20)
    ema50_s = compute_ema(closes, 50)
    atr14 = compute_atr(history, 14)
    if not ema20_s or not ema50_s or atr14 is None or atr14 <= 0.0:
        return None
    ema20 = ema20_s[-1]
    ema50 = ema50_s[-1]
    ema50_rising = len(ema50_s) >= 11 and ema50 > ema50_s[-11]

    if stress_id in ("V1_H1_A3", "V2_H1_A3_TPFIX"):
        plan = evaluate_ema_pullback(sym, market, history)
        if plan is None:
            return None
        spread_atr = (ema20 - ema50) / atr14
        adx14 = compute_adx(history, 14)
        if spread_atr < 0.75 or adx14 is None or adx14 < 18.0 or not ema50_rising:
            return None
        sl = float(plan["stop_loss"])
        fill = find_realistic_entry_fill(
            signal_idx=t,
            side="LONG",
            entry_low=float(plan["entry_low"]),
            entry_high=float(plan["entry_high"]),
            stop_loss=sl,
            candles=candles,
        )
        if fill is None:
            return None
        entry_idx, raw_entry = fill
        if raw_entry <= sl:
            return None
        tp = (
            round(raw_entry + 2.5 * (raw_entry - sl), decimals)
            if stress_id == "V2_H1_A3_TPFIX"
            else float(plan["target_price"])
        )
        return entry_idx, raw_entry, sl, tp

    if stress_id in ("V3_DONCHIAN_A3", "V3_DONCHIAN_A4"):
        if not (close > ema20 > ema50) or not ema50_rising:
            return None
        adx14 = compute_adx(history, 14)
        if adx14 is None or adx14 < 18.0:
            return None
        if len(highs) < 21 or close <= max(highs[-21:-1]):
            return None
        next_open = float(candles[t + 1]["open"])
        if next_open <= 0.0 or next_open > close + 1.0 * atr14:
            return None
        sl = round(next_open - 2.0 * atr14, decimals)
        if next_open <= sl:
            return None
        tp = round(next_open + 2.5 * (next_open - sl), decimals)
        return t + 1, next_open, sl, tp

    # V4_COIL_BO_A3 / V4_COIL_BO_A4
    if not (close > ema20 > ema50) or not ema50_rising:
        return None
    if len(highs) < 6 or len(lows) < 6:
        return None
    prior_high = max(highs[-6:-1])
    prior_low = min(lows[-6:-1])
    if (prior_high - prior_low) > 2.5 * atr14:
        return None
    sig_open = float(candles[t]["open"])
    if close <= prior_high or close <= sig_open:
        return None
    next_open = float(candles[t + 1]["open"])
    if next_open <= 0.0 or next_open > close + 1.0 * atr14:
        return None
    sl = round(min(min(lows[-6:]), next_open - 1.5 * atr14), decimals)
    if next_open <= sl:
        return None
    tp = round(next_open + 2.5 * (next_open - sl), decimals)
    return t + 1, next_open, sl, tp


def run_stress_variant(
    *,
    stress_id: StressVariantId,
    exit_variant: AblationVariant,
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    train_days: int = 180,
    test_days: int = 90,
    starting_equity: float = 10_000.0,
) -> dict[str, Any]:
    all_trades: list[dict[str, Any]] = []
    active_symbols = 0

    for sym, candles in candles_by_symbol.items():
        if len(candles) < train_days + 30:
            continue
        active_symbols += 1
        market = "CRYPTO" if ("-USD" in sym or sym.endswith("USDT")) else "US"
        sym_equity = float(starting_equity)
        start_idx = max(95, train_days)

        while start_idx < len(candles) - 5:
            end_idx = min(len(candles), start_idx + test_days)
            t = start_idx
            while t < end_idx - 1:
                history = candles[: t + 1]
                regime_info = evaluate_macro_regime(market, history)
                allow_longs = bool(regime_info.get("allow_longs"))

                if allow_longs:
                    side: Literal["LONG", "SHORT"] = "LONG"
                    risk_pct = 0.01
                    res = _evaluate_long_variant(
                        stress_id=stress_id,
                        sym=sym,
                        market=market,
                        t=t,
                        candles=candles,
                    )
                    if res is None:
                        t += 1
                        continue
                    entry_idx, raw_entry, sl, tp = res
                else:
                    side = "SHORT"
                    risk_pct = 0.005
                    plan = evaluate_ema_pullback_short(sym, market, history)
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

                sizing = calculate_position_size(
                    equity=sym_equity,
                    entry_price=raw_entry,
                    stop_loss=sl,
                    risk_pct=risk_pct,
                    max_position_pct=0.20,
                    asset_class=market,
                )
                qty = float(sizing["quantity"])
                if qty <= 0.0:
                    t += 1
                    continue

                entry_costs = apply_execution_costs(
                    price=raw_entry,
                    side="BUY" if side == "LONG" else "SELL",
                    asset_class=market,
                    quantity=qty,
                )
                trade_rec, exit_idx = simulate_trade_with_variant(
                    symbol=sym,
                    market=market,
                    side=side,
                    window=0,
                    entry_idx=entry_idx,
                    raw_entry=raw_entry,
                    fill_entry=float(entry_costs["fill_price"]),
                    entry_fee=float(entry_costs["fee_usd"]),
                    entry_slip=float(entry_costs["slippage_usd"]),
                    sl=sl,
                    tp=tp,
                    qty=qty,
                    candles=candles,
                    variant=exit_variant,
                )
                sym_equity += float(trade_rec["realized_pnl"])
                all_trades.append(trade_rec)
                t = exit_idx + 1

            start_idx = end_idx

    diag = build_diagnostic_report(all_trades, unsettled_dropped_trades=0)
    _, net_ret_pct, max_dd_pct = _compute_portfolio_equity_stats(
        all_trades,
        num_symbols=active_symbols,
        starting_equity=starting_equity,
    )
    overall = diag["overall_summary"]
    by_side = diag["by_side"]
    ts_row = next(
        (r for r in diag["by_exit_reason"] if r["exit_reason"] == "TIME_STOP"),
        {"pct_of_total": 0.0},
    )
    by_market = {
        mkt: _compute_group_metrics([tr for tr in all_trades if tr.get("market") == mkt])
        for mkt in ("US", "CRYPTO")
    }

    return {
        "variant": stress_id,
        "exit_rule": exit_variant,
        "trades": overall["total_trades"],
        "long_trades": by_side["LONG"]["trades"],
        "short_trades": by_side["SHORT"]["trades"],
        "long_pf": by_side["LONG"]["profit_factor"],
        "short_pf": by_side["SHORT"]["profit_factor"],
        "overall_pf": overall["profit_factor_net"],
        "expectancy_r": overall["expectancy_r"],
        "long_exp_r": by_side["LONG"]["expectancy_r"],
        "short_exp_r": by_side["SHORT"]["expectancy_r"],
        "max_drawdown_pct": max_dd_pct,
        "net_return_pct": net_ret_pct,
        "time_stop_pct": ts_row["pct_of_total"],
        "by_market": by_market,
        "by_symbol": diag["by_symbol"],
    }


def _load_or_fetch_universe(
    *,
    symbols: list[str],
    years: int,
    cache_path: Path,
    refresh_cache: bool,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    if cache_path.exists() and not refresh_cache:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        candles_by_sym = {
            s: cached[s] for s in symbols if s in cached and len(cached[s]) >= 210
        }
        failed = [s for s in symbols if s not in candles_by_sym]
        return candles_by_sym, failed

    candles_by_sym: dict[str, list[dict[str, Any]]] = {}
    failed: list[str] = []
    for sym in symbols:
        rows = _download_yfinance_candles(sym, years)
        if len(rows) < 210:
            failed.append(sym)
        else:
            candles_by_sym[sym] = rows

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(candles_by_sym), encoding="utf-8")
    return candles_by_sym, failed


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo Task 11.3 Multi-Asset Stress Test")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument(
        "--cache-json",
        default=str(Path(__file__).resolve().parent / "output" / "ohlcv_cache_18_2y.json"),
    )
    parser.add_argument(
        "--output-json",
        default=str(Path(__file__).resolve().parent / "output" / "stress_test_18_v051.json"),
    )
    args = parser.parse_args()

    all_symbols = list(DEFAULT_US_SYMBOLS) + list(DEFAULT_CRYPTO_SYMBOLS)
    candles_by_sym, failed = _load_or_fetch_universe(
        symbols=all_symbols,
        years=args.years,
        cache_path=Path(args.cache_json),
        refresh_cache=args.refresh_cache,
    )
    us_loaded = [s for s in DEFAULT_US_SYMBOLS if s in candles_by_sym]
    crypto_loaded = [s for s in DEFAULT_CRYPTO_SYMBOLS if s in candles_by_sym]

    print(f"\nLoaded Universe ({len(candles_by_sym)}/{len(all_symbols)} symbols, {args.years}Y daily):")
    print(f"  US ({len(us_loaded)}): {', '.join(us_loaded)}")
    print(f"  CRYPTO ({len(crypto_loaded)}): {', '.join(crypto_loaded)}")
    if failed:
        print(f"  Excluded/Failed ({len(failed)}): {', '.join(failed)}")

    results: list[dict[str, Any]] = []
    for stress_id, exit_var in STRESS_VARIANTS:
        results.append(
            run_stress_variant(
                stress_id=stress_id,
                exit_variant=exit_var,
                candles_by_symbol=candles_by_sym,
            )
        )

    print("\n=== TASK 11.3: MULTI-ASSET STRESS TEST (OOS WALK-FORWARD) ===")
    hdr = (
        f"{'Variant':<16} | {'Trd (L/S)':>11} | {'L_PF':>5} | {'S_PF':>5} | "
        f"{'AllPF':>5} | {'Exp(R)':>7} | {'L_Exp':>6} | {'S_Exp':>6} | "
        f"{'MaxDD%':>6} | {'NetRet%':>7} | {'TS%':>5}"
    )
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        ls = f"{r['trades']} ({r['long_trades']}/{r['short_trades']})"
        print(
            f"{r['variant']:<16} | {ls:>11} | {r['long_pf']:>5.3f} | {r['short_pf']:>5.3f} | "
            f"{r['overall_pf']:>5.3f} | {r['expectancy_r']:>+7.3f} | {r['long_exp_r']:>+6.3f} | "
            f"{r['short_exp_r']:>+6.3f} | {r['max_drawdown_pct']:>5.2f}% | "
            f"{r['net_return_pct']:>+6.2f}% | {r['time_stop_pct']:>4.1f}%"
        )

    winner = max(results, key=lambda x: (x["overall_pf"], x["expectancy_r"]))
    print(f"\n=== WINNING CANDIDATE: {winner['variant']} (Overall PF {winner['overall_pf']:.3f}, Exp {winner['expectancy_r']:+.3f}R) ===")
    print("Asset-Class Breakdown:")
    for mkt in ("US", "CRYPTO"):
        m = winner["by_market"][mkt]
        print(
            f"  {mkt:<6}: Trades={m['trades']:>3} | WR={m['win_rate_pct']:>5.1f}% | "
            f"PF={m['profit_factor']:>5.3f} | Exp={m['expectancy_r']:>+6.3f}R | NetPnL=${m['net_pnl_usd']:>+8.2f}"
        )

    sym_rows = sorted(
        winner["by_symbol"].items(),
        key=lambda kv: (kv[1]["net_pnl_usd"], kv[1]["profit_factor"]),
        reverse=True,
    )
    print("Top 3 Best Symbols:")
    for sym, m in sym_rows[:3]:
        print(
            f"  {sym:<8}: Trades={m['trades']:>2} | PF={m['profit_factor']:>5.3f} | "
            f"Exp={m['expectancy_r']:>+6.3f}R | NetPnL=${m['net_pnl_usd']:>+8.2f}"
        )
    print("Top 3 Worst Symbols:")
    for sym, m in sym_rows[-3:]:
        print(
            f"  {sym:<8}: Trades={m['trades']:>2} | PF={m['profit_factor']:>5.3f} | "
            f"Exp={m['expectancy_r']:>+6.3f}R | NetPnL=${m['net_pnl_usd']:>+8.2f}"
        )

    out_path = Path(args.output_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "us_symbols": us_loaded,
                "crypto_symbols": crypto_loaded,
                "failed_symbols": failed,
                "results": results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved stress-test JSON to {out_path}")


if __name__ == "__main__":
    main()
