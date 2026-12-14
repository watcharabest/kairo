from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from typing import Any, Callable, Literal

import lightgbm as lgb
import pandas as pd
from pydantic import BaseModel, Field

from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import (
    compute_atr,
    compute_ema,
    compute_rsi,
    evaluate_ema_pullback,
)

logger = logging.getLogger(__name__)

FEATURE_NAMES: tuple[str, ...] = (
    "ema_spread_pct",
    "dist_to_ema20_pct",
    "atr_pct",
    "rsi_14",
    "vol_ratio_20",
    "return_5bar",
    "rr_ratio",
)

MIN_TOTAL_SIGNALS = 20


class MetaPrediction(BaseModel):
    """Meta-labeling confidence output for a single trade setup."""

    meta_prob: float | None = Field(default=None, ge=0.0, le=1.0)
    meta_tier: Literal["HIGH", "MEDIUM", "LOW", "UNAVAILABLE"]
    status: Literal["ok", "fallback_insufficient_data", "fallback_error"]
    threshold: float = 0.55


class StrategyComparisonMetrics(BaseModel):
    """Out-of-sample trade performance summary in R-multiples."""

    trades: int = Field(ge=0)
    win_rate: float = Field(ge=0.0, le=1.0)
    total_r: float
    avg_r: float
    max_drawdown_r: float = Field(ge=0.0)


class WalkForwardEvalReport(BaseModel):
    """Purged temporal walk-forward evaluation report comparing Base Rule vs ML Meta-Filter."""

    total_signals: int = Field(ge=0)
    train_size: int = Field(ge=0)
    test_size: int = Field(ge=0)
    threshold: float
    roc_auc: float | None = None
    base_test_metrics: StrategyComparisonMetrics
    meta_filtered_test_metrics: StrategyComparisonMetrics
    feature_importances: dict[str, float] = Field(default_factory=dict)


@dataclass(frozen=True)
class LabeledSignal:
    entry_bar_idx: int
    exit_bar_idx: int
    label: int
    realized_r: float
    features: dict[str, float]


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def extract_signal_features(
    candles_up_to_t: list[dict[str, Any]],
    plan: dict[str, Any],
) -> dict[str, float]:
    """Extract strictly causal (<= t) tabular features for meta-labeling."""
    closes = [_safe_float(c.get("close"), 0.0) for c in candles_up_to_t]
    volumes = [_safe_float(c.get("volume"), 0.0) for c in candles_up_to_t]

    close_t = closes[-1] if closes else 0.0
    if close_t <= 0.0:
        return {name: 0.0 for name in FEATURE_NAMES}

    ema20_series = compute_ema(closes, 20)
    ema50_series = compute_ema(closes, 50)
    ema20 = ema20_series[-1] if ema20_series else close_t
    ema50 = ema50_series[-1] if ema50_series else close_t

    atr14 = compute_atr(candles_up_to_t, 14)
    rsi14 = compute_rsi(closes, 14)

    ema_spread_pct = (ema20 - ema50) / close_t
    dist_to_ema20_pct = (close_t - ema20) / close_t
    atr_pct = (atr14 / close_t) if (atr14 is not None and atr14 > 0.0) else 0.0
    rsi_val = rsi14 if rsi14 is not None else 50.0

    # Volume ratio: volume_t / mean(volume[t-20:t])
    if len(volumes) >= 2:
        prior_vols = volumes[max(0, len(volumes) - 21) : len(volumes) - 1]
        mean_prior_vol = sum(prior_vols) / len(prior_vols) if prior_vols else 0.0
        vol_ratio_20 = (
            volumes[-1] / mean_prior_vol if mean_prior_vol > 0.0 else 1.0
        )
    else:
        vol_ratio_20 = 1.0

    # 5-bar return: (close_t - close_{t-5}) / close_{t-5}
    if len(closes) >= 6 and closes[-6] > 0.0:
        return_5bar = (close_t - closes[-6]) / closes[-6]
    else:
        return_5bar = 0.0

    rr_ratio = _safe_float(plan.get("rr_ratio"), 0.0)

    return {
        "ema_spread_pct": round(ema_spread_pct, 6),
        "dist_to_ema20_pct": round(dist_to_ema20_pct, 6),
        "atr_pct": round(atr_pct, 6),
        "rsi_14": round(rsi_val, 4),
        "vol_ratio_20": round(vol_ratio_20, 4),
        "return_5bar": round(return_5bar, 6),
        "rr_ratio": round(rr_ratio, 4),
    }


