from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.engine.sniper_watch import evaluate_pick_live_status
from app.services.line_client import dispatch_pick_line_alert
from app.services.market_data import (
    DEFAULT_PRICE_CACHE_TTL_SECONDS,
    fetch_latest_prices_batch,
)

router = APIRouter(prefix="/api/picks", tags=["picks"])

_PHASE3_OPTIONAL_FIELDS = (
    "catalyst_report",
    "gap_status",
    "gap_pct",
    "live_price_at_check",
    "effective_rr",
    "meta_prob",
    "meta_tier",
)


def _build_calculation_trace(row: dict[str, Any]) -> dict[str, Any]:
    """Build a null-safe 5-stage Glass-Box calculation trace from stored row fields."""
    report = row.get("catalyst_report")
    stored = (
        report.get("calculation_trace")
        if isinstance(report, dict) and isinstance(report.get("calculation_trace"), dict)
        else {}
    )
    stored_tech = stored.get("technical") if isinstance(stored.get("technical"), dict) else {}
    stored_gap = stored.get("gap") if isinstance(stored.get("gap"), dict) else {}
    stored_meta = stored.get("meta") if isinstance(stored.get("meta"), dict) else {}

    return {
        "regime": stored.get("regime"),
        "technical": {
            "strategy_name": row.get("strategy_name"),
            "indicators": stored_tech.get("indicators") or {},
            "entry_low": row.get("entry_low"),
            "entry_high": row.get("entry_high"),
            "stop_loss": row.get("stop_loss"),
            "target_price": row.get("target_price"),
            "planned_rr": row.get("rr_ratio"),
            "win_prob": row.get("win_prob"),
        },
        "gap": {
            "planned_entry": stored_gap.get("planned_entry") or row.get("entry_high"),
            "live_price": row.get("live_price_at_check"),
            "gap_pct": row.get("gap_pct"),
            "effective_rr": row.get("effective_rr"),
            "status": row.get("gap_status"),
            "max_chase_pct": stored_gap.get("max_chase_pct", 0.02),
            "min_effective_rr": stored_gap.get("min_effective_rr", 1.5),
        },
        "meta": {
            "meta_prob": row.get("meta_prob"),
            "meta_tier": row.get("meta_tier"),
            "threshold": stored_meta.get("threshold", 0.55),
            "status": stored_meta.get("status"),
        },
        "catalyst": report if isinstance(report, dict) else None,
    }


def _normalize_pick_row(
    row: dict[str, Any],
    *,
    current_price: float | None = None,
) -> dict[str, Any]:
    """Ensure every serialized pick includes Phase 3-7 fields (null-safe for older rows)."""
    out = dict(row)
    for field in _PHASE3_OPTIONAL_FIELDS:
        out.setdefault(field, None)

    live_eval = evaluate_pick_live_status(
        current_price=current_price,
        entry_low=out.get("entry_low"),
        entry_high=out.get("entry_high"),
        stop_loss=out.get("stop_loss"),
        target_price=out.get("target_price"),
    )
    out["current_price"] = live_eval.current_price
    out["live_status"] = live_eval.live_status
    out["distance_to_entry_pct"] = live_eval.distance_to_entry_pct
    out["is_actionable"] = live_eval.is_actionable

    # Never report a pick as ACTIONABLE if current_price <= stop_loss
    if live_eval.live_status == "INVALIDATED":
        if str(out.get("gap_status") or "").upper().strip() == "ACTIONABLE":
            out["gap_status"] = "INVALIDATED_GAP"

    out["calculation_trace"] = _build_calculation_trace(out)
    return out


def _fetch_pick_or_404(db: Any, pick_id: str) -> dict[str, Any]:
    resp = db.table("kairo_trade_picks").select("*").eq("id", pick_id).limit(1).execute()
    rows = resp.data or []
    if not rows:
        raise HTTPException(status_code=404, detail=f"Trade pick {pick_id} not found")
    return _normalize_pick_row(dict(rows[0]))


