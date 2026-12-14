from __future__ import annotations

import math
from typing import Any


def _as_finite_float(plan: dict[str, Any], key: str) -> float | None:
    raw = plan.get(key)
    if raw is None:
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def validate_trade_plan(
    plan: dict[str, Any],
    min_rr: float = 2.0,
) -> tuple[bool, str]:
    """Strictly validate price geometry and minimum risk-reward ratio."""
    entry_low = _as_finite_float(plan, "entry_low")
    entry_high = _as_finite_float(plan, "entry_high")
    stop_loss = _as_finite_float(plan, "stop_loss")
    target_price = _as_finite_float(plan, "target_price")

    if None in (entry_low, entry_high, stop_loss, target_price):
        return False, "Missing or non-numeric price level"

    assert entry_low is not None
    assert entry_high is not None
    assert stop_loss is not None
    assert target_price is not None

    if stop_loss <= 0.0:
        return False, "stop_loss must be positive"

    if not (stop_loss < entry_low <= entry_high < target_price):
        return (
            False,
            "Invalid price hierarchy: requires stop_loss < entry_low <= entry_high < target_price",
        )

    risk = entry_high - stop_loss
    reward = target_price - entry_high
    computed_rr = reward / risk

    reported_rr = _as_finite_float(plan, "rr_ratio")
    effective_rr = min(computed_rr, reported_rr) if reported_rr is not None else computed_rr

    if effective_rr < min_rr:
        return False, f"R:R ratio {effective_rr:.2f} is below minimum {min_rr:.2f}"

    return True, "passed"
