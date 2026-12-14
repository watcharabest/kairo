from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

CLOSE_EVENT_TYPES = frozenset({"CLOSE_TP", "CLOSE_SL", "CLOSE_MANUAL"})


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


__all__ = [
    "CLOSE_EVENT_TYPES",
    "PortfolioMetrics",
    "compute_portfolio_metrics",
    "evaluate_kill_switch",
    "extract_open_trades",
]
