from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.services.line_client import dispatch_pick_line_alert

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


def _normalize_pick_row(row: dict[str, Any]) -> dict[str, Any]:
    """Ensure every serialized pick includes Phase 3 fields (null-safe for older rows)."""
    out = dict(row)
    for field in _PHASE3_OPTIONAL_FIELDS:
        out.setdefault(field, None)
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
    rows = [_normalize_pick_row(dict(r)) for r in (resp.data or [])]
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
