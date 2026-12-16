from __future__ import annotations

from abc import ABC, abstractmethod
import logging
import os
from typing import Any
from uuid import uuid4

from app.engine.position_sizer import (
    apply_execution_costs,
    calculate_position_size,
    normalize_asset_class,
)
from app.engine.risk_ledger import CLOSE_EVENT_TYPES, compute_portfolio_metrics

logger = logging.getLogger(__name__)


class ExecutionAdapter(ABC):
    """Abstract broker-agnostic execution interface."""

    @abstractmethod
    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "MARKET",
        stop_loss: float | None = None,
        take_profit: float | None = None,
        asset_class: str = "US",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Submit an order and return structured fill/order metadata."""

    @abstractmethod
    def cancel_order(self, order_id: str) -> dict[str, Any]:
        """Cancel an open order or position by order/trade identifier."""

    @abstractmethod
    def get_account_equity(self) -> float:
        """Return current account equity in USD."""


class PaperExecutionAdapter(ExecutionAdapter):
    """Paper execution adapter backed by Supabase kairo_paper_ledger."""

    def __init__(self, db: Any, *, default_equity: float = 10000.0) -> None:
        self._db = db
        self._default_equity = float(default_equity)

    def get_account_equity(self) -> float:
        if self._db is None:
            return self._default_equity
        try:
            risk_resp = (
                self._db.table("kairo_risk_state")
                .select("starting_equity")
                .eq("id", 1)
                .limit(1)
                .execute()
            )
            risk_rows = risk_resp.data or []
            starting_equity = (
                float(risk_rows[0].get("starting_equity") or self._default_equity)
                if risk_rows
                else self._default_equity
            )
            ledger_resp = (
                self._db.table("kairo_paper_ledger")
                .select("*")
                .order("created_at", desc=False)
                .execute()
            )
            events = [dict(r) for r in (ledger_resp.data or [])]
            metrics = compute_portfolio_metrics(events, starting_equity=starting_equity)
            return float(metrics.current_equity)
        except Exception as exc:
            logger.warning("PaperExecutionAdapter failed to compute equity: %s", exc)
            return self._default_equity

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "MARKET",
        stop_loss: float | None = None,
        take_profit: float | None = None,
        asset_class: str = "US",
        **kwargs: Any,
    ) -> dict[str, Any]:
        ref_price = kwargs.get("price")
        if ref_price is None or float(ref_price) <= 0.0:
            raise ValueError("PaperExecutionAdapter.place_order requires price > 0")

        price_val = float(ref_price)
        norm_asset = normalize_asset_class(asset_class)
        pick_id = kwargs.get("pick_id")
        strategy_name = str(kwargs.get("strategy_name") or "EMA_PULLBACK")
        ml_prob = kwargs.get("ml_prob")
        note = kwargs.get("note")
        auto_size = bool(kwargs.get("auto_size", False))
        risk_pct = float(kwargs.get("risk_pct", 0.01))
        max_position_pct = float(kwargs.get("max_position_pct", 0.20))

        qty_val = float(quantity)
        sizing: dict[str, float] | None = None
        if auto_size or (qty_val <= 0.0 and stop_loss is not None):
            if stop_loss is None or float(stop_loss) <= 0.0:
                return {
                    "status": "rejected",
                    "reason": "stop_loss > 0 required for auto_size",
                }
            equity = self.get_account_equity()
            sizing = calculate_position_size(
                equity=equity,
                entry_price=price_val,
                stop_loss=float(stop_loss),
                risk_pct=risk_pct,
                max_position_pct=max_position_pct,
                asset_class=norm_asset,
            )
            qty_val = float(sizing["quantity"])
            if qty_val <= 0.0:
                return {
                    "status": "rejected",
                    "reason": "Calculated position size is zero",
                    "sizing": sizing,
                }

        costs = apply_execution_costs(
            price=price_val,
            side=side,
            asset_class=norm_asset,
            quantity=qty_val,
        )
        fill_price = float(costs["fill_price"])
        entry_fee_usd = float(costs["fee_usd"])
        slippage_usd = float(costs["slippage_usd"])
        trade_id = str(uuid4())
        ledger_side = (
            "SHORT"
            if str(side).upper().strip() in ("SELL", "SHORT")
            else "LONG"
        )
        entry_context = kwargs.get("entry_context")

        full_row: dict[str, Any] = {
            "trade_id": trade_id,
            "pick_id": pick_id,
            "symbol": symbol.upper().strip(),
            "asset_class": norm_asset,
            "event_type": "OPEN",
            "side": ledger_side,
            "quantity": qty_val,
            "price": fill_price,
            "realized_pnl": None,
            "stop_loss": float(stop_loss) if stop_loss is not None else None,
            "target_price": float(take_profit) if take_profit is not None else None,
            "entry_fee_usd": entry_fee_usd,
            "exit_fee_usd": 0.0,
            "slippage_usd": slippage_usd,
            "initial_stop_loss": float(stop_loss) if stop_loss is not None else None,
            "breakeven_armed": False,
            "strategy_name": strategy_name,
            "ml_prob": float(ml_prob) if ml_prob is not None else None,
            "entry_context": entry_context if isinstance(entry_context, dict) else {},
            "note": note
            or (
                f"PAPER {order_type.upper()} {ledger_side} fill @ {fill_price} "
                f"(fee=${entry_fee_usd:.4f}, slip=${slippage_usd:.4f})"
            ),
        }

        persisted = dict(full_row)
        if self._db is not None:
            try:
                ins = self._db.table("kairo_paper_ledger").insert(full_row).execute()
                if ins.data:
                    persisted = dict(ins.data[0])
            except Exception as exc:
                logger.warning(
                    "PaperExecutionAdapter extended insert failed (%s); retrying base schema.",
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
                    "stop_loss",
                    "target_price",
                    "note",
                )
                fallback_row = {
                    k: full_row[k]
                    for k in base_keys
                    if k in full_row and full_row[k] is not None
                }
                ins = self._db.table("kairo_paper_ledger").insert(fallback_row).execute()
                if ins.data:
                    persisted = dict(ins.data[0])

        return {
            "status": "filled",
            "mode": "PAPER",
            "order_id": trade_id,
            "trade_id": trade_id,
            "symbol": symbol.upper().strip(),
            "side": side.upper().strip(),
            "asset_class": norm_asset,
            "order_type": order_type.upper().strip(),
            "quantity": qty_val,
            "requested_price": price_val,
            "fill_price": fill_price,
            "entry_fee_usd": entry_fee_usd,
            "slippage_usd": slippage_usd,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "strategy_name": strategy_name,
            "ml_prob": ml_prob,
            "sizing": sizing,
            "event": persisted,
        }

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        if self._db is None:
            return {"status": "not_found", "order_id": order_id, "mode": "PAPER"}
        resp = (
            self._db.table("kairo_paper_ledger")
            .select("*")
            .eq("trade_id", order_id)
            .order("created_at", desc=False)
            .execute()
        )
        rows = [dict(r) for r in (resp.data or [])]
        open_ev = next(
            (r for r in rows if str(r.get("event_type") or "").upper() == "OPEN"),
            None,
        )
        already_closed = any(
            str(r.get("event_type") or "").upper() in CLOSE_EVENT_TYPES for r in rows
        )
        if open_ev is None or already_closed:
            return {"status": "not_found", "order_id": order_id, "mode": "PAPER"}

        open_side = (
            "SHORT"
            if str(open_ev.get("side") or "").upper().strip() in ("SELL", "SHORT")
            else "LONG"
        )
        close_row: dict[str, Any] = {
            "trade_id": order_id,
            "pick_id": open_ev.get("pick_id"),
            "symbol": open_ev["symbol"],
            "asset_class": open_ev["asset_class"],
            "event_type": "CLOSE_MANUAL",
            "side": open_side,
            "quantity": float(open_ev["quantity"]),
            "price": float(open_ev["price"]),
            "realized_pnl": 0.0,
            "exit_reason": "CANCELLED",
            "note": "Cancelled via PaperExecutionAdapter",
        }
        try:
            self._db.table("kairo_paper_ledger").insert(close_row).execute()
        except Exception:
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
            self._db.table("kairo_paper_ledger").insert(
                {k: close_row[k] for k in base_keys}
            ).execute()
        return {"status": "cancelled", "order_id": order_id, "mode": "PAPER"}


def _is_live_broker_enabled(enabled: bool | None) -> bool:
    if enabled is not None:
        return bool(enabled)
    mode = (os.getenv("EXECUTION_MODE", "PAPER") or "PAPER").upper().strip()
    flag = (os.getenv("LIVE_BROKER_ENABLED", "") or "").lower().strip()
    return mode == "LIVE" and flag == "true"


class AlpacaExecutionAdapter(ExecutionAdapter):
    """Non-blocking stub for Alpaca US equities live execution."""

    def __init__(self, *, enabled: bool | None = None) -> None:
        self._enabled = _is_live_broker_enabled(enabled)

    def _guard(self) -> None:
        if not self._enabled:
            raise NotImplementedError("Live broker adapter disabled in PAPER mode")
        raise NotImplementedError(
            "Live broker adapter requires broker credentials and live SDK integration"
        )

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "MARKET",
        stop_loss: float | None = None,
        take_profit: float | None = None,
        asset_class: str = "US",
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._guard()
        return {}

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        self._guard()
        return {}

    def get_account_equity(self) -> float:
        self._guard()
        return 0.0


class BinanceCCXTExecutionAdapter(ExecutionAdapter):
    """Non-blocking stub for Binance CCXT crypto live execution."""

    def __init__(self, *, enabled: bool | None = None) -> None:
        self._enabled = _is_live_broker_enabled(enabled)

    def _guard(self) -> None:
        if not self._enabled:
            raise NotImplementedError("Live broker adapter disabled in PAPER mode")
        raise NotImplementedError(
            "Live broker adapter requires broker credentials and live SDK integration"
        )

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str = "MARKET",
        stop_loss: float | None = None,
        take_profit: float | None = None,
        asset_class: str = "CRYPTO",
        **kwargs: Any,
    ) -> dict[str, Any]:
        self._guard()
        return {}

    def cancel_order(self, order_id: str) -> dict[str, Any]:
        self._guard()
        return {}

    def get_account_equity(self) -> float:
        self._guard()
        return 0.0


def get_execution_adapter(
    db: Any,
    execution_mode: str = "PAPER",
    asset_class: str = "US",
    live_broker_enabled: bool = False,
) -> ExecutionAdapter:
    """Factory returning PaperExecutionAdapter by default or live stub when LIVE."""
    mode = (execution_mode or "PAPER").upper().strip()
    if mode == "LIVE":
        norm_asset = normalize_asset_class(asset_class)
        if norm_asset == "CRYPTO":
            return BinanceCCXTExecutionAdapter(enabled=live_broker_enabled)
        return AlpacaExecutionAdapter(enabled=live_broker_enabled)
    return PaperExecutionAdapter(db)


__all__ = [
    "AlpacaExecutionAdapter",
    "BinanceCCXTExecutionAdapter",
    "ExecutionAdapter",
    "PaperExecutionAdapter",
    "get_execution_adapter",
]