def _simulate_label_from_future(
    candles: list[dict[str, Any]],
    signal_bar_idx: int,
    plan: dict[str, Any],
    max_hold_bars: int = 20,
) -> tuple[int, int, int, float] | None:
    """Determine binary outcome strictly from bars > signal_bar_idx.

    Returns (entry_bar_idx, exit_bar_idx, label, realized_r) or None if skipped.
    """
    entry_idx = signal_bar_idx + 1
    if entry_idx >= len(candles):
        return None

    entry_high = _safe_float(plan.get("entry_high"), 0.0)
    stop_loss = _safe_float(plan.get("stop_loss"), 0.0)
    target_price = _safe_float(plan.get("target_price"), 0.0)

    bar_next = candles[entry_idx]
    open_next = _safe_float(bar_next.get("open"), 0.0)
    low_next = _safe_float(bar_next.get("low"), 0.0)

    # Gap guardrail: skip if next open gaps above entry_high or below stop_loss
    if open_next > entry_high or open_next <= stop_loss or low_next > entry_high:
        return None

    fill_price = min(open_next, entry_high)
    risk = fill_price - stop_loss
    if risk <= 0.0:
        return None

    last_idx = min(len(candles) - 1, entry_idx + max_hold_bars)
    for j in range(entry_idx, last_idx + 1):
        low_j = _safe_float(candles[j].get("low"), 0.0)
        high_j = _safe_float(candles[j].get("high"), 0.0)
        close_j = _safe_float(candles[j].get("close"), 0.0)

        hit_sl = low_j <= stop_loss
        hit_tp = high_j >= target_price

        if hit_sl:
            # Conservative tie-breaker: Stop-Loss wins if both hit on same bar
            return entry_idx, j, 0, -1.0
        if hit_tp:
            realized_r = round((target_price - fill_price) / risk, 4)
            return entry_idx, j, 1, realized_r
        if j == last_idx:
            realized_r = round((close_j - fill_price) / risk, 4)
            label = 1 if realized_r > 0.0 else 0
            return entry_idx, j, label, realized_r

    return None


def build_meta_dataset(
    candles: list[dict[str, Any]],
    symbol: str = "SYNTH",
    market: str = "US",
    evaluator: Callable[[str, str, list[dict[str, Any]]], dict[str, Any] | None] | None = None,
    max_hold_bars: int = 20,
) -> list[LabeledSignal]:
    """Walk historical candles chronologically and build zero-look-ahead labeled signals."""
    eval_fn = evaluator if evaluator is not None else evaluate_ema_pullback
    samples: list[LabeledSignal] = []

    if len(candles) < 57:
        return samples

    for t in range(54, len(candles) - 1):
        window = candles[: t + 1]
        plan = eval_fn(symbol, market, window)
        if plan is None:
            continue
        passed, _reason = validate_trade_plan(plan, min_rr=2.0)
        if not passed:
            continue

        outcome = _simulate_label_from_future(
            candles,
            signal_bar_idx=t,
            plan=plan,
            max_hold_bars=max_hold_bars,
        )
        if outcome is None:
            continue

        entry_idx, exit_idx, label, realized_r = outcome
        features = extract_signal_features(window, plan)
        samples.append(
            LabeledSignal(
                entry_bar_idx=entry_idx,
                exit_bar_idx=exit_idx,
                label=label,
                realized_r=realized_r,
                features=features,
            )
        )

    return samples


def split_purged_temporal(
    samples: list[LabeledSignal],
    train_ratio: float = 0.65,
) -> tuple[list[LabeledSignal], list[LabeledSignal]]:
    """Chronological train/test split with strict purging of overlapping outcomes."""
    if len(samples) < 2:
        return [], list(samples)

    ordered = sorted(samples, key=lambda s: (s.entry_bar_idx, s.exit_bar_idx))
    split_idx = max(1, min(len(ordered) - 1, int(len(ordered) * train_ratio)))
    raw_train = ordered[:split_idx]
    test_samples = ordered[split_idx:]
    first_test_entry = test_samples[0].entry_bar_idx

    purged_train = [s for s in raw_train if s.exit_bar_idx < first_test_entry]
    return purged_train, test_samples


