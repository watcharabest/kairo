from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.engine.position_sizer import (
    apply_execution_costs,
    get_round_trip_fee_buffer,
)
from app.engine.post_mortem import analyze_closed_trade_forensics
from app.services.reflective_coach import ReflectiveMemoryService
from app.engine.risk_ledger import (
    CLOSE_EVENT_TYPES,
    compute_portfolio_metrics,
    evaluate_kill_switch,
    extract_open_trades,
)
from app.engine.telemetry import build_telemetry_event
from app.services.market_data import (
    fetch_crypto_candles,
    fetch_latest_price,
    fetch_us_candles,
)

logger = logging.getLogger(__name__)


class SettlementDecision(BaseModel):
    """Deterministic SL/TP/Time-Stop/Breakeven evaluation for a single open paper trade."""

    should_settle: bool
    event_type: Literal["CLOSE_TP", "CLOSE_SL", "CLOSE_TIME_STOP"] | None = None
    exit_reason: Literal["TP_HIT", "SL_HIT", "TIME_STOP"] | None = None
    exit_price: float | None = None
    realized_pnl: float | None = None
    realized_pnl_pct: float | None = None
    realized_r: float | None = None
    exit_fee_usd: float = 0.0
    slippage_usd: float = 0.0
    breakeven_triggered: bool = False
    new_stop_loss: float | None = None
    trigger_timestamp: str | None = None
    reason: str = ""


class SettledTradeRecord(BaseModel):
    """Summary of one paper trade closed by auto-settlement."""

    trade_id: str
    symbol: str
    asset_class: str
    event_type: Literal["CLOSE_TP", "CLOSE_SL", "CLOSE_TIME_STOP"]
    exit_reason: Literal["TP_HIT", "SL_HIT", "TIME_STOP"]
    entry_price: float
    exit_price: float
    stop_loss: float
    target_price: float
    quantity: float
    realized_pnl: float
    realized_pnl_pct: float
    realized_r: float
    entry_fee_usd: float = 0.0
    exit_fee_usd: float = 0.0
    slippage_usd: float = 0.0
    breakeven_armed: bool = False
    closed_at: str


class SettlementSummary(BaseModel):
    """Aggregate summary of an auto-settlement sweep across OPEN paper trades."""

    checked_open_trades: int = Field(default=0, ge=0)
    settled_count: int = Field(default=0, ge=0)
    tp_hits: int = Field(default=0, ge=0)
    sl_hits: int = Field(default=0, ge=0)
    time_stops: int = Field(default=0, ge=0)
    breakeven_armed_count: int = Field(default=0, ge=0)
    breakeven_events: list[dict[str, Any]] = Field(default_factory=list)
    skipped_count: int = Field(default=0, ge=0)
    kill_switch_triggered: bool = False
    checked_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    settled_trades: list[SettledTradeRecord] = Field(default_factory=list)


def _positive_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0.0 else None


