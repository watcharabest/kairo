from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel


class GapGuardrailResult(BaseModel):
    """Deterministic market-open / live-price gap guardrail evaluation."""

    status: Literal["ACTIONABLE", "WAIT_PULLBACK", "INVALIDATED_GAP", "UNKNOWN_PRICE"]
    planned_entry: float
    live_price: float | None = None
    gap_pct: float | None = None
    effective_rr: float | None = None
    reason: str


def evaluate_gap_guardrail(
    planned_entry: float,
    stop_loss: float,
    target_price: float,
    live_price: float | None,
    max_chase_pct: float = 0.02,
    min_effective_rr: float = 1.5,
) -> GapGuardrailResult:
    """Evaluate whether a planned trade setup is still actionable at the live market price.

    Strictly read-only/deterministic: never mutates the quantitative entry, stop, or target.
    """
    if (
        live_price is None
        or not math.isfinite(live_price)
        or live_price <= 0.0
    ):
        return GapGuardrailResult(
            status="UNKNOWN_PRICE",
            planned_entry=planned_entry,
            live_price=None,
            gap_pct=None,
            effective_rr=None,
            reason="Live market price unavailable or non-positive.",
        )

    if not math.isfinite(planned_entry) or planned_entry <= 0.0:
        return GapGuardrailResult(
            status="UNKNOWN_PRICE",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=None,
            effective_rr=None,
            reason="Planned entry price is invalid.",
        )

    raw_gap_pct = (live_price - planned_entry) / planned_entry
    gap_pct = round(raw_gap_pct, 4)

    if live_price <= stop_loss:
        return GapGuardrailResult(
            status="INVALIDATED_GAP",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=gap_pct,
            effective_rr=None,
            reason=(
                f"Live price {live_price} broke stop loss {stop_loss} "
                f"(gap {gap_pct * 100:+.2f}%)."
            ),
        )

    raw_effective_rr = (target_price - live_price) / (live_price - stop_loss)
    effective_rr = round(raw_effective_rr, 2)

    if live_price >= target_price:
        return GapGuardrailResult(
            status="WAIT_PULLBACK",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=gap_pct,
            effective_rr=effective_rr,
            reason=(
                f"Live price {live_price} already reached/exceeded target {target_price} "
                f"(gap {gap_pct * 100:+.2f}%); do not chase."
            ),
        )

    exceeded_chase = raw_gap_pct > max_chase_pct
    degraded_rr = raw_effective_rr < min_effective_rr

    if exceeded_chase or degraded_rr:
        reasons: list[str] = []
        if exceeded_chase:
            reasons.append(
                f"gap {gap_pct * 100:+.2f}% exceeds max chase +{max_chase_pct * 100:.2f}%"
            )
        if degraded_rr:
            reasons.append(
                f"effective R:R {effective_rr:.2f} is below minimum {min_effective_rr:.2f}"
            )
        return GapGuardrailResult(
            status="WAIT_PULLBACK",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=gap_pct,
            effective_rr=effective_rr,
            reason=f"Do not chase: {'; '.join(reasons)}.",
        )

    return GapGuardrailResult(
        status="ACTIONABLE",
        planned_entry=planned_entry,
        live_price=live_price,
        gap_pct=gap_pct,
        effective_rr=effective_rr,
        reason=(
            f"Actionable at {live_price} (gap {gap_pct * 100:+.2f}%, "
            f"effective R:R 1:{effective_rr:.2f})."
        ),
    )


__all__ = [
    "GapGuardrailResult",
    "evaluate_gap_guardrail",
]
