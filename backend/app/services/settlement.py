from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from app.engine.risk_ledger import (
    CLOSE_EVENT_TYPES,
    compute_portfolio_metrics,
    evaluate_kill_switch,
    extract_open_trades,
)
from app.services.market_data import (
    fetch_crypto_candles,
    fetch_latest_price,
    fetch_us_candles,
)

logger = logging.getLogger(__name__)


class SettlementDecision(BaseModel):
    """Deterministic SL/TP settlement evaluation for a single open paper trade."""

    should_settle: bool
    event_type: Literal["CLOSE_TP", "CLOSE_SL"] | None = None
    exit_reason: Literal["TP_HIT", "SL_HIT"] | None = None
    exit_price: float | None = None
    realized_pnl: float | None = None
    realized_pnl_pct: float | None = None
    realized_r: float | None = None
    trigger_timestamp: str | None = None
    reason: str = ""


class SettledTradeRecord(BaseModel):
    """Summary of one paper trade closed by auto-settlement."""

    trade_id: str
    symbol: str
    asset_class: str
    event_type: Literal["CLOSE_TP", "CLOSE_SL"]
    exit_reason: Literal["TP_HIT", "SL_HIT"]
    entry_price: float
    exit_price: float
    stop_loss: float
    target_price: float
    quantity: float
    realized_pnl: float
    realized_pnl_pct: float
    realized_r: float
    closed_at: str


class SettlementSummary(BaseModel):
    """Aggregate summary of an auto-settlement sweep across OPEN paper trades."""

    checked_open_trades: int = Field(default=0, ge=0)
    settled_count: int = Field(default=0, ge=0)
    tp_hits: int = Field(default=0, ge=0)
    sl_hits: int = Field(default=0, ge=0)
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
    exit_reason: Literal["TP_HIT", "SL_HIT"],
    trigger_timestamp: str | None,
    reason: str,
) -> SettlementDecision:
    if exit_reason == "SL_HIT":
        event_type: Literal["CLOSE_TP", "CLOSE_SL"] = "CLOSE_SL"
        exit_price = stop_loss
    else:
        event_type = "CLOSE_TP"
        exit_price = target_price

    realized_pnl = round((exit_price - entry_price) * quantity, 4)
    realized_pnl_pct = (
        round(((exit_price - entry_price) / entry_price) * 100.0, 4)
        if entry_price > 0.0
        else 0.0
    )
    risk_per_unit = entry_price - stop_loss
    realized_r = (
        round((exit_price - entry_price) / risk_per_unit, 4)
        if risk_per_unit > 0.0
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
) -> SettlementDecision:
    """Evaluate whether an OPEN LONG paper trade hit SL or TP.

    Conservative fill rule:
      - Walks candles chronologically on/after `opened_at`.
      - If BOTH `low <= stop_loss` and `high >= target_price` occur on the same
        candle, conservatively assumes `SL_HIT` first.
      - If no candle touched SL/TP, checks `live_price` against `stop_loss` / `target_price`.
    """
    if entry_price <= 0.0 or stop_loss <= 0.0 or target_price <= 0.0 or quantity <= 0.0:
        return SettlementDecision(
            should_settle=False,
            reason="Invalid entry, stop_loss, target_price, or quantity.",
        )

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

    for bar in candidate_candles:
        low_val = _positive_float(bar.get("low"))
        high_val = _positive_float(bar.get("high"))
        ts_val = str(bar.get("timestamp") or "") or None
        if low_val is None or high_val is None:
            continue

        hit_sl = low_val <= stop_loss
        hit_tp = high_val >= target_price

        if hit_sl and hit_tp:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=ts_val,
                reason=(
                    f"Same-bar SL ({stop_loss}) and TP ({target_price}) touch "
                    f"(low={low_val}, high={high_val}); conservative SL_HIT applied."
                ),
            )
        if hit_sl:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=ts_val,
                reason=f"Candle low {low_val} <= stop_loss {stop_loss}.",
            )
        if hit_tp:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                exit_reason="TP_HIT",
                trigger_timestamp=ts_val,
                reason=f"Candle high {high_val} >= target_price {target_price}.",
            )

    live_val = _positive_float(live_price)
    if live_val is not None:
        now_iso = datetime.now(timezone.utc).isoformat()
        if live_val <= stop_loss:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                exit_reason="SL_HIT",
                trigger_timestamp=now_iso,
                reason=f"Live price {live_val} <= stop_loss {stop_loss}.",
            )
        if live_val >= target_price:
            return _build_settled_decision(
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                exit_reason="TP_HIT",
                trigger_timestamp=now_iso,
                reason=f"Live price {live_val} >= target_price {target_price}.",
            )

    return SettlementDecision(
        should_settle=False,
        reason="Position remains OPEN within SL/TP bounds.",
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
        ins = db.table("kairo_paper_ledger").insert(fallback_row).execute()
        return dict(ins.data[0]) if ins.data else fallback_row


def settle_open_paper_trades(
    db: Any,
    *,
    market: Literal["US", "CRYPTO"] | None = None,
    candles_by_symbol: dict[str, list[dict[str, Any]]] | None = None,
    live_prices_by_symbol: dict[str, float | None] | None = None,
    fetch_candles_fn: Callable[[str, Literal["US", "CRYPTO"]], list[dict[str, Any]]] | None = None,
    fetch_price_fn: Callable[[str, str], float | None] | None = None,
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
    tp_hits = 0
    sl_hits = 0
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

        decision = evaluate_position_settlement(
            entry_price=entry_price,
            stop_loss=stop_loss,
            target_price=target_price,
            quantity=quantity,
            candles=candle_cache.get(symbol),
            live_price=price_cache.get(symbol),
            opened_at=str(trade.get("created_at") or "") or None,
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
        closed_at = datetime.now(timezone.utc).isoformat()
        close_row: dict[str, Any] = {
            "trade_id": trade_id,
            "pick_id": trade.get("pick_id"),
            "symbol": symbol,
            "asset_class": asset_class,
            "event_type": decision.event_type,
            "side": "LONG",
            "quantity": quantity,
            "price": decision.exit_price,
            "stop_loss": stop_loss,
            "target_price": target_price,
            "realized_pnl": decision.realized_pnl,
            "exit_reason": decision.exit_reason,
            "realized_pnl_pct": decision.realized_pnl_pct,
            "realized_r": decision.realized_r,
            "closed_at": closed_at,
            "note": (
                f"Auto-settled ({decision.exit_reason}): "
                f"R={decision.realized_r:+.2f}R ({decision.realized_pnl_pct:+.2f}%). "
                f"{decision.reason}"
            ),
        }
        _insert_close_row_backcompat(db, close_row)

        if decision.exit_reason == "TP_HIT":
            tp_hits += 1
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
                stop_loss=stop_loss,
                target_price=target_price,
                quantity=quantity,
                realized_pnl=decision.realized_pnl,
                realized_pnl_pct=decision.realized_pnl_pct,
                realized_r=decision.realized_r,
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