def _parse_iso_ts(raw: str | None) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _build_settled_decision(
    *,
    entry_price: float,
    stop_loss: float,
    target_price: float,
    quantity: float,
    exit_reason: Literal["TP_HIT", "SL_HIT", "TIME_STOP"],
    trigger_timestamp: str | None,
    reason: str,
    raw_exit_price: float | None = None,
    initial_stop_loss: float | None = None,
    asset_class: str = "US",
    entry_fee_usd: float = 0.0,
    apply_costs: bool = True,
    breakeven_triggered: bool = False,
    new_stop_loss: float | None = None,
    side: Literal["LONG", "SHORT"] = "LONG",
) -> SettlementDecision:
    if exit_reason == "SL_HIT":
        event_type: Literal["CLOSE_TP", "CLOSE_SL", "CLOSE_TIME_STOP"] = "CLOSE_SL"
        base_exit_price = raw_exit_price if raw_exit_price is not None else stop_loss
    elif exit_reason == "TIME_STOP":
        event_type = "CLOSE_TIME_STOP"
        base_exit_price = raw_exit_price if raw_exit_price is not None else entry_price
    else:
        event_type = "CLOSE_TP"
        base_exit_price = raw_exit_price if raw_exit_price is not None else target_price

    side_norm: Literal["LONG", "SHORT"] = "SHORT" if str(side).upper().strip() == "SHORT" else "LONG"
    if apply_costs:
        costs = apply_execution_costs(
            price=base_exit_price,
            side="BUY" if side_norm == "SHORT" else "SELL",
            asset_class=asset_class,
            quantity=quantity,
        )
        exit_price = float(costs["fill_price"])
        exit_fee_usd = float(costs["fee_usd"])
        exit_slippage_usd = float(costs["slippage_usd"])
    else:
        exit_price = float(base_exit_price)
        exit_fee_usd = 0.0
        exit_slippage_usd = 0.0

    gross_pnl = (
        (entry_price - exit_price) * quantity
        if side_norm == "SHORT"
        else (exit_price - entry_price) * quantity
    )
    realized_pnl = round(gross_pnl - float(entry_fee_usd) - exit_fee_usd, 4)
    notional_entry = entry_price * quantity
    realized_pnl_pct = (
        round((realized_pnl / notional_entry) * 100.0, 4)
        if notional_entry > 0.0
        else 0.0
    )
    eff_initial_sl = (
        float(initial_stop_loss)
        if initial_stop_loss is not None and initial_stop_loss > 0.0
        else stop_loss
    )
    initial_risk_usd = (
        (eff_initial_sl - entry_price) * quantity
        if side_norm == "SHORT"
        else (entry_price - eff_initial_sl) * quantity
    )
    realized_r = (
        round(realized_pnl / initial_risk_usd, 4)
        if initial_risk_usd > 0.0
        else 0.0
    )

    return SettlementDecision(
        should_settle=True,
        event_type=event_type,
        exit_reason=exit_reason,
        exit_price=round(exit_price, 6),
        realized_pnl=realized_pnl,
        realized_pnl_pct=realized_pnl_pct,
        realized_r=realized_r,
        exit_fee_usd=exit_fee_usd,
        slippage_usd=exit_slippage_usd,
        breakeven_triggered=breakeven_triggered,
        new_stop_loss=new_stop_loss,
        trigger_timestamp=trigger_timestamp,
        reason=reason,
    )


