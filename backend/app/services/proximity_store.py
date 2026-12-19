from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from app.core.config import get_settings
from app.engine.proximity_radar import rank_proximity_candidates

logger = logging.getLogger(__name__)


def persist_proximity_radar(
    db: Any,
    *,
    run_id: str,
    market: str,
    candidates: list[dict[str, Any]],
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Merge fresh market candidates with recent other-market rows, rank Top 5, and persist snapshot."""
    crypto_enabled = get_settings().enable_crypto_market
    market_norm = "CRYPTO" if market.upper().strip() == "CRYPTO" else "US"
    if market_norm == "CRYPTO" and not crypto_enabled:
        return []
    other_market = "US" if market_norm == "CRYPTO" else "CRYPTO"
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    cutoff_dt = now_dt - timedelta(hours=24)

    merged: list[dict[str, Any]] = []
    for item in candidates:
        item_mkt = str(item.get("market") or market_norm).upper().strip()
        if item_mkt == "CRYPTO" and not crypto_enabled:
            continue
        row = dict(item)
        row["patrol_run_id"] = run_id
        row["updated_at"] = now_iso
        merged.append(row)

    if db is not None and crypto_enabled:
        try:
            resp = (
                db.table("kairo_proximity_radar")
                .select("*")
                .eq("market", other_market)
                .order("updated_at", desc=True)
                .limit(limit)
                .execute()
            )
            for existing in resp.data or []:
                raw_ts = str(existing.get("updated_at") or existing.get("created_at") or "").strip()
                if raw_ts.endswith("Z"):
                    raw_ts = raw_ts[:-1] + "+00:00"
                try:
                    ts_dt = datetime.fromisoformat(raw_ts) if raw_ts else now_dt
                    if ts_dt.tzinfo is None:
                        ts_dt = ts_dt.replace(tzinfo=timezone.utc)
                except ValueError:
                    ts_dt = now_dt
                if ts_dt >= cutoff_dt:
                    merged.append(
                        {
                            "patrol_run_id": existing.get("patrol_run_id"),
                            "symbol": existing.get("symbol"),
                            "market": existing.get("market"),
                            "strategy": existing.get("strategy"),
                            "side": existing.get("side")
                            or (
                                "SHORT"
                                if existing.get("strategy") == "EMA_PULLBACK_SHORT"
                                else "LONG"
                            ),
                            "current_price": existing.get("current_price"),
                            "entry_zone_low": existing.get("entry_zone_low"),
                            "entry_zone_high": existing.get("entry_zone_high"),
                            "trigger_price": existing.get("trigger_price"),
                            "distance_pct": existing.get("distance_pct"),
                            "distance_atr": existing.get("distance_atr"),
                            "proximity_score": existing.get("proximity_score"),
                            "regime_aligned": existing.get("regime_aligned", True),
                            "status": existing.get("status"),
                            "miss_reason": existing.get("miss_reason"),
                            "updated_at": existing.get("updated_at") or now_iso,
                        }
                    )
        except Exception as exc:
            logger.warning("Could not read existing %s proximity rows: %s", other_market, exc)

    top_rows = rank_proximity_candidates(merged, limit=limit, balance_markets=crypto_enabled)
    if db is None:
        return top_rows

    db_columns = (
        "patrol_run_id",
        "symbol",
        "market",
        "strategy",
        "side",
        "current_price",
        "entry_zone_low",
        "entry_zone_high",
        "trigger_price",
        "distance_pct",
        "distance_atr",
        "proximity_score",
        "regime_aligned",
        "status",
        "miss_reason",
        "updated_at",
    )
    db_rows: list[dict[str, Any]] = []
    for row in top_rows:
        sanitized = {col: row.get(col) for col in db_columns if col in row}
        if "side" not in sanitized or not sanitized["side"]:
            sanitized["side"] = (
                "SHORT" if sanitized.get("strategy") == "EMA_PULLBACK_SHORT" else "LONG"
            )
        db_rows.append(sanitized)

    try:
        tbl = db.table("kairo_proximity_radar")
        if hasattr(tbl, "delete"):
            tbl.delete().neq("symbol", "__NEVER__").execute()
        if db_rows:
            db.table("kairo_proximity_radar").insert(db_rows).execute()
    except Exception as exc:
        logger.warning("Failed to persist kairo_proximity_radar snapshot: %s", exc)

    return top_rows
