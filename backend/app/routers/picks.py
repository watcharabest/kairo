from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.services.line_client import LinePushClient
from app.services.line_flex import build_trade_plan_flex

router = APIRouter(prefix="/api/picks", tags=["picks"])


def _fetch_pick_or_404(db: Any, pick_id: str) -> dict[str, Any]:
    resp = db.table("kairo_trade_picks").select("*").eq("id", pick_id).limit(1).execute()
    rows = resp.data or []
    if not rows:
        raise HTTPException(status_code=404, detail=f"Trade pick {pick_id} not found")
    return dict(rows[0])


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


@router.post("/{pick_id}/approve")
def approve_pick(
    pick_id: str,
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Approve a trade pick, log the decision, and dispatch a LINE Flex alert."""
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

    flex_message = build_trade_plan_flex(
        pick,
        frontend_url=settings.resolved_frontend_url,
    )

    notif_status = "sent"
    error_message: str | None = None
    delivery: dict[str, Any] = {}

    try:
        with LinePushClient(settings.line_channel_access_token) as line:
            delivery = line.push_messages(settings.line_target_user_id, [flex_message])
    except Exception as exc:
        notif_status = "failed"
        error_message = str(exc)
        delivery = {"status": "failed", "error": error_message}

    db.table("kairo_notification_logs").insert(
        {
            "pick_id": pick_id,
            "channel": "LINE",
            "payload": flex_message,
            "status": notif_status,
            "error_message": error_message,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
    ).execute()

    if notif_status == "failed":
        _log_pick_event(
            db,
            pick,
            "ERROR",
            "line_notify",
            f"{pick.get('symbol')}: LINE alert failed ({error_message}).",
            {"pick_id": pick_id},
        )
    else:
        _log_pick_event(
            db,
            pick,
            "INFO",
            "line_notify",
            f"{pick.get('symbol')}: LINE Flex alert dispatched ({delivery.get('status')}).",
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