def evaluate_position_settlement(
    *,
    entry_price: float,
    stop_loss: float,
    target_price: float,
    quantity: float,
    candles: list[dict[str, Any]] | None = None,
    live_price: float | None = None,
    opened_at: str | None = None,
    asset_class: str = "US",
    initial_stop_loss: float | None = None,
    entry_fee_usd: float = 0.0,
    breakeven_armed: bool = False,
    max_hold_hours: float | None = None,
    now: datetime | None = None,
    apply_costs: bool = True,
    side: Literal["LONG", "SHORT"] = "LONG",
    breakeven_r_multiple: float | None = 1.0,
) -> SettlementDecision:
    """Evaluate whether an OPEN LONG paper trade hit SL, TP, 1R Breakeven, or Time-Stop.

    Conservative fill rule:
      - Walks candles chronologically on/after `opened_at`.
      - If BOTH `low <= stop_loss` and `high >= target_price` occur on the same
        candle, conservatively assumes `SL_HIT` first.
      - Auto-Breakeven (1R): if unrealized profit >= 1.0 * initial_risk_distance
        and `stop_loss < entry_price`, moves stop_loss to `entry_price * (1 + fee_buffer)`.
      - Time-Stop: if held > `max_hold_hours` (72h Crypto, 168h US) and not in profit,
        closes at current market price with `TIME_STOP`.
    """
    if entry_price <= 0.0 or stop_loss <= 0.0 or target_price <= 0.0 or quantity <= 0.0:
        return SettlementDecision(
            should_settle=False,
            reason="Invalid entry, stop_loss, target_price, or quantity.",
        )

    side_norm: Literal["LONG", "SHORT"] = "SHORT" if str(side).upper().strip() == "SHORT" else "LONG"
    eff_initial_sl = (
        float(initial_stop_loss)
        if initial_stop_loss is not None and initial_stop_loss > 0.0
        else stop_loss
    )
    initial_risk_distance = (
        max(0.0, eff_initial_sl - entry_price)
        if side_norm == "SHORT"
        else max(0.0, entry_price - eff_initial_sl)
    )
    fee_buffer = get_round_trip_fee_buffer(asset_class)
    active_sl = float(stop_loss)
    be_armed = bool(breakeven_armed)
    be_triggered_now = False
    new_stop_loss: float | None = None

    opened_dt = _parse_iso_ts(opened_at)
    candidate_candles: list[dict[str, Any]] = []
    if candles:
        if opened_dt is not None:
            for bar in candles:
                bar_dt = _parse_iso_ts(str(bar.get("timestamp") or ""))
                if bar_dt is None or bar_dt >= opened_dt:
                    candidate_candles.append(bar)
            if not candidate_candles:
                candidate_candles = [candles[-1]]
        else:
            candidate_candles = list(candles)

    last_candle_close: float | None = None
    for bar in candidate_candles:
        open_val = _positive_float(bar.get("open"))
        low_val = _positive_float(bar.get("low"))
        high_val = _positive_float(bar.get("high"))
        close_val = _positive_float(bar.get("close"))
        if close_val is not None:
            last_candle_close = close_val
        ts_val = str(bar.get("timestamp") or "") or None
        if low_val is None or high_val is None:
            continue

        hit_sl = high_val >= active_sl if side_norm == "SHORT" else low_val <= active_sl
        hit_tp = low_val <= target_price if side_norm == "SHORT" else high_val >= target_price

        if hit_sl and hit_tp:
            sl_fill = (
                open_val
                if (open_val is not None and ((side_norm == "SHORT" and open_val >= active_sl) or (side_norm == "LONG" and open_val <= active_sl)))
                else active_sl
            )
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=ts_val,
                reason=(
                    f"Same-bar SL ({active_sl}) and TP ({target_price}) touch "
                    f"(low={low_val}, high={high_val}); conservative SL_HIT applied."
                ),
                raw_exit_price=sl_fill,
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )
        if hit_sl:
            sl_fill = (
                open_val
                if (open_val is not None and ((side_norm == "SHORT" and open_val >= active_sl) or (side_norm == "LONG" and open_val <= active_sl)))
                else active_sl
            )
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=ts_val,
                reason=(
                    f"Candle high {high_val} >= stop_loss {active_sl}."
                    if side_norm == "SHORT"
                    else f"Candle low {low_val} <= stop_loss {active_sl}."
                ),
                raw_exit_price=sl_fill,
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )
        if hit_tp:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="TP_HIT",
                trigger_timestamp=ts_val,
                reason=(
                    f"Candle low {low_val} <= target_price {target_price}."
                    if side_norm == "SHORT"
                    else f"Candle high {high_val} >= target_price {target_price}."
                ),
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )

        if breakeven_r_multiple is not None and breakeven_r_multiple > 0.0:
            be_trigger_dist = breakeven_r_multiple * initial_risk_distance
            if side_norm == "SHORT":
                if (
                    not be_armed
                    and initial_risk_distance > 0.0
                    and active_sl > entry_price
                    and (entry_price - low_val) >= be_trigger_dist
                ):
                    active_sl = round(entry_price * (1.0 - fee_buffer), 6)
                    be_armed = True
                    be_triggered_now = True
                    new_stop_loss = active_sl
            elif (
                not be_armed
                and initial_risk_distance > 0.0
                and active_sl < entry_price
                and (high_val - entry_price) >= be_trigger_dist
            ):
                active_sl = round(entry_price * (1.0 + fee_buffer), 6)
                be_armed = True
                be_triggered_now = True
                new_stop_loss = active_sl

    live_val = _positive_float(live_price)
    ref_now = now or datetime.now(timezone.utc)
    now_iso = ref_now.isoformat()

    if live_val is not None:
        live_hit_sl = live_val >= active_sl if side_norm == "SHORT" else live_val <= active_sl
        live_hit_tp = live_val <= target_price if side_norm == "SHORT" else live_val >= target_price

        if live_hit_sl:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=now_iso,
                reason=(
                    f"Live price {live_val} >= stop_loss {active_sl}."
                    if side_norm == "SHORT"
                    else f"Live price {live_val} <= stop_loss {active_sl}."
                ),
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )
        if live_hit_tp:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="TP_HIT",
                trigger_timestamp=now_iso,
                reason=(
                    f"Live price {live_val} <= target_price {target_price}."
                    if side_norm == "SHORT"
                    else f"Live price {live_val} >= target_price {target_price}."
                ),
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )
        if breakeven_r_multiple is not None and breakeven_r_multiple > 0.0:
            be_trigger_dist = breakeven_r_multiple * initial_risk_distance
            if side_norm == "SHORT":
                if (
                    not be_armed
                    and initial_risk_distance > 0.0
                    and active_sl > entry_price
                    and (entry_price - live_val) >= be_trigger_dist
                ):
                    active_sl = round(entry_price * (1.0 - fee_buffer), 6)
                    be_armed = True
                    be_triggered_now = True
                    new_stop_loss = active_sl
            elif (
                not be_armed
                and initial_risk_distance > 0.0
                and active_sl < entry_price
                and (live_val - entry_price) >= be_trigger_dist
            ):
                active_sl = round(entry_price * (1.0 + fee_buffer), 6)
                be_armed = True
                be_triggered_now = True
                new_stop_loss = active_sl

    mark_price = live_val if live_val is not None else last_candle_close
    resolved_max_hold = (
        float(max_hold_hours)
        if max_hold_hours is not None
        else (72.0 if _normalize_market_from_asset_class(asset_class) == "CRYPTO" else 168.0)
    )
    if opened_dt is not None and mark_price is not None and resolved_max_hold > 0.0:
        held_hours = (ref_now - opened_dt).total_seconds() / 3600.0
        not_in_profit = (mark_price >= entry_price) if side_norm == "SHORT" else (mark_price <= entry_price)
        if held_hours > resolved_max_hold and not_in_profit:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=active_sl,
                target_price=target_price,
                quantity=quantity,
                exit_reason="TIME_STOP",
                trigger_timestamp=now_iso,
                reason=(
                    f"Time-Stop triggered: held {held_hours:.1f}h > "
                    f"{resolved_max_hold:.1f}h with mark {mark_price} "
                    f"{'>=' if side_norm == 'SHORT' else '<='} entry {entry_price}."
                ),
                raw_exit_price=mark_price,
                initial_stop_loss=eff_initial_sl,
                asset_class=asset_class,
                entry_fee_usd=entry_fee_usd,
                apply_costs=apply_costs,
                breakeven_triggered=be_triggered_now,
                new_stop_loss=new_stop_loss,
                side=side_norm,
            )

    return SettlementDecision(
        should_settle=False,
        breakeven_triggered=be_triggered_now,
        new_stop_loss=new_stop_loss,
        reason=(
            f"Breakeven armed at {new_stop_loss}; position remains OPEN."
            if be_triggered_now
            else "Position remains OPEN within SL/TP bounds."
        ),
    )