def _compute_r_metrics(samples: list[LabeledSignal]) -> StrategyComparisonMetrics:
    if not samples:
        return StrategyComparisonMetrics(
            trades=0,
            win_rate=0.0,
            total_r=0.0,
            avg_r=0.0,
            max_drawdown_r=0.0,
        )

    wins = sum(1 for s in samples if s.realized_r > 0.0)
    total_r = sum(s.realized_r for s in samples)
    avg_r = total_r / len(samples)

    cum_r = 0.0
    peak_r = 0.0
    max_dd_r = 0.0
    for s in samples:
        cum_r += s.realized_r
        if cum_r > peak_r:
            peak_r = cum_r
        dd = peak_r - cum_r
        if dd > max_dd_r:
            max_dd_r = dd

    return StrategyComparisonMetrics(
        trades=len(samples),
        win_rate=round(wins / len(samples), 4),
        total_r=round(total_r, 3),
        avg_r=round(avg_r, 3),
        max_drawdown_r=round(max_dd_r, 3),
    )


def _samples_to_df(samples: list[LabeledSignal]) -> pd.DataFrame:
    rows = [[s.features.get(col, 0.0) for col in FEATURE_NAMES] for s in samples]
    return pd.DataFrame(rows, columns=list(FEATURE_NAMES))


def _tier_from_prob(prob: float) -> Literal["HIGH", "MEDIUM", "LOW"]:
    if prob >= 0.65:
        return "HIGH"
    if prob >= 0.50:
        return "MEDIUM"
    return "LOW"


def _compute_roc_auc(y_true: list[int], y_score: list[float]) -> float | None:
    """Exact ROC-AUC via average-rank Mann-Whitney U statistic (zero sklearn dependency)."""
    n_pos = sum(1 for y in y_true if y == 1)
    n_neg = len(y_true) - n_pos
    if n_pos == 0 or n_neg == 0:
        return None

    paired = sorted(zip(y_score, y_true), key=lambda pair: pair[0])
    rank_sum_pos = 0.0
    i = 0
    n = len(paired)
    while i < n:
        j = i + 1
        while j < n and paired[j][0] == paired[i][0]:
            j += 1
        # Average 1-based rank for tied scores
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            if paired[k][1] == 1:
                rank_sum_pos += avg_rank
        i = j

    u_stat = rank_sum_pos - (n_pos * (n_pos + 1)) / 2.0
    return round(u_stat / (n_pos * n_neg), 4)


