from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from typing import Any, Literal
from uuid import uuid4

from app.core.config import Settings, get_settings
from app.engine.portfolio_guard import OpenPositionRisk, evaluate_portfolio_guard
from app.engine.position_sizer import (
    apply_execution_costs,
    calculate_position_size,
    normalize_asset_class,
)
from app.engine.post_mortem import analyze_closed_trade_forensics
from app.engine.risk_ledger import (
    CLOSE_EVENT_TYPES,
    compute_portfolio_metrics,
    extract_open_trades,
)
from app.services.reflective_coach import ReflectiveMemoryService
from app.services.settlement import evaluate_position_settlement

logger = logging.getLogger(__name__)

ShadowTier = Literal["SHADOW_CORE", "SHADOW_LAB"]


def _fetch_all_shadow_events(db: Any) -> list[dict[str, Any]]:
    if db is None:
        return []
    try:
        resp = (
            db.table("kairo_shadow_ledger")
            .select("*")
            .order("created_at", desc=False)
            .execute()
        )
        return [dict(r) for r in (resp.data or [])]
    except Exception as exc:
        logger.warning("Failed to read kairo_shadow_ledger: %s", exc)
        return []


def get_open_shadow_positions(
    db: Any,
    *,
    market: Literal["US", "CRYPTO"] | None = None,
    tier: ShadowTier | None = None,
) -> list[dict[str, Any]]:
    """Return currently OPEN positions in kairo_shadow_ledger."""
    events = _fetch_all_shadow_events(db)
    open_trades = extract_open_trades(events)
    if market is not None:
        mkt_norm = normalize_asset_class(market)
        open_trades = [
            t
            for t in open_trades
            if normalize_asset_class(str(t.get("asset_class") or "US")) == mkt_norm
        ]
    if tier is not None:
        open_trades = [
            t for t in open_trades if str(t.get("tier") or "").upper() == tier
        ]
    return open_trades


def get_open_shadow_symbols(
    db: Any,
    *,
    market: Literal["US", "CRYPTO"],
) -> list[str]:
    """Return unique symbols with OPEN shadow positions for Zombie Position Guard."""
    open_trades = get_open_shadow_positions(db, market=market)
    seen: list[str] = []
    for t in open_trades:
        sym = str(t.get("symbol") or "").upper().strip()
        if sym and sym not in seen:
            seen.append(sym)
    return seen


def compute_shadow_tier_equity(
    db: Any,
    *,
    tier: ShadowTier,
    starting_equity: float = 10000.0,
) -> float:
    """Compute virtual equity for an isolated shadow tier."""
    events = [
        e
        for e in _fetch_all_shadow_events(db)
        if str(e.get("tier") or "").upper() == tier
    ]
    metrics = compute_portfolio_metrics(events, starting_equity=starting_equity)
    return float(metrics.current_equity)


def _build_open_position_risks(
    open_positions: list[dict[str, Any]],
    *,
    default_equity: float = 10000.0,
) -> list[OpenPositionRisk]:
    """Convert open shadow ledger rows into OpenPositionRisk records for CRO guard."""
    equity = max(1.0, float(default_equity))
    out: list[OpenPositionRisk] = []
    for pos in open_positions:
        sym = str(pos.get("symbol") or "").upper().strip()
        if not sym:
            continue
        asset_cls = normalize_asset_class(str(pos.get("asset_class") or "US"))
        entry_p = float(pos.get("price") or 0.0)
        init_sl = float(pos.get("initial_stop_loss") or pos.get("stop_loss") or 0.0)
        qty = float(pos.get("quantity") or 0.0)
        risk_usd = abs(entry_p - init_sl) * qty if (entry_p > 0.0 and init_sl > 0.0 and qty > 0.0) else 0.0
        risk_pct = round((risk_usd / equity) * 100.0, 4) if risk_usd > 0.0 else 0.5
        out.append(OpenPositionRisk(symbol=sym, asset_class=asset_cls, risk_pct=risk_pct))
    return out


