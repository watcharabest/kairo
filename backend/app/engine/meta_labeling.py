from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import math
from typing import Any, Callable, Literal

import lightgbm as lgb
import pandas as pd
from pydantic import BaseModel, Field

from app.engine.gap_guardrail import evaluate_gap_guardrail, normalize_asset_class
from app.engine.regime_gate import evaluate_macro_regime
from app.engine.risk_gate import validate_trade_plan
from app.engine.rules.ema_pullback import (
    compute_atr,
    compute_ema,
    compute_rsi,
    evaluate_ema_pullback,
)
from app.engine.rules.strategist import evaluate_strategist_candidates

logger = logging.getLogger(__name__)

# All features are strictly causal (<= t) and scale-invariant / normalized so
# multi-ticker LightGBM pooling never leaks raw price-level bias.
FEATURE_NAMES: tuple[str, ...] = (
    "ema_spread_pct",
    "dist_to_ema20_pct",
    "atr_pct",
    "rsi_14",
    "vol_ratio_20",
    "return_5bar",
    "rr_ratio",
    "dist_to_ema20_atr",
    "ema_spread_atr",
    "close_zscore_20",
    "return_5bar_atr",
    "macro_regime_bull",
    "is_crypto",
    "is_volatility_squeeze",
)

MIN_TOTAL_SIGNALS = 20
MODEL_CACHE_VERSION = "2.0.0"

DEFAULT_LGBM_HYPERPARAMS: dict[str, Any] = {
    "objective": "binary",
    "boosting_type": "gbdt",
    "max_depth": 3,
    "num_leaves": 7,
    "learning_rate": 0.05,
    "feature_fraction": 0.85,
    "bagging_fraction": 0.85,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "num_boost_round": 40,
}


