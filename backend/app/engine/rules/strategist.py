from __future__ import annotations

from typing import Any

from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import evaluate_ema_pullback
from app.engine.rules.volatility_squeeze import evaluate_volatility_squeeze


def _candidate_rank_key(plan: dict[str, Any]) -> tuple[float, float, float]:
    rr = float(plan.get("rr_ratio") or 0.0)
    win_prob = float(plan.get("win_prob") or 0.0)
    indicators = plan.get("indicators") or {}
    close = float(indicators.get("close") or plan.get("entry_high") or 0.0)
    atr14 = float(indicators.get("atr14") or 0.0)
    entry_mid = (float(plan.get("entry_low") or 0.0) + float(plan.get("entry_high") or 0.0)) / 2.0
    dist_atr = abs(close - entry_mid) / atr14 if atr14 > 0.0 else 0.0
    return (rr, -dist_atr, win_prob)


def evaluate_strategist_candidates(
    symbol: str,
    market: str,
    candles: list[dict[str, Any]],
    *,
    min_rr: float = 2.0,
) -> tuple[dict[str, Any] | None, list[tuple[dict[str, Any], str]]]:
    """Evaluate Strategy A (EMA_PULLBACK) and Strategy B (VOLATILITY_SQUEEZE) in parallel.

    Returns (winning_plan_or_None, list_of_risk_rejected_plans_with_reasons).
    Deduplicates when both strategies qualify on the same bar so a symbol never
    emits duplicate picks.
    """
    raw_candidates = [
        evaluate_ema_pullback(symbol, market, candles),
        evaluate_volatility_squeeze(symbol, market, candles),
    ]

    valid: list[dict[str, Any]] = []
    rejected: list[tuple[dict[str, Any], str]] = []

    for plan in raw_candidates:
        if plan is None:
            continue
        passed, reason = validate_trade_plan(plan, min_rr=min_rr)
        if passed:
            valid.append(plan)
        else:
            rejected.append((plan, reason))

    if not valid:
        return None, rejected

    valid.sort(key=_candidate_rank_key, reverse=True)
    winner = dict(valid[0])
    if len(valid) > 1:
        secondary = valid[1]
        sec_strategy = str(secondary.get("strategy") or secondary.get("strategy_name") or "")
        winner["secondary_strategy"] = sec_strategy
        winner["catalyst_summary"] = (
            f"{winner.get('catalyst_summary', '')} [Also qualified: {sec_strategy}]"
        ).strip()

    return winner, rejected
