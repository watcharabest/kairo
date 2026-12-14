from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any, Literal

from app.engine.meta_labeling import (
    MetaLabelingModel,
    compute_feature_schema_hash,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL_CACHE_BUCKET = "kairo-models"
DEFAULT_MODEL_CACHE_TTL_HOURS = 168.0  # 7 days


def _object_paths(market: str) -> tuple[str, str]:
    key = market.strip().lower()
    return f"{key}_lgbm_model.txt", f"{key}_lgbm_meta.json"


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_cached_meta_model(
    db: Any,
    market: Literal["US", "CRYPTO"],
    *,
    ttl_hours: float | None = None,
    force_retrain: bool = False,
    bucket: str | None = None,
    now_utc: datetime | None = None,
) -> tuple[MetaLabelingModel | None, str, dict[str, Any] | None]:
    """Load a cached LightGBM MetaLabelingModel from Supabase Storage if fresh and schema-compatible."""
    if force_retrain:
        return None, "force_retrain", None

    if db is None or getattr(db, "storage", None) is None:
        return None, "storage_unavailable", None

    bucket_name = (bucket or DEFAULT_MODEL_CACHE_BUCKET).strip() or DEFAULT_MODEL_CACHE_BUCKET
    eff_ttl_hours = (
        float(ttl_hours)
        if ttl_hours is not None and ttl_hours > 0.0
        else DEFAULT_MODEL_CACHE_TTL_HOURS
    )
    model_path, meta_path = _object_paths(market)

    try:
        storage_bucket = db.storage.from_(bucket_name)
        meta_raw = storage_bucket.download(meta_path)
        if not meta_raw:
            return None, "cache_miss", None
        meta_text = meta_raw.decode("utf-8") if isinstance(meta_raw, (bytes, bytearray)) else str(meta_raw)
        meta = json.loads(meta_text)
        if not isinstance(meta, dict):
            return None, "invalid_meta", None

        expected_hash = compute_feature_schema_hash()
        if str(meta.get("feature_schema_hash") or "") != expected_hash:
            logger.info("Model cache schema mismatch for %s; retraining.", market)
            return None, "schema_mismatch", meta

        trained_at = _parse_iso_utc(meta.get("trained_at"))
        if trained_at is None:
            return None, "invalid_timestamp", meta

        ref_now = now_utc or datetime.now(timezone.utc)
        age_hours = (ref_now - trained_at).total_seconds() / 3600.0
        if age_hours > eff_ttl_hours or age_hours < -1.0:
            logger.info("Model cache expired for %s (age=%.1fh > ttl=%.1fh).", market, age_hours, eff_ttl_hours)
            return None, "expired", meta

        model_raw = storage_bucket.download(model_path)
        if not model_raw:
            return None, "cache_miss", meta
        model_str = model_raw.decode("utf-8") if isinstance(model_raw, (bytes, bytearray)) else str(model_raw)

        model = MetaLabelingModel.from_model_string(
            model_str,
            threshold=float(meta.get("threshold") or 0.55),
            pooled_samples=int(meta.get("sample_count") or 0),
            pooled_tickers=int(meta.get("pooled_tickers") or 0),
        )
        return model, "cache_hit", meta
    except Exception as exc:
        logger.warning("Model cache load failed for %s (%s); falling back to retrain.", market, exc)
        return None, "storage_error", None


def save_cached_meta_model(
    db: Any,
    market: Literal["US", "CRYPTO"],
    model: MetaLabelingModel,
    *,
    watchlist_size: int,
    validation_metrics: dict[str, Any] | None = None,
    bucket: str | None = None,
    now_utc: datetime | None = None,
) -> bool:
    """Serialize and upload a fitted LightGBM MetaLabelingModel + metadata sidecar to Supabase Storage."""
    if not model.is_fitted:
        return False
    if db is None or getattr(db, "storage", None) is None:
        return False

    bucket_name = (bucket or DEFAULT_MODEL_CACHE_BUCKET).strip() or DEFAULT_MODEL_CACHE_BUCKET
    model_path, meta_path = _object_paths(market)
    ref_now = now_utc or datetime.now(timezone.utc)

    meta_payload: dict[str, Any] = {
        "market": market,
        "trained_at": ref_now.isoformat(),
        "feature_schema_hash": compute_feature_schema_hash(),
        "watchlist_size": int(watchlist_size),
        "sample_count": int(model.pooled_samples),
        "pooled_tickers": int(model.pooled_tickers),
        "threshold": float(model.threshold),
        "strategy_support": ["EMA_PULLBACK", "VOLATILITY_SQUEEZE"],
        "validation_metrics": validation_metrics or {},
    }

    try:
        model_bytes = model.to_model_string().encode("utf-8")
        meta_bytes = json.dumps(meta_payload, sort_keys=True, indent=2).encode("utf-8")
        storage_bucket = db.storage.from_(bucket_name)
        storage_bucket.upload(
            model_path,
            model_bytes,
            file_options={"content-type": "text/plain; charset=utf-8", "upsert": "true"},
        )
        storage_bucket.upload(
            meta_path,
            meta_bytes,
            file_options={"content-type": "application/json", "upsert": "true"},
        )
        return True
    except Exception as exc:
        logger.warning("Model cache upload failed for %s (%s); continuing in-memory.", market, exc)
        return False
