from __future__ import annotations

import copy
from typing import Any

from fastapi.testclient import TestClient
import pytest

from app.engine.meta_labeling import (
    FEATURE_NAMES,
    LabeledSignal,
    MetaLabelingModel,
    WalkForwardEvalReport,
    build_meta_dataset,
    build_pooled_meta_dataset,
    extract_signal_features,
    fit_pooled_meta_model,
    generate_synthetic_meta_candles,
    score_candidate_with_meta_model,
    split_purged_temporal,
)
from app.main import app


def test_extract_signal_features_zero_lookahead_invariance() -> None:
    candles = generate_synthetic_meta_candles(n_cycles=4)
    t = 75
    plan = {"rr_ratio": 2.5}

    feats_original = extract_signal_features(candles[: t + 1], plan)
    assert set(feats_original.keys()) == set(FEATURE_NAMES)

    # Mutate ALL future bars (> t) dramatically; features at t must remain bit-identical
    mutated = copy.deepcopy(candles)
    for j in range(t + 1, len(mutated)):
        mutated[j]["open"] *= 9.9
        mutated[j]["high"] *= 9.9
        mutated[j]["low"] *= 0.1
        mutated[j]["close"] *= 5.5
        mutated[j]["volume"] *= 50.0

    feats_after_future_mutation = extract_signal_features(mutated[: t + 1], plan)
    assert feats_after_future_mutation == feats_original


def test_purged_temporal_split_prevents_outcome_overlap() -> None:
    samples = [
        LabeledSignal(
            entry_bar_idx=10 + i * 5,
            # Deliberately make sample 5's exit overlap into the test window!
            exit_bar_idx=(120 if i == 5 else 12 + i * 5),
            label=i % 2,
            realized_r=2.0 if i % 2 else -1.0,
            features={name: 0.1 for name in FEATURE_NAMES},
        )
        for i in range(10)
    ]

    train_samples, test_samples = split_purged_temporal(samples, train_ratio=0.65)
    assert len(test_samples) >= 1
    first_test_entry = test_samples[0].entry_bar_idx

    # Sample 5 (exit_bar_idx=120) must be purged from train_samples
    assert all(s.exit_bar_idx < first_test_entry for s in train_samples)
    assert all(s.exit_bar_idx != 120 for s in train_samples)


def test_lightgbm_walk_forward_train_eval_and_predict() -> None:
    candles = generate_synthetic_meta_candles(n_cycles=36)
    samples = build_meta_dataset(candles, symbol="SYNTH", market="US")
    assert len(samples) >= 20

    model = MetaLabelingModel(threshold=0.55)
    report = model.fit_and_evaluate(samples, threshold=0.55, train_ratio=0.65)

    assert isinstance(report, WalkForwardEvalReport)
    assert report.total_signals == len(samples)
    assert report.train_size >= 10
    assert report.test_size >= 5
    assert report.roc_auc is not None
    assert 0.0 <= report.roc_auc <= 1.0
    assert report.base_test_metrics.trades == report.test_size
    assert report.meta_filtered_test_metrics.trades <= report.base_test_metrics.trades
    assert sum(report.feature_importances.values()) == pytest.approx(1.0, abs=0.02)

    pred = model.predict(samples[-1].features)
    assert pred.status == "ok"
    assert pred.meta_prob is not None
    assert 0.0 <= pred.meta_prob <= 1.0
    assert pred.meta_tier in ("HIGH", "MEDIUM", "LOW")


def test_meta_model_fallback_insufficient_data() -> None:
    few_samples = [
        LabeledSignal(
            entry_bar_idx=10 + i * 5,
            exit_bar_idx=13 + i * 5,
            label=i % 2,
            realized_r=2.5 if i % 2 else -1.0,
            features={name: 0.05 * i for name in FEATURE_NAMES},
        )
        for i in range(10)
    ]

    model = MetaLabelingModel(threshold=0.55)
    report = model.fit_and_evaluate(few_samples)
    assert report.roc_auc is None
    assert report.meta_filtered_test_metrics.trades == 0
    assert model.is_fitted is False

    pred = model.predict(few_samples[0].features)
    assert pred.status == "fallback_insufficient_data"
    assert pred.meta_prob is None
    assert pred.meta_tier == "UNAVAILABLE"


def test_meta_evaluate_api_demo_mode() -> None:
    client = TestClient(app)
    resp = client.post(
        "/api/meta/evaluate",
        json={"demo_mode": True, "threshold": 0.55},
    )
    assert resp.status_code == 200
    data: dict[str, Any] = resp.json()
    assert data["status"] == "ok"
    assert data["demo_mode"] is True
    assert data["total_signals"] >= 20
    assert "base_test_metrics" in data
    assert "meta_filtered_test_metrics" in data
    assert "feature_importances" in data


