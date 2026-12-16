from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import Settings, get_settings
from app.core.supabase import get_supabase_admin
from app.engine.catalyst import evaluate_earnings_blackout
from app.engine.sniper_watch import evaluate_pick_live_status, resolve_pick_side
from app.services.finnhub_client import (
    get_company_news,
    get_upcoming_earnings,
    is_finnhub_configured,
)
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


_US_MARKETS = ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF")


def _normalize_news_headlines(raw: Any, limit: int = 3) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        headline = str(item.get("headline") or "").strip()
        if not headline:
            continue
        out.append(
            {
                "headline": headline,
                "source": str(item.get("source") or "").strip() or "Finnhub",
                "datetime_utc": item.get("datetime_utc"),
                "url": str(item.get("url") or "").strip(),
            }
        )
        if len(out) >= limit:
            break
    return out


def _build_catalyst_context(
    row: dict[str, Any],
    *,
    allow_live_enrichment: bool = True,
) -> dict[str, Any]:
    """Extract catalyst_context from calculation_trace['catalyst'] or cached Finnhub data."""
    report = row.get("catalyst_report")
    trace = (
        report.get("calculation_trace")
        if isinstance(report, dict) and isinstance(report.get("calculation_trace"), dict)
        else (
            row.get("calculation_trace")
            if isinstance(row.get("calculation_trace"), dict)
            else {}
        )
    )
    stored_cat = trace.get("catalyst") if isinstance(trace.get("catalyst"), dict) else None
    has_structured_catalyst = isinstance(stored_cat, dict) and any(
        k in stored_cat
        for k in ("next_earnings_date", "days_until_earnings", "earnings_status", "news_headlines", "data_source")
    )

    if has_structured_catalyst and stored_cat is not None:
        next_date = stored_cat.get("next_earnings_date")
        days_until = stored_cat.get("days_until_earnings")
        if "is_earnings_blackout" in stored_cat:
            is_blackout = bool(stored_cat.get("is_earnings_blackout"))
        elif next_date is not None:
            is_blackout = evaluate_earnings_blackout(next_date, blackout_days=5).is_blackout
        else:
            is_blackout = False
        source = "finnhub" if stored_cat.get("data_source") == "finnhub" else "fallback"
        return {
            "next_earnings_date": next_date,
            "days_until_earnings": days_until,
            "is_earnings_blackout": is_blackout,
            "news_headlines": _normalize_news_headlines(stored_cat.get("news_headlines"), limit=3),
            "data_source": source,
        }

    symbol = str(row.get("symbol") or "").upper().strip()
    market = str(row.get("market") or "US").upper().strip() or "US"
    if allow_live_enrichment and symbol and market in _US_MARKETS and is_finnhub_configured():
        upcoming = get_upcoming_earnings(symbol, lookahead_days=14)
        news = get_company_news(symbol, lookback_days=7, limit=3)
        next_date = upcoming.get("date") if isinstance(upcoming, dict) else None
        blackout = evaluate_earnings_blackout(next_date, blackout_days=5)
        return {
            "next_earnings_date": blackout.next_earnings_date,
            "days_until_earnings": blackout.days_until_earnings,
            "is_earnings_blackout": blackout.is_blackout,
            "news_headlines": _normalize_news_headlines(news, limit=3),
            "data_source": "finnhub",
        }

    return {
        "next_earnings_date": None,
        "days_until_earnings": None,
        "is_earnings_blackout": False,
        "news_headlines": [],
        "data_source": "fallback",
    }


def _resolve_strategy_code(row: dict[str, Any]) -> str:
    raw = str(row.get("strategy") or "").upper().strip()
    if raw in ("EMA_PULLBACK", "EMA_PULLBACK_SHORT", "VOLATILITY_SQUEEZE"):
        return raw
    name_lower = str(row.get("strategy_name") or "").lower()
    if "squeeze" in name_lower:
        return "VOLATILITY_SQUEEZE"
    if "short" in name_lower:
        return "EMA_PULLBACK_SHORT"
    return "EMA_PULLBACK"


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
    stored_catalyst = stored.get("catalyst") if isinstance(stored.get("catalyst"), dict) else None

    return {
        "regime": stored.get("regime"),
        "technical": {
            "strategy": _resolve_strategy_code(row),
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
            "feature_contributions": stored_meta.get("feature_contributions") or [],
            "shap_base_value": stored_meta.get("shap_base_value"),
        },
        "catalyst": stored_catalyst if stored_catalyst is not None else (report if isinstance(report, dict) else None),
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
    out["strategy"] = _resolve_strategy_code(out)
    report = out.get("catalyst_report")
    report_side = report.get("side") if isinstance(report, dict) else None
    resolved_side = resolve_pick_side(
        side=out.get("side") or report_side,
        entry_low=out.get("entry_low"),
        entry_high=out.get("entry_high"),
        stop_loss=out.get("stop_loss"),
        target_price=out.get("target_price"),
        strategy=out.get("strategy"),
        strategy_name=out.get("strategy_name"),
    )
    out["side"] = resolved_side

    live_eval = evaluate_pick_live_status(
        current_price=current_price,
        entry_low=out.get("entry_low"),
        entry_high=out.get("entry_high"),
        stop_loss=out.get("stop_loss"),
        target_price=out.get("target_price"),
        side=resolved_side,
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
    out["catalyst_context"] = _build_catalyst_context(out)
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


@router.post("/{pick_id}/cancel")
def cancel_pick_watch(pick_id: str) -> dict[str, object]:
    """Cancel Sniper Watch for an approved pick by archiving it (never mutates paper ledger)."""
    db = get_supabase_admin()
    if db is None:
        raise HTTPException(status_code=503, detail="Supabase is not configured")

    pick = _fetch_pick_or_404(db, pick_id)
    current_status = str(pick.get("status") or "").lower().strip()

    if current_status == "archived":
        return {
            "status": "archived",
            "pick_id": pick_id,
            "previous_status": "archived",
        }

    if current_status != "approved":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot cancel Sniper Watch for pick in '{current_status}' status",
        )

    db.table("kairo_trade_picks").update({"status": "archived"}).eq(
        "id", pick_id
    ).execute()

    _log_pick_event(
        db,
        pick,
        "INFO",
        "pick_watch_cancelled",
        f"{pick.get('symbol')}: Sniper Watch cancelled by operator.",
        {
            "pick_id": pick_id,
            "previous_status": "approved",
            "new_status": "archived",
        },
    )

    return {
        "status": "archived",
        "pick_id": pick_id,
        "previous_status": "approved",
    }