def _normalize_market_from_asset_class(asset_class: str) -> Literal["US", "CRYPTO"]:
    norm = (asset_class or "").upper().strip()
    return "CRYPTO" if norm == "CRYPTO" else "US"


def _resolve_sl_tp_for_open_trade(
    db: Any,
    open_trade: dict[str, Any],
) -> tuple[float | None, float | None]:
    sl = _positive_float(open_trade.get("stop_loss"))
    tp = _positive_float(open_trade.get("target_price"))
    if sl is not None and tp is not None:
        return sl, tp

    pick_id = open_trade.get("pick_id")
    if db is not None and pick_id:
        try:
            resp = (
                db.table("kairo_trade_picks")
                .select("stop_loss,target_price")
                .eq("id", pick_id)
                .limit(1)
                .execute()
            )
            rows = resp.data or []
            if rows:
                sl = sl or _positive_float(rows[0].get("stop_loss"))
                tp = tp or _positive_float(rows[0].get("target_price"))
        except Exception as exc:
            logger.warning("Failed to resolve pick %s SL/TP: %s", pick_id, exc)
    return sl, tp


def _insert_close_row_backcompat(db: Any, full_row: dict[str, Any]) -> dict[str, Any]:
    """Insert CLOSE_* event, gracefully falling back if migration 006 columns are absent."""
    try:
        ins = db.table("kairo_paper_ledger").insert(full_row).execute()
        return dict(ins.data[0]) if ins.data else full_row
    except Exception as exc:
        logger.warning(
            "Insert with extended settlement columns failed (%s); retrying base schema.",
            exc,
        )
        base_keys = (
            "trade_id",
            "pick_id",
            "symbol",
            "asset_class",
            "event_type",
            "side",
            "quantity",
            "price",
            "realized_pnl",
            "note",
        )
        fallback_row = {k: full_row[k] for k in base_keys if k in full_row}
        if fallback_row.get("event_type") == "CLOSE_TIME_STOP":
            fallback_row["event_type"] = "CLOSE_MANUAL"
        ins = db.table("kairo_paper_ledger").insert(fallback_row).execute()
        return dict(ins.data[0]) if ins.data else fallback_row


