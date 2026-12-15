from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel

AssetClass = Literal["US", "CRYPTO"]

# Principled, inspectable ATR-normalized gap profiles per asset class:
# - US equities trade in discrete sessions with normal overnight gaps (~0.1-0.8 ATR);
#   earnings/macro shocks exceed ~1.25 ATR from prior close.
# - Crypto trades 24/7 continuously with near-zero bar-to-bar gaps; tighter chase and
#   shock bounds prevent chasing intraday spikes.
ASSET_CLASS_GAP_PROFILES: dict[AssetClass, dict[str, float]] = {
    "US": {
        "max_chase_atr": 0.85,
        "max_overnight_shock_atr": 1.25,
        "min_effective_rr": 1.5,
    },
    "CRYPTO": {
        "max_chase_atr": 0.60,
        "max_overnight_shock_atr": 0.75,
        "min_effective_rr": 1.5,
    },
}


def normalize_asset_class(market: str | None) -> AssetClass | None:
    if market is None:
        return None
    norm = market.upper().strip()
    if not norm:
        return None
    if norm == "CRYPTO":
        return "CRYPTO"
    return "US"


class GapGuardrailResult(BaseModel):
    """Deterministic market-open / live-price gap guardrail evaluation."""

    status: Literal["ACTIONABLE", "WAIT_PULLBACK", "INVALIDATED_GAP", "UNKNOWN_PRICE"]
    planned_entry: float
    live_price: float | None = None
    gap_pct: float | None = None
    effective_rr: float | None = None
    reason: str
    market: AssetClass | None = None
    mode: Literal["atr_normalized", "static_pct"] = "static_pct"
    gap_atr: float | None = None
    overnight_gap_atr: float | None = None
    max_chase_atr: float | None = None
    max_overnight_shock_atr: float | None = None
    threshold_formula: str = ""


