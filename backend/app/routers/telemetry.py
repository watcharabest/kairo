from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.supabase import get_supabase_admin
from app.engine.risk_ledger import (
    EdgeMetricsSummary,
    compute_portfolio_metrics,
    compute_strategy_edge_metrics,
)
from app.engine.telemetry import (
    AgentLiveStatus,
    AgentTelemetryEvent,
    aggregate_live_agent_statuses,
    build_deterministic_replay_sequence,
    extract_telemetry_event_from_log,
)
from app.routers.ledger import fetch_risk_state
from app.services.market_data import fetch_latest_price

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/telemetry", tags=["telemetry"])

QUOTE_SNAPSHOT_SYMBOLS: tuple[str, ...] = ("SPY", "NVDA", "AAPL", "MSFT")


class QuoteSnapshotItem(BaseModel):
    symbol: str
    market: Literal["US", "CRYPTO"] = "US"
    price: float | None = None
    timestamp: str


class AutoSettlementSnapshot(BaseModel):
    last_checked_at: str | None = None
    settled_count: int = 0
    tp_hits: int = 0
    sl_hits: int = 0


class PaperLedgerTelemetry(BaseModel):
    open_positions_count: int = 0
    total_closed_trades: int = 0
    current_equity: float = 10000.0
    realized_pnl: float = 0.0
    drawdown_pct: float = 0.0
    win_rate: float = 0.0
    kill_switch_active: bool = False
    auto_settlement: AutoSettlementSnapshot = Field(
        default_factory=AutoSettlementSnapshot
    )


class NextPatrolMetadata(BaseModel):
    schedule_cron: str = "0 */4 * * *"
    description: str = "Automated US & Crypto 4-hour patrol via GitHub Actions cron"
    next_run_utc: str
    seconds_until_next: int = Field(ge=0)


class LiveTelemetryResponse(BaseModel):
    status: Literal["ok"] = "ok"
    generated_at: str
    latest_run: dict[str, Any] | None = None
    agents: list[AgentLiveStatus]
    macro_regime: dict[str, Any] = Field(default_factory=dict)
    quote_snapshot: list[QuoteSnapshotItem] = Field(default_factory=list)
    paper_ledger: PaperLedgerTelemetry
    next_patrol: NextPatrolMetadata


class ReplayTelemetryResponse(BaseModel):
    status: Literal["ok"] = "ok"
    source: Literal["database", "deterministic_replay"]
    run_id: str
    market: Literal["US", "CRYPTO"]
    started_at: str
    total_events: int = Field(ge=0)
    events: list[AgentTelemetryEvent]