class MetaLabelingModel:
    """Conservative shallow LightGBM meta-labeling classifier with purged walk-forward eval."""

    def __init__(self, threshold: float = 0.55) -> None:
        self.threshold = float(threshold)
        self._booster: lgb.Booster | None = None

    def _train_booster(
        self,
        X_train: pd.DataFrame,
        y_train: list[int],
    ) -> lgb.Booster:
        params: dict[str, Any] = {
            "objective": "binary",
            "boosting_type": "gbdt",
            "max_depth": 3,
            "num_leaves": 7,
            "learning_rate": 0.05,
            "min_data_in_leaf": 5,
            "seed": 42,
            "deterministic": True,
            "verbose": -1,
        }
        dataset = lgb.Dataset(
            X_train,
            label=y_train,
            feature_name=list(FEATURE_NAMES),
            free_raw_data=False,
        )
        return lgb.train(params, dataset, num_boost_round=40)

    @property
    def is_fitted(self) -> bool:
        return self._booster is not None

    def fit_for_inference(self, samples: list[LabeledSignal]) -> bool:
        """Fit on historical labeled signals if minimum sample & class diversity checks pass."""
        if len(samples) < MIN_TOTAL_SIGNALS:
            self._booster = None
            return False
        labels = [s.label for s in samples]
        if len(set(labels)) < 2:
            self._booster = None
            return False

        X = _samples_to_df(samples)
        self._booster = self._train_booster(X, labels)
        return True

    def fit_and_evaluate(
        self,
        samples: list[LabeledSignal],
        *,
        threshold: float | None = None,
        train_ratio: float = 0.65,
    ) -> WalkForwardEvalReport:
        """Run strict purged temporal walk-forward evaluation."""
        eff_threshold = self.threshold if threshold is None else float(threshold)
        train_samples, test_samples = split_purged_temporal(
            samples, train_ratio=train_ratio
        )
        base_metrics = _compute_r_metrics(test_samples)

        y_train = [s.label for s in train_samples]
        if (
            len(samples) < MIN_TOTAL_SIGNALS
            or len(train_samples) < 10
            or not test_samples
            or len(set(y_train)) < 2
        ):
            self._booster = None
            return WalkForwardEvalReport(
                total_signals=len(samples),
                train_size=len(train_samples),
                test_size=len(test_samples),
                threshold=eff_threshold,
                roc_auc=None,
                base_test_metrics=base_metrics,
                meta_filtered_test_metrics=StrategyComparisonMetrics(
                    trades=0,
                    win_rate=0.0,
                    total_r=0.0,
                    avg_r=0.0,
                    max_drawdown_r=0.0,
                ),
                feature_importances={},
            )

        X_train = _samples_to_df(train_samples)
        X_test = _samples_to_df(test_samples)
        y_test = [s.label for s in test_samples]

        booster = self._train_booster(X_train, y_train)
        self._booster = booster

        probs = [float(p) for p in booster.predict(X_test)]
        roc_auc = _compute_roc_auc(y_test, probs)

        filtered_samples = [
            sample
            for sample, prob in zip(test_samples, probs)
            if prob >= eff_threshold
        ]
        filtered_metrics = _compute_r_metrics(filtered_samples)

        raw_imp = [float(v) for v in booster.feature_importance(importance_type="split")]
        imp_sum = sum(raw_imp)
        importances: dict[str, float] = {}
        if imp_sum > 0.0:
            pairs = sorted(
                zip(FEATURE_NAMES, raw_imp),
                key=lambda item: item[1],
                reverse=True,
            )
            importances = {name: round(val / imp_sum, 4) for name, val in pairs}

        return WalkForwardEvalReport(
            total_signals=len(samples),
            train_size=len(train_samples),
            test_size=len(test_samples),
            threshold=eff_threshold,
            roc_auc=roc_auc,
            base_test_metrics=base_metrics,
            meta_filtered_test_metrics=filtered_metrics,
            feature_importances=importances,
        )

    def predict(
        self,
        features: dict[str, float],
        *,
        threshold: float | None = None,
    ) -> MetaPrediction:
        eff_threshold = self.threshold if threshold is None else float(threshold)
        if self._booster is None:
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_insufficient_data",
                threshold=eff_threshold,
            )
        try:
            row = pd.DataFrame(
                [[float(features.get(col, 0.0)) for col in FEATURE_NAMES]],
                columns=list(FEATURE_NAMES),
            )
            prob = float(self._booster.predict(row)[0])
            prob = max(0.0, min(1.0, round(prob, 4)))
            return MetaPrediction(
                meta_prob=prob,
                meta_tier=_tier_from_prob(prob),
                status="ok",
                threshold=eff_threshold,
            )
        except Exception as exc:
            logger.warning("MetaLabelingModel prediction failed: %s", exc)
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_error",
                threshold=eff_threshold,
            )


def score_candidate_with_meta_model(
    candles: list[dict[str, Any]],
    plan: dict[str, Any],
    symbol: str,
    market: str,
    threshold: float = 0.55,
) -> MetaPrediction:
    """Train on historical signals strictly prior to current bar and score current plan."""
    try:
        if len(candles) < 80:
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_insufficient_data",
                threshold=threshold,
            )
        # Strictly exclude the current bar from training labels
        history = candles[:-1]
        samples = build_meta_dataset(history, symbol=symbol, market=market)
        model = MetaLabelingModel(threshold=threshold)
        if not model.fit_for_inference(samples):
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_insufficient_data",
                threshold=threshold,
            )
        features = extract_signal_features(candles, plan)
        return model.predict(features, threshold=threshold)
    except Exception as exc:
        logger.warning("Meta-scoring failed for %s: %s", symbol, exc)
        return MetaPrediction(
            meta_prob=None,
            meta_tier="UNAVAILABLE",
            status="fallback_error",
            threshold=threshold,
        )