def _emit_breakeven_telemetry(
    db: Any,
    *,
    run_id: str | None,
    symbol: str,
    market: Literal["US", "CRYPTO"],
    trade_id: str,
    entry_price: float,
    old_stop_loss: float,
    new_stop_loss: float,
) -> None:
    if db is None:
        return
    resolved_run_id = run_id
    if not resolved_run_id:
        try:
            r_resp = (
                db.table("kairo_bot_runs")
                .select("id")
                .order("started_at", desc=True)
                .limit(1)
                .execute()
            )
            if r_resp.data:
                resolved_run_id = str(r_resp.data[0]["id"])
        except Exception:
            resolved_run_id = None
    if not resolved_run_id:
        return

    summary = (
        f"{symbol}: BREAKEVEN_ARMED at 1R; moved SL from "
        f"{old_stop_loss:.4f} to {new_stop_loss:.4f} (entry {entry_price:.4f})."
    )
    event = build_telemetry_event(
        run_id=resolved_run_id,
        agent_id="catalyst",
        state="ALERT",
        market=market,
        ticker=symbol,
        formula="unrealized_profit >= 1.0 * initial_risk_distance",
        summary=summary,
        metrics={
            "trade_id": trade_id,
            "entry_price": entry_price,
            "old_stop_loss": old_stop_loss,
            "new_stop_loss": new_stop_loss,
        },
    )
    try:
        db.table("kairo_bot_logs").insert(
            {
                "run_id": resolved_run_id,
                "level": "INFO",
                "stage": "breakeven_armed",
                "message": summary,
                "meta": {
                    "event_type": "BREAKEVEN_ARMED",
                    "trade_id": trade_id,
                    "symbol": symbol,
                    "old_stop_loss": old_stop_loss,
                    "new_stop_loss": new_stop_loss,
                    "telemetry": event.model_dump(),
                },
            }
        ).execute()
    except Exception as exc:
        logger.warning("Failed to log BREAKEVEN_ARMED telemetry for %s: %s", symbol, exc)


