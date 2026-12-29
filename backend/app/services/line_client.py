from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import logging
from typing import Any

import httpx

from app.core.config import Settings
from app.services.line_flex import (
    build_entry_confirmed_flex,
    build_exit_trigger_flex,
    build_position_closed_flex,
    build_trade_plan_flex,
)

logger = logging.getLogger(__name__)

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"
LINE_REPLY_URL = "https://api.line.me/v2/bot/message/reply"


def verify_line_signature(body: bytes, signature: str, channel_secret: str) -> bool:
    """Verify LINE X-Line-Signature (HMAC-SHA256 base64 digest)."""
    if not signature or not channel_secret or channel_secret.startswith("your-"):
        return False
    digest = hmac.new(
        channel_secret.encode("utf-8"), body, hashlib.sha256
    ).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature)


class LinePushClient:
    """Minimal LINE Messaging API client with graceful dry-run fallback."""

    def __init__(
        self,
        channel_access_token: str | None = None,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        token = (channel_access_token or "").strip()
        self._dry_run = not token or token.startswith("your-")
        self._client: httpx.Client | None = None
        if not self._dry_run:
            self._client = httpx.Client(
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                timeout=timeout,
                transport=transport,
            )

    @property
    def is_dry_run(self) -> bool:
        return self._dry_run

    def __enter__(self) -> "LinePushClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def push_messages(
        self,
        line_user_id: str,
        messages: list[dict[str, Any]],
    ) -> dict[str, Any]:
        capped = messages[:5]
        if self._dry_run or not line_user_id or line_user_id.startswith("your-"):
            return {
                "status": "dry_run",
                "to": line_user_id,
                "message_count": len(capped),
            }
        assert self._client is not None
        resp = self._client.post(
            LINE_PUSH_URL,
            json={"to": line_user_id, "messages": capped},
        )
        resp.raise_for_status()
        return {
            "status": "sent",
            "http_status": resp.status_code,
            "message_count": len(capped),
        }

    def push_text(self, line_user_id: str, text: str) -> dict[str, Any]:
        return self.push_messages(line_user_id, [{"type": "text", "text": text[:5000]}])


def _log_notification_audit(
    db: Any,
    *,
    payload: dict[str, Any],
    status: str,
    event_type: str,
    pick_id: Any = None,
    position_id: Any = None,
    error_message: str | None = None,
    sent_at: str | None = None,
) -> None:
    """Fail-open audit logger for kairo_notification_logs (never raises)."""
    if db is None:
        return
    now_iso = sent_at or datetime.now(timezone.utc).isoformat()
    row: dict[str, Any] = {
        "channel": "LINE",
        "payload": payload,
        "status": status,
        "error_message": error_message,
        "sent_at": now_iso,
    }
    if pick_id is not None:
        row["pick_id"] = pick_id
    if position_id is not None:
        row["position_id"] = position_id
    if event_type:
        row["event_type"] = event_type
    try:
        db.table("kairo_notification_logs").insert(row).execute()
    except Exception as exc:
        logger.warning(
            "LINE notification audit log failed (event=%s, pick_id=%s, position_id=%s): %s",
            event_type,
            pick_id,
            position_id,
            exc,
        )


