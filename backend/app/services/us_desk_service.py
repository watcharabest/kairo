from __future__ import annotations

from datetime import date, datetime, timezone
import gc
import logging
import time
from typing import Any, Callable

import httpx
import pandas as pd
import yfinance as yf

from app.core.config import Settings, get_settings
from app.engine.universe_data import get_u2_expanded_universe
from app.engine.us_calendar import current_us_eastern_date
from app.engine.us_conviction_desk import (
    DEFAULT_MAX_CHASE_WARN_PCT,
    DEFAULT_RISK_CAP_PCT,
    DEFAULT_SLOT_USD,
    DEFAULT_TIME_STOP_TRADING_DAYS,
    DIME_MIN_SHARE_PRICE_USD,
    US_DESK_SLEEVE_CODE,
    US_DESK_UNIVERSE_MODE_U1,
    US_DESK_UNIVERSE_MODE_U2,
    USDeskExitDecision,
    USDeskScanResult,
    compute_cap_risk_sizing,
    compute_confirmed_entry_levels,
    compute_dime_realized_pnl,
    evaluate_us_desk_cash_gate,
    evaluate_us_desk_exit,
    evaluate_us_desk_symbol,
    rank_and_shield_us_desk_candidates,
)
from app.services.audit_ledger import append_audit_event
from app.services.earnings_shield import fetch_us_desk_earnings_map
from app.services.line_client import (
    dispatch_entry_confirmed_line_alert,
    dispatch_exit_trigger_line_alert,
    dispatch_position_closed_line_alert,
)
from app.services.market_data import (
    DEFAULT_US_WATCHLIST,
    _df_to_candles,
    fetch_latest_prices_batch,
)

logger = logging.getLogger(__name__)


class USDeskSlotBusyError(RuntimeError):
    """Raised when operator attempts to confirm a second concurrent US Desk position."""


class USDeskNotFoundError(LookupError):
    """Raised when a referenced US Desk candidate or position is not found."""


class USDeskAlreadyClosedError(RuntimeError):
    """Raised when attempting to close an already-CLOSED US Desk position."""