def open_shadow_position(
    db: Any,
    *,
    tier: ShadowTier,
    sleeve_code: str,
    plan: dict[str, Any],
    run_id: str | None,
    entry_context: dict[str, Any],
    settings: Settings | None = None,
    pick_id: str | None = None,
    open_positions_cache: list[dict[str, Any]] | None = None,
    live_price: float | None = None,
    return_series_map: dict[str, list[float]] | None = None,
    enforce_portfolio_guard: bool = True,
) -> dict[str, Any] | None:
    """Open an isolated autonomous shadow paper position in kairo_shadow_ledger."""
    if db is None:
        return None
    cfg = settings or get_settings()
    if not cfg.enable_shadow_ledger:
        return None
    if tier == "SHADOW_CORE" and not cfg.enable_shadow_core_entries:
        return None
    if tier == "SHADOW_LAB" and not cfg.enable_shadow_lab:
        return None

    symbol = str(plan.get("symbol") or "").upper().strip()
    asset_class = normalize_asset_class(str(plan.get("market") or "US"))
    raw_side = str(plan.get("side") or "LONG").upper().strip()
    side: Literal["LONG", "SHORT"] = "SHORT" if raw_side in ("SHORT", "SELL") else "LONG"

    if live_price is not None and math.isfinite(float(live_price)) and float(live_price) > 0.0:
        entry_ref = float(live_price)
    else:
        entry_ref = float(
            plan.get("trigger_price")
            or (plan.get("entry_low") if side == "SHORT" else plan.get("entry_high"))
            or 0.0
        )
    stop_loss = float(plan.get("stop_loss") or 0.0)
    target_price = float(plan.get("target_price") or 0.0)
    if not symbol or entry_ref <= 0.0 or stop_loss <= 0.0 or target_price <= 0.0:
        return None
    if side == "SHORT" and (entry_ref >= stop_loss or entry_ref <= target_price):
        return None
    if side == "LONG" and (entry_ref <= stop_loss or entry_ref >= target_price):
        return None

    open_tier_positions = (
        [p for p in open_positions_cache if str(p.get("tier") or "").upper() == tier]
        if open_positions_cache is not None
        else get_open_shadow_positions(db, tier=tier)
    )

    # Guard 1: Max 1 open position per (tier, symbol)
    if any(str(p.get("symbol") or "").upper().strip() == symbol for p in open_tier_positions):
        return None

    # Guard 2: Tier concurrency cap
    if tier == "SHADOW_LAB" and len(open_tier_positions) >= int(cfg.shadow_lab_max_open):
        return None
    if tier == "SHADOW_CORE" and len(open_tier_positions) >= int(cfg.shadow_core_max_open):
        return None

    equity = float(cfg.shadow_virtual_equity)
    if tier == "SHADOW_LAB":
        risk_pct = float(cfg.shadow_lab_risk_pct)
        max_pos_pct = float(cfg.max_position_pct) * 0.5
    else:
        risk_pct = (
            float(cfg.default_risk_pct) * float(cfg.bear_short_risk_multiplier)
            if side == "SHORT"
            else float(cfg.default_risk_pct)
        )
        max_pos_pct = (
            float(cfg.max_position_pct) * float(cfg.bear_short_risk_multiplier)
            if side == "SHORT"
            else float(cfg.max_position_pct)
        )

    # Guard 3: Portfolio heat & correlation protection (prevents simultaneous multi-asset wipeouts)
    if enforce_portfolio_guard and cfg.enable_cro_guard:
        tier_risks = _build_open_position_risks(open_tier_positions, default_equity=equity)
        cro_dec = evaluate_portfolio_guard(
            candidate_symbol=symbol,
            candidate_asset_class=asset_class,
            proposed_risk_pct=round(risk_pct * 100.0, 4),
            open_positions=tier_risks,
            return_series_map=return_series_map,
            max_portfolio_heat_pct=cfg.cro_max_portfolio_heat_pct,
            min_viable_risk_pct=cfg.cro_min_viable_risk_pct,
            correlation_threshold=cfg.cro_correlation_threshold,
            max_correlated_positions=cfg.cro_max_correlated_positions,
        )
        if cro_dec.action in ("REJECT_HEAT", "REJECT_CORRELATION"):
            return None
        if cro_dec.action == "SCALE_HEAT":
            risk_pct = max(0.0, cro_dec.adjusted_risk_pct / 100.0)

    sizing = calculate_position_size(
        equity=equity,
        entry_price=entry_ref,
        stop_loss=stop_loss,
        risk_pct=risk_pct,
        max_position_pct=max_pos_pct,
        asset_class=asset_class,
    )
    qty = float(sizing.get("quantity") or 0.0)
    if qty <= 0.0:
        return None

    order_side = "SELL" if side == "SHORT" else "BUY"
    costs = apply_execution_costs(
        price=entry_ref,
        side=order_side,
        asset_class=asset_class,
        quantity=qty,
    )
    fill_price = float(costs["fill_price"])
    entry_fee_usd = float(costs["fee_usd"])
    slippage_usd = float(costs["slippage_usd"])
    trade_id = str(uuid4())

    ctx = dict(entry_context or {})
    if plan.get("max_hold_hours") is not None:
        ctx.setdefault("max_hold_hours", float(plan["max_hold_hours"]))
    ctx.setdefault("breakeven_r_multiple", 1.0 if tier == "SHADOW_CORE" else None)
    ctx.setdefault("planned_rr", float(plan.get("rr_ratio") or 0.0))

    row: dict[str, Any] = {
        "trade_id": trade_id,
        "run_id": run_id,
        "pick_id": pick_id,
        "tier": tier,
        "sleeve_code": sleeve_code,
        "symbol": symbol,
        "asset_class": asset_class,
        "event_type": "OPEN",
        "side": side,
        "quantity": qty,
        "price": fill_price,
        "stop_loss": stop_loss,
        "initial_stop_loss": stop_loss,
        "target_price": target_price,
        "breakeven_armed": False,
        "realized_pnl": None,
        "entry_fee_usd": entry_fee_usd,
        "exit_fee_usd": 0.0,
        "slippage_usd": slippage_usd,
        "entry_context": ctx,
        "note": (
            f"{tier} [{sleeve_code}] {side} OPEN @ {fill_price} "
            f"(SL {stop_loss}, TP {target_price}, fee=${entry_fee_usd:.4f})"
        ),
    }

    try:
        ins = db.table("kairo_shadow_ledger").insert(row).execute()
        persisted = dict(ins.data[0]) if ins.data else row
        if open_positions_cache is not None:
            open_positions_cache.append(persisted)
        return persisted
    except Exception as exc:
        logger.warning("Failed to open shadow position for %s (%s): %s", symbol, sleeve_code, exc)
        return None


