from __future__ import annotations

import math
from typing import Literal

AssetClass = Literal["US", "CRYPTO"]

COST_MODELS: dict[AssetClass, dict[str, float | int]] = {
    "US": {
        "slippage_pct": 0.0005,
        "fee_pct": 0.0,
        "fee_buffer": 0.0010,
        "qty_decimals": 4,
    },
    "CRYPTO": {
        "slippage_pct": 0.0008,
        "fee_pct": 0.0010,
        "fee_buffer": 0.0030,
        "qty_decimals": 6,
    },
}


def normalize_asset_class(asset_class: str) -> AssetClass:
    """Normalize asset class string to 'US' or 'CRYPTO'."""
    norm = (asset_class or "").upper().strip()
    return "CRYPTO" if norm == "CRYPTO" else "US"


def get_round_trip_fee_buffer(asset_class: str = "US") -> float:
    """Return conservative round-trip fee + slippage buffer for breakeven stops."""
    resolved = normalize_asset_class(asset_class)
    return float(COST_MODELS[resolved]["fee_buffer"])


def calculate_position_size(
    equity: float,
    entry_price: float,
    stop_loss: float,
    risk_pct: float = 0.01,
    max_position_pct: float = 0.20,
    asset_class: str = "US",
) -> dict[str, float]:
    """Calculate volatility/stop-distance position size capped by max_position_pct.

    Uses fixed fractional risk (equity * risk_pct) divided by stop distance,
    capped so notional_value <= equity * max_position_pct, floored to asset precision.
    """
    zero_result: dict[str, float] = {
        "quantity": 0.0,
        "notional_value": 0.0,
        "risk_amount": 0.0,
        "risk_pct_actual": 0.0,
        "stop_distance_pct": 0.0,
    }

    if (
        not math.isfinite(equity)
        or not math.isfinite(entry_price)
        or not math.isfinite(stop_loss)
        or not math.isfinite(risk_pct)
        or not math.isfinite(max_position_pct)
    ):
        return zero_result

    if equity <= 0.0 or entry_price <= 0.0 or stop_loss <= 0.0:
        return zero_result
    if risk_pct <= 0.0 or max_position_pct <= 0.0:
        return zero_result

    stop_distance = abs(entry_price - stop_loss)
    if stop_distance <= 1e-12:
        return zero_result

    resolved = normalize_asset_class(asset_class)
    qty_decimals = int(COST_MODELS[resolved]["qty_decimals"])
    factor = 10 ** qty_decimals

    target_risk_usd = equity * risk_pct
    raw_qty = target_risk_usd / stop_distance
    max_qty = (equity * max_position_pct) / entry_price
    capped_qty = min(raw_qty, max_qty)
    quantity = math.floor(capped_qty * factor) / factor

    if quantity <= 0.0:
        return zero_result

    notional_value = round(quantity * entry_price, 4)
    risk_amount = round(quantity * stop_distance, 4)
    risk_pct_actual = round(risk_amount / equity, 6)
    stop_distance_pct = round(stop_distance / entry_price, 6)

    return {
        "quantity": quantity,
        "notional_value": notional_value,
        "risk_amount": risk_amount,
        "risk_pct_actual": risk_pct_actual,
        "stop_distance_pct": stop_distance_pct,
    }


def apply_execution_costs(
    price: float,
    side: str,
    asset_class: str = "US",
    quantity: float = 1.0,
) -> dict[str, float]:
    """Apply realistic broker slippage and commission/taker fees.

    US: 0.05% slippage, $0 commission.
    CRYPTO: 0.08% slippage, 0.10% taker fee.
    """
    if not math.isfinite(price) or price <= 0.0:
        raise ValueError(f"price must be finite and > 0, got {price}")
    if not math.isfinite(quantity) or quantity < 0.0:
        raise ValueError(f"quantity must be finite and >= 0, got {quantity}")

    norm_side = (side or "").upper().strip()
    resolved = normalize_asset_class(asset_class)
    model = COST_MODELS[resolved]
    slippage_pct = float(model["slippage_pct"])
    fee_pct = float(model["fee_pct"])

    if norm_side in ("BUY", "LONG", "OPEN"):
        fill_price = price * (1.0 + slippage_pct)
    elif norm_side in ("SELL", "SHORT", "CLOSE"):
        fill_price = price * (1.0 - slippage_pct)
    else:
        raise ValueError(f"Unsupported side '{side}'; expected BUY/LONG or SELL/SHORT")

    slippage_usd = round(abs(fill_price - price) * quantity, 6)
    fee_usd = round((fill_price * quantity) * fee_pct, 6)

    return {
        "fill_price": round(fill_price, 6),
        "fee_usd": fee_usd,
        "slippage_usd": slippage_usd,
    }


__all__ = [
    "COST_MODELS",
    "apply_execution_costs",
    "calculate_position_size",
    "get_round_trip_fee_buffer",
    "normalize_asset_class",
]