def _log_pick_event(
    db: Any,
    pick: dict[str, Any],
    level: str,
    stage: str,
    message: str,
    meta: dict[str, Any] | None = None,
) -> None:
    run_id = pick.get("run_id")
    if not run_id:
        return
    db.table("kairo_bot_logs").insert(
        {
            "run_id": run_id,
            "level": level,
            "stage": stage,
            "message": message,
            "meta": meta or {},
        }
    ).execute()


@router.get("")
def list_picks(
    market: str | None = Query(default=None),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, object]:
    """List recent trade picks with full Phase 3 catalyst and gap guardrail fields."""
    db = get_supabase_admin()
    if db is None:
        return {"status": "ok", "picks": []}

    query = db.table("kairo_trade_picks").select("*")
    if market:
        query = query.eq("market", market.upper().strip())
    if status:
        query = query.eq("status", status.lower().strip())
    resp = query.order("created_at", desc=True).limit(limit).execute()
    raw_rows = [dict(r) for r in (resp.data or [])]
    price_keys = [
        (str(r.get("symbol") or ""), str(r.get("market") or "US"))
        for r in raw_rows
        if r.get("symbol")
    ]
    prices_map = fetch_latest_prices_batch(
        price_keys,
        ttl_seconds=DEFAULT_PRICE_CACHE_TTL_SECONDS,
        timeout=3.0,
    )
    rows = [
        _normalize_pick_row(
            r,
            current_price=prices_map.get(
                (
                    str(r.get("symbol") or "").upper().strip(),
                    str(r.get("market") or "US").upper().strip() or "US",
                )
            ),
        )
        for r in raw_rows
    ]
    return {"status": "ok", "picks": rows}


@router.post("/{pick_id}/approve")
def approve_pick(
    pick_id: str,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Approve a trade pick, log the decision, and dispatch a gap-aware LINE Flex alert."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    pick = _fetch_pick_or_404(db, pick_id)
    now_iso = datetime.now(timezone.utc).isoformat()

    db.table("kairo_trade_picks").update(
        {"status": "approved", "approved_at": now_iso}
    ).eq("id", pick_id).execute()

    _log_pick_event(
        db,
        pick,
        "INFO",
        "pick_approved",
        f"{pick.get('symbol')}: approved by operator.",
        {"pick_id": pick_id},
    )

    delivery = dispatch_pick_line_alert(
        pick,
        settings=settings,
        db=db,
        demo_mode=False,
    )
    delivery_status = str(delivery.get("status") or "dry_run")

    if delivery_status == "failed":
        _log_pick_event(
            db,
            pick,
            "ERROR",
            "line_notify",
            f"{pick.get('symbol')}: LINE alert failed ({delivery.get('error')}).",
            {"pick_id": pick_id},
        )
    elif delivery_status == "skipped_invalidated_gap":
        _log_pick_event(
            db,
            pick,
            "WARN",
            "line_notify",
            f"{pick.get('symbol')}: LINE alert skipped (INVALIDATED_GAP).",
            {"pick_id": pick_id, "delivery": delivery},
        )
    else:
        _log_pick_event(
            db,
            pick,
            "INFO",
            "line_notify",
            f"{pick.get('symbol')}: LINE Flex alert dispatched ({delivery_status}).",
            {"pick_id": pick_id, "delivery": delivery},
        )

    return {
        "status": "approved",
        "pick_id": pick_id,
        "line_delivery": delivery,
    }


@router.post("/{pick_id}/reject")
def reject_pick(pick_id: str) -> dict[str, object]:
    """Reject a trade pick and record the decision in bot_logs."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    pick = _fetch_pick_or_404(db, pick_id)

    db.table("kairo_trade_picks").update({"status": "rejected"}).eq("id", pick_id).execute()

    _log_pick_event(
        db,
        pick,
        "INFO",
        "pick_rejected",
        f"{pick.get('symbol')}: rejected by operator.",
        {"pick_id": pick_id},
    )

    return {
        "status": "rejected",
        "pick_id": pick_id,
    }
