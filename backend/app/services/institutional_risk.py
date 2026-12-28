from __future__ import annotations

import math

from pydantic import BaseModel, Field

DEFAULT_FCD_ANNUAL_RATE = 0.045
DEFAULT_DIME_RT_FEE = 0.00421


class AssetClampAllocation(BaseModel):
    """Per-asset allocation after deterministic clamp-to-cash sizing."""

    symbol: str
    raw_weight: float
    clamped_weight: float
    clipped_excess_weight: float
    notional_usd: float = 0.0
    shares: float = 0.0


class ClampToCashResult(BaseModel):
    """Deterministic portfolio sizing where all capped excess flows to USD FCD cash."""

    allocations: list[AssetClampAllocation] = Field(default_factory=list)
    target_weights: dict[str, float] = Field(default_factory=dict)
    total_invested_weight: float = 0.0
    cash_fcd_weight: float = 1.0
    total_clipped_to_cash_weight: float = 0.0
    equity_usd: float = 0.0
    total_invested_usd: float = 0.0
    cash_fcd_usd: float = 0.0
    max_weight_per_asset: float = 0.50
    max_gross_exposure: float = 1.0
    fcd_annual_rate: float = DEFAULT_FCD_ANNUAL_RATE


def clamp_weights_to_cash(
    raw_weights: dict[str, float],
    *,
    max_weight_per_asset: float = 0.50,
    max_gross_exposure: float = 1.0,
    min_weight_threshold: float = 0.0,
    fcd_annual_rate: float = DEFAULT_FCD_ANNUAL_RATE,
) -> ClampToCashResult:
    """Clamp asset target weights deterministically with excess routed strictly to cash.

    Guarantees:
    - Non-finite, non-positive, or sub-threshold weights are dropped to cash.
    - Each asset weight is capped at `max_weight_per_asset`.
    - Clipped excess is NEVER reallocated into other (weaker) names.
    - Total invested weight is capped at `max_gross_exposure` by trimming from the
      lowest raw-weight entries first, routing any trimmed weight strictly to USD FCD.
    """
    cap_asset = (
        max(0.0, min(1.0, float(max_weight_per_asset)))
        if math.isfinite(max_weight_per_asset)
        else 0.0
    )
    cap_gross = (
        max(0.0, min(1.0, float(max_gross_exposure)))
        if math.isfinite(max_gross_exposure)
        else 0.0
    )
    min_thresh = (
        max(0.0, float(min_weight_threshold))
        if math.isfinite(min_weight_threshold)
        else 0.0
    )
    fcd_rate = (
        float(fcd_annual_rate) if math.isfinite(fcd_annual_rate) and fcd_annual_rate >= 0.0 else DEFAULT_FCD_ANNUAL_RATE
    )

    cleaned: list[tuple[str, float]] = []
    for raw_sym, raw_val in raw_weights.items():
        sym = str(raw_sym or "").upper().strip()
        if not sym:
            continue
        try:
            w = float(raw_val)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(w) or w <= 0.0 or w < min_thresh:
            continue
        cleaned.append((sym, w))

    # Deterministic tie-break: highest raw weight first, then alphabetical symbol.
    cleaned.sort(key=lambda item: (-item[1], item[0]))

    clamped_rows: list[list[float | str]] = []
    for sym, raw_w in cleaned:
        clamped_w = min(raw_w, cap_asset)
        clamped_rows.append([sym, raw_w, clamped_w])

    # Enforce gross exposure cap by trimming lowest-priority entries without ever
    # increasing any asset weight.
    total_w = sum(float(row[2]) for row in clamped_rows)
    if total_w > cap_gross:
        excess = total_w - cap_gross
        for row in reversed(clamped_rows):
            if excess <= 0.0:
                break
            cur = float(row[2])
            cut = min(cur, excess)
            row[2] = cur - cut
            excess -= cut

    allocations: list[AssetClampAllocation] = []
    target_weights: dict[str, float] = {}
    total_invested = 0.0
    total_clipped = 0.0

    for sym_raw, raw_w_raw, clamped_w_raw in clamped_rows:
        sym = str(sym_raw)
        raw_w = round(float(raw_w_raw), 6)
        clamped_w = round(max(0.0, float(clamped_w_raw)), 6)
        clipped = round(max(0.0, float(raw_w_raw) - clamped_w), 6)
        total_invested += clamped_w
        total_clipped += clipped
        allocations.append(
            AssetClampAllocation(
                symbol=sym,
                raw_weight=raw_w,
                clamped_weight=clamped_w,
                clipped_excess_weight=clipped,
            )
        )
        if clamped_w > 0.0:
            target_weights[sym] = clamped_w

    total_invested_r = round(min(1.0, total_invested), 6)
    cash_fcd_w = round(max(0.0, 1.0 - total_invested_r), 6)

    return ClampToCashResult(
        allocations=allocations,
        target_weights=target_weights,
        total_invested_weight=total_invested_r,
        cash_fcd_weight=cash_fcd_w,
        total_clipped_to_cash_weight=round(total_clipped, 6),
        max_weight_per_asset=round(cap_asset, 6),
        max_gross_exposure=round(cap_gross, 6),
        fcd_annual_rate=fcd_rate,
    )


