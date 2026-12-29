from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.routers.jobs import verify_cron_secret
from app.services.haa_sleeve import (
    HAA_SLEEVE_CODE,
    evaluate_haa_top2_pos_filter,
    fetch_haa_etf_closes,
    get_latest_haa_sleeve_snapshot,
    persist_haa_sleeve_snapshot,
)
from app.services.us_desk_service import (
    USDeskAlreadyClosedError,
    USDeskNotFoundError,
    USDeskSlotBusyError,
    check_us_desk_exits,
    close_us_desk_position,
    confirm_us_desk_entry,
    get_us_desk_status,
)

router = APIRouter(prefix="/api/us-desk", tags=["us-desk"])


class ConfirmEntryRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    actual_entry_price: float = Field(..., gt=0)
    candidate_id: str | None = None
    signal_close_price: float | None = Field(default=None, gt=0)
    atr14: float | None = Field(default=None, gt=0)
    notional_usd: float | None = Field(default=None, gt=0)
    shares: float | None = Field(default=None, gt=0)
    entry_date: date | None = None
    note: str | None = Field(default=None, max_length=500)


class ClosePositionRequest(BaseModel):
    actual_exit_price: float = Field(..., gt=0)
    actual_exit_date: date | None = None
    used_free_quota_leg: bool = False
    close_reason: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=500)


@router.get("/status")
def read_us_desk_status(
    history_limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    """Return latest US Conviction Desk scan, ranked candidates, active slot, and history."""
    db = get_supabase_admin()
    return {
        "status": "ok",
        **get_us_desk_status(db, history_limit=history_limit),
    }


@router.post("/positions/confirm-entry", dependencies=[Depends(verify_cron_secret)])
def post_confirm_entry(
    body: ConfirmEntryRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Confirm actual Dime! fill price and open the strict 1-slot US Desk position."""
    db = get_supabase_admin()
    try:
        res = confirm_us_desk_entry(
            db,
            symbol=body.symbol,
            actual_entry_price=body.actual_entry_price,
            candidate_id=body.candidate_id,
            signal_close_price=body.signal_close_price,
            atr14=body.atr14,
            notional_usd=body.notional_usd,
            shares=body.shares,
            entry_date=body.entry_date,
            note=body.note,
            settings=settings,
        )
    except USDeskSlotBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"status": "ok", **res}


@router.post("/positions/{position_id}/close", dependencies=[Depends(verify_cron_secret)])
def post_close_position(
    position_id: str,
    body: ClosePositionRequest,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Confirm Dime! sell execution, compute net PnL, and release the 1-slot."""
    db = get_supabase_admin()
    try:
        res = close_us_desk_position(
            db,
            position_id=position_id,
            actual_exit_price=body.actual_exit_price,
            actual_exit_date=body.actual_exit_date,
            used_free_quota_leg=body.used_free_quota_leg,
            close_reason=body.close_reason,
            note=body.note,
            settings=settings,
        )
    except USDeskNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except USDeskAlreadyClosedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"status": "ok", **res}


@router.post("/check-exits", dependencies=[Depends(verify_cron_secret)])
def post_check_exits(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Idempotent 3-exit check (TP_HIT / SL_HIT / TIME_STOP_25TD) with LINE alerts."""
    db = get_supabase_admin()
    return {"status": "ok", **check_us_desk_exits(db, settings=settings)}


@router.get("/haa-sleeve")
def read_haa_sleeve_snapshot() -> dict[str, Any]:
    """Read-only latest persisted HAA_Top2_PosFilter orthogonal sleeve snapshot."""
    db = get_supabase_admin()
    snapshot = get_latest_haa_sleeve_snapshot(db)
    return {
        "status": "ok",
        "sleeve_code": HAA_SLEEVE_CODE,
        "snapshot": snapshot,
    }


@router.post("/haa-sleeve/evaluate", dependencies=[Depends(verify_cron_secret)])
def post_evaluate_haa_sleeve(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Evaluate and persist HAA_Top2_PosFilter orthogonal sleeve snapshot."""
    db = get_supabase_admin()
    closes_map, latest_date = fetch_haa_etf_closes()
    decision = evaluate_haa_top2_pos_filter(
        closes_map,
        as_of_date=latest_date,
        fcd_annual_rate=settings.haa_fcd_annual_rate,
        rt_fee_rate=settings.haa_rt_fee_rate,
    )
    persisted = persist_haa_sleeve_snapshot(db, decision)
    return {"status": "ok", **persisted}
