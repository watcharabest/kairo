from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any

import httpx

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