def _push_flex_fail_open(
    *,
    flex_message: dict[str, Any],
    event_type: str,
    symbol: str,
    settings: Settings,
    db: Any = None,
    pick_id: Any = None,
    position_id: Any = None,
    demo_mode: bool = False,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Push a LINE Flex message fail-open and record audit log in kairo_notification_logs."""
    token = "" if demo_mode else settings.line_channel_access_token
    target_user = "" if demo_mode else settings.line_target_user_id
    clamped_timeout = max(1.0, min(float(timeout), 10.0))

    notif_status = "dry_run"
    error_message: str | None = None
    delivery: dict[str, Any] = {}

    try:
        with LinePushClient(
            channel_access_token=token,
            timeout=clamped_timeout,
            transport=transport,
        ) as line:
            delivery = line.push_messages(target_user, [flex_message])
        notif_status = str(delivery.get("status") or "dry_run")
    except Exception as exc:
        logger.warning(
            "LINE push (%s) failed for %s: %s",
            event_type,
            symbol,
            exc,
        )
        notif_status = "failed"
        error_message = str(exc)
        delivery = {"status": "failed", "error": error_message}

    _log_notification_audit(
        db,
        payload=flex_message,
        status=notif_status,
        event_type=event_type,
        pick_id=pick_id,
        position_id=position_id,
        error_message=error_message,
    )
    return delivery


def dispatch_pick_line_alert(
    pick: dict[str, Any],
    *,
    settings: Settings,
    db: Any = None,
    demo_mode: bool = False,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Gap-aware and CASH-safe LINE Flex BUY alert dispatcher with audit logging.

    - Skips push for CASH radar-only / BLOCKED_BY_GATE_2 candidates (0 BUY alerts during CASH).
    - Skips push for INVALIDATED_GAP picks and logs `skipped_invalidated_gap`.
    - Sends real HTTP POST only when `demo_mode=False` and credentials are configured.
    - Never raises on HTTP or DB logging errors; returns a structured delivery dict.
    """
    gap_status = str(pick.get("gap_status") or "").upper().strip()
    pick_id = pick.get("id")
    now_iso = datetime.now(timezone.utc).isoformat()
    exec_status = str(pick.get("execution_status") or "").upper().strip()
    desk_status = str(pick.get("desk_status") or "").upper().strip()

    if bool(pick.get("radar_only")) or exec_status == "BLOCKED_BY_GATE_2" or desk_status == "CASH":
        reason = "Skipped BUY LINE alert: CASH regime / BLOCKED_BY_GATE_2 radar-only candidate."
        payload = {
            "skipped": True,
            "reason": reason,
            "radar_only": True,
            "execution_status": exec_status or "BLOCKED_BY_GATE_2",
        }
        if db is not None and pick_id:
            _log_notification_audit(
                db,
                payload=payload,
                status="skipped_cash_regime",
                event_type="buy_signal_skipped_cash",
                pick_id=pick_id,
                error_message=reason,
                sent_at=now_iso,
            )
        return {
            "status": "skipped_cash_regime",
            "reason": reason,
        }

    if gap_status == "INVALIDATED_GAP":
        reason = "Skipped LINE alert: live price broke stop loss (INVALIDATED_GAP)."
        payload = {
            "skipped": True,
            "gap_status": "INVALIDATED_GAP",
            "reason": reason,
        }
        if db is not None and pick_id:
            _log_notification_audit(
                db,
                payload=payload,
                status="skipped_invalidated_gap",
                event_type="buy_signal_skipped_gap",
                pick_id=pick_id,
                error_message=reason,
                sent_at=now_iso,
            )
        return {
            "status": "skipped_invalidated_gap",
            "reason": reason,
        }

    flex_message = build_trade_plan_flex(
        pick,
        frontend_url=settings.resolved_frontend_url,
    )
    return _push_flex_fail_open(
        flex_message=flex_message,
        event_type="buy_signal",
        symbol=str(pick.get("symbol") or "UNKNOWN"),
        settings=settings,
        db=db if pick_id else None,
        pick_id=pick_id,
        demo_mode=demo_mode,
        timeout=timeout,
        transport=transport,
    )


def dispatch_entry_confirmed_line_alert(
    position: dict[str, Any],
    *,
    settings: Settings,
    db: Any = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fail-open Entry Confirmed Receipt LINE Flex push + kairo_notification_logs audit."""
    flex_message = build_entry_confirmed_flex(
        position,
        frontend_url=settings.resolved_frontend_url,
    )
    return _push_flex_fail_open(
        flex_message=flex_message,
        event_type="entry_confirmed",
        symbol=str(position.get("symbol") or "UNKNOWN"),
        settings=settings,
        db=db,
        position_id=position.get("id"),
        timeout=timeout,
        transport=transport,
    )


def dispatch_exit_trigger_line_alert(
    position: dict[str, Any],
    decision: Any,
    *,
    settings: Settings,
    db: Any = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fail-open Position Exit Trigger (TP_HIT/SL_HIT/TIME_STOP_25TD) LINE Flex push + audit."""
    flex_message = build_exit_trigger_flex(
        position,
        decision,
        frontend_url=settings.resolved_frontend_url,
    )
    return _push_flex_fail_open(
        flex_message=flex_message,
        event_type="exit_trigger",
        symbol=str(position.get("symbol") or "UNKNOWN"),
        settings=settings,
        db=db,
        position_id=position.get("id"),
        timeout=timeout,
        transport=transport,
    )


def dispatch_position_closed_line_alert(
    position: dict[str, Any],
    pnl: dict[str, Any] | None = None,
    *,
    settings: Settings,
    db: Any = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fail-open Position Closed Receipt LINE Flex push + kairo_notification_logs audit."""
    flex_message = build_position_closed_flex(
        position,
        pnl=pnl,
        frontend_url=settings.resolved_frontend_url,
    )
    return _push_flex_fail_open(
        flex_message=flex_message,
        event_type="position_closed",
        symbol=str(position.get("symbol") or "UNKNOWN"),
        settings=settings,
        db=db,
        position_id=position.get("id"),
        timeout=timeout,
        transport=transport,
    )


def dispatch_sniper_line_alert(
    pick: dict[str, Any],
    *,
    alert_text: str,
    alert_kind: str,
    settings: Settings,
    db: Any = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Send a concise high-level Sniper Watch LINE text alert and log audit trail.

    Never raises on HTTP or DB logging errors; returns a structured delivery dict.
    """
    pick_id = pick.get("id")
    now_iso = datetime.now(timezone.utc).isoformat()
    token = settings.line_channel_access_token
    target_user = settings.line_target_user_id
    clamped_timeout = max(1.0, min(float(timeout), 10.0))

    notif_status = "dry_run"
    error_message: str | None = None
    delivery: dict[str, Any] = {}

    try:
        with LinePushClient(
            channel_access_token=token,
            timeout=clamped_timeout,
            transport=transport,
        ) as line:
            delivery = line.push_text(target_user, alert_text)
        notif_status = str(delivery.get("status") or "dry_run")
    except Exception as exc:
        logger.warning(
            "Sniper LINE push (%s) failed for %s: %s",
            alert_kind,
            pick.get("symbol"),
            exc,
        )
        notif_status = "failed"
        error_message = str(exc)
        delivery = {"status": "failed", "error": error_message}

    if db is not None and pick_id:
        try:
            db.table("kairo_notification_logs").insert(
                {
                    "pick_id": pick_id,
                    "channel": "LINE",
                    "payload": {
                        "type": "text",
                        "alert_kind": alert_kind,
                        "text": alert_text,
                    },
                    "status": notif_status,
                    "error_message": error_message,
                    "sent_at": now_iso,
                }
            ).execute()
        except Exception as exc:
            logger.warning(
                "Sniper notification audit log failed for %s: %s",
                pick_id,
                exc,
            )

    return delivery