def persist_us_desk_scan(
    db: Any,
    *,
    run_id: str | None,
    scan_result: USDeskScanResult,
) -> dict[str, Any]:
    """Persist daily ACTIVE/CASH US Desk snapshot and ranked candidates."""
    scan_row: dict[str, Any] = {
        "run_id": run_id,
        "scan_date": scan_result.scan_date,
        "sleeve_code": scan_result.sleeve_code,
        "desk_status": scan_result.desk_status,
        "cash_gate_reason": scan_result.cash_gate.reason,
        "spy_close": scan_result.cash_gate.spy_close,
        "spy_ema20": scan_result.cash_gate.spy_ema20,
        "spy_ema30": scan_result.cash_gate.spy_ema30,
        "spy_ema90": scan_result.cash_gate.spy_ema90,
        "spy_roc20": scan_result.cash_gate.spy_roc20,
        "macro_regime_score": scan_result.cash_gate.macro_regime_score,
        "universe_count": scan_result.universe_count,
        "eligible_count": scan_result.eligible_count,
        "candidates_count": len(scan_result.candidates),
        "ranker_code": scan_result.ranker_code,
        "earnings_shield_enabled": scan_result.earnings_shield_enabled,
        "earnings_shield_window_td": scan_result.earnings_shield_window_td,
        "earnings_shield_source": scan_result.earnings_shield_source,
        "earnings_shield_blocked_count": len(scan_result.earnings_shield_blocked),
        "earnings_shield_blocked": [b.model_dump() for b in scan_result.earnings_shield_blocked],
    }
    if db is None:
        return {
            "persisted": False,
            "scan": scan_row,
            "candidates_saved": 0,
        }

    scan_id: str | None = None
    try:
        ins = db.table("kairo_us_desk_scans").insert(scan_row).execute()
        if ins.data:
            scan_id = str(ins.data[0].get("id") or "") or None
            scan_row = dict(ins.data[0])
    except Exception as exc:
        logger.warning("Failed to persist kairo_us_desk_scans: %s", exc)
        return {"persisted": False, "error": str(exc), "candidates_saved": 0}

    saved_count = 0
    radar_saved_count = 0
    rows_to_persist = (
        scan_result.candidates
        if scan_result.desk_status == "ACTIVE"
        else scan_result.radar_preview[:5]
    )
    is_radar_preview = scan_result.desk_status == "CASH" and bool(rows_to_persist)
    if scan_id and rows_to_persist:
        cand_rows = [
            {
                "scan_id": scan_id,
                "scan_date": scan_result.scan_date,
                "sleeve_code": c.sleeve_code,
                "rank": c.rank,
                "symbol": c.symbol,
                "close_price": c.close_price,
                "atr14": c.atr14,
                "atr_pct": c.atr_pct,
                "rsi14": c.rsi14,
                "vol_ratio": c.vol_ratio,
                "rs_60": c.rs_60,
                "planned_entry": c.planned_entry,
                "planned_sl": c.planned_sl,
                "planned_tp": c.planned_tp,
                "stop_dist_pct": c.stop_dist_pct,
                "conviction_score": c.conviction_score,
                "macro_regime_score": c.macro_regime_score,
                "stock_volume_score": c.stock_volume_score,
                "tie_breaker_score": c.tie_breaker_score,
                "suggested_notional_usd": c.suggested_notional_usd,
                "suggested_shares": c.suggested_shares,
                "suggested_risk_usd": c.suggested_risk_usd,
                "indicators": (
                    {
                        **dict(c.indicators or {}),
                        "radar_only": True,
                        "execution_status": "BLOCKED_BY_GATE_2",
                    }
                    if is_radar_preview
                    else dict(c.indicators or {})
                ),
            }
            for c in rows_to_persist
        ]
        try:
            db.table("kairo_us_desk_candidates").insert(cand_rows).execute()
            if is_radar_preview:
                radar_saved_count = len(cand_rows)
            else:
                saved_count = len(cand_rows)
        except Exception as exc:
            logger.warning("Failed to persist kairo_us_desk_candidates: %s", exc)

    return {
        "persisted": True,
        "scan_id": scan_id,
        "desk_status": scan_result.desk_status,
        "ranker_code": scan_result.ranker_code,
        "earnings_shield_source": scan_result.earnings_shield_source,
        "earnings_shield_blocked_count": len(scan_result.earnings_shield_blocked),
        "candidates_saved": saved_count,
        "radar_preview_saved": radar_saved_count,
    }


def get_active_us_desk_position(db: Any) -> dict[str, Any] | None:
    """Return the active (OPEN or EXIT_SIGNALED) 1-slot US Desk position, or None when flat."""
    if db is None:
        return None
    try:
        resp = (
            db.table("kairo_us_desk_positions")
            .select("*")
            .order("opened_at", desc=True)
            .execute()
        )
        rows = [
            dict(r)
            for r in (resp.data or [])
            if str(r.get("status") or "").upper() in ("OPEN", "EXIT_SIGNALED")
        ]
        return rows[0] if rows else None
    except Exception as exc:
        logger.warning("Failed to query active US Desk position: %s", exc)
        return None