def compute_feature_schema_hash() -> str:
    """Compute a deterministic SHA-256 hash of feature schema, hyperparams, and strategies."""
    payload = {
        "version": MODEL_CACHE_VERSION,
        "features": list(FEATURE_NAMES),
        "hyperparams": DEFAULT_LGBM_HYPERPARAMS,
        "strategies": ["EMA_PULLBACK", "VOLATILITY_SQUEEZE"],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class FeatureContribution(BaseModel):
    """Per-feature LightGBM native SHAP contribution (log-odds space)."""

    feature: str
    value: float
    contribution: float


class MetaPrediction(BaseModel):
    """Meta-labeling confidence output for a single trade setup."""

    meta_prob: float | None = Field(default=None, ge=0.0, le=1.0)
    meta_tier: Literal["HIGH", "MEDIUM", "LOW", "UNAVAILABLE"]
    status: Literal["ok", "fallback_insufficient_data", "fallback_error"]
    threshold: float = 0.55
    pooled_samples: int = Field(default=0, ge=0)
    pooled_tickers: int = Field(default=0, ge=0)
    feature_contributions: list[FeatureContribution] = Field(default_factory=list)
    shap_base_value: float | None = None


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
    oos_accuracy: float | None = None
    pooled_tickers: int = Field(default=0, ge=0)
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
    symbol: str = ""
    market: str = "US"
    entry_timestamp: str = ""
    exit_timestamp: str = ""


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def extract_signal_features(
    candles_up_to_t: list[dict[str, Any]],
    plan: dict[str, Any],
    *,
    market: str | None = None,
    macro_regime_bull: bool | None = None,
) -> dict[str, float]:
    """Extract strictly causal (<= t), scale-invariant tabular features for meta-labeling."""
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

    has_atr = atr14 is not None and atr14 > 0.0
    ema_spread_pct = (ema20 - ema50) / close_t
    dist_to_ema20_pct = (close_t - ema20) / close_t
    atr_pct = (atr14 / close_t) if has_atr else 0.0
    rsi_val = rsi14 if rsi14 is not None else 50.0

    # ATR-normalized distance and trend spread (scale-invariant across assets)
    dist_to_ema20_atr = ((close_t - ema20) / atr14) if has_atr else 0.0
    ema_spread_atr = ((ema20 - ema50) / atr14) if has_atr else 0.0

    # 20-bar rolling close Z-score (strictly causal <= t)
    z_window = closes[-20:] if len(closes) >= 2 else closes
    if len(z_window) >= 2:
        mean_20 = sum(z_window) / len(z_window)
        var_20 = sum((x - mean_20) ** 2 for x in z_window) / len(z_window)
        std_20 = math.sqrt(var_20)
        close_zscore_20 = (close_t - mean_20) / std_20 if std_20 > 1e-12 else 0.0
    else:
        close_zscore_20 = 0.0

    # Volume ratio: volume_t / mean(volume[t-20:t])
    if len(volumes) >= 2:
        prior_vols = volumes[max(0, len(volumes) - 21) : len(volumes) - 1]
        mean_prior_vol = sum(prior_vols) / len(prior_vols) if prior_vols else 0.0
        vol_ratio_20 = (
            volumes[-1] / mean_prior_vol if mean_prior_vol > 0.0 else 1.0
        )
    else:
        vol_ratio_20 = 1.0

    # 5-bar return and ATR-normalized 5-bar momentum
    if len(closes) >= 6 and closes[-6] > 0.0:
        return_5bar = (close_t - closes[-6]) / closes[-6]
        return_5bar_atr = ((close_t - closes[-6]) / atr14) if has_atr else 0.0
    else:
        return_5bar = 0.0
        return_5bar_atr = 0.0

    rr_ratio = _safe_float(plan.get("rr_ratio"), 0.0)

    resolved_market = normalize_asset_class(market or str(plan.get("market") or "US")) or "US"
    is_crypto = 1.0 if resolved_market == "CRYPTO" else 0.0
    strategy_tag = str(plan.get("strategy") or "").upper().strip()
    strategy_name_lower = str(plan.get("strategy_name") or "").lower()
    is_vol_squeeze = (
        1.0
        if (strategy_tag == "VOLATILITY_SQUEEZE" or "squeeze" in strategy_name_lower)
        else 0.0
    )

    if macro_regime_bull is True:
        regime_flag = 1.0
    elif macro_regime_bull is False:
        regime_flag = 0.0
    else:
        regime_flag = 0.5

    return {
        "ema_spread_pct": round(ema_spread_pct, 6),
        "dist_to_ema20_pct": round(dist_to_ema20_pct, 6),
        "atr_pct": round(atr_pct, 6),
        "rsi_14": round(rsi_val, 4),
        "vol_ratio_20": round(vol_ratio_20, 4),
        "return_5bar": round(return_5bar, 6),
        "rr_ratio": round(rr_ratio, 4),
        "dist_to_ema20_atr": round(dist_to_ema20_atr, 4),
        "ema_spread_atr": round(ema_spread_atr, 4),
        "close_zscore_20": round(close_zscore_20, 4),
        "return_5bar_atr": round(return_5bar_atr, 4),
        "macro_regime_bull": regime_flag,
        "is_crypto": is_crypto,
        "is_volatility_squeeze": is_vol_squeeze,
    }


def _simulate_label_from_future(
    candles: list[dict[str, Any]],
    signal_bar_idx: int,
    plan: dict[str, Any],
    *,
    market: str = "US",
    max_hold_bars: int = 20,
) -> tuple[int, int, int, float] | None:
    """Determine binary outcome strictly from bars > signal_bar_idx.

    Uses the calibrated asset-class aware, ATR-normalized gap guardrail on bar t+1.
    Returns (entry_bar_idx, exit_bar_idx, label, realized_r) or None if skipped.
    """
    entry_idx = signal_bar_idx + 1
    if entry_idx >= len(candles):
        return None

    entry_high = _safe_float(plan.get("entry_high"), 0.0)
    stop_loss = _safe_float(plan.get("stop_loss"), 0.0)
    target_price = _safe_float(plan.get("target_price"), 0.0)
    raw_atr = (plan.get("indicators") or {}).get("atr14")
    atr14 = _safe_float(raw_atr, 0.0) if raw_atr is not None else 0.0
    if atr14 <= 0.0:
        computed_atr = compute_atr(candles[: signal_bar_idx + 1], 14)
        atr14 = float(computed_atr) if computed_atr is not None else 0.0

    prev_close = _safe_float(candles[signal_bar_idx].get("close"), 0.0)
    bar_next = candles[entry_idx]
    open_next = _safe_float(bar_next.get("open"), 0.0)

    gap_eval = evaluate_gap_guardrail(
        planned_entry=entry_high,
        stop_loss=stop_loss,
        target_price=target_price,
        live_price=open_next,
        market=market,
        atr=atr14 if atr14 > 0.0 else None,
        prev_close=prev_close if prev_close > 0.0 else None,
    )
    if gap_eval.status != "ACTIONABLE":
        return None

    fill_price = open_next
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
    benchmark_candles: list[dict[str, Any]] | None = None,
) -> list[LabeledSignal]:
    """Walk historical candles chronologically and build zero-look-ahead labeled signals."""
    eval_fn = evaluator if evaluator is not None else evaluate_ema_pullback
    symbol_norm = symbol.upper().strip() or "SYNTH"
    market_norm = normalize_asset_class(market) or "US"
    samples: list[LabeledSignal] = []

    if len(candles) < 57:
        return samples

    bench_idx = 0
    bench_len = len(benchmark_candles) if benchmark_candles else 0

    for t in range(54, len(candles) - 1):
        window = candles[: t + 1]
        if evaluator is not None:
            plan = eval_fn(symbol_norm, market_norm, window)
            if plan is None:
                continue
            passed, _reason = validate_trade_plan(plan, min_rr=2.0)
            if not passed:
                continue
        else:
            plan, _rejected = evaluate_strategist_candidates(
                symbol_norm, market_norm, window, min_rr=2.0
            )
            if plan is None:
                continue

        outcome = _simulate_label_from_future(
            candles,
            signal_bar_idx=t,
            plan=plan,
            market=market_norm,
            max_hold_bars=max_hold_bars,
        )
        if outcome is None:
            continue

        ts_t = str(candles[t].get("timestamp") or "")
        macro_bull: bool | None = None
        if benchmark_candles is not None:
            while (
                bench_idx < bench_len
                and str(benchmark_candles[bench_idx].get("timestamp") or "") <= ts_t
            ):
                bench_idx += 1
            regime = evaluate_macro_regime(market_norm, benchmark_candles[:bench_idx])
            macro_bull = bool(regime["allow_longs"])

        entry_idx, exit_idx, label, realized_r = outcome
        features = extract_signal_features(
            window,
            plan,
            market=market_norm,
            macro_regime_bull=macro_bull,
        )
        entry_ts = str(candles[entry_idx].get("timestamp") or "")
        exit_ts = str(candles[exit_idx].get("timestamp") or "")
        samples.append(
            LabeledSignal(
                entry_bar_idx=entry_idx,
                exit_bar_idx=exit_idx,
                label=label,
                realized_r=realized_r,
                features=features,
                symbol=symbol_norm,
                market=market_norm,
                entry_timestamp=entry_ts,
                exit_timestamp=exit_ts,
            )
        )

    return samples