def evaluate_gap_guardrail(
    planned_entry: float,
    stop_loss: float,
    target_price: float,
    live_price: float | None,
    max_chase_pct: float = 0.02,
    min_effective_rr: float | None = None,
    *,
    market: str | None = None,
    atr: float | None = None,
    prev_close: float | None = None,
    max_chase_atr: float | None = None,
    max_overnight_shock_atr: float | None = None,
    side: str | None = None,
) -> GapGuardrailResult:
    """Evaluate whether a planned trade setup is still actionable at the live/open price.

    Strictly read-only/deterministic: never mutates the quantitative entry, stop, or target.
    When `atr` (> 0) is supplied, uses asset-class aware ATR-normalized thresholds to
    distinguish normal session opens from abnormal shock/earnings gaps. Otherwise falls
    back cleanly to the static percentage `max_chase_pct` guardrail.
    """
    market_norm = normalize_asset_class(market)
    profile = ASSET_CLASS_GAP_PROFILES[market_norm or "US"]
    eff_min_rr = (
        float(min_effective_rr)
        if min_effective_rr is not None
        else profile["min_effective_rr"]
    )

    use_atr = atr is not None and math.isfinite(atr) and atr > 0.0
    eff_max_chase_atr = (
        float(max_chase_atr)
        if max_chase_atr is not None
        else (profile["max_chase_atr"] if use_atr else None)
    )
    eff_max_overnight_atr = (
        float(max_overnight_shock_atr)
        if max_overnight_shock_atr is not None
        else (profile["max_overnight_shock_atr"] if use_atr else None)
    )
    has_prev_close = (
        prev_close is not None and math.isfinite(prev_close) and prev_close > 0.0
    )

    if use_atr:
        assert eff_max_chase_atr is not None and eff_max_overnight_atr is not None
        if has_prev_close:
            formula = (
                f"[{market_norm or 'US'}] chase_atr <= {eff_max_chase_atr:.2f} "
                f"AND |overnight_gap_atr| <= {eff_max_overnight_atr:.2f} "
                f"AND effective_rr >= {eff_min_rr:.2f}"
            )
        else:
            formula = (
                f"[{market_norm or 'US'}] chase_atr <= {eff_max_chase_atr:.2f} "
                f"AND effective_rr >= {eff_min_rr:.2f}"
            )
        mode: Literal["atr_normalized", "static_pct"] = "atr_normalized"
    else:
        formula = (
            f"gap_pct <= {max_chase_pct * 100:.2f}% "
            f"AND effective_rr >= {eff_min_rr:.2f}"
        )
        mode = "static_pct"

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
            market=market_norm,
            mode=mode,
            max_chase_atr=eff_max_chase_atr,
            max_overnight_shock_atr=eff_max_overnight_atr,
            threshold_formula=formula,
        )

    if not math.isfinite(planned_entry) or planned_entry <= 0.0:
        return GapGuardrailResult(
            status="UNKNOWN_PRICE",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=None,
            effective_rr=None,
            reason="Planned entry price is invalid.",
            market=market_norm,
            mode=mode,
            max_chase_atr=eff_max_chase_atr,
            max_overnight_shock_atr=eff_max_overnight_atr,
            threshold_formula=formula,
        )

    is_short = (
        str(side).upper().strip() in ("SHORT", "SELL")
        if side is not None
        else (stop_loss > planned_entry)
    )
    raw_gap_pct = (
        (planned_entry - live_price) / planned_entry
        if is_short
        else (live_price - planned_entry) / planned_entry
    )
    gap_pct = round(raw_gap_pct, 4)

    raw_gap_atr: float | None = None
    gap_atr: float | None = None
    raw_overnight_atr: float | None = None
    overnight_gap_atr: float | None = None

    if use_atr:
        assert atr is not None
        raw_gap_atr = (
            (planned_entry - live_price) / atr
            if is_short
            else (live_price - planned_entry) / atr
        )
        gap_atr = round(raw_gap_atr, 3)
        if has_prev_close:
            assert prev_close is not None
            raw_overnight_atr = (live_price - prev_close) / atr
            overnight_gap_atr = round(raw_overnight_atr, 3)

    sl_broken = (live_price >= stop_loss) if is_short else (live_price <= stop_loss)
    if sl_broken:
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
            market=market_norm,
            mode=mode,
            gap_atr=gap_atr,
            overnight_gap_atr=overnight_gap_atr,
            max_chase_atr=eff_max_chase_atr,
            max_overnight_shock_atr=eff_max_overnight_atr,
            threshold_formula=formula,
        )

    raw_effective_rr = (
        (live_price - target_price) / (stop_loss - live_price)
        if is_short
        else (target_price - live_price) / (live_price - stop_loss)
    )
    effective_rr = round(raw_effective_rr, 2)

    tp_reached = (live_price <= target_price) if is_short else (live_price >= target_price)
    if tp_reached:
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
            market=market_norm,
            mode=mode,
            gap_atr=gap_atr,
            overnight_gap_atr=overnight_gap_atr,
            max_chase_atr=eff_max_chase_atr,
            max_overnight_shock_atr=eff_max_overnight_atr,
            threshold_formula=formula,
        )

    degraded_rr = raw_effective_rr < eff_min_rr
    reasons: list[str] = []

    if use_atr:
        assert (
            raw_gap_atr is not None
            and eff_max_chase_atr is not None
            and eff_max_overnight_atr is not None
        )
        exceeded_chase = raw_gap_atr > eff_max_chase_atr
        exceeded_shock = (
            raw_overnight_atr is not None
            and abs(raw_overnight_atr) > eff_max_overnight_atr
        )
        if exceeded_chase:
            reasons.append(
                f"chase {gap_atr:+.2f} ATR exceeds max chase {eff_max_chase_atr:.2f} ATR"
            )
        if exceeded_shock:
            reasons.append(
                f"overnight gap {overnight_gap_atr:+.2f} ATR exceeds shock limit "
                f"+/-{eff_max_overnight_atr:.2f} ATR"
            )
    else:
        exceeded_chase = raw_gap_pct > max_chase_pct
        exceeded_shock = False
        if exceeded_chase:
            reasons.append(
                f"gap {gap_pct * 100:+.2f}% exceeds max chase +{max_chase_pct * 100:.2f}%"
            )

    if degraded_rr:
        reasons.append(
            f"effective R:R {effective_rr:.2f} is below minimum {eff_min_rr:.2f}"
        )

    if exceeded_chase or exceeded_shock or degraded_rr:
        return GapGuardrailResult(
            status="WAIT_PULLBACK",
            planned_entry=planned_entry,
            live_price=live_price,
            gap_pct=gap_pct,
            effective_rr=effective_rr,
            reason=f"Do not chase: {'; '.join(reasons)}.",
            market=market_norm,
            mode=mode,
            gap_atr=gap_atr,
            overnight_gap_atr=overnight_gap_atr,
            max_chase_atr=eff_max_chase_atr,
            max_overnight_shock_atr=eff_max_overnight_atr,
            threshold_formula=formula,
        )

    if use_atr:
        overnight_note = (
            f", overnight {overnight_gap_atr:+.2f} ATR"
            if overnight_gap_atr is not None
            else ""
        )
        detail = (
            f"Actionable at {live_price} (gap {gap_pct * 100:+.2f}%, "
            f"chase {gap_atr:+.2f} ATR{overnight_note}, "
            f"effective R:R 1:{effective_rr:.2f})."
        )
    else:
        detail = (
            f"Actionable at {live_price} (gap {gap_pct * 100:+.2f}%, "
            f"effective R:R 1:{effective_rr:.2f})."
        )

    return GapGuardrailResult(
        status="ACTIONABLE",
        planned_entry=planned_entry,
        live_price=live_price,
        gap_pct=gap_pct,
        effective_rr=effective_rr,
        reason=detail,
        market=market_norm,
        mode=mode,
        gap_atr=gap_atr,
        overnight_gap_atr=overnight_gap_atr,
        max_chase_atr=eff_max_chase_atr,
        max_overnight_shock_atr=eff_max_overnight_atr,
        threshold_formula=formula,
    )


__all__ = [
    "ASSET_CLASS_GAP_PROFILES",
    "AssetClass",
    "GapGuardrailResult",
    "evaluate_gap_guardrail",
    "normalize_asset_class",
]