def settle_shadow_positions(
    db: Any,
    *,
    market: Literal["US", "CRYPTO"],
    candles_by_symbol: dict[str, list[dict[str, Any]]],
    live_prices_by_symbol: dict[str, float | None] | None = None,
    current_regime: str | None = None,
    run_id: str | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
    reflective_service: ReflectiveMemoryService | None = None,
    scan_llm_counter: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Settle open kairo_shadow_ledger positions for market and record 2-stage post-mortem lessons."""
    summary: dict[str, Any] = {
        "checked": 0,
        "settled": 0,
        "core_settled": 0,
        "lab_settled": 0,
        "tp_hits": 0,
        "sl_hits": 0,
        "time_stops": 0,
        "memory_lessons_recorded": 0,
    }
    if db is None:
        return summary

    cfg = settings or get_settings()
    if not cfg.enable_shadow_ledger:
        return summary

    open_trades = get_open_shadow_positions(db, market=market)
    summary["checked"] = len(open_trades)
    if not open_trades:
        return summary

    coach = reflective_service or ReflectiveMemoryService(db=db, settings=cfg)
    ref_now = now or datetime.now(timezone.utc)

    for trade in open_trades:
        trade_id = str(trade.get("trade_id") or "").strip()
        symbol = str(trade.get("symbol") or "").upper().strip()
        tier_raw = str(trade.get("tier") or "SHADOW_LAB").upper().strip()
        tier: ShadowTier = "SHADOW_CORE" if tier_raw == "SHADOW_CORE" else "SHADOW_LAB"
        sleeve_code = str(trade.get("sleeve_code") or "EMA_PULLBACK")
        asset_class = normalize_asset_class(str(trade.get("asset_class") or market))
        side: Literal["LONG", "SHORT"] = (
            "SHORT"
            if str(trade.get("side") or "").upper().strip() in ("SHORT", "SELL")
            else "LONG"
        )
        entry_price = float(trade.get("price") or 0.0)
        stop_loss = float(trade.get("stop_loss") or 0.0)
        initial_sl = float(trade.get("initial_stop_loss") or stop_loss)
        target_price = float(trade.get("target_price") or 0.0)
        quantity = float(trade.get("quantity") or 0.0)
        entry_fee_usd = float(trade.get("entry_fee_usd") or 0.0)
        open_slip = float(trade.get("slippage_usd") or 0.0)
        be_armed = bool(trade.get("breakeven_armed", False))
        ctx = trade.get("entry_context") if isinstance(trade.get("entry_context"), dict) else {}

        if not trade_id or not symbol or entry_price <= 0.0 or stop_loss <= 0.0 or target_price <= 0.0 or quantity <= 0.0:
            continue

        candles = candles_by_symbol.get(symbol) or []
        if not candles:
            continue

        max_hold_hours = (
            float(ctx["max_hold_hours"])
            if ctx.get("max_hold_hours") is not None
            else (72.0 if asset_class == "CRYPTO" else 168.0)
        )
        be_r = ctx.get("breakeven_r_multiple")
        if be_r is None and "breakeven_r_multiple" not in ctx:
            be_r = 1.0 if tier == "SHADOW_CORE" else None

        decision = evaluate_position_settlement(
            entry_price=entry_price,
            stop_loss=stop_loss,
            target_price=target_price,
            quantity=quantity,
            candles=candles,
            live_price=(live_prices_by_symbol or {}).get(symbol),
            opened_at=str(trade.get("created_at") or "") or None,
            asset_class=asset_class,
            initial_stop_loss=initial_sl,
            entry_fee_usd=entry_fee_usd,
            breakeven_armed=be_armed,
            max_hold_hours=max_hold_hours,
            now=ref_now,
            apply_costs=True,
            side=side,
            breakeven_r_multiple=float(be_r) if be_r is not None else None,
        )

        if decision.breakeven_triggered and decision.new_stop_loss is not None and not decision.should_settle:
            try:
                db.table("kairo_shadow_ledger").update(
                    {
                        "stop_loss": decision.new_stop_loss,
                        "breakeven_armed": True,
                        "initial_stop_loss": initial_sl,
                    }
                ).eq("trade_id", trade_id).eq("event_type", "OPEN").execute()
            except Exception as exc:
                logger.warning("Failed to update shadow breakeven stop for %s: %s", trade_id, exc)
            continue

        if not decision.should_settle:
            continue

        assert (
            decision.event_type is not None
            and decision.exit_reason is not None
            and decision.exit_price is not None
            and decision.realized_pnl is not None
            and decision.realized_pnl_pct is not None
            and decision.realized_r is not None
        )

        # Idempotency guard
        try:
            existing_resp = (
                db.table("kairo_shadow_ledger")
                .select("event_type")
                .eq("trade_id", trade_id)
                .execute()
            )
            if any(
                str(r.get("event_type") or "").upper() in CLOSE_EVENT_TYPES
                for r in (existing_resp.data or [])
            ):
                continue
        except Exception:
            pass

        closed_at = ref_now.isoformat()
        pm = analyze_closed_trade_forensics(
            symbol=symbol,
            asset_class=asset_class,
            side=side,
            strategy=sleeve_code,
            entry_price=entry_price,
            exit_price=decision.exit_price,
            initial_stop_loss=initial_sl,
            target_price=target_price,
            exit_reason=decision.exit_reason,
            realized_r=decision.realized_r,
            realized_pnl=decision.realized_pnl,
            opened_at=str(trade.get("created_at") or "") or None,
            closed_at=closed_at,
            candles=candles,
            entry_context=ctx,
            current_regime=current_regime,
            breakeven_armed=(be_armed or decision.breakeven_triggered),
        )

        close_row: dict[str, Any] = {
            "trade_id": trade_id,
            "run_id": run_id or trade.get("run_id"),
            "pick_id": trade.get("pick_id"),
            "tier": tier,
            "sleeve_code": sleeve_code,
            "symbol": symbol,
            "asset_class": asset_class,
            "event_type": decision.event_type,
            "side": side,
            "quantity": quantity,
            "price": decision.exit_price,
            "stop_loss": decision.new_stop_loss or stop_loss,
            "initial_stop_loss": initial_sl,
            "target_price": target_price,
            "breakeven_armed": be_armed or decision.breakeven_triggered,
            "realized_pnl": decision.realized_pnl,
            "realized_pnl_pct": decision.realized_pnl_pct,
            "realized_r": decision.realized_r,
            "entry_fee_usd": entry_fee_usd,
            "exit_fee_usd": decision.exit_fee_usd,
            "slippage_usd": round(open_slip + decision.slippage_usd, 6),
            "mfe_r": pm.mfe_r,
            "mae_r": pm.mae_r,
            "hold_hours": pm.hold_hours,
            "exit_reason": decision.exit_reason,
            "entry_context": ctx,
            "closed_at": closed_at,
            "note": (
                f"{tier} [{sleeve_code}] {decision.exit_reason}: "
                f"R={decision.realized_r:+.2f}R ({pm.mistake_category})"
            ),
        }

        try:
            db.table("kairo_shadow_ledger").insert(close_row).execute()
        except Exception as exc:
            logger.warning("Failed to insert shadow close row for %s: %s", trade_id, exc)
            continue

        summary["settled"] += 1
        if tier == "SHADOW_CORE":
            summary["core_settled"] += 1
        else:
            summary["lab_settled"] += 1
        if decision.exit_reason == "TP_HIT":
            summary["tp_hits"] += 1
        elif decision.exit_reason == "TIME_STOP":
            summary["time_stops"] += 1
        else:
            summary["sl_hits"] += 1

        try:
            coach.record_post_mortem_lesson(
                close_row,
                open_trade=trade,
                candles=candles,
                current_regime=current_regime,
                ledger_tier=tier,
                sleeve_code=sleeve_code,
                scan_llm_counter=scan_llm_counter,
            )
            summary["memory_lessons_recorded"] += 1
        except Exception as exc:
            logger.warning("Shadow post-mortem recording failed for %s: %s", symbol, exc)

    return summary


__all__ = [
    "ShadowTier",
    "compute_shadow_tier_equity",
    "get_open_shadow_positions",
    "get_open_shadow_symbols",
    "open_shadow_position",
    "settle_shadow_positions",
]