def build_pooled_meta_dataset(
    universe: dict[str, list[dict[str, Any]]],
    *,
    market: str = "US",
    market_map: dict[str, str] | None = None,
    benchmark_candles_by_market: dict[str, list[dict[str, Any]]] | None = None,
    evaluator: Callable[[str, str, list[dict[str, Any]]], dict[str, Any] | None] | None = None,
    max_hold_bars: int = 20,
    exclude_last_bar: bool = False,
    max_bars_per_symbol: int = 320,
    max_total_samples: int = 4000,
) -> list[LabeledSignal]:
    """Pool zero-look-ahead labeled signals across all tickers in a universe.

    When `exclude_last_bar=True` (used for live inference), slices `candles[:-1]` for
    every ticker so no current-bar information can leak into training labels.
    Caps per-symbol lookback bars and total pooled samples to keep Railway memory bounded.
    """
    pooled: list[LabeledSignal] = []
    for symbol, candles in universe.items():
        if not candles:
            continue
        series = candles[:-1] if exclude_last_bar else candles
        if max_bars_per_symbol > 0 and len(series) > max_bars_per_symbol:
            series = series[-max_bars_per_symbol:]
        if len(series) < 57:
            continue
        sym_market_raw = (market_map or {}).get(symbol, market)
        sym_market = normalize_asset_class(sym_market_raw) or "US"
        bench = (
            benchmark_candles_by_market.get(sym_market)
            if benchmark_candles_by_market
            else None
        )
        ticker_samples = build_meta_dataset(
            series,
            symbol=symbol,
            market=sym_market,
            evaluator=evaluator,
            max_hold_bars=max_hold_bars,
            benchmark_candles=bench,
        )
        pooled.extend(ticker_samples)

    if pooled and all(s.entry_timestamp and s.exit_timestamp for s in pooled):
        pooled.sort(
            key=lambda s: (s.entry_timestamp, s.exit_timestamp, s.symbol, s.entry_bar_idx)
        )
    else:
        pooled.sort(key=lambda s: (s.entry_bar_idx, s.exit_bar_idx, s.symbol))
    if max_total_samples > 0 and len(pooled) > max_total_samples:
        pooled = pooled[-max_total_samples:]
    return pooled