def generate_synthetic_meta_candles(n_cycles: int = 36) -> list[dict[str, Any]]:
    """Deterministic multi-regime synthetic OHLCV dataset for offline walk-forward eval.

    Alternates high-conviction trend pullbacks (strong volume + clean target follow-through)
    and weak/exhausted pullbacks (low volume + stop-out reversal) so LightGBM learns
    meaningful out-of-sample separation with zero network calls.
    """
    candles: list[dict[str, Any]] = []
    price = 100.0
    bar_idx = 0

    def _append_bar(open_p: float, close_p: float, spread_pct: float, volume: float) -> None:
        nonlocal bar_idx
        spread = max(abs(close_p - open_p), open_p * spread_pct)
        high_p = round(max(open_p, close_p) + spread * 0.5, 4)
        low_p = round(max(0.01, min(open_p, close_p) - spread * 0.5), 4)
        year = 2023 + (bar_idx // 336)
        month = ((bar_idx % 336) // 28) + 1
        day = (bar_idx % 28) + 1
        candles.append(
            {
                "timestamp": f"{year:04d}-{month:02d}-{day:02d}T00:00:00+00:00",
                "open": round(open_p, 4),
                "high": high_p,
                "low": low_p,
                "close": round(close_p, 4),
                "volume": round(volume, 2),
            }
        )
        bar_idx += 1

    # Warmup uptrend (60 bars) to seed EMA20 > EMA50
    for i in range(60):
        drift = 0.0045 if i % 3 != 0 else -0.0024
        nxt = price * (1.0 + drift)
        _append_bar(price, nxt, 0.006, 1_000_000.0)
        price = nxt

    for cycle in range(n_cycles):
        is_quality = (cycle % 5) in (0, 1, 3)

        # Phase A: Steady uptrend rally keeping EMA20 > EMA50 and RSI healthy
        for i in range(14):
            drift = 0.0048 if i % 3 != 0 else -0.0026
            nxt = price * (1.0 + drift)
            _append_bar(price, nxt, 0.006, 1_000_000.0)
            price = nxt

        # Phase B: Controlled pullback onto EMA20 zone (RSI 45-62, Close just above EMA20)
        closes_now = [c["close"] for c in candles]
        ema20_now = compute_ema(closes_now, 20)[-1]
        for step in range(3):
            target_step = price + (ema20_now * 1.004 - price) * ((step + 1) / 3.0)
            vol = (
                2_100_000.0
                if (is_quality and step == 2)
                else (480_000.0 if (not is_quality and step == 2) else 950_000.0)
            )
            _append_bar(price, target_step, 0.007, vol)
            price = target_step

        # Phase C: Outcome resolution strictly on subsequent bars
        if is_quality:
            # Opens slightly below signal close (<= entry_high), then trends to >2.5R target
            for i in range(12):
                open_p = price * (0.998 if i == 0 else 1.0)
                nxt = open_p * (1.0125 if i > 0 else 1.006)
                _append_bar(open_p, nxt, 0.007, 1_450_000.0)
                price = nxt
        else:
            # Opens inside entry zone, then breaks stop_loss sharply, then recovers trend
            for i in range(5):
                open_p = price * (0.998 if i == 0 else 1.0)
                nxt = open_p * 0.985
                _append_bar(open_p, nxt, 0.008, 750_000.0)
                price = nxt
            for i in range(14):
                drift = 0.0065 if i % 4 != 0 else -0.0015
                nxt = price * (1.0 + drift)
                _append_bar(price, nxt, 0.006, 1_000_000.0)
                price = nxt

    return candles


__all__ = [
    "FEATURE_NAMES",
    "LabeledSignal",
    "MetaLabelingModel",
    "MetaPrediction",
    "StrategyComparisonMetrics",
    "WalkForwardEvalReport",
    "build_meta_dataset",
    "extract_signal_features",
    "generate_synthetic_meta_candles",
    "score_candidate_with_meta_model",
    "split_purged_temporal",
]