def settle_open_paper_trades(
    db: Any,
    *,
    market: Literal["US", "CRYPTO"] | None = None,
    candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    live_prices_by_symbol: dict[str, float | None] | None = None,
    fetch_candles_fn: Callable[[str, Literal["US", "CRYPTO"]], list[dict[str, Any]]] | None = None,
    fetch_price_fn: Callable[[str, str], float | None] | None = None,
    run_id: str | None = None,
    now: datetime | None = None,
    apply_costs: bool = True,
    current_regime: str | None = None,
    scan_llm_counter: dict[str, int] | None = None,
) -> SettlementSummary:
    """Inspect all OPEN paper trades in kairo_paper_ledger and settle SL/TP hits idempotently."""
    now_iso = datetime.now(timezone.utc).isoformat()
    if db is None:
        return SettlementSummary(checked_at=now_iso)

    try:
        resp = (
            db.table("kairo_paper_ledger")
            .select("*")
            .order("created_at", desc=False)
            .execute()
        )
        all_events = [dict(r) for r in (resp.data or [])]
    except Exception as exc:
        logger.warning("Auto-settlement failed to read kairo_paper_ledger: %s", exc)
        return SettlementSummary(checked_at=now_iso)

    open_trades = extract_open_trades(all_events)
    if market is not None:
        open_trades = [
            t
            for t in open_trades
            if _normalize_market_from_asset_class(str(t.get("asset_class") or "")) == market
        ]

    if not open_trades:
        return SettlementSummary(checked_open_trades=0, checked_at=now_iso)

    candle_cache: dict[str, list[dict[str, Any]]] = dict(candles_by_symbol or {})
    price_cache: dict[str, float | None] = dict(live_prices_by_symbol or {})

    def _default_fetch_candles(sym: str, mkt: Literal["US", "CRYPTO"]) -> list[dict[str, Any]]:
        if mkt == "CRYPTO":
            return fetch_crypto_candles(sym, interval="4h", limit=50)
        return fetch_us_candles(sym, period="1mo", interval="1d")

    candles_loader = fetch_candles_fn or _default_fetch_candles
    price_loader = fetch_price_fn or fetch_latest_price

    settled_records: list[SettledTradeRecord] = []
    be_events: list[dict[str, Any]] = []
    tp_hits = 0
    sl_hits = 0
    time_stops = 0
    breakeven_armed_count = 0
    skipped_count = 0

    for trade in open_trades:
        trade_id = str(trade.get("trade_id") or "").strip()
        symbol = str(trade.get("symbol") or "").upper().strip()
        asset_class = str(trade.get("asset_class") or "US").upper().strip()
        trade_market = _normalize_market_from_asset_class(asset_class)
        entry_price = _positive_float(trade.get("price"))
        quantity = _positive_float(trade.get("quantity"))

        if not trade_id or not symbol or entry_price is None or quantity is None:
            skipped_count += 1
            continue

        # Double-check idempotency per trade_id directly before evaluating/writing
        try:
            existing_resp = (
                db.table("kairo_paper_ledger")
                .select("event_type")
                .eq("trade_id", trade_id)
                .execute()
            )
            if any(
                str(r.get("event_type") or "").upper() in CLOSE_EVENT_TYPES
                for r in (existing_resp.data or [])
            ):
                continue
        except Exception as exc:
            logger.warning("Idempotency check failed for trade %s: %s", trade_id, exc)
            skipped_count += 1
            continue

        stop_loss, target_price = _resolve_sl_tp_for_open_trade(db, trade)
        if stop_loss is None or target_price is None:
            skipped_count += 1
            continue

        if symbol not in candle_cache:
            try:
                candle_cache[symbol] = candles_loader(symbol, trade_market)
            except Exception as exc:
                logger.warning("Settlement candle fetch failed for %s: %s", symbol, exc)
                candle_cache[symbol] = []

        if symbol not in price_cache:
            try:
                price_cache[symbol] = price_loader(symbol, trade_market)
            except Exception as exc:
                logger.warning("Settlement live price fetch failed for %s: %s", symbol, exc)
                price_cache[symbol] = None

        entry_fee_usd = float(trade.get("entry_fee_usd") or 0.0)
        open_slippage_usd = float(trade.get("slippage_usd") or 0.0)
        initial_stop_loss = _positive_float(trade.get("initial_stop_loss")) or stop_loss
        be_armed = bool(trade.get("breakeven_armed", False))
        strategy_name = str(trade.get("strategy_name") or "EMA_PULLBACK")
        ml_prob = trade.get("ml_prob")
        trade_side: Literal["LONG", "SHORT"] = (
            "SHORT"
            if str(trade.get("side") or "").upper().strip() in ("SHORT", "SELL")
            else "LONG"
        )

        decision = evaluate_position_settlement(
            entry_price=entry_price,
            stop_loss=stop_loss,
            target_price=target_price,
            quantity=quantity,
            candles=candle_cache.get(symbol),
            live_price=price_cache.get(symbol),
            opened_at=str(trade.get("created_at") or "") or None,
            asset_class=asset_class,
            initial_stop_loss=initial_stop_loss,
            entry_fee_usd=entry_fee_usd,
            breakeven_armed=be_armed,
            now=now,
            apply_costs=apply_costs,
            side=trade_side,
        )

        if decision.breakeven_triggered and decision.new_stop_loss is not None:
            breakeven_armed_count += 1
            be_events.append(
                {
                    "trade_id": trade_id,
                    "symbol": symbol,
                    "old_stop_loss": stop_loss,
                    "new_stop_loss": decision.new_stop_loss,
                }
            )
            if not decision.should_settle:
                try:
                    db.table("kairo_paper_ledger").update(
                        {
                            "stop_loss": decision.new_stop_loss,
                            "breakeven_armed": True,
                            "initial_stop_loss": initial_stop_loss,
                        }
                    ).eq("trade_id", trade_id).eq("event_type", "OPEN").execute()
                except Exception:
                    try:
                        db.table("kairo_paper_ledger").update(
                            {"stop_loss": decision.new_stop_loss}
                        ).eq("trade_id", trade_id).eq("event_type", "OPEN").execute()
                    except Exception as exc:
                        logger.warning(
                            "Failed to persist breakeven stop update for %s: %s",
                            trade_id,
                            exc,
                        )
                _emit_breakeven_telemetry(
                    db,
                    run_id=run_id,
                    symbol=symbol,
                    market=trade_market,
                    trade_id=trade_id,
                    entry_price=entry_price,
                    old_stop_loss=stop_loss,
                    new_stop_loss=decision.new_stop_loss,
                )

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
        effective_sl = (
            decision.new_stop_loss
            if decision.new_stop_loss is not None
            else stop_loss
        )
        effective_be_armed = be_armed or decision.breakeven_triggered
        total_slippage_usd = round(open_slippage_usd + decision.slippage_usd, 6)
        closed_at = (now or datetime.now(timezone.utc)).isoformat()
        pm = analyze_closed_trade_forensics(
            symbol=symbol,
            asset_class=asset_class,
            side=trade_side,
            strategy=strategy_name,
            entry_price=entry_price,
            exit_price=decision.exit_price,
            initial_stop_loss=initial_stop_loss,
            target_price=target_price,
            exit_reason=decision.exit_reason,
            realized_r=decision.realized_r,
            realized_pnl=decision.realized_pnl,
            opened_at=str(trade.get("created_at") or "") or None,
            closed_at=closed_at,
            candles=candle_cache.get(symbol),
            entry_context=trade.get("entry_context") if isinstance(trade.get("entry_context"), dict) else {},
            current_regime=current_regime,
            breakeven_armed=effective_be_armed,
        )
        close_row: dict[str, Any] = {
            "trade_id": trade_id,
            "pick_id": trade.get("pick_id"),
            "symbol": symbol,
            "asset_class": asset_class,
            "event_type": decision.event_type,
            "side": trade_side,
            "quantity": quantity,
            "price": decision.exit_price,
            "stop_loss": effective_sl,
            "target_price": target_price,
            "realized_pnl": decision.realized_pnl,
            "exit_reason": decision.exit_reason,
            "realized_pnl_pct": decision.realized_pnl_pct,
            "realized_r": decision.realized_r,
            "entry_fee_usd": entry_fee_usd,
            "exit_fee_usd": decision.exit_fee_usd,
            "slippage_usd": total_slippage_usd,
            "initial_stop_loss": initial_stop_loss,
            "breakeven_armed": effective_be_armed,
            "strategy_name": strategy_name,
            "ml_prob": ml_prob,
            "mfe_r": pm.mfe_r,
            "mae_r": pm.mae_r,
            "hold_hours": pm.hold_hours,
            "closed_at": closed_at,
            "note": (
                f"Auto-settled ({decision.exit_reason}): "
                f"R={decision.realized_r:+.2f}R ({decision.realized_pnl_pct:+.2f}%). "
                f"{decision.reason}"
            ),
        }
        _insert_close_row_backcompat(db, close_row)
        try:
            ReflectiveMemoryService(db=db).record_post_mortem_lesson(
                close_row,
                open_trade=trade,
                candles=candle_cache.get(symbol),
                current_regime=current_regime,
                ledger_tier="OPERATOR",
                sleeve_code=strategy_name,
                scan_llm_counter=scan_llm_counter,
            )
        except Exception as exc:
            logger.warning("Post-settlement reflective memory hook failed: %s", exc)

        if decision.exit_reason == "TP_HIT":
            tp_hits += 1
        elif decision.exit_reason == "TIME_STOP":
            time_stops += 1
        else:
            sl_hits += 1

        settled_records.append(
            SettledTradeRecord(
                trade_id=trade_id,
                symbol=symbol,
                asset_class=asset_class,
                event_type=decision.event_type,
                exit_reason=decision.exit_reason,
                entry_price=entry_price,
                exit_price=decision.exit_price,
                stop_loss=effective_sl,
                target_price=target_price,
                quantity=quantity,
                realized_pnl=decision.realized_pnl,
                realized_pnl_pct=decision.realized_pnl_pct,
                realized_r=decision.realized_r,
                entry_fee_usd=entry_fee_usd,
                exit_fee_usd=decision.exit_fee_usd,
                slippage_usd=total_slippage_usd,
                breakeven_armed=effective_be_armed,
                closed_at=closed_at,
            )
        )

    kill_switch_triggered = False
    if settled_records:
        try:
            refreshed_resp = (
                db.table("kairo_paper_ledger")
                .select("*")
                .order("created_at", desc=False)
                .execute()
            )
            refreshed_events = [dict(r) for r in (refreshed_resp.data or [])]
            risk_resp = (
                db.table("kairo_risk_state").select("*").eq("id", 1).limit(1).execute()
            )
            risk_row = (risk_resp.data or [{}])[0]
            metrics = compute_portfolio_metrics(
                refreshed_events,
                starting_equity=float(risk_row.get("starting_equity") or 10000.0),
            )
            tripped, trip_reason = evaluate_kill_switch(
                metrics,
                max_drawdown_pct=float(risk_row.get("max_drawdown_pct") or 0.05),
                max_consecutive_losses=int(risk_row.get("max_consecutive_losses") or 3),
            )
            if tripped:
                kill_switch_triggered = True
                trip_iso = datetime.now(timezone.utc).isoformat()
                db.table("kairo_risk_state").update(
                    {
                        "kill_switch_active": True,
                        "kill_switch_reason": trip_reason,
                        "triggered_at": trip_iso,
                        "updated_at": trip_iso,
                    }
                ).eq("id", 1).execute()
        except Exception as exc:
            logger.warning("Post-settlement kill-switch evaluation failed: %s", exc)

    return SettlementSummary(
        checked_open_trades=len(open_trades),
        settled_count=len(settled_records),
        tp_hits=tp_hits,
        sl_hits=sl_hits,
        time_stops=time_stops,
        breakeven_armed_count=breakeven_armed_count,
        breakeven_events=be_events,
        skipped_count=skipped_count,
        kill_switch_triggered=kill_switch_triggered,
        checked_at=now_iso,
        settled_trades=settled_records,
    )


__all__ = [
    "SettledTradeRecord",
    "SettlementDecision",
    "SettlementSummary",
    "evaluate_position_settlement",
    "settle_open_paper_trades",
]
