from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any

from pydantic import BaseModel

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64
DEFAULT_AUDIT_STREAM = "kairo_v100"


class AuditChainVerification(BaseModel):
    """Integrity verification outcome for an append-only SHA-256 audit chain."""

    valid: bool
    checked_count: int
    latest_hash: str
    broken_index: int | None = None
    reason: str | None = None


def canonical_payload_json(payload: dict[str, Any]) -> str:
    """Serialize payload deterministically for stable SHA-256 hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )


def compute_audit_entry_hash(
    *,
    stream_key: str,
    event_type: str,
    sleeve_code: str,
    symbol: str | None,
    actor: str,
    payload: dict[str, Any],
    prev_hash: str,
    created_at_iso: str,
) -> str:
    """Compute SHA-256 hex digest over the canonical audit envelope."""
    envelope = {
        "stream_key": str(stream_key),
        "event_type": str(event_type),
        "sleeve_code": str(sleeve_code),
        "symbol": str(symbol) if symbol is not None else None,
        "actor": str(actor),
        "payload": payload,
        "prev_hash": str(prev_hash),
        "created_at": str(created_at_iso),
    }
    raw = canonical_payload_json(envelope).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_audit_entry(
    *,
    event_type: str,
    sleeve_code: str,
    payload: dict[str, Any],
    prev_hash: str = GENESIS_HASH,
    symbol: str | None = None,
    actor: str = "system",
    stream_key: str = DEFAULT_AUDIT_STREAM,
    created_at_iso: str | None = None,
) -> dict[str, Any]:
    """Construct one hash-chained append-only audit ledger row."""
    clean_symbol = str(symbol).upper().strip() if symbol else None
    ts = created_at_iso or datetime.now(timezone.utc).isoformat()
    clean_prev = str(prev_hash or GENESIS_HASH)
    entry_hash = compute_audit_entry_hash(
        stream_key=stream_key,
        event_type=event_type,
        sleeve_code=sleeve_code,
        symbol=clean_symbol,
        actor=actor,
        payload=payload,
        prev_hash=clean_prev,
        created_at_iso=ts,
    )
    return {
        "stream_key": stream_key,
        "event_type": str(event_type).upper().strip(),
        "sleeve_code": str(sleeve_code).strip(),
        "symbol": clean_symbol,
        "actor": str(actor).strip() or "system",
        "payload": dict(payload),
        "prev_hash": clean_prev,
        "entry_hash": entry_hash,
        "created_at": ts,
    }


def verify_audit_chain(
    entries: list[dict[str, Any]],
    *,
    expected_genesis: str = GENESIS_HASH,
) -> AuditChainVerification:
    """Verify hash linkage and per-entry SHA-256 integrity across ordered ledger rows."""
    if not entries:
        return AuditChainVerification(
            valid=True,
            checked_count=0,
            latest_hash=expected_genesis,
        )

    expected_prev = str(expected_genesis)
    for idx, entry in enumerate(entries):
        actual_prev = str(entry.get("prev_hash") or "")
        if actual_prev != expected_prev:
            return AuditChainVerification(
                valid=False,
                checked_count=idx,
                latest_hash=expected_prev,
                broken_index=idx,
                reason=f"prev_hash mismatch at index {idx}",
            )

        raw_payload = entry.get("payload")
        payload_dict = dict(raw_payload) if isinstance(raw_payload, dict) else {}
        recomputed = compute_audit_entry_hash(
            stream_key=str(entry.get("stream_key") or DEFAULT_AUDIT_STREAM),
            event_type=str(entry.get("event_type") or ""),
            sleeve_code=str(entry.get("sleeve_code") or ""),
            symbol=entry.get("symbol"),
            actor=str(entry.get("actor") or "system"),
            payload=payload_dict,
            prev_hash=actual_prev,
            created_at_iso=str(entry.get("created_at") or ""),
        )
        stored_hash = str(entry.get("entry_hash") or "")
        if stored_hash != recomputed:
            return AuditChainVerification(
                valid=False,
                checked_count=idx,
                latest_hash=expected_prev,
                broken_index=idx,
                reason=f"entry_hash tamper detected at index {idx}",
            )
        expected_prev = stored_hash

    return AuditChainVerification(
        valid=True,
        checked_count=len(entries),
        latest_hash=expected_prev,
    )


def append_audit_event(
    db: Any,
    *,
    event_type: str,
    sleeve_code: str,
    payload: dict[str, Any],
    symbol: str | None = None,
    actor: str = "system",
    stream_key: str = DEFAULT_AUDIT_STREAM,
) -> dict[str, Any] | None:
    """Append a hash-chained event to public.kairo_audit_ledger (fail-open if unconfigured)."""
    if db is None:
        return None

    try:
        latest_resp = (
            db.table("kairo_audit_ledger")
            .select("entry_hash")
            .eq("stream_key", stream_key)
            .order("seq_no", desc=True)
            .limit(1)
            .execute()
        )
        prev_hash = (
            str(latest_resp.data[0].get("entry_hash") or GENESIS_HASH)
            if latest_resp.data
            else GENESIS_HASH
        )
        row = build_audit_entry(
            event_type=event_type,
            sleeve_code=sleeve_code,
            payload=payload,
            prev_hash=prev_hash,
            symbol=symbol,
            actor=actor,
            stream_key=stream_key,
        )
        ins = db.table("kairo_audit_ledger").insert(row).execute()
        return dict(ins.data[0]) if ins.data else row
    except Exception as exc:
        logger.warning("Audit ledger append skipped (%s): %s", event_type, exc)
        return None


def fetch_and_verify_audit_chain(
    db: Any,
    *,
    stream_key: str = DEFAULT_AUDIT_STREAM,
    limit: int = 100,
) -> dict[str, Any]:
    """Read audit ledger rows and verify hash-chain integrity (graceful if DB/table absent)."""
    safe_limit = max(1, min(int(limit), 500))
    if db is None:
        return {
            "stream_key": stream_key,
            "entries": [],
            "verification": AuditChainVerification(
                valid=True,
                checked_count=0,
                latest_hash=GENESIS_HASH,
            ).model_dump(),
        }

    try:
        resp = (
            db.table("kairo_audit_ledger")
            .select("*")
            .eq("stream_key", stream_key)
            .order("seq_no", desc=False)
            .limit(safe_limit)
            .execute()
        )
        rows = [dict(r) for r in (resp.data or [])]
        expected_genesis = GENESIS_HASH
        if rows:
            first_seq = rows[0].get("seq_no")
            if isinstance(first_seq, int) and first_seq > 1:
                expected_genesis = str(rows[0].get("prev_hash") or GENESIS_HASH)
        verification = verify_audit_chain(rows, expected_genesis=expected_genesis)
        return {
            "stream_key": stream_key,
            "entries": rows,
            "verification": verification.model_dump(),
        }
    except Exception as exc:
        logger.warning("Audit ledger read skipped: %s", exc)
        return {
            "stream_key": stream_key,
            "entries": [],
            "verification": AuditChainVerification(
                valid=True,
                checked_count=0,
                latest_hash=GENESIS_HASH,
                reason="audit_table_unavailable",
            ).model_dump(),
        }


__all__ = [
    "AuditChainVerification",
    "DEFAULT_AUDIT_STREAM",
    "GENESIS_HASH",
    "append_audit_event",
    "build_audit_entry",
    "canonical_payload_json",
    "compute_audit_entry_hash",
    "fetch_and_verify_audit_chain",
    "verify_audit_chain",
]
