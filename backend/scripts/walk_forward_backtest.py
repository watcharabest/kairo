from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import pandas as pd
import yfinance as yf

# Ensure backend/ is on sys.path when executed as a standalone script
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.engine.position_sizer import apply_execution_costs, calculate_position_size  # noqa: E402
from app.engine.regime_gate import evaluate_macro_regime  # noqa: E402
from app.engine.rules.ema_pullback import (  # noqa: E402
    evaluate_ema_pullback,
    evaluate_ema_pullback_short,
)
from app.services.settlement import evaluate_position_settlement  # noqa: E402


def _generate_synthetic_candles(symbol: str, total_bars: int = 560) -> list[dict[str, Any]]:
    """Deterministic multi-regime synthetic OHLCV generator for offline testing."""
    candles: list[dict[str, Any]] = []
    price = 100.0 if not symbol.endswith("USD") else 30000.0
    for i in range(total_bars):
        phase = (i // 140) % 4
        if phase == 0:
            drift = 0.004 if (i % 7) not in (4, 5) else -0.005
        elif phase == 1:
            drift = -0.004 if (i % 7) not in (4, 5) else 0.005
        elif phase == 2:
            drift = 0.0035 if (i % 6) != 4 else -0.0045
        else:
            drift = -0.0035 if (i % 6) != 4 else 0.0045

        open_p = price
        close_p = max(5.0, open_p * (1.0 + drift))
        high_p = max(open_p, close_p) * 1.012
        low_p = min(open_p, close_p) * 0.988
        candles.append(
            {
                "timestamp": f"2025-01-01T00:00:00+00:00#{i}",
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
                "volume": 1_500_000.0,
            }
        )
        price = close_p
    return candles


def _download_yfinance_candles(symbol: str, years: int) -> list[dict[str, Any]]:
    df = yf.download(
        tickers=symbol,
        period=f"{max(1, years)}y",
        interval="1d",
        auto_adjust=True,
        progress=False,
    )
    if df is None or getattr(df, "empty", True):
        return []
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [col[0] for col in df.columns]
    rows: list[dict[str, Any]] = []
    for idx, rec in df.iterrows():
        try:
            o = float(rec["Open"])
            h = float(rec["High"])
            l = float(rec["Low"])
            c = float(rec["Close"])
            v = float(rec.get("Volume", 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if c <= 0.0 or h <= 0.0 or l <= 0.0:
            continue
        rows.append(
            {
                "timestamp": str(idx),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": max(0.0, v),
            }
        )
    return rows


def run_walk_forward_backtest(
    *,
    symbols: list[str],
    years: int = 2,
    train_days: int = 180,
    test_days: int = 90,
    starting_equity: float = 10_000.0,
    synthetic: bool = False,
) -> dict[str, Any]:
    """Run strictly out-of-sample rolling walk-forward backtest across symbols."""
    all_trades: list[dict[str, Any]] = []
    windows_summary: list[dict[str, Any]] = []
    equity = float(starting_equity)
    peak_equity = equity
    max_drawdown_pct = 0.0

    for raw_sym in symbols:
        sym = raw_sym.strip().upper()
        if not sym:
            continue
        market = "CRYPTO" if ("-USD" in sym or sym.endswith("USDT")) else "US"
        candles = (
            _generate_synthetic_candles(sym, total_bars=max(420, years * 252))
            if synthetic
            else _download_yfinance_candles(sym, years)
        )
        if len(candles) < train_days + 30:
            continue

        start_idx = max(95, train_days)
        win_idx = 0
        while start_idx < len(candles) - 5:
            end_idx = min(len(candles), start_idx + test_days)
            win_trades: list[dict[str, Any]] = []
            t = start_idx
            while t < end_idx - 1:
                history = candles[: t + 1]
                regime_info = evaluate_macro_regime(market, history)
                allow_longs = bool(regime_info.get("allow_longs"))

                if allow_longs:
                    plan = evaluate_ema_pullback(sym, market, history)
                    side = "LONG"
                    risk_pct = 0.01
                else:
                    plan = evaluate_ema_pullback_short(sym, market, history)
                    side = "SHORT"
                    risk_pct = 0.005

                if plan is None:
                    t += 1
                    continue

                raw_entry = float(plan["entry_high"] if side == "LONG" else plan["entry_low"])
                sl = float(plan["stop_loss"])
                tp = float(plan["target_price"])
                sizing = calculate_position_size(
                    equity=equity,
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
                fill_entry = float(entry_costs["fill_price"])
                entry_fee = float(entry_costs["fee_usd"])

                future_bars = candles[t + 1 : min(len(candles), t + 30)]
                decision = evaluate_position_settlement(
                    entry_price=fill_entry,
                    stop_loss=sl,
                    target_price=tp,
                    quantity=qty,
                    candles=future_bars,
                    asset_class=market,
                    initial_stop_loss=sl,
                    entry_fee_usd=entry_fee,
                    apply_costs=True,
                    side=side,  # type: ignore[arg-type]
                )
                if decision.should_settle and decision.realized_pnl is not None:
                    pnl = float(decision.realized_pnl)
                    r_mult = float(decision.realized_r or 0.0)
                    equity += pnl
                    peak_equity = max(peak_equity, equity)
                    dd = ((peak_equity - equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
                    max_drawdown_pct = max(max_drawdown_pct, dd)

                    trade_rec = {
                        "symbol": sym,
                        "market": market,
                        "side": side,
                        "window": win_idx,
                        "exit_reason": decision.exit_reason,
                        "realized_pnl": round(pnl, 2),
                        "realized_r": round(r_mult, 3),
                    }
                    win_trades.append(trade_rec)
                    all_trades.append(trade_rec)
                    t += 5
                else:
                    t += 1

            windows_summary.append(
                {
                    "symbol": sym,
                    "window": win_idx,
                    "trades": len(win_trades),
                    "net_pnl": round(sum(tr["realized_pnl"] for tr in win_trades), 2),
                }
            )
            win_idx += 1
            start_idx = end_idx

    total = len(all_trades)
    wins = [t for t in all_trades if t["realized_pnl"] > 0]
    losses = [t for t in all_trades if t["realized_pnl"] <= 0]
    gross_profit = sum(t["realized_pnl"] for t in wins)
    gross_loss = abs(sum(t["realized_pnl"] for t in losses))
    profit_factor = round(gross_profit / gross_loss, 3) if gross_loss > 0 else (round(gross_profit, 3) if gross_profit > 0 else 0.0)
    win_rate = round((len(wins) / total) * 100.0, 2) if total > 0 else 0.0
    expectancy_r = round(sum(t["realized_r"] for t in all_trades) / total, 3) if total > 0 else 0.0
    net_return_pct = round(((equity - starting_equity) / starting_equity) * 100.0, 2)

    return {
        "symbols": [s.strip().upper() for s in symbols if s.strip()],
        "years": years,
        "train_days": train_days,
        "test_days": test_days,
        "total_trades": total,
        "long_trades": sum(1 for t in all_trades if t["side"] == "LONG"),
        "short_trades": sum(1 for t in all_trades if t["side"] == "SHORT"),
        "win_rate_pct": win_rate,
        "profit_factor": profit_factor,
        "expectancy_r": expectancy_r,
        "max_drawdown_pct": round(max_drawdown_pct, 2),
        "net_return_pct": net_return_pct,
        "ending_equity": round(equity, 2),
        "windows": windows_summary,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Kairo Walk-Forward Out-of-Sample Backtester")
    parser.add_argument("--symbols", default="SPY,QQQ,NVDA,AAPL,MSFT,BTC-USD,ETH-USD")
    parser.add_argument("--years", type=int, default=2)
    parser.add_argument("--train-days", type=int, default=180)
    parser.add_argument("--test-days", type=int, default=90)
    parser.add_argument("--output-json", default="")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    report = run_walk_forward_backtest(
        symbols=symbols,
        years=args.years,
        train_days=args.train_days,
        test_days=args.test_days,
        synthetic=args.synthetic,
    )

    print("=== Kairo Walk-Forward Backtest (Out-of-Sample) ===")
    print(f"Symbols:        {', '.join(report['symbols'])}")
    print(f"Total Trades:   {report['total_trades']} (LONG={report['long_trades']}, SHORT={report['short_trades']})")
    print(f"Win Rate:       {report['win_rate_pct']:.2f}%")
    print(f"Profit Factor:  {report['profit_factor']:.3f}")
    print(f"Expectancy (R): {report['expectancy_r']:+.3f}R")
    print(f"Max Drawdown:   {report['max_drawdown_pct']:.2f}%")
    print(f"Net Return:     {report['net_return_pct']:+.2f}% (Ending Equity: ${report['ending_equity']:.2f})")

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Saved JSON report to {out_path}")


if __name__ == "__main__":
    main()