def size_portfolio_clamp_to_cash(
    equity_usd: float,
    raw_weights: dict[str, float],
    prices: dict[str, float],
    *,
    max_weight_per_asset: float = 0.50,
    max_gross_exposure: float = 1.0,
    qty_decimals: int = 6,
    fcd_annual_rate: float = DEFAULT_FCD_ANNUAL_RATE,
) -> ClampToCashResult:
    """Convert raw target weights into floored share sizes with remainder in USD FCD cash."""
    if not math.isfinite(equity_usd) or equity_usd <= 0.0:
        return ClampToCashResult(
            max_weight_per_asset=max_weight_per_asset,
            max_gross_exposure=max_gross_exposure,
            fcd_annual_rate=fcd_annual_rate,
        )

    base = clamp_weights_to_cash(
        raw_weights,
        max_weight_per_asset=max_weight_per_asset,
        max_gross_exposure=max_gross_exposure,
        fcd_annual_rate=fcd_annual_rate,
    )
    norm_prices: dict[str, float] = {}
    for k, v in prices.items():
        sym = str(k or "").upper().strip()
        try:
            p = float(v)
        except (TypeError, ValueError):
            continue
        if sym and math.isfinite(p) and p > 0.0:
            norm_prices[sym] = p

    factor = 10 ** max(0, int(qty_decimals))
    sized_allocations: list[AssetClampAllocation] = []
    final_weights: dict[str, float] = {}
    total_invested_usd = 0.0
    total_clipped = 0.0

    for alloc in base.allocations:
        price = norm_prices.get(alloc.symbol)
        if price is None or alloc.clamped_weight <= 0.0:
            clipped = round(max(0.0, alloc.raw_weight), 6)
            total_clipped += clipped
            sized_allocations.append(
                AssetClampAllocation(
                    symbol=alloc.symbol,
                    raw_weight=alloc.raw_weight,
                    clamped_weight=0.0,
                    clipped_excess_weight=clipped,
                    notional_usd=0.0,
                    shares=0.0,
                )
            )
            continue

        raw_notional = equity_usd * alloc.clamped_weight
        raw_shares = raw_notional / price
        shares = math.floor(raw_shares * factor) / factor
        notional = round(shares * price, 2)
        eff_weight = round(notional / equity_usd, 6) if equity_usd > 0.0 else 0.0
        clipped = round(max(0.0, alloc.raw_weight - eff_weight), 6)

        total_invested_usd += notional
        total_clipped += clipped
        sized_allocations.append(
            AssetClampAllocation(
                symbol=alloc.symbol,
                raw_weight=alloc.raw_weight,
                clamped_weight=eff_weight,
                clipped_excess_weight=clipped,
                notional_usd=notional,
                shares=shares,
            )
        )
        if shares > 0.0 and eff_weight > 0.0:
            final_weights[alloc.symbol] = eff_weight

    total_invested_usd_r = round(min(equity_usd, total_invested_usd), 2)
    cash_fcd_usd = round(max(0.0, equity_usd - total_invested_usd_r), 2)
    total_invested_weight = round(min(1.0, total_invested_usd_r / equity_usd), 6)
    cash_fcd_weight = round(max(0.0, 1.0 - total_invested_weight), 6)

    return ClampToCashResult(
        allocations=sized_allocations,
        target_weights=final_weights,
        total_invested_weight=total_invested_weight,
        cash_fcd_weight=cash_fcd_weight,
        total_clipped_to_cash_weight=round(total_clipped, 6),
        equity_usd=round(float(equity_usd), 2),
        total_invested_usd=total_invested_usd_r,
        cash_fcd_usd=cash_fcd_usd,
        max_weight_per_asset=base.max_weight_per_asset,
        max_gross_exposure=base.max_gross_exposure,
        fcd_annual_rate=base.fcd_annual_rate,
    )


__all__ = [
    "AssetClampAllocation",
    "ClampToCashResult",
    "DEFAULT_DIME_RT_FEE",
    "DEFAULT_FCD_ANNUAL_RATE",
    "clamp_weights_to_cash",
    "size_portfolio_clamp_to_cash",
]
