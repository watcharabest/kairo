from __future__ import annotations

import math
from typing import Literal, Sequence

from pydantic import BaseModel, Field


class OpenPositionRisk(BaseModel):
    symbol: str
    asset_class: str
    risk_pct: float = Field(ge=0.0)


class PortfolioGuardDecision(BaseModel):
    action: Literal["APPROVE", "SCALE_HEAT", "REJECT_HEAT", "REJECT_CORRELATION"]
    adjusted_risk_pct: float
    current_heat_pct: float
    projected_heat_pct: float
    max_heat_pct: float
    remaining_heat_pct: float
    correlated_symbols: list[str] = Field(default_factory=list)
    max_corr: float | None = None
    reason: str


def _pearson_corr(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Compute Pearson correlation in pure Python over overlapping tail points."""
    n = min(len(xs), len(ys))
    if n < 10:
        return None
    x_tail = [float(v) for v in xs[-n:]]
    y_tail = [float(v) for v in ys[-n:]]
    if not all(math.isfinite(v) for v in x_tail + y_tail):
        return None

    mean_x = sum(x_tail) / n
    mean_y = sum(y_tail) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(x_tail, y_tail))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in x_tail))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in y_tail))
    if den_x <= 1e-12 or den_y <= 1e-12:
        return None
    return max(-1.0, min(1.0, num / (den_x * den_y)))


def evaluate_portfolio_guard(
    *,
    candidate_symbol: str,
    candidate_asset_class: str,
    proposed_risk_pct: float,
    open_positions: Sequence[OpenPositionRisk],
    return_series_map: dict[str, list[float]] | None = None,
    max_portfolio_heat_pct: float = 3.5,
    min_viable_risk_pct: float = 0.25,
    correlation_threshold: float = 0.75,
    max_correlated_positions: int = 2,
) -> PortfolioGuardDecision:
    """Deterministic Sub-Agent 08-A: Portfolio Heat & Correlation Guard."""
    sym = candidate_symbol.upper().strip()
    asset_norm = candidate_asset_class.upper().strip()
    proposed = max(0.0, float(proposed_risk_pct))
    max_heat = max(0.0, float(max_portfolio_heat_pct))
    min_viable = max(0.0, float(min_viable_risk_pct))

    current_heat = round(sum(max(0.0, float(p.risk_pct)) for p in open_positions), 4)
    remaining_heat = round(max(0.0, max_heat - current_heat), 4)

    if remaining_heat < min_viable:
        return PortfolioGuardDecision(
            action="REJECT_HEAT",
            adjusted_risk_pct=0.0,
            current_heat_pct=current_heat,
            projected_heat_pct=current_heat,
            max_heat_pct=max_heat,
            remaining_heat_pct=remaining_heat,
            reason=(
                f"Portfolio heat exhausted: current {current_heat:.2f}% / {max_heat:.2f}% "
                f"(remaining {remaining_heat:.2f}% < {min_viable:.2f}% minimum)."
            ),
        )

    series_map = return_series_map or {}
    cand_series = series_map.get(sym, [])
    correlated: list[str] = []
    max_corr: float | None = None

    for pos in open_positions:
        pos_sym = pos.symbol.upper().strip()
        pos_asset = pos.asset_class.upper().strip()
        pos_series = series_map.get(pos_sym, [])

        corr = _pearson_corr(cand_series, pos_series)
        if corr is not None:
            if max_corr is None or corr > max_corr:
                max_corr = round(corr, 4)
            if corr >= correlation_threshold:
                correlated.append(pos_sym)
        elif asset_norm == "CRYPTO" and pos_asset == "CRYPTO":
            correlated.append(pos_sym)

    if len(correlated) >= max(1, int(max_correlated_positions)):
        return PortfolioGuardDecision(
            action="REJECT_CORRELATION",
            adjusted_risk_pct=0.0,
            current_heat_pct=current_heat,
            projected_heat_pct=current_heat,
            max_heat_pct=max_heat,
            remaining_heat_pct=remaining_heat,
            correlated_symbols=correlated,
            max_corr=max_corr,
            reason=(
                f"Correlation cap reached: {len(correlated)} open correlated position(s) "
                f"({', '.join(correlated)}) >= max {max_correlated_positions}."
            ),
        )

    if proposed > remaining_heat:
        adjusted = round(remaining_heat, 4)
        return PortfolioGuardDecision(
            action="SCALE_HEAT",
            adjusted_risk_pct=adjusted,
            current_heat_pct=current_heat,
            projected_heat_pct=round(current_heat + adjusted, 4),
            max_heat_pct=max_heat,
            remaining_heat_pct=remaining_heat,
            correlated_symbols=correlated,
            max_corr=max_corr,
            reason=(
                f"Scaled risk from {proposed:.2f}% to {adjusted:.2f}% to stay within "
                f"{max_heat:.2f}% portfolio heat cap."
            ),
        )

    adjusted = round(proposed, 4)
    return PortfolioGuardDecision(
        action="APPROVE",
        adjusted_risk_pct=adjusted,
        current_heat_pct=current_heat,
        projected_heat_pct=round(current_heat + adjusted, 4),
        max_heat_pct=max_heat,
        remaining_heat_pct=remaining_heat,
        correlated_symbols=correlated,
        max_corr=max_corr,
        reason=(
            f"Approved within portfolio heat ({current_heat + adjusted:.2f}% / {max_heat:.2f}%)."
        ),
    )
