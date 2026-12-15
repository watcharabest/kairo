from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel

LivePickStatus = Literal[
    "INVALIDATED",
    "IN_ZONE",
    "ABOVE_ZONE",
    "BELOW_ZONE",
    "UNKNOWN",
]


class LivePickEvaluation(BaseModel):
    """Deterministic real-time validity evaluation for a trade pick."""

    current_price: float | None = None
    live_status: LivePickStatus = "UNKNOWN"
    distance_to_entry_pct: float | None = None
    is_actionable: bool = False


def _positive_finite(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) and num > 0.0 else None


def resolve_pick_side(
    *,
    side: Any = None,
    entry_low: Any = None,
    entry_high: Any = None,
    stop_loss: Any = None,
    target_price: Any = None,
    strategy: Any = None,
    strategy_name: Any = None,
) -> Literal["LONG", "SHORT"]:
    """Resolve pick direction deterministically from explicit side, strategy, or SL geometry."""
    if side is not None:
        side_norm = str(side).upper().strip()
        if side_norm in ("SHORT", "SELL"):
            return "SHORT"
        if side_norm in ("LONG", "BUY"):
            return "LONG"

    strat_text = f"{strategy or ''} {strategy_name or ''}".upper()
    if "SHORT" in strat_text:
        return "SHORT"

    low = _positive_finite(entry_low)
    high = _positive_finite(entry_high)
    sl = _positive_finite(stop_loss)
    _ = _positive_finite(target_price)
    if sl is not None and (high is not None or low is not None):
        ref_high = max(x for x in (low, high) if x is not None)
        if sl > ref_high:
            return "SHORT"
    return "LONG"


def evaluate_pick_live_status(
    *,
    current_price: Any,
    entry_low: Any,
    entry_high: Any,
    stop_loss: Any,
    target_price: Any = None,
    side: str | None = None,
) -> LivePickEvaluation:
    """Compute live_status and distance_to_entry_pct deterministically for LONG and SHORT.

    Rules (checked in strict safety order):
      - LONG:  INVALIDATED when current_price <= stop_loss
      - SHORT: INVALIDATED when current_price >= stop_loss
      - IN_ZONE:     entry_low <= current_price <= entry_high
      - ABOVE_ZONE:  current_price > entry_high (and < stop_loss for SHORT)
      - BELOW_ZONE:  current_price < entry_low (and > stop_loss for LONG)
      - UNKNOWN:     missing or non-positive price / plan levels
    """
    price = _positive_finite(current_price)
    low = _positive_finite(entry_low)
    high = _positive_finite(entry_high)
    sl = _positive_finite(stop_loss)
    tp = _positive_finite(target_price)

    if price is None or low is None or high is None or sl is None:
        return LivePickEvaluation(
            current_price=price,
            live_status="UNKNOWN",
            distance_to_entry_pct=None,
            is_actionable=False,
        )

    zone_low = min(low, high)
    zone_high = max(low, high)
    resolved_side = resolve_pick_side(
        side=side,
        entry_low=zone_low,
        entry_high=zone_high,
        stop_loss=sl,
        target_price=tp,
    )

    if resolved_side == "SHORT":
        if price >= sl:
            dist_pct = round(((price - zone_high) / zone_high) * 100.0, 2)
            return LivePickEvaluation(
                current_price=price,
                live_status="INVALIDATED",
                distance_to_entry_pct=dist_pct,
                is_actionable=False,
            )
        if zone_low <= price <= zone_high:
            return LivePickEvaluation(
                current_price=price,
                live_status="IN_ZONE",
                distance_to_entry_pct=0.0,
                is_actionable=True,
            )
        if price > zone_high:
            dist_pct = round(((price - zone_high) / zone_high) * 100.0, 2)
            return LivePickEvaluation(
                current_price=price,
                live_status="ABOVE_ZONE",
                distance_to_entry_pct=dist_pct,
                is_actionable=False,
            )
        dist_pct = round(((price - zone_low) / zone_low) * 100.0, 2)
        return LivePickEvaluation(
            current_price=price,
            live_status="BELOW_ZONE",
            distance_to_entry_pct=dist_pct,
            is_actionable=False,
        )

    if price <= sl:
        dist_pct = round(((price - zone_low) / zone_low) * 100.0, 2)
        return LivePickEvaluation(
            current_price=price,
            live_status="INVALIDATED",
            distance_to_entry_pct=dist_pct,
            is_actionable=False,
        )

    if zone_low <= price <= zone_high:
        return LivePickEvaluation(
            current_price=price,
            live_status="IN_ZONE",
            distance_to_entry_pct=0.0,
            is_actionable=True,
        )

    if price > zone_high:
        dist_pct = round(((price - zone_high) / zone_high) * 100.0, 2)
        return LivePickEvaluation(
            current_price=price,
            live_status="ABOVE_ZONE",
            distance_to_entry_pct=dist_pct,
            is_actionable=False,
        )

    dist_pct = round(((price - zone_low) / zone_low) * 100.0, 2)
    return LivePickEvaluation(
        current_price=price,
        live_status="BELOW_ZONE",
        distance_to_entry_pct=dist_pct,
        is_actionable=False,
    )


__all__ = [
    "LivePickEvaluation",
    "LivePickStatus",
    "evaluate_pick_live_status",
    "resolve_pick_side",
]