def _compute_next_patrol(now: datetime | None = None) -> NextPatrolMetadata:
    """Compute the next 4-hour UTC patrol window (00:00, 04:00, 08:00, 12:00, 16:00, 20:00 UTC)."""
    ref = now or datetime.now(timezone.utc)
    next_hour_slot = ((ref.hour // 4) + 1) * 4
    if next_hour_slot >= 24:
        nxt = (ref + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        nxt = ref.replace(hour=next_hour_slot, minute=0, second=0, microsecond=0)
    secs = max(0, int((nxt - ref).total_seconds()))
    return NextPatrolMetadata(
        next_run_utc=nxt.isoformat(),
        seconds_until_next=secs,
    )


def _fetch_latest_runs(db: Any, limit: int = 10) -> list[dict[str, Any]]:
    if db is None:
        return []
    try:
        resp = (
            db.table("kairo_bot_runs")
            .select("*")
            .order("started_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [dict(r) for r in (resp.data or [])]
    except Exception as exc:
        logger.warning("Telemetry failed to read kairo_bot_runs: %s", exc)
        return []


def _fetch_logs_for_run(db: Any, run_id: str, limit: int = 200) -> list[dict[str, Any]]:
    if db is None or not run_id:
        return []
    try:
        resp = (
            db.table("kairo_bot_logs")
            .select("*")
            .eq("run_id", run_id)
            .order("created_at", desc=False)
            .limit(limit)
            .execute()
        )
        return [dict(r) for r in (resp.data or [])]
    except Exception as exc:
        logger.warning("Telemetry failed to read kairo_bot_logs for %s: %s", run_id, exc)
        return []


def _fetch_quote_snapshot(include_quotes: bool) -> list[QuoteSnapshotItem]:
    if not include_quotes:
        return []
    now_iso = datetime.now(timezone.utc).isoformat()
    items: list[QuoteSnapshotItem] = []
    for sym in QUOTE_SNAPSHOT_SYMBOLS:
        price = fetch_latest_price(sym, "US", timeout=2.0)
        items.append(
            QuoteSnapshotItem(
                symbol=sym,
                market="US",
                price=price,
                timestamp=now_iso,
            )
        )
    return items


@router.get("/live", response_model=LiveTelemetryResponse)
def get_live_telemetry(
    include_quotes: bool = Query(
        default=True,
        description="Include live US quote snapshot (SPY, NVDA, AAPL, MSFT).",
    ),
) -> LiveTelemetryResponse:
    """Return live 6-agent status, macro regime, US quotes, ledger stats, and next patrol."""
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    db = get_supabase_admin()

    runs = _fetch_latest_runs(db, limit=10)
    latest_run = runs[0] if runs else None

    events: list[AgentTelemetryEvent] = []
    if latest_run is not None:
        raw_logs = _fetch_logs_for_run(db, str(latest_run.get("id") or ""))
        for row in raw_logs:
            parsed = extract_telemetry_event_from_log(row)
            if parsed is not None:
                events.append(parsed)

    agents = aggregate_live_agent_statuses(events)

    # Extract latest US and CRYPTO macro regime snapshots from recent runs
    macro_regime: dict[str, Any] = {"us": None, "crypto": None}
    auto_settlement = AutoSettlementSnapshot()
    for run in runs:
        summary = run.get("summary") if isinstance(run.get("summary"), dict) else {}
        mkt = str(run.get("market") or "").upper()
        if mkt == "US" and macro_regime["us"] is None and summary.get("regime"):
            macro_regime["us"] = summary["regime"]
        elif mkt == "CRYPTO" and macro_regime["crypto"] is None and summary.get("regime"):
            macro_regime["crypto"] = summary["regime"]

        if auto_settlement.last_checked_at is None and isinstance(
            summary.get("settlement"), dict
        ):
            st = summary["settlement"]
            auto_settlement = AutoSettlementSnapshot(
                last_checked_at=st.get("checked_at") or run.get("finished_at"),
                settled_count=int(st.get("settled_count") or 0),
                tp_hits=int(st.get("tp_hits") or 0),
                sl_hits=int(st.get("sl_hits") or 0),
            )

    # Paper ledger metrics
    risk_state = fetch_risk_state(db)
    ledger_events: list[dict[str, Any]] = []
    if db is not None:
        try:
            l_resp = (
                db.table("kairo_paper_ledger")
                .select("*")
                .order("created_at", desc=False)
                .execute()
            )
            ledger_events = [dict(r) for r in (l_resp.data or [])]
        except Exception as exc:
            logger.warning("Telemetry failed to read kairo_paper_ledger: %s", exc)

    metrics = compute_portfolio_metrics(
        ledger_events,
        starting_equity=float(risk_state.get("starting_equity") or 10000.0),
    )
    paper_ledger = PaperLedgerTelemetry(
        open_positions_count=metrics.open_positions_count,
        total_closed_trades=metrics.total_closed_trades,
        current_equity=metrics.current_equity,
        realized_pnl=metrics.realized_pnl,
        drawdown_pct=metrics.drawdown_pct,
        win_rate=metrics.win_rate,
        kill_switch_active=bool(risk_state.get("kill_switch_active")),
        auto_settlement=auto_settlement,
    )

    active_pending_picks = 0
    if db is not None:
        try:
            p_resp = (
                db.table("kairo_trade_picks")
                .select("id")
                .eq("status", "pending")
                .execute()
            )
            active_pending_picks = len(p_resp.data or [])
        except Exception as exc:
            logger.warning("Telemetry failed to count pending picks: %s", exc)

    latest_run_meta: dict[str, Any] | None = None
    if latest_run is not None:
        summary = (
            latest_run.get("summary")
            if isinstance(latest_run.get("summary"), dict)
            else {}
        )
        latest_run_meta = {
            "run_id": str(latest_run.get("id") or ""),
            "market": str(latest_run.get("market") or "US"),
            "status": str(latest_run.get("status") or "completed"),
            "started_at": latest_run.get("started_at"),
            "finished_at": latest_run.get("finished_at"),
            "demo_mode": bool(summary.get("demo_mode", False)),
            "picks_created": int(
                summary.get("picks_created") or summary.get("bear_short_picks") or 0
            ),
            "active_pending_picks": active_pending_picks,
            "scanned": int(summary.get("scanned") or 0),
        }

    return LiveTelemetryResponse(
        status="ok",
        generated_at=now_iso,
        latest_run=latest_run_meta,
        agents=agents,
        macro_regime=macro_regime,
        quote_snapshot=_fetch_quote_snapshot(include_quotes),
        paper_ledger=paper_ledger,
        next_patrol=_compute_next_patrol(now),
    )


@router.get("/replay", response_model=ReplayTelemetryResponse)
def get_telemetry_replay(
    market: Literal["US", "CRYPTO"] | None = Query(
        default=None,
        description="Optional market filter for selecting the latest complete run.",
    ),
) -> ReplayTelemetryResponse:
    """Return ordered 6-agent events from the latest complete multi-stage run (or deterministic replay)."""
    db = get_supabase_admin()
    runs = _fetch_latest_runs(db, limit=15)

    for run in runs:
        run_market = str(run.get("market") or "US").upper()
        if market is not None and run_market != market:
            continue
        run_id = str(run.get("id") or "")
        raw_logs = _fetch_logs_for_run(db, run_id)
        parsed = [
            ev
            for row in raw_logs
            if (ev := extract_telemetry_event_from_log(row)) is not None
        ]
        # Require a multi-stage run (>= 3 distinct agents) so replay animates a real funnel
        distinct_agents = {ev.agent_id for ev in parsed}
        if len(distinct_agents) >= 3:
            resolved_mkt: Literal["US", "CRYPTO"] = (
                "CRYPTO" if run_market == "CRYPTO" else "US"
            )
            return ReplayTelemetryResponse(
                status="ok",
                source="database",
                run_id=run_id,
                market=resolved_mkt,
                started_at=str(run.get("started_at") or parsed[0].timestamp),
                total_events=len(parsed),
                events=parsed,
            )

    fallback_market: Literal["US", "CRYPTO"] = market or "US"
    fallback_events = build_deterministic_replay_sequence(market=fallback_market)
    return ReplayTelemetryResponse(
        status="ok",
        source="deterministic_replay",
        run_id=fallback_events[0].run_id,
        market=fallback_market,
        started_at=fallback_events[0].timestamp,
        total_events=len(fallback_events),
        events=fallback_events,
    )


class EdgeMetricsResponse(EdgeMetricsSummary):
    status: Literal["ok"] = "ok"
    generated_at: str


@router.get("/edge-metrics", response_model=EdgeMetricsResponse)
def get_edge_metrics() -> EdgeMetricsResponse:
    """Return cost-adjusted per-strategy edge analytics from closed paper trades."""
    now_iso = datetime.now(timezone.utc).isoformat()
    db = get_supabase_admin()
    settings = get_settings()
    risk_state = fetch_risk_state(db)
    starting_equity = float(risk_state.get("starting_equity") or 10000.0)

    ledger_events: list[dict[str, Any]] = []
    if db is not None:
        try:
            resp = (
                db.table("kairo_paper_ledger")
                .select("*")
                .order("created_at", desc=False)
                .execute()
            )
            ledger_events = [dict(r) for r in (resp.data or [])]
        except Exception as exc:
            logger.warning("Edge metrics failed to read kairo_paper_ledger: %s", exc)

    summary = compute_strategy_edge_metrics(
        ledger_events,
        starting_equity=starting_equity,
        execution_mode=settings.resolved_execution_mode,
    )
    return EdgeMetricsResponse(
        status="ok",
        generated_at=now_iso,
        **summary.model_dump(),
    )
