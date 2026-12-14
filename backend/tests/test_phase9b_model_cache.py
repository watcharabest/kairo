from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from app.engine.meta_labeling import (
    MetaLabelingModel,
    build_meta_dataset,
    compute_feature_schema_hash,
    generate_synthetic_meta_candles,
)
from app.services.model_cache import (
    load_cached_meta_model,
    save_cached_meta_model,
)


class _FakeStorageBucket:
    def __init__(self, store: dict[str, bytes], *, fail_upload: bool = False, fail_download: bool = False) -> None:
        self._store = store
        self._fail_upload = fail_upload
        self._fail_download = fail_download

    def upload(self, path: str, data: bytes, file_options: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._fail_upload:
            raise RuntimeError("simulated storage upload outage")
        self._store[path] = data
        return {"path": path}

    def download(self, path: str) -> bytes:
        if self._fail_download:
            raise RuntimeError("simulated storage download outage")
        if path not in self._store:
            raise FileNotFoundError(path)
        return self._store[path]


class _FakeStorageClient:
    def __init__(self, *, fail_upload: bool = False, fail_download: bool = False) -> None:
        self.buckets: dict[str, dict[str, bytes]] = {}
        self.fail_upload = fail_upload
        self.fail_download = fail_download

    def from_(self, bucket_name: str) -> _FakeStorageBucket:
        store = self.buckets.setdefault(bucket_name, {})
        return _FakeStorageBucket(
            store,
            fail_upload=self.fail_upload,
            fail_download=self.fail_download,
        )


class _FakeDBWithStorage:
    def __init__(self, *, fail_upload: bool = False, fail_download: bool = False) -> None:
        self.storage = _FakeStorageClient(fail_upload=fail_upload, fail_download=fail_download)


def _fit_sample_model() -> tuple[MetaLabelingModel, dict[str, float]]:
    candles = generate_synthetic_meta_candles(n_cycles=36)
    samples = build_meta_dataset(candles, symbol="NVDA", market="US")
    model = MetaLabelingModel(threshold=0.55)
    assert model.fit_for_inference(samples) is True
    return model, samples[-1].features


def test_model_cache_save_hit_and_native_shap_parity() -> None:
    db = _FakeDBWithStorage()
    model, sample_features = _fit_sample_model()
    orig_pred = model.predict(sample_features)
    assert orig_pred.status == "ok"
    assert len(orig_pred.feature_contributions) >= 1

    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    saved = save_cached_meta_model(
        db,
        "US",
        model,
        watchlist_size=35,
        validation_metrics={"roc_auc": 0.72},
        now_utc=now,
    )
    assert saved is True

    loaded, reason, meta = load_cached_meta_model(
        db,
        "US",
        ttl_hours=168.0,
        now_utc=now + timedelta(hours=4),
    )
    assert reason == "cache_hit"
    assert loaded is not None and loaded.is_fitted
    assert meta is not None
    assert meta["market"] == "US"
    assert meta["watchlist_size"] == 35
    assert meta["feature_schema_hash"] == compute_feature_schema_hash()

    cached_pred = loaded.predict(sample_features)
    assert cached_pred.status == "ok"
    assert cached_pred.meta_prob == orig_pred.meta_prob
    assert cached_pred.shap_base_value == orig_pred.shap_base_value
    assert cached_pred.feature_contributions == orig_pred.feature_contributions


def test_model_cache_miss_ttl_expiry_schema_mismatch_and_force_retrain() -> None:
    db = _FakeDBWithStorage()
    # 1. Cache miss on empty bucket
    loaded, reason, _ = load_cached_meta_model(db, "CRYPTO")
    assert loaded is None
    assert reason == "storage_error"  # FileNotFoundError caught cleanly

    # Save fresh model
    model, _ = _fit_sample_model()
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    assert save_cached_meta_model(db, "CRYPTO", model, watchlist_size=20, now_utc=now) is True

    # 2. force_retrain=True bypasses cache
    loaded_force, reason_force, _ = load_cached_meta_model(
        db, "CRYPTO", force_retrain=True, now_utc=now + timedelta(hours=1)
    )
    assert loaded_force is None
    assert reason_force == "force_retrain"

    # 3. TTL expiry (> 168h)
    loaded_exp, reason_exp, _ = load_cached_meta_model(
        db, "CRYPTO", ttl_hours=168.0, now_utc=now + timedelta(hours=169)
    )
    assert loaded_exp is None
    assert reason_exp == "expired"

    # 4. Schema hash mismatch
    meta_bytes = db.storage.buckets["kairo-models"]["crypto_lgbm_meta.json"]
    meta_obj = json.loads(meta_bytes.decode("utf-8"))
    meta_obj["feature_schema_hash"] = "stale_hash_123"
    db.storage.buckets["kairo-models"]["crypto_lgbm_meta.json"] = json.dumps(meta_obj).encode("utf-8")

    loaded_schema, reason_schema, _ = load_cached_meta_model(
        db, "CRYPTO", ttl_hours=168.0, now_utc=now + timedelta(hours=1)
    )
    assert loaded_schema is None
    assert reason_schema == "schema_mismatch"


def test_model_cache_graceful_degradation_on_storage_outage() -> None:
    model, _ = _fit_sample_model()
    db_fail = _FakeDBWithStorage(fail_upload=True, fail_download=True)

    assert save_cached_meta_model(db_fail, "US", model, watchlist_size=35) is False
    loaded, reason, _ = load_cached_meta_model(db_fail, "US")
    assert loaded is None
    assert reason == "storage_error"

    assert save_cached_meta_model(None, "US", model, watchlist_size=35) is False
    loaded_none, reason_none, _ = load_cached_meta_model(None, "US")
    assert loaded_none is None
    assert reason_none == "storage_unavailable"