def split_purged_temporal(
    samples: list[LabeledSignal],
    train_ratio: float = 0.65,
) -> tuple[list[LabeledSignal], list[LabeledSignal]]:
    """Chronological train/test split with strict purging of overlapping outcomes.

    Uses ISO-8601 timestamps across multi-ticker pooled datasets when present on all
    samples, guaranteeing zero cross-ticker future lookahead leakage. Falls back to
    bar-index ordering when timestamps are absent.
    """
    if len(samples) < 2:
        return [], list(samples)

    use_timestamps = all(bool(s.entry_timestamp and s.exit_timestamp) for s in samples)
    if use_timestamps:
        ordered = sorted(
            samples,
            key=lambda s: (s.entry_timestamp, s.exit_timestamp, s.symbol, s.entry_bar_idx),
        )
        split_idx = max(1, min(len(ordered) - 1, int(len(ordered) * train_ratio)))
        raw_train = ordered[:split_idx]
        test_samples = ordered[split_idx:]
        first_test_ts = test_samples[0].entry_timestamp
        purged_train = [s for s in raw_train if s.exit_timestamp < first_test_ts]
        return purged_train, test_samples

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
    rows = [[_safe_float(s.features.get(col, 0.0), 0.0) for col in FEATURE_NAMES] for s in samples]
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


def _count_unique_tickers(samples: list[LabeledSignal]) -> int:
    symbols = {s.symbol for s in samples if s.symbol}
    return len(symbols) if symbols else (1 if samples else 0)


