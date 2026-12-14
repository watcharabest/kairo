from __future__ import annotations

from typing import Any, Callable, Literal

from app.engine.gap_guardrail import evaluate_gap_guardrail
from app.engine.regime_gate import evaluate_macro_regime
from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import compute_atr, evaluate_ema_pullback
from app.engine.skill_registry import StrategySkill


def run_backtest(
    symbol: str,
    market: Literal["US", "CRYPTO"],
    candles: list[dict[str, Any]],
    benchmark_candles: list[dict[str, Any]] | None = None,
    initial_capital: float = 10_000.0,
    risk_per_trade_pct: float = 0.01,
    fee_bps: float = 10.0,
    max_hold_bars: int = 20,
    strategy_skill: StrategySkill | None = None,
    strategy_fn: Callable[[str, str, list[dict[str, Any]]], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Strict zero-look-ahead bar-by-bar backtester for Phase-2 rule strategies.

    Execution invariants:
      - At bar t, signal evaluation sees ONLY candles[:t+1] and benchmark bars
        with timestamp <= candles[t]["timestamp"].
      - Entry fill and exit checks occur strictly on bar t+1 onward.
      - Gap guardrail: evaluates open[t+1] using the asset-class aware, ATR-normalized
        gap guardrail (distinguishing normal US overnight opens from shock gaps while
        enforcing minimum effective R:R). Non-actionable gaps are skipped and counted.
      - Conservative same-bar tie-breaker: if low <= stop_loss and high >= target_price
        on the same bar, Stop-Loss is assumed to hit first.
    """
    symbol_norm = symbol.upper().strip()
    market_norm: Literal["US", "CRYPTO"] = "CRYPTO" if market.upper().strip() == "CRYPTO" else "US"
    resolved_strategy_id = (
        strategy_skill.metadata.skill_id if strategy_skill is not None else "ema_pullback"
    )

    if not candles or initial_capital <= 0.0:
        return {
            "symbol": symbol_norm,
            "market": market_norm,
            "strategy_id": resolved_strategy_id,
            "total_trades": 0,
            "wins": 0,
            "losses": 0,
            "skipped_gaps": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "total_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "buy_and_hold_return_pct": 0.0,
            "trades": [],
        }

    equity = float(initial_capital)
    peak_equity = equity
    max_drawdown = 0.0
    skipped_gaps = 0
    trades: list[dict[str, Any]] = []

    position: dict[str, Any] | None = None
    pending_signal: dict[str, Any] | None = None
    pending_prev_close: float | None = None
    fee_rate = max(0.0, float(fee_bps)) / 10_000.0
    bench_idx = 0
    bench_len = len(benchmark_candles) if benchmark_candles else 0

    for i, bar in enumerate(candles):
        open_i = float(bar["open"])
        high_i = float(bar["high"])
        low_i = float(bar["low"])
        close_i = float(bar["close"])
        ts_i = str(bar.get("timestamp") or f"bar-{i}")

        # 1. Evaluate pending signal from bar i-1 strictly on bar i (t+1)
        if position is None and pending_signal is not None:
            entry_high = float(pending_signal["entry_high"])
            stop_loss = float(pending_signal["stop_loss"])
            target_price = float(pending_signal["target_price"])
            raw_atr = (pending_signal.get("indicators") or {}).get("atr14")
            atr14 = float(raw_atr) if raw_atr is not None else compute_atr(candles[:i], 14)

            gap_eval = evaluate_gap_guardrail(
                planned_entry=entry_high,
                stop_loss=stop_loss,
                target_price=target_price,
                live_price=open_i,
                market=market_norm,
                atr=atr14,
                prev_close=pending_prev_close,
            )

            if gap_eval.status != "ACTIONABLE":
                skipped_gaps += 1
            else:
                fill_price = open_i
                risk_per_unit = fill_price - stop_loss
                if risk_per_unit > 0.0 and equity > 0.0:
                    risk_budget = equity * max(0.0, float(risk_per_trade_pct))
                    qty = min(risk_budget / risk_per_unit, equity / fill_price)
                    if qty > 0.0:
                        entry_fee = fill_price * qty * fee_rate
                        position = {
                            "entry_bar": i,
                            "entry_timestamp": ts_i,
                            "entry_price": fill_price,
                            "stop_loss": stop_loss,
                            "target_price": target_price,
                            "qty": qty,
                            "entry_fee": entry_fee,
                            "risk_amount": risk_per_unit * qty,
                            "strategy_name": pending_signal["strategy_name"],
                        }
            pending_signal = None
            pending_prev_close = None

        # 2. Check conservative exits on open position (bar t+1 onward)
        if position is not None:
            stop_loss = float(position["stop_loss"])
            target_price = float(position["target_price"])
            bars_held = i - int(position["entry_bar"])

            hit_sl = low_i <= stop_loss
            hit_tp = high_i >= target_price

            exit_price: float | None = None
            exit_reason: str | None = None

            if hit_sl and hit_tp:
                # Conservative tie-breaker: Stop-Loss assumed hit first
                exit_price = stop_loss
                exit_reason = "STOP_LOSS"
            elif hit_sl:
                exit_price = stop_loss
                exit_reason = "STOP_LOSS"
            elif hit_tp:
                exit_price = target_price
                exit_reason = "TARGET"
            elif bars_held >= max_hold_bars:
                exit_price = close_i
                exit_reason = "TIME_EXIT"

            if exit_price is not None and exit_reason is not None:
                qty = float(position["qty"])
                entry_price = float(position["entry_price"])
                entry_fee = float(position["entry_fee"])
                exit_fee = exit_price * qty * fee_rate
                gross_pnl = (exit_price - entry_price) * qty
                net_pnl = gross_pnl - entry_fee - exit_fee
                risk_amount = float(position["risk_amount"])
                r_mult = (net_pnl / risk_amount) if risk_amount > 0.0 else 0.0
                equity += net_pnl

                trades.append(
                    {
                        "entry_bar": position["entry_bar"],
                        "exit_bar": i,
                        "entry_timestamp": position["entry_timestamp"],
                        "exit_timestamp": ts_i,
                        "strategy_name": position["strategy_name"],
                        "entry_price": round(entry_price, 4),
                        "exit_price": round(exit_price, 4),
                        "stop_loss": round(stop_loss, 4),
                        "target_price": round(target_price, 4),
                        "qty": round(qty, 6),
                        "net_pnl": round(net_pnl, 2),
                        "r_multiple": round(r_mult, 3),
                        "exit_reason": exit_reason,
                    }
                )
                position = None

        # 3. Track mark-to-market equity & peak-to-trough max drawdown
        mtm_equity = equity
        if position is not None:
            mtm_equity += (close_i - float(position["entry_price"])) * float(position["qty"]) - float(position["entry_fee"])
        if mtm_equity > peak_equity:
            peak_equity = mtm_equity
        if peak_equity > 0.0:
            dd = (peak_equity - mtm_equity) / peak_equity
            if dd > max_drawdown:
                max_drawdown = dd

        # 4. Evaluate rule signal at bar i close (strictly candles[:i+1])
        if position is None and i >= 54 and i < len(candles) - 1:
            allow_longs = True
            if benchmark_candles is not None:
                while (
                    bench_idx < bench_len
                    and str(benchmark_candles[bench_idx].get("timestamp") or "") <= ts_i
                ):
                    bench_idx += 1
                regime = evaluate_macro_regime(market_norm, benchmark_candles[:bench_idx])
                allow_longs = bool(regime["allow_longs"])

            if allow_longs:
                if strategy_skill is not None:
                    plan = strategy_skill.evaluate(candles[: i + 1], symbol_norm, market_norm)
                elif strategy_fn is not None:
                    plan = strategy_fn(symbol_norm, market_norm, candles[: i + 1])
                else:
                    plan = evaluate_ema_pullback(symbol_norm, market_norm, candles[: i + 1])
                if plan is not None:
                    passed, _reason = validate_trade_plan(plan, min_rr=2.0)
                    if passed:
                        pending_signal = plan
                        pending_prev_close = close_i

    total_trades = len(trades)
    wins = sum(1 for t in trades if float(t["net_pnl"]) > 0.0)
    losses = total_trades - wins
    gross_profit = sum(float(t["net_pnl"]) for t in trades if float(t["net_pnl"]) > 0.0)
    gross_loss = abs(sum(float(t["net_pnl"]) for t in trades if float(t["net_pnl"]) <= 0.0))

    win_rate_pct = round((wins / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
    if gross_loss > 0.0:
        profit_factor = round(gross_profit / gross_loss, 2)
    else:
        profit_factor = round(gross_profit, 2) if gross_profit > 0.0 else 0.0

    expectancy_r = (
        round(sum(float(t["r_multiple"]) for t in trades) / total_trades, 3)
        if total_trades > 0
        else 0.0
    )

    final_equity = equity
    if position is not None:
        last_close = float(candles[-1]["close"])
        final_equity += (last_close - float(position["entry_price"])) * float(position["qty"]) - float(position["entry_fee"])

    total_return_pct = round(((final_equity - initial_capital) / initial_capital) * 100.0, 2)

    first_close = float(candles[0]["close"])
    last_close = float(candles[-1]["close"])
    buy_and_hold_return_pct = (
        round(((last_close - first_close) / first_close) * 100.0, 2)
        if first_close > 0.0
        else 0.0
    )

    return {
        "symbol": symbol_norm,
        "market": market_norm,
        "strategy_id": resolved_strategy_id,
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "skipped_gaps": skipped_gaps,
        "win_rate_pct": win_rate_pct,
        "profit_factor": profit_factor,
        "expectancy_r": expectancy_r,
        "total_return_pct": total_return_pct,
        "max_drawdown_pct": round(max_drawdown * 100.0, 2),
        "buy_and_hold_return_pct": buy_and_hold_return_pct,
        "trades": trades,
    }