def test_extract_signal_features_scale_invariance_across_price_levels() -> None:
    """Scaling all OHLC prices by 10x must leave all pooled features bit-identical."""
    candles_low = generate_synthetic_meta_candles(n_cycles=4, base_price=50.0)
    candles_high = copy.deepcopy(candles_low)
    for bar in candles_high:
        bar["open"] = round(bar["open"] * 10.0, 4)
        bar["high"] = round(bar["high"] * 10.0, 4)
        bar["low"] = round(bar["low"] * 10.0, 4)
        bar["close"] = round(bar["close"] * 10.0, 4)

    plan = {"rr_ratio": 2.5, "market": "US"}
    feats_low = extract_signal_features(
        candles_low[:80], plan, market="US", macro_regime_bull=True
    )
    feats_high = extract_signal_features(
        candles_high[:80], plan, market="US", macro_regime_bull=True
    )
    assert feats_low == feats_high
    assert feats_low["macro_regime_bull"] == 1.0
    assert feats_low["is_crypto"] == 0.0

    feats_crypto = extract_signal_features(
        candles_low[:80], plan, market="CRYPTO", macro_regime_bull=False
    )
    assert feats_crypto["is_crypto"] == 1.0
    assert feats_crypto["macro_regime_bull"] == 0.0


def test_pooled_purged_temporal_split_uses_timestamps_across_tickers() -> None:
    """Cross-ticker split must purge any train trade whose exit_timestamp overlaps test."""
    samples = [
        LabeledSignal(
            entry_bar_idx=10,
            exit_bar_idx=15,
            label=1,
            realized_r=2.0,
            features={name: 0.1 for name in FEATURE_NAMES},
            symbol="AAPL",
            market="US",
            entry_timestamp=f"2025-01-{1 + i:02d}T00:00:00+00:00",
            # Deliberately make sample 4 (MSFT) exit AFTER test window starts!
            exit_timestamp=(
                "2025-01-25T00:00:00+00:00"
                if i == 4
                else f"2025-01-{2 + i:02d}T00:00:00+00:00"
            ),
        )
        for i in range(10)
    ]

    train_samples, test_samples = split_purged_temporal(samples, train_ratio=0.65)
    assert len(test_samples) >= 1
    first_test_ts = test_samples[0].entry_timestamp
    assert all(s.exit_timestamp < first_test_ts for s in train_samples)
    assert all(s.exit_timestamp != "2025-01-25T00:00:00+00:00" for s in train_samples)


def test_pooled_multi_ticker_lightgbm_train_eval_and_inference() -> None:
    universe = {
        "NVDA": generate_synthetic_meta_candles(n_cycles=18, base_price=120.0),
        "AAPL": generate_synthetic_meta_candles(n_cycles=18, base_price=210.0),
        "BTCUSDT": generate_synthetic_meta_candles(n_cycles=18, base_price=65_000.0),
    }
    market_map = {"NVDA": "US", "AAPL": "US", "BTCUSDT": "CRYPTO"}

    pooled = build_pooled_meta_dataset(universe, market_map=market_map)
    assert len(pooled) >= 60

    model = MetaLabelingModel(threshold=0.55)
    report = model.fit_and_evaluate(pooled, threshold=0.55, train_ratio=0.65)
    assert report.pooled_tickers == 3
    assert report.total_signals == len(pooled)
    assert report.train_size >= 20
    assert report.test_size >= 10
    assert report.roc_auc is not None
    assert report.oos_accuracy is not None and 0.0 <= report.oos_accuracy <= 1.0

    # Inference via fit_pooled_meta_model + score_candidate_with_meta_model
    inf_model = fit_pooled_meta_model(universe, market_map=market_map)
    assert inf_model.is_fitted is True
    assert inf_model.pooled_tickers == 3
    pred = score_candidate_with_meta_model(
        candles=universe["NVDA"],
        plan={"rr_ratio": 2.5, "market": "US"},
        symbol="NVDA",
        market="US",
        pooled_model=inf_model,
        macro_regime_bull=True,
    )
    assert pred.status == "ok"
    assert pred.meta_prob is not None
    assert pred.pooled_tickers == 3
    assert pred.pooled_samples >= 60

    # Pooled demo API endpoint
    client = TestClient(app)
    resp = client.post(
        "/api/meta/evaluate",
        json={"demo_mode": True, "pooled": True, "threshold": 0.55},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "ok"
    assert payload["pooled_tickers"] == 2
    assert payload["total_signals"] >= 40
