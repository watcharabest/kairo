from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.engine.risk_ledger import (
    CLOSE_EVENT_TYPES,
    compute_portfolio_metrics,
    evaluate_kill_switch,
    extract_open_trades,
)
from app.services.audit_ledger import DEFAULT_AUDIT_STREAM, fetch_and_verify_audit_chain
from app.services.settlement import settle_open_paper_trades

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ledger", tags=["ledger"])

DEFAULT_RISK_STATE: dict[str, Any] = {
    "id": 1,
    "starting_equity": 10000.0,
    "max_drawdown_pct": 0.05,
    "max_consecutive_losses": 3,
    "kill_switch_active": False,
    "kill_switch_reason": None,
    "triggered_at": None,
    "updated_at": None,
}


class OpenTradeRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    asset_class: str = Field(min_length=1, max_length=32)
    price: float = Field(gt=0.0)
    quantity: float = Field(gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    target_price: float | None = Field(default=None, gt=0.0)
    pick_id: str | None = None
    note: str | None = Field(default=None, max_length=500)


class SettleTradesRequest(BaseModel):
    market: Literal["US", "CRYPTO"] | None = None


class CloseTradeRequest(BaseModel):
    trade_id: str = Field(min_length=1)
    event_type: Literal["CLOSE_TP", "CLOSE_SL", "CLOSE_MANUAL"]
    exit_price: float = Field(gt=0.0)
    note: str | None = Field(default=None, max_length=500)


class KillSwitchRequest(BaseModel):
    active: bool
    reason: str = Field(default="", max_length=500)


def fetch_risk_state(db: Any) -> dict[str, Any]:
    """Fetch single-row kairo_risk_state (id=1), falling back to safe defaults."""
    if db is None:
        return dict(DEFAULT_RISK_STATE)
    try:
        resp = (
            db.table("kairo_risk_state")
            .select("*")
            .eq("id", 1)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            merged = dict(DEFAULT_RISK_STATE)
            merged.update(rows[0])
            return merged
    except Exception as exc:
        logger.warning("Failed to fetch kairo_risk_state: %s", exc)
    return dict(DEFAULT_RISK_STATE)


def _fetch_all_ledger_events(db: Any) -> list[dict[str, Any]]:
    if db is None:
        return []
    resp = (
        db.table("kairo_paper_ledger")
        .select("*")
        .order("created_at", desc=False)
        .execute()
    )
    return [dict(r) for r in (resp.data or [])]


def _log_kill_switch_event(
    db: Any,
    level: Literal["INFO", "WARN", "ERROR"],
    message: str,
    meta: dict[str, Any] | None = None,
) -> None:
    """Write a kill-switch audit event to kairo_bot_logs if a parent run exists."""
    if db is None:
        return
    try:
        run_resp = (
            db.table("kairo_bot_runs")
            .select("id")
            .order("started_at", desc=True)
            .limit(1)
            .execute()
        )
        runs = run_resp.data or []
        if not runs:
            return
        run_id = runs[0]["id"]
        db.table("kairo_bot_logs").insert(
            {
                "run_id": run_id,
                "level": level,
                "stage": "kill_switch",
                "message": message,
                "meta": meta or {},
            }
        ).execute()
    except Exception as exc:
        logger.warning("Failed to write kill_switch bot log: %s", exc)


@router.get("/summary")
def get_ledger_summary() -> dict[str, object]:
    """Return current risk state, computed portfolio metrics, open trades, and recent events."""
    db = get_supabase_admin()
    risk_state = fetch_risk_state(db)
    all_events = _fetch_all_ledger_events(db)
    starting_equity = float(risk_state.get("starting_equity") or 10000.0)

    metrics = compute_portfolio_metrics(all_events, starting_equity=starting_equity)
    open_trades = extract_open_trades(all_events)
    recent_events = list(reversed(all_events))[:30]

    return {
        "status": "ok",
        "risk_state": risk_state,
        "metrics": metrics.model_dump(),
        "open_trades": open_trades,
        "events": recent_events,
    }


@router.post("/open")
def open_paper_trade(body: OpenTradeRequest) -> dict[str, object]:
    """Append a new OPEN event to kairo_paper_ledger (blocked when Kill Switch is active)."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    risk_state = fetch_risk_state(db)
    if risk_state.get("kill_switch_active"):
        raise HTTPException(
            status_code=409,
            detail="Kill switch is active; new paper trades are blocked.",
        )

    trade_id = str(uuid4())
    event_row: dict[str, Any] = {
        "trade_id": trade_id,
        "pick_id": body.pick_id,
        "symbol": body.symbol.upper().strip(),
        "asset_class": body.asset_class.upper().strip(),
        "event_type": "OPEN",
        "side": "LONG",
        "quantity": float(body.quantity),
        "price": float(body.price),
        "realized_pnl": None,
        "note": body.note,
    }
    if body.stop_loss is not None:
        event_row["stop_loss"] = float(body.stop_loss)
    if body.target_price is not None:
        event_row["target_price"] = float(body.target_price)
    ins = db.table("kairo_paper_ledger").insert(event_row).execute()
    created = dict(ins.data[0]) if ins.data else event_row

    return {
        "status": "ok",
        "trade_id": created.get("trade_id", trade_id),
        "event": created,
    }


@router.post("/close")
def close_paper_trade(body: CloseTradeRequest) -> dict[str, object]:
    """Append a CLOSE_* event, compute realized PnL, and auto-evaluate Kill Switch."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    resp = (
        db.table("kairo_paper_ledger")
        .select("*")
        .eq("trade_id", body.trade_id)
        .order("created_at", desc=False)
        .execute()
    )
    trade_events = [dict(r) for r in (resp.data or [])]
    open_event = next(
        (ev for ev in trade_events if str(ev.get("event_type")).upper() == "OPEN"),
        None,
    )
    if open_event is None:
        raise HTTPException(
            status_code=404,
            detail=f"Open paper trade {body.trade_id} not found.",
        )

    already_closed = any(
        str(ev.get("event_type")).upper() in CLOSE_EVENT_TYPES
        for ev in trade_events
    )
    if already_closed:
        raise HTTPException(
            status_code=400,
            detail=f"Paper trade {body.trade_id} is already closed.",
        )

    entry_price = float(open_event["price"])
    quantity = float(open_event["quantity"])
    realized_pnl = round((float(body.exit_price) - entry_price) * quantity, 4)

    close_row: dict[str, Any] = {
        "trade_id": body.trade_id,
        "pick_id": open_event.get("pick_id"),
        "symbol": open_event["symbol"],
        "asset_class": open_event["asset_class"],
        "event_type": body.event_type,
        "side": "LONG",
        "quantity": quantity,
        "price": float(body.exit_price),
        "realized_pnl": realized_pnl,
        "note": body.note,
    }
    ins = db.table("kairo_paper_ledger").insert(close_row).execute()
    created = dict(ins.data[0]) if ins.data else close_row

    risk_state = fetch_risk_state(db)
    all_events = _fetch_all_ledger_events(db)
    metrics = compute_portfolio_metrics(
        all_events,
        starting_equity=float(risk_state.get("starting_equity") or 10000.0),
    )

    tripped, trip_reason = evaluate_kill_switch(
        metrics,
        max_drawdown_pct=float(risk_state.get("max_drawdown_pct") or 0.05),
        max_consecutive_losses=int(risk_state.get("max_consecutive_losses") or 3),
    )

    if tripped:
        now_iso = datetime.now(timezone.utc).isoformat()
        update_payload = {
            "kill_switch_active": True,
            "kill_switch_reason": trip_reason,
            "triggered_at": now_iso,
            "updated_at": now_iso,
        }
        db.table("kairo_risk_state").update(update_payload).eq("id", 1).execute()
        risk_state.update(update_payload)
        _log_kill_switch_event(
            db,
            "WARN",
            f"KILL SWITCH AUTO-TRIGGERED: {trip_reason}",
            {"trade_id": body.trade_id, "metrics": metrics.model_dump()},
        )

    return {
        "status": "ok",
        "event": created,
        "metrics": metrics.model_dump(),
        "kill_switch_triggered": tripped,
        "risk_state": risk_state,
    }


@router.post("/kill-switch")
def set_kill_switch(body: KillSwitchRequest) -> dict[str, object]:
    """Manually engage or unlock/reset the portfolio Kill Switch."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    now_iso = datetime.now(timezone.utc).isoformat()
    clean_reason = body.reason.strip()
    if body.active:
        resolved_reason = clean_reason or "Manual emergency kill switch engaged."
        update_payload = {
            "kill_switch_active": True,
            "kill_switch_reason": resolved_reason,
            "triggered_at": now_iso,
            "updated_at": now_iso,
        }
    else:
        resolved_reason = clean_reason or "Manual unlock by operator."
        update_payload = {
            "kill_switch_active": False,
            "kill_switch_reason": None,
            "triggered_at": None,
            "updated_at": now_iso,
        }

    db.table("kairo_risk_state").update(update_payload).eq("id", 1).execute()
    updated_state = fetch_risk_state(db)
    updated_state.update(update_payload)

    _log_kill_switch_event(
        db,
        "WARN" if body.active else "INFO",
        (
            f"KILL SWITCH ENGAGED (manual): {resolved_reason}"
            if body.active
            else f"Kill switch unlocked (manual): {resolved_reason}"
        ),
        {"active": body.active, "reason": resolved_reason},
    )

    return {
        "status": "ok",
        "risk_state": updated_state,
    }


def _verify_settle_secret(
    x_cron_secret: str | None = Header(default=None, alias="X-CRON-SECRET"),
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.cron_secret and x_cron_secret != settings.cron_secret:
        raise HTTPException(status_code=401, detail="Invalid X-Cron-Secret")


@router.post("/settle", dependencies=[Depends(_verify_settle_secret)])
def trigger_paper_settlement(
    body: SettleTradesRequest | None = None,
) -> dict[str, object]:
    """Manually trigger idempotent SL/TP auto-settlement for all OPEN paper trades."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    req = body or SettleTradesRequest()
    summary = settle_open_paper_trades(db, market=req.market)
    return {
        "status": "ok",
        **summary.model_dump(),
    }


@router.get("/audit-chain")
def get_audit_chain(
    stream_key: str = Query(default=DEFAULT_AUDIT_STREAM, min_length=1, max_length=64),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, object]:
    """Return append-only hash-chained audit ledger entries and integrity verification."""
    db = get_supabase_admin()
    return {
        "status": "ok",
        **fetch_and_verify_audit_chain(db, stream_key=stream_key, limit=limit),
    }