def get_us_desk_status(db: Any, *, history_limit: int = 20) -> dict[str, Any]:
    """Read-only Supabase snapshot for Wave 2b frontend (zero yfinance/Railway bloat)."""
    if db is None:
        return {
            "sleeve_code": US_DESK_SLEEVE_CODE,
            "latest_scan": None,
            "candidates": [],
            "radar_preview": [],
            "active_position": None,
            "closed_positions": [],
        }

    latest_scan: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = []
    radar_preview: list[dict[str, Any]] = []
    try:
        s_resp = (
            db.table("kairo_us_desk_scans")
            .select("*")
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        if s_resp.data:
            latest_scan = dict(s_resp.data[0])
            scan_id = latest_scan.get("id")
            if scan_id:
                c_resp = (
                    db.table("kairo_us_desk_candidates")
                    .select("*")
                    .eq("scan_id", scan_id)
                    .order("rank", desc=False)
                    .execute()
                )
                all_cands = [dict(r) for r in (c_resp.data or [])]
                is_cash_scan = str(latest_scan.get("desk_status") or "").upper() == "CASH"
                for row in all_cands:
                    ind = row.get("indicators") if isinstance(row.get("indicators"), dict) else {}
                    if is_cash_scan or bool(ind.get("radar_only")):
                        radar_preview.append(row)
                    else:
                        candidates.append(row)
    except Exception as exc:
        logger.warning("Failed to read latest US Desk scan: %s", exc)

    active_pos = get_active_us_desk_position(db)
    closed_rows: list[dict[str, Any]] = []
    try:
        cl_resp = (
            db.table("kairo_us_desk_positions")
            .select("*")
            .eq("status", "CLOSED")
            .order("closed_at", desc=True)
            .limit(max(1, min(history_limit, 100)))
            .execute()
        )
        closed_rows = [dict(r) for r in (cl_resp.data or [])]
    except Exception as exc:
        logger.warning("Failed to read closed US Desk positions: %s", exc)

    return {
        "sleeve_code": US_DESK_SLEEVE_CODE,
        "latest_scan": latest_scan,
        "candidates": candidates,
        "radar_preview": radar_preview,
        "active_position": active_pos,
        "closed_positions": closed_rows,
    }


def _lookup_candidate(
    db: Any,
    *,
    candidate_id: str | None,
    symbol: str | None,
) -> dict[str, Any] | None:
    if db is None:
        return None
    if candidate_id:
        resp = (
            db.table("kairo_us_desk_candidates")
            .select("*")
            .eq("id", candidate_id)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        return dict(rows[0]) if rows else None
    if symbol:
        resp = (
            db.table("kairo_us_desk_candidates")
            .select("*")
            .eq("symbol", symbol.upper().strip())
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        return dict(rows[0]) if rows else None
    return None


def confirm_us_desk_entry(
    db: Any,
    *,
    symbol: str,
    actual_entry_price: float,
    candidate_id: str | None = None,
    signal_close_price: float | None = None,
    atr14: float | None = None,
    notional_usd: float | None = None,
    shares: float | None = None,
    entry_date: date | None = None,
    note: str | None = None,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Confirm operator's actual Dime! fill price and open the strict 1-slot US Desk position."""
    cfg = settings or get_settings()
    if db is None:
        raise RuntimeError("Supabase admin client is not configured.")

    active = get_active_us_desk_position(db)
    if active is not None:
        raise USDeskSlotBusyError(
            f"US Desk 1-slot is already occupied by {active.get('symbol')} (status={active.get('status')})."
        )

    clean_symbol = symbol.upper().strip()
    cand = _lookup_candidate(db, candidate_id=candidate_id, symbol=clean_symbol)
    if cand is not None:
        ind = cand.get("indicators") if isinstance(cand.get("indicators"), dict) else {}
        if bool(cand.get("radar_only")) or bool(ind.get("radar_only")) or str(
            cand.get("execution_status") or ind.get("execution_status") or ""
        ).upper() == "BLOCKED_BY_GATE_2":
            raise ValueError(
                "Cannot confirm entry on a CASH radar-only preview candidate (BLOCKED_BY_GATE_2)."
            )

    resolved_sig_close = (
        float(signal_close_price)
        if signal_close_price is not None and signal_close_price > 0.0
        else (float(cand["close_price"]) if cand and cand.get("close_price") else float(actual_entry_price))
    )
    resolved_atr = (
        float(atr14)
        if atr14 is not None and atr14 > 0.0
        else (float(cand["atr14"]) if cand and cand.get("atr14") else 0.0)
    )
    if resolved_atr <= 0.0:
        raise ValueError("atr14 is required (either directly or via a valid candidate_id/symbol).")

    resolved_entry_date = entry_date or current_us_eastern_date()
    levels = compute_confirmed_entry_levels(
        actual_entry_price=actual_entry_price,
        signal_close_price=resolved_sig_close,
        atr14=resolved_atr,
        entry_date=resolved_entry_date,
        max_chase_warn_pct=cfg.us_desk_max_chase_warn_pct,
        time_stop_trading_days=cfg.us_desk_time_stop_trading_days,
    )

    if shares is not None and shares > 0.0:
        final_shares = round(float(shares), 6)
        final_notional = round(final_shares * levels.actual_entry_price, 2)
    elif notional_usd is not None and notional_usd > 0.0:
        final_notional = round(float(notional_usd), 2)
        final_shares = round(final_notional / levels.actual_entry_price, 6)
    else:
        sizing = compute_cap_risk_sizing(
            entry_price=levels.actual_entry_price,
            stop_loss=levels.stop_loss,
            slot_usd=cfg.us_desk_default_slot_usd,
            risk_cap_pct=cfg.us_desk_risk_cap_pct,
        )
        final_notional = sizing["notional_usd"]
        final_shares = sizing["shares"]

    now_iso = datetime.now(timezone.utc).isoformat()
    row: dict[str, Any] = {
        "candidate_id": str(cand["id"]) if cand and cand.get("id") else candidate_id,
        "sleeve_code": US_DESK_SLEEVE_CODE,
        "symbol": clean_symbol,
        "status": "OPEN",
        "signal_close_price": levels.signal_close_price,
        "actual_entry_price": levels.actual_entry_price,
        "entry_gap_pct": levels.entry_gap_pct,
        "chase_warning": levels.chase_warning,
        "atr14_at_entry": round(resolved_atr, 4),
        "stop_loss": levels.stop_loss,
        "target_price": levels.target_price,
        "notional_usd": final_notional,
        "shares": final_shares,
        "entry_date": levels.entry_date,
        "time_stop_date": levels.time_stop_date,
        "time_stop_trading_days": levels.time_stop_trading_days,
        "used_free_quota_leg": False,
        "note": note,
        "opened_at": now_iso,
        "updated_at": now_iso,
    }
    ins = db.table("kairo_us_desk_positions").insert(row).execute()
    created = dict(ins.data[0]) if ins.data else row
    append_audit_event(
        db,
        event_type="US_DESK_ENTRY_CONFIRMED",
        sleeve_code=US_DESK_SLEEVE_CODE,
        symbol=clean_symbol,
        payload={
            "position_id": created.get("id"),
            "candidate_id": created.get("candidate_id"),
            "actual_entry_price": levels.actual_entry_price,
            "stop_loss": levels.stop_loss,
            "target_price": levels.target_price,
            "notional_usd": final_notional,
            "shares": final_shares,
            "time_stop_date": levels.time_stop_date,
        },
    )
    line_delivery: dict[str, Any] = {"status": "dry_run"}
    try:
        line_delivery = dispatch_entry_confirmed_line_alert(
            created,
            settings=cfg,
            db=db,
            transport=transport,
        )
    except Exception as exc:
        logger.warning("Entry confirmed LINE receipt failed for %s: %s", clean_symbol, exc)
        line_delivery = {"status": "failed", "error": str(exc)}
    return {
        "position": created,
        "chase_warning": levels.chase_warning,
        "entry_gap_pct": levels.entry_gap_pct,
        "line_delivery": line_delivery,
    }


def close_us_desk_position(
    db: Any,
    *,
    position_id: str,
    actual_exit_price: float,
    actual_exit_date: date | None = None,
    used_free_quota_leg: bool = False,
    close_reason: str | None = None,
    note: str | None = None,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Record operator's actual Dime! sell execution, compute net PnL, and free the 1-slot."""
    if db is None:
        raise RuntimeError("Supabase admin client is not configured.")
    if actual_exit_price <= 0.0:
        raise ValueError("actual_exit_price must be > 0")

    resp = (
        db.table("kairo_us_desk_positions")
        .select("*")
        .eq("id", position_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        raise USDeskNotFoundError(f"US Desk position '{position_id}' not found.")
    pos = dict(rows[0])
    if str(pos.get("status") or "").upper() == "CLOSED":
        raise USDeskAlreadyClosedError(f"US Desk position '{position_id}' is already CLOSED.")

    pnl = compute_dime_realized_pnl(
        entry_price=float(pos["actual_entry_price"]),
        exit_price=float(actual_exit_price),
        shares=float(pos["shares"]),
        stop_loss=float(pos["stop_loss"]),
        used_free_quota_leg=used_free_quota_leg,
    )
    resolved_exit_date = actual_exit_date or current_us_eastern_date()
    now_iso = datetime.now(timezone.utc).isoformat()
    resolved_reason = close_reason or str(pos.get("exit_signal_reason") or "MANUAL_CLOSE")
    update_payload: dict[str, Any] = {
        "status": "CLOSED",
        "actual_exit_price": round(float(actual_exit_price), 4),
        "actual_exit_date": resolved_exit_date.isoformat(),
        "used_free_quota_leg": bool(used_free_quota_leg),
        "dime_fee_usd": pnl["dime_fee_usd"],
        "realized_pnl_usd": pnl["realized_pnl_usd"],
        "realized_pnl_pct": pnl["realized_pnl_pct"],
        "realized_r": pnl["realized_r"],
        "close_reason": resolved_reason,
        "note": note if note is not None else pos.get("note"),
        "closed_at": now_iso,
        "updated_at": now_iso,
    }
    db.table("kairo_us_desk_positions").update(update_payload).eq("id", position_id).execute()
    pos.update(update_payload)
    append_audit_event(
        db,
        event_type="US_DESK_POSITION_CLOSED",
        sleeve_code=US_DESK_SLEEVE_CODE,
        symbol=str(pos.get("symbol") or "").upper().strip() or None,
        payload={
            "position_id": position_id,
            "actual_exit_price": round(float(actual_exit_price), 4),
            "close_reason": resolved_reason,
            "realized_pnl_usd": pnl["realized_pnl_usd"],
            "realized_pnl_pct": pnl["realized_pnl_pct"],
            "realized_r": pnl["realized_r"],
            "dime_fee_usd": pnl["dime_fee_usd"],
        },
    )
    cfg = settings or get_settings()
    line_delivery: dict[str, Any] = {"status": "dry_run"}
    try:
        line_delivery = dispatch_position_closed_line_alert(
            pos,
            pnl=pnl,
            settings=cfg,
            db=db,
            transport=transport,
        )
    except Exception as exc:
        logger.warning(
            "Position closed LINE receipt failed for %s: %s",
            pos.get("symbol"),
            exc,
        )
        line_delivery = {"status": "failed", "error": str(exc)}
    return {"position": pos, "pnl": pnl, "line_delivery": line_delivery}


def build_us_desk_exit_line_text(
    position: dict[str, Any],
    decision: USDeskExitDecision,
) -> str:
    """Build crisp, zero-emoji LINE text alert for the 3 Conviction Desk exits."""
    symbol = str(position.get("symbol") or "").upper()
    entry_p = float(position.get("actual_entry_price") or 0.0)
    trigger_p = float(decision.trigger_price or 0.0)
    sl = float(position.get("stop_loss") or 0.0)
    tp = float(position.get("target_price") or 0.0)
    ts_date = str(position.get("time_stop_date") or "")[:10]
    exit_reason = str(decision.exit_reason or "EXIT")
    est_pct = float(decision.est_pnl_pct or 0.0)
    est_usd = float(decision.est_pnl_usd or 0.0)
    est_r = float(decision.est_r or 0.0)

    return (
        f"[KAIRO US DESK] EXIT ALERT: {exit_reason}\n"
        f"Symbol: {symbol}\n"
        f"Actual Entry: ${entry_p:.2f}\n"
        f"Trigger Price: ${trigger_p:.2f}\n"
        f"Plan: SL ${sl:.2f} | TP ${tp:.2f} | Time-Stop {ts_date}\n"
        f"Est. Net PnL: {est_pct:+.2f}% (${est_usd:+.2f}, {est_r:+.2f}R)\n"
        f"Action: Review and execute sell order on Dime!, then confirm exit in Kairo."
    )


def check_us_desk_exits(
    db: Any,
    *,
    settings: Settings | None = None,
    live_prices: dict[str, float | None] | None = None,
    now: datetime | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Check OPEN Conviction Desk position for TP_HIT / SL_HIT / TIME_STOP_25TD.

    Zero-wakeup / zero-fetch safe: returns immediately without calling price providers
    when 0 OPEN un-alerted positions exist. Idempotent via exit_alert_sent_at.
    """
    cfg = settings or get_settings()
    if db is None:
        return {"checked": 0, "alerted": 0, "zero_fetch": True, "reason": "no_db"}

    try:
        resp = (
            db.table("kairo_us_desk_positions")
            .select("*")
            .eq("status", "OPEN")
            .execute()
        )
        open_rows = [
            dict(r)
            for r in (resp.data or [])
            if not r.get("exit_alert_sent_at")
        ]
    except Exception as exc:
        logger.warning("US Desk exit check failed to query positions: %s", exc)
        return {"checked": 0, "alerted": 0, "zero_fetch": True, "error": str(exc)}

    if not open_rows:
        return {"checked": 0, "alerted": 0, "zero_fetch": True}

    prices_map: dict[str, float | None] = dict(live_prices or {})
    missing_keys = [
        (str(p["symbol"]).upper().strip(), "US")
        for p in open_rows
        if str(p["symbol"]).upper().strip() not in prices_map
    ]
    if missing_keys:
        fetched = fetch_latest_prices_batch(missing_keys, ttl_seconds=0.0, timeout=4.0)
        for (sym, _mkt), price in fetched.items():
            prices_map[sym] = price

    ref_now = now or datetime.now(timezone.utc)
    now_iso = ref_now.isoformat()
    today_et = current_us_eastern_date(ref_now)

    alerted = 0
    results: list[dict[str, Any]] = []
    for pos in open_rows:
        pos_id = str(pos.get("id") or "")
        sym = str(pos.get("symbol") or "").upper().strip()
        live_price = prices_map.get(sym)
        decision = evaluate_us_desk_exit(pos, live_price=live_price, current_date_et=today_et)
        if not decision.should_alert:
            results.append({"position_id": pos_id, "symbol": sym, "action": "hold", "live_price": live_price})
            continue

        delivery = dispatch_exit_trigger_line_alert(
            pos,
            decision,
            settings=cfg,
            db=db,
            transport=transport,
        )
        alert_status = str(delivery.get("status") or "dry_run")
        alert_err = str(delivery.get("error")) if delivery.get("error") else None

        update_payload = {
            "status": "EXIT_SIGNALED",
            "exit_signal_reason": decision.exit_reason,
            "exit_signal_price": decision.trigger_price,
            "exit_signal_at": now_iso,
            "exit_alert_sent_at": now_iso if alert_status in ("sent", "dry_run") else None,
            "exit_alert_status": alert_status,
            "exit_alert_error": alert_err,
            "updated_at": now_iso,
        }
        try:
            db.table("kairo_us_desk_positions").update(update_payload).eq("id", pos_id).execute()
        except Exception as exc:
            logger.warning("Failed to update EXIT_SIGNALED state for %s: %s", pos_id, exc)

        if alert_status in ("sent", "dry_run"):
            alerted += 1
        results.append(
            {
                "position_id": pos_id,
                "symbol": sym,
                "action": decision.exit_reason,
                "trigger_price": decision.trigger_price,
                "alert_status": alert_status,
            }
        )

    return {
        "checked": len(open_rows),
        "alerted": alerted,
        "zero_fetch": len(missing_keys) == 0,
        "results": results,
    }


def resolve_us_desk_universe_config(
    settings: Settings,
) -> tuple[str, list[str], float, float, float]:
    """Resolve active US Conviction Desk universe mode and liquidity/volatility floors.

    Returns (mode_label, symbols, min_share_price, min_adv50_usd, min_atr_pct).
    """
    mode = str(settings.us_desk_universe_mode or US_DESK_UNIVERSE_MODE_U2).upper().strip()
    if mode == US_DESK_UNIVERSE_MODE_U1:
        return (
            US_DESK_UNIVERSE_MODE_U1,
            list(DEFAULT_US_WATCHLIST),
            DIME_MIN_SHARE_PRICE_USD,
            0.0,
            1.5,
        )
    return (
        US_DESK_UNIVERSE_MODE_U2,
        get_u2_expanded_universe(),
        float(settings.us_desk_min_share_price),
        float(settings.us_desk_min_adv50_usd),
        float(settings.us_desk_min_atr_pct),
    )


def _download_us_desk_chunk(
    chunk: list[str],
    *,
    period: str = "6mo",
    interval: str = "1d",
    timeout: float = 20.0,
) -> dict[str, list[dict[str, Any]]]:
    """Download one bounded chunk of US OHLCV candles and drop the DataFrame immediately."""
    if not chunk:
        return {}
    df_chunk: pd.DataFrame | None = None
    for attempt in range(2):
        try:
            df_chunk = yf.download(
                tickers=" ".join(chunk),
                period=period,
                interval=interval,
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
                timeout=timeout,
            )
            if df_chunk is not None and not getattr(df_chunk, "empty", True):
                break
        except Exception as exc:
            logger.warning("US Desk chunk download attempt %d failed (%d syms): %s", attempt + 1, len(chunk), exc)
            if attempt == 0:
                time.sleep(0.5)

    out: dict[str, list[dict[str, Any]]] = {}
    if df_chunk is not None and not getattr(df_chunk, "empty", True):
        is_multi = isinstance(df_chunk.columns, pd.MultiIndex)
        lvl0 = set(df_chunk.columns.get_level_values(0)) if is_multi else set()
        for sym in chunk:
            try:
                if is_multi and sym in lvl0:
                    rows = _df_to_candles(df_chunk[sym].dropna(how="all"))
                elif len(chunk) == 1 and not is_multi:
                    rows = _df_to_candles(df_chunk)
                else:
                    rows = []
                if rows:
                    out[sym] = rows
            except Exception:
                continue
    del df_chunk
    return out


def scan_us_desk_chunked(
    *,
    symbols: list[str],
    spy_candles: list[dict[str, Any]],
    settings: Settings,
    scan_date: str | None = None,
    preloaded_universe: dict[str, list[dict[str, Any]]] | None = None,
    chunk_fetcher: Callable[[list[str]], dict[str, list[dict[str, Any]]]] | None = None,
    earnings_fetcher: Callable[..., tuple[dict[str, dict[str, Any]], str]] | None = None,
) -> USDeskScanResult:
    """Memory-bounded chunked US Conviction Desk scan (Railway 512MB RAM / 300s safe).

    - CASH Fast-Path: skips all chunk downloads when SPY fails Gate 1 or Gate 2.
    - ACTIVE Mode: streams chunks of `us_desk_chunk_size`, discards raw OHLCV per chunk + gc.collect().
    - Candidate-Only Earnings Shield: queries 09 Earnings Shield strictly for top shortlisted candidates.
    """
    clean_symbols = list(dict.fromkeys(s.upper().strip() for s in symbols if s and s.strip()))
    gate = evaluate_us_desk_cash_gate(spy_candles)
    resolved_date = scan_date or (
        str(spy_candles[-1].get("timestamp") or "")[:10] if spy_candles else date.today().isoformat()
    )
    is_cash_radar = not gate.allow_entries
    if is_cash_radar and not settings.enable_cash_radar_preview:
        return USDeskScanResult(
            scan_date=resolved_date,
            desk_status="CASH",
            cash_gate=gate,
            universe_count=len(clean_symbols),
            eligible_count=0,
            earnings_shield_enabled=settings.enable_us_desk_earnings_shield,
            earnings_shield_window_td=settings.us_desk_earnings_shield_trading_days,
            earnings_shield_source="standby_cash",
            earnings_shield_blocked=[],
            candidates=[],
            radar_preview=[],
        )

    _mode, _default_syms, min_price, min_adv50, min_atr_pct = resolve_us_desk_universe_config(settings)
    spy_roc60 = float(gate.spy_roc60 or 0.0)
    preloaded = {k.upper().strip(): v for k, v in (preloaded_universe or {}).items() if v}
    raw_candidates: list[dict[str, Any]] = []
    eligible_count = 0
    seen_syms: set[str] = set()

    # 1. Reuse any already-fetched symbols from the main scan
    remaining: list[str] = []
    for sym in clean_symbols:
        bars = preloaded.get(sym)
        if bars:
            seen_syms.add(sym)
            is_elig, cand = evaluate_us_desk_symbol(
                sym,
                bars,
                spy_roc60=spy_roc60,
                macro_regime_score=gate.macro_regime_score,
                slot_usd=settings.us_desk_default_slot_usd,
                risk_cap_pct=settings.us_desk_risk_cap_pct,
                min_share_price=min_price,
                min_adv50_usd=min_adv50,
                min_atr_pct=min_atr_pct,
            )
            if is_elig:
                eligible_count += 1
            if cand is not None:
                raw_candidates.append(cand)
        else:
            remaining.append(sym)

    # 2. Stream remaining tickers in bounded chunks, discarding raw OHLCV immediately per chunk
    chunk_step = max(1, int(settings.us_desk_chunk_size))
    fetcher = chunk_fetcher or _download_us_desk_chunk
    for i in range(0, len(remaining), chunk_step):
        chunk = remaining[i : i + chunk_step]
        chunk_data = fetcher(chunk)
        for sym in chunk:
            if sym in seen_syms:
                continue
            bars = chunk_data.get(sym)
            if not bars:
                continue
            seen_syms.add(sym)
            is_elig, cand = evaluate_us_desk_symbol(
                sym,
                bars,
                spy_roc60=spy_roc60,
                macro_regime_score=gate.macro_regime_score,
                slot_usd=settings.us_desk_default_slot_usd,
                risk_cap_pct=settings.us_desk_risk_cap_pct,
                min_share_price=min_price,
                min_adv50_usd=min_adv50,
                min_atr_pct=min_atr_pct,
            )
            if is_elig:
                eligible_count += 1
            if cand is not None:
                raw_candidates.append(cand)
        chunk_data.clear()
        del chunk_data
        gc.collect()

    # 3. Scope 09 Earnings Shield (K=5 TD) strictly to top shortlisted candidate setups only
    earnings_map: dict[str, dict[str, Any]] = {}
    shield_source = "disabled"
    if settings.enable_us_desk_earnings_shield:
        if raw_candidates:
            preview = rank_and_shield_us_desk_candidates(
                raw_candidates,
                gate=gate,
                scan_date=resolved_date,
                universe_count=len(clean_symbols),
                eligible_count=eligible_count,
                earnings_map=None,
                earnings_shield_enabled=False,
            )
            top_n = max(1, int(settings.us_desk_earnings_shield_top_n))
            shortlist_syms = [c.symbol for c in preview.candidates[:top_n]]
            raw_by_sym = {str(c["symbol"]).upper().strip(): c for c in raw_candidates}
            raw_candidates = [raw_by_sym[s] for s in shortlist_syms if s in raw_by_sym]
            earn_fn = earnings_fetcher or fetch_us_desk_earnings_map
            earnings_map, shield_source = earn_fn(
                shortlist_syms,
                window_trading_days=settings.us_desk_earnings_shield_trading_days,
            )
        else:
            shield_source = "no_candidates"

    return rank_and_shield_us_desk_candidates(
        raw_candidates,
        gate=gate,
        scan_date=resolved_date,
        universe_count=len(clean_symbols),
        eligible_count=eligible_count,
        earnings_map=earnings_map,
        earnings_shield_enabled=settings.enable_us_desk_earnings_shield,
        earnings_shield_window_td=settings.us_desk_earnings_shield_trading_days,
        earnings_shield_source=shield_source,
        radar_only=is_cash_radar,
        execution_status="BLOCKED_BY_GATE_2" if is_cash_radar else "ACTIONABLE",
        max_candidates=int(settings.us_desk_cash_radar_top_n) if is_cash_radar else None,
    )


__all__ = [
    "USDeskAlreadyClosedError",
    "USDeskNotFoundError",
    "USDeskSlotBusyError",
    "build_us_desk_exit_line_text",
    "check_us_desk_exits",
    "close_us_desk_position",
    "confirm_us_desk_entry",
    "get_active_us_desk_position",
    "get_us_desk_status",
    "persist_us_desk_scan",
    "resolve_us_desk_universe_config",
    "scan_us_desk_chunked",
]
