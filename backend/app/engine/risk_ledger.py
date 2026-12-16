from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

CLOSE_EVENT_TYPES = frozenset({"CLOSE_TP", "CLOSE_SL", "CLOSE_MANUAL", "CLOSE_TIME_STOP"})


class PortfolioMetrics(BaseModel):
    """Deterministic portfolio equity, drawdown, and streak telemetry."""

    starting_equity: float
    current_equity: float
    peak_equity: float
    realized_pnl: float
    drawdown_pct: float = Field(ge=0.0)
    consecutive_losses: int = Field(ge=0)
    total_closed_trades: int = Field(ge=0)
    open_positions_count: int = Field(ge=0)
    win_rate: float = Field(ge=0.0, le=1.0)


def _sort_events_chronological(
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    indexed = list(enumerate(events))
    indexed.sort(key=lambda pair: (str(pair[1].get("created_at") or ""), pair[0]))
    return [item for _, item in indexed]


def extract_open_trades(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return currently open paper trades (have OPEN and no CLOSE_* event yet)."""
    ordered = _sort_events_chronological(events)
    open_by_id: dict[str, dict[str, Any]] = {}
    for ev in ordered:
        trade_id = str(ev.get("trade_id") or "").strip()
        if not trade_id:
            continue
        ev_type = str(ev.get("event_type") or "").upper().strip()
        if ev_type == "OPEN":
            open_by_id[trade_id] = dict(ev)
        elif ev_type in CLOSE_EVENT_TYPES:
            open_by_id.pop(trade_id, None)
    return list(open_by_id.values())


def compute_portfolio_metrics(
    events: list[dict[str, Any]],
    starting_equity: float = 10000.0,
) -> PortfolioMetrics:
    """Compute portfolio equity, peak drawdown, win rate, and trailing loss streak.

    Walks append-only ledger events in chronological order (`created_at` asc).
    """
    ordered = _sort_events_chronological(events)

    equity = float(starting_equity)
    peak_equity = equity
    total_realized_pnl = 0.0
    consecutive_losses = 0
    total_closed_trades = 0
    winning_trades = 0
    open_trade_ids: set[str] = set()

    for ev in ordered:
        trade_id = str(ev.get("trade_id") or "").strip()
        ev_type = str(ev.get("event_type") or "").upper().strip()

        if ev_type == "OPEN":
            if trade_id:
                open_trade_ids.add(trade_id)
        elif ev_type in CLOSE_EVENT_TYPES:
            if trade_id:
                open_trade_ids.discard(trade_id)
            raw_pnl = ev.get("realized_pnl")
            pnl = float(raw_pnl) if raw_pnl is not None else 0.0
            equity += pnl
            total_realized_pnl += pnl
            if equity > peak_equity:
                peak_equity = equity

            total_closed_trades += 1
            if pnl < 0.0:
                consecutive_losses += 1
            else:
                consecutive_losses = 0
                if pnl > 0.0:
                    winning_trades += 1

    drawdown_pct = (
        max(0.0, (peak_equity - equity) / peak_equity)
        if peak_equity > 0.0
        else 0.0
    )
    win_rate = (
        winning_trades / total_closed_trades
        if total_closed_trades > 0
        else 0.0
    )

    return PortfolioMetrics(
        starting_equity=round(float(starting_equity), 2),
        current_equity=round(equity, 2),
        peak_equity=round(peak_equity, 2),
        realized_pnl=round(total_realized_pnl, 2),
        drawdown_pct=round(drawdown_pct, 6),
        consecutive_losses=consecutive_losses,
        total_closed_trades=total_closed_trades,
        open_positions_count=len(open_trade_ids),
        win_rate=round(win_rate, 4),
    )


def evaluate_kill_switch(
    metrics: PortfolioMetrics,
    max_drawdown_pct: float = 0.05,
    max_consecutive_losses: int = 3,
) -> tuple[bool, str | None]:
    """Evaluate hard portfolio kill-switch thresholds against current metrics."""
    if metrics.drawdown_pct >= max_drawdown_pct:
        return (
            True,
            (
                f"Max drawdown breached: {metrics.drawdown_pct * 100:.2f}% "
                f">= {max_drawdown_pct * 100:.2f}%"
            ),
        )
    if metrics.consecutive_losses >= max_consecutive_losses:
        return (
            True,
            (
                f"Max consecutive losses reached: {metrics.consecutive_losses} "
                f">= {max_consecutive_losses}"
            ),
        )
    return False, None


class StrategyEdgeMetrics(BaseModel):
    """Per-strategy performance & cost-adjusted edge telemetry."""

    strategy_name: str
    total_trades: int = Field(default=0, ge=0)
    winning_trades: int = Field(default=0, ge=0)
    losing_trades: int = Field(default=0, ge=0)
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    profit_factor: float = Field(default=0.0, ge=0.0)
    expectancy_usd: float = 0.0
    total_pnl_usd: float = 0.0
    total_fees_usd: float = Field(default=0.0, ge=0.0)
    total_slippage_usd: float = Field(default=0.0, ge=0.0)
    avg_r_multiple: float = 0.0


class EdgeMetricsSummary(BaseModel):
    """Aggregate strategy edge & portfolio drawdown summary."""

    execution_mode: str = "PAPER"
    total_closed_trades: int = Field(default=0, ge=0)
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    profit_factor: float = Field(default=0.0, ge=0.0)
    expectancy_usd: float = 0.0
    total_pnl_usd: float = 0.0
    total_fees_usd: float = Field(default=0.0, ge=0.0)
    total_slippage_usd: float = Field(default=0.0, ge=0.0)
    avg_r_multiple: float = 0.0
    max_drawdown_pct: float = Field(default=0.0, ge=0.0)
    strategies: list[StrategyEdgeMetrics] = Field(default_factory=list)


def _normalize_strategy_name(raw: Any) -> str:
    text = str(raw or "").upper().strip()
    if text.startswith("LAB_"):
        return text
    if "SHORT" in text:
        return "EMA_PULLBACK_SHORT"
    if "SQUEEZE" in text:
        return "VOLATILITY_SQUEEZE"
    return "EMA_PULLBACK"


def _compute_profit_factor(gross_profit: float, gross_loss: float) -> float:
    if gross_loss > 0.0:
        return round(gross_profit / gross_loss, 4)
    if gross_profit > 0.0:
        return 99.99
    return 0.0


def compute_strategy_edge_metrics(
    events: list[dict[str, Any]],
    starting_equity: float = 10000.0,
    execution_mode: str = "PAPER",
) -> EdgeMetricsSummary:
    """Compute per-strategy and overall cost-adjusted edge metrics from ledger events."""
    ordered = _sort_events_chronological(events)
    open_by_id: dict[str, dict[str, Any]] = {}

    buckets: dict[str, list[dict[str, float]]] = {
        "EMA_PULLBACK": [],
        "EMA_PULLBACK_SHORT": [],
        "VOLATILITY_SQUEEZE": [],
    }

    equity = float(starting_equity)
    peak_equity = equity
    max_drawdown_pct = 0.0

    for ev in ordered:
        trade_id = str(ev.get("trade_id") or "").strip()
        ev_type = str(ev.get("event_type") or "").upper().strip()
        if ev_type == "OPEN":
            if trade_id:
                open_by_id[trade_id] = ev
            continue
        if ev_type not in CLOSE_EVENT_TYPES:
            continue

        open_ev = open_by_id.pop(trade_id, {}) if trade_id else {}
        strat = _normalize_strategy_name(
            ev.get("strategy_name") or open_ev.get("strategy_name")
        )
        if strat not in buckets:
            buckets[strat] = []

        pnl = float(ev.get("realized_pnl") or 0.0)
        entry_fee = float(
            ev.get("entry_fee_usd")
            if ev.get("entry_fee_usd") is not None
            else (open_ev.get("entry_fee_usd") or 0.0)
        )
        exit_fee = float(ev.get("exit_fee_usd") or 0.0)
        fees = max(0.0, entry_fee + exit_fee)

        close_slip = float(ev.get("slippage_usd") or 0.0)
        open_slip = float(open_ev.get("slippage_usd") or 0.0)
        slippage = max(0.0, close_slip if close_slip > 0.0 else open_slip)

        r_mult = ev.get("realized_r")
        if r_mult is None:
            entry_p = float(open_ev.get("price") or 0.0)
            init_sl = float(
                ev.get("initial_stop_loss")
                or open_ev.get("initial_stop_loss")
                or open_ev.get("stop_loss")
                or 0.0
            )
            qty = float(ev.get("quantity") or open_ev.get("quantity") or 0.0)
            ev_side = str(ev.get("side") or open_ev.get("side") or "LONG").upper().strip()
            risk_usd = (
                (init_sl - entry_p) * qty
                if ev_side in ("SHORT", "SELL")
                else (entry_p - init_sl) * qty
            )
            r_val = pnl / risk_usd if risk_usd > 0.0 else 0.0
        else:
            r_val = float(r_mult)

        buckets[strat].append(
            {
                "pnl": pnl,
                "fees": fees,
                "slippage": slippage,
                "r": r_val,
            }
        )

        equity += pnl
        if equity > peak_equity:
            peak_equity = equity
        if peak_equity > 0.0:
            dd = max(0.0, (peak_equity - equity) / peak_equity)
            if dd > max_drawdown_pct:
                max_drawdown_pct = dd

    strategy_rows: list[StrategyEdgeMetrics] = []
    all_trades: list[dict[str, float]] = []

    base_order = ["EMA_PULLBACK", "EMA_PULLBACK_SHORT", "VOLATILITY_SQUEEZE"]
    extra_strats = sorted(k for k in buckets.keys() if k not in base_order)
    for strat_name in base_order + extra_strats:
        trades = buckets.get(strat_name, [])
        all_trades.extend(trades)
        n = len(trades)
        if n == 0:
            strategy_rows.append(StrategyEdgeMetrics(strategy_name=strat_name))
            continue

        wins = sum(1 for t in trades if t["pnl"] > 0.0)
        losses = sum(1 for t in trades if t["pnl"] < 0.0)
        gross_profit = sum(t["pnl"] for t in trades if t["pnl"] > 0.0)
        gross_loss = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0.0))
        total_pnl = sum(t["pnl"] for t in trades)
        total_fees = sum(t["fees"] for t in trades)
        total_slip = sum(t["slippage"] for t in trades)
        avg_r = sum(t["r"] for t in trades) / n

        strategy_rows.append(
            StrategyEdgeMetrics(
                strategy_name=strat_name,
                total_trades=n,
                winning_trades=wins,
                losing_trades=losses,
                win_rate=round(wins / n, 4),
                profit_factor=_compute_profit_factor(gross_profit, gross_loss),
                expectancy_usd=round(total_pnl / n, 4),
                total_pnl_usd=round(total_pnl, 4),
                total_fees_usd=round(total_fees, 4),
                total_slippage_usd=round(total_slip, 4),
                avg_r_multiple=round(avg_r, 4),
            )
        )

    total_n = len(all_trades)
    if total_n == 0:
        return EdgeMetricsSummary(
            execution_mode=execution_mode,
            max_drawdown_pct=0.0,
            strategies=strategy_rows,
        )

    total_wins = sum(1 for t in all_trades if t["pnl"] > 0.0)
    total_gp = sum(t["pnl"] for t in all_trades if t["pnl"] > 0.0)
    total_gl = abs(sum(t["pnl"] for t in all_trades if t["pnl"] < 0.0))
    overall_pnl = sum(t["pnl"] for t in all_trades)
    overall_fees = sum(t["fees"] for t in all_trades)
    overall_slip = sum(t["slippage"] for t in all_trades)
    overall_r = sum(t["r"] for t in all_trades) / total_n

    return EdgeMetricsSummary(
        execution_mode=execution_mode,
        total_closed_trades=total_n,
        win_rate=round(total_wins / total_n, 4),
        profit_factor=_compute_profit_factor(total_gp, total_gl),
        expectancy_usd=round(overall_pnl / total_n, 4),
        total_pnl_usd=round(overall_pnl, 4),
        total_fees_usd=round(overall_fees, 4),
        total_slippage_usd=round(overall_slip, 4),
        avg_r_multiple=round(overall_r, 4),
        max_drawdown_pct=round(max_drawdown_pct, 6),
        strategies=strategy_rows,
    )


__all__ = [
    "CLOSE_EVENT_TYPES",
    "EdgeMetricsSummary",
    "PortfolioMetrics",
    "StrategyEdgeMetrics",
    "compute_portfolio_metrics",
    "compute_strategy_edge_metrics",
    "evaluate_kill_switch",
    "extract_open_trades",
]