class MetaLabelingModel:
    """Conservative shallow LightGBM meta-labeling classifier with purged walk-forward eval."""

    def __init__(self, threshold: float = 0.55) -> None:
        self.threshold = float(threshold)
        self._booster: lgb.Booster | None = None
        self.pooled_samples: int = 0
        self.pooled_tickers: int = 0

    def _train_booster(
        self,
        X_train: pd.DataFrame,
        y_train: list[int],
    ) -> lgb.Booster:
        n_train = len(y_train)
        min_leaf = max(5, min(20, n_train // 15))
        params: dict[str, Any] = {
            "objective": "binary",
            "boosting_type": "gbdt",
            "max_depth": 3,
            "num_leaves": 7,
            "learning_rate": 0.05,
            "min_data_in_leaf": min_leaf,
            "feature_fraction": 0.85,
            "bagging_fraction": 0.85,
            "bagging_freq": 1,
            "lambda_l2": 1.0,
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

    def to_model_string(self) -> str:
        """Serialize the fitted LightGBM Booster to a portable text string."""
        if self._booster is None:
            raise ValueError("Cannot serialize an unfitted MetaLabelingModel")
        return str(self._booster.model_to_string())

    @classmethod
    def from_model_string(
        cls,
        model_str: str,
        *,
        threshold: float = 0.55,
        pooled_samples: int = 0,
        pooled_tickers: int = 0,
    ) -> MetaLabelingModel:
        """Restore a fitted MetaLabelingModel from a LightGBM text model string."""
        if not model_str or not model_str.strip():
            raise ValueError("Empty LightGBM model string")
        instance = cls(threshold=threshold)
        instance._booster = lgb.Booster(model_str=model_str)
        instance.pooled_samples = max(0, int(pooled_samples))
        instance.pooled_tickers = max(0, int(pooled_tickers))
        return instance

    def fit_for_inference(self, samples: list[LabeledSignal]) -> bool:
        """Fit on historical labeled signals if minimum sample & class diversity checks pass."""
        self.pooled_samples = len(samples)
        self.pooled_tickers = _count_unique_tickers(samples)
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
        n_tickers = _count_unique_tickers(samples)
        self.pooled_samples = len(samples)
        self.pooled_tickers = n_tickers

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
                oos_accuracy=None,
                pooled_tickers=n_tickers,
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
        correct = sum(
            1
            for y_t, prob in zip(y_test, probs)
            if (1 if prob >= eff_threshold else 0) == y_t
        )
        oos_accuracy = round(correct / len(y_test), 4) if y_test else None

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
            oos_accuracy=oos_accuracy,
            pooled_tickers=n_tickers,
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
                pooled_samples=self.pooled_samples,
                pooled_tickers=self.pooled_tickers,
            )
        try:
            row = pd.DataFrame(
                [[float(features.get(col, 0.0)) for col in FEATURE_NAMES]],
                columns=list(FEATURE_NAMES),
            )
            prob = float(self._booster.predict(row)[0])
            prob = max(0.0, min(1.0, round(prob, 4)))

            top_contributions: list[FeatureContribution] = []
            shap_base_value: float | None = None
            try:
                raw_contrib = self._booster.predict(row, pred_contrib=True)
                contrib_row = raw_contrib[0] if len(raw_contrib) > 0 else []
                if len(contrib_row) == len(FEATURE_NAMES) + 1:
                    raw_base = float(contrib_row[-1])
                    if math.isfinite(raw_base):
                        shap_base_value = round(raw_base, 4)
                    all_contribs: list[FeatureContribution] = []
                    for idx, name in enumerate(FEATURE_NAMES):
                        c_val = float(contrib_row[idx])
                        if not math.isfinite(c_val):
                            continue
                        all_contribs.append(
                            FeatureContribution(
                                feature=name,
                                value=round(_safe_float(features.get(name, 0.0)), 6),
                                contribution=round(c_val, 4),
                            )
                        )
                    all_contribs.sort(
                        key=lambda item: (-abs(item.contribution), item.feature)
                    )
                    top_contributions = all_contribs[:5]
            except Exception as shap_exc:
                logger.warning("LightGBM pred_contrib extraction failed: %s", shap_exc)

            return MetaPrediction(
                meta_prob=prob,
                meta_tier=_tier_from_prob(prob),
                status="ok",
                threshold=eff_threshold,
                pooled_samples=self.pooled_samples,
                pooled_tickers=self.pooled_tickers,
                feature_contributions=top_contributions,
                shap_base_value=shap_base_value,
            )
        except Exception as exc:
            logger.warning("MetaLabelingModel prediction failed: %s", exc)
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_error",
                threshold=eff_threshold,
                pooled_samples=self.pooled_samples,
                pooled_tickers=self.pooled_tickers,
            )


def fit_pooled_meta_model(
    universe: dict[str, list[dict[str, Any]]],
    *,
    market: str = "US",
    market_map: dict[str, str] | None = None,
    benchmark_candles_by_market: dict[str, list[dict[str, Any]]] | None = None,
    threshold: float = 0.55,
) -> MetaLabelingModel:
    """Build a pooled multi-ticker historical dataset (strictly excluding latest bar) and fit."""
    model = MetaLabelingModel(threshold=threshold)
    samples = build_pooled_meta_dataset(
        universe,
        market=market,
        market_map=market_map,
        benchmark_candles_by_market=benchmark_candles_by_market,
        exclude_last_bar=True,
    )
    model.fit_for_inference(samples)
    return model


def score_candidate_with_meta_model(
    candles: list[dict[str, Any]],
    plan: dict[str, Any],
    symbol: str,
    market: str,
    threshold: float = 0.55,
    *,
    pooled_model: MetaLabelingModel | None = None,
    universe: dict[str, list[dict[str, Any]]] | None = None,
    benchmark_candles: list[dict[str, Any]] | None = None,
    macro_regime_bull: bool | None = None,
) -> MetaPrediction:
    """Score a candidate trade plan using a pooled multi-ticker LightGBM meta-model.

    Priority order:
      1. Reuse a pre-fitted `pooled_model` if provided (avoids re-training per ticker).
      2. If `universe` is provided, pool strictly historical signals (`candles[:-1]`) across
         all tickers in `universe`.
      3. Otherwise fall back to single-ticker historical signals (`candles[:-1]`).
    """
    try:
        features = extract_signal_features(
            candles,
            plan,
            market=market,
            macro_regime_bull=macro_regime_bull,
        )

        if pooled_model is not None:
            return pooled_model.predict(features, threshold=threshold)

        market_norm = normalize_asset_class(market) or "US"
        bench_map = (
            {market_norm: benchmark_candles} if benchmark_candles is not None else None
        )

        if universe:
            model = fit_pooled_meta_model(
                universe,
                market=market_norm,
                benchmark_candles_by_market=bench_map,
                threshold=threshold,
            )
            return model.predict(features, threshold=threshold)

        if len(candles) < 80:
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_insufficient_data",
                threshold=threshold,
            )
        # Strictly exclude the current bar from training labels
        history = candles[:-1]
        samples = build_meta_dataset(
            history,
            symbol=symbol,
            market=market_norm,
            benchmark_candles=benchmark_candles,
        )
        model = MetaLabelingModel(threshold=threshold)
        if not model.fit_for_inference(samples):
            return MetaPrediction(
                meta_prob=None,
                meta_tier="UNAVAILABLE",
                status="fallback_insufficient_data",
                threshold=threshold,
                pooled_samples=len(samples),
                pooled_tickers=1 if samples else 0,
            )
        return model.predict(features, threshold=threshold)
    except Exception as exc:
        logger.warning("Meta-scoring failed for %s: %s", symbol, exc)
        return MetaPrediction(
            meta_prob=None,
            meta_tier="UNAVAILABLE",
            status="fallback_error",
            threshold=threshold,
        )


def generate_synthetic_meta_candles(
    n_cycles: int = 36,
    *,
    base_price: float = 100.0,
) -> list[dict[str, Any]]:
    """Deterministic multi-regime synthetic OHLCV dataset for offline walk-forward eval.

    Alternates high-conviction trend pullbacks (strong volume + clean target follow-through)
    and weak/exhausted pullbacks (low volume + stop-out reversal) so LightGBM learns
    meaningful out-of-sample separation with zero network calls.
    """
    candles: list[dict[str, Any]] = []
    price = float(base_price)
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
    "DEFAULT_LGBM_HYPERPARAMS",
    "FEATURE_NAMES",
    "LabeledSignal",
    "MIN_TOTAL_SIGNALS",
    "MODEL_CACHE_VERSION",
    "MetaLabelingModel",
    "MetaPrediction",
    "StrategyComparisonMetrics",
    "WalkForwardEvalReport",
    "build_meta_dataset",
    "build_pooled_meta_dataset",
    "compute_feature_schema_hash",
    "extract_signal_features",
    "fit_pooled_meta_model",
    "generate_synthetic_meta_candles",
    "score_candidate_with_meta_model",
    "split_purged_temporal",
]
