from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings
from app.main import app
from app.routers import picks as picks_module
from app.services.line_client import (
    LINE_PUSH_URL,
    LinePushClient,
    dispatch_pick_line_alert,
)
from app.services.line_flex import build_trade_plan_flex


def _collect_texts(node: Any) -> list[str]:
    texts: list[str] = []
    if isinstance(node, dict):
        if node.get("type") in ("text", "span") and isinstance(node.get("text"), str):
            texts.append(node["text"])
        for value in node.values():
            texts.extend(_collect_texts(value))
    elif isinstance(node, list):
        for item in node:
            texts.extend(_collect_texts(item))
    return texts


class _FakeNotifTable:
    def __init__(self, store: list[dict[str, Any]]) -> None:
        self._store = store
        self._pending: dict[str, Any] | None = None

    def insert(self, row: dict[str, Any]) -> _FakeNotifTable:
        self._pending = dict(row)
        return self

    def execute(self) -> Any:
        if self._pending is not None:
            self._store.append(self._pending)
        return type("_Resp", (), {"data": [self._pending] if self._pending else []})()


class _FakeNotifDB:
    def __init__(self) -> None:
        self.logs: list[dict[str, Any]] = []

    def table(self, name: str) -> _FakeNotifTable:
        assert name == "kairo_notification_logs"
        return _FakeNotifTable(self.logs)


def test_build_trade_plan_flex_structure() -> None:
    pick = {
        "symbol": "NVDA",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 68.5,
        "entry_low": 134.2,
        "entry_high": 136.0,
        "stop_loss": 129.5,
        "target_price": 152.25,
        "rr_ratio": 2.5,
        "catalyst_summary": "Uptrend pullback holding EMA20 with healthy RSI(14) at 54.2.",
    }
    msg = build_trade_plan_flex(pick, frontend_url="https://kairo.example.com")

    assert msg["type"] == "flex"
    assert "NVDA" in msg["altText"]
    assert len(msg["altText"]) <= 400

    bubble = msg["contents"]
    assert bubble["type"] == "bubble"
    assert "header" in bubble
    assert "body" in bubble
    assert "footer" in bubble

    # Missing gap_status defaults to slate CHECK LIVE pill
    badge_box = bubble["header"]["contents"][0]["contents"][0]
    assert badge_box["backgroundColor"] == "#64748B"
    assert badge_box["contents"][0]["text"] == "CHECK LIVE"

    # Missing catalyst_report renders clean fallback note
    all_texts = _collect_texts(bubble)
    assert "Technical setup only (Catalyst unavailable)" in all_texts

    # Verify footer Clipboard Action row and primary /desk deep-link CTA button
    clipboard_row = bubble["footer"]["contents"][0]
    assert clipboard_row["type"] == "box"
    assert clipboard_row["layout"] == "horizontal"
    clip_actions = [btn["action"] for btn in clipboard_row["contents"]]
    assert clip_actions == [
        {"type": "clipboard", "label": "Copy Ticker", "clipboardText": "NVDA"},
        {"type": "clipboard", "label": "Copy SL", "clipboardText": "129.50"},
        {"type": "clipboard", "label": "Copy TP", "clipboardText": "152.25"},
    ]

    footer_btn = bubble["footer"]["contents"][1]
    assert footer_btn["type"] == "button"
    assert footer_btn["action"]["type"] == "uri"
    assert footer_btn["action"]["label"] == "Open Desk to Confirm"
    assert footer_btn["action"]["uri"] == "https://kairo.example.com/desk?symbol=NVDA&action=confirm"


def test_build_trade_plan_flex_high_level_actionable_strips_low_level_details() -> None:
    pick = {
        "symbol": "NVDA",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 70.0,
        "entry_low": 134.2,
        "entry_high": 136.0,
        "stop_loss": 129.5,
        "target_price": 152.25,
        "rr_ratio": 2.5,
        "gap_status": "ACTIONABLE",
        "gap_pct": 0.0075,
        "live_price_at_check": 137.02,
        "effective_rr": 2.03,
        "meta_prob": 0.68,
        "catalyst_report": {
            "symbol": "NVDA",
            "catalyst_summary": "Hyperscaler capex raise reinforces GPU demand across Q4 cloud builds.",
            "bull_case": [
                "Cloud capex revisions beat consensus.",
                "Healthy EMA20 pullback with low volume.",
            ],
            "bear_case": [
                "Macro yield spike could compress multiples.",
            ],
            "invalidation_trigger": "Daily close below 129.50 stop loss.",
            "conviction_score": 4,
            "risk_flags": ["HIGH_VOLATILITY"],
            "status": "ok",
            "model_used": "gemini-4-hydrogen",
        },
    }
    msg = build_trade_plan_flex(pick, frontend_url="https://kairo.example.com")
    bubble = msg["contents"]

    badge_box = bubble["header"]["contents"][0]["contents"][0]
    assert badge_box["backgroundColor"] == "#10B981"
    assert badge_box["contents"][0]["text"] == "ACTIONABLE"

    texts = _collect_texts(bubble)
    joined = "\n".join(texts)

    # High-level elements MUST be present
    assert "EMA20/50 Pullback · AI 4/5 · ML 68%" in joined
    assert "134.20 – 136.00" in joined
    assert "129.50" in joined
    assert "152.25" in joined
    assert "Net R:R" in joined
    assert "1 : 2.03" in joined
    assert "Hyperscaler capex raise reinforces GPU demand" in joined

    # Low-level details MUST be absent from the executive LINE card
    assert "Planned R:R" not in joined
    assert "Live Price" not in joined
    assert "Gap %" not in joined
    assert "+0.75%" not in joined
    assert "137.02" not in joined
    assert "Cloud capex revisions beat consensus." not in joined
    assert "Macro yield spike could compress multiples." not in joined
    assert "Invalidation:" not in joined


def test_build_trade_plan_flex_wait_pullback_and_fallback_catalyst() -> None:
    pick = {
        "symbol": "BTCUSDT",
        "market": "CRYPTO",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 64.0,
        "entry_low": 84000.0,
        "entry_high": 85000.0,
        "stop_loss": 81000.0,
        "target_price": 95000.0,
        "rr_ratio": 2.5,
        "gap_status": "WAIT_PULLBACK",
        "gap_pct": 0.032,
        "live_price_at_check": 87720.0,
        "effective_rr": 1.08,
        "catalyst_report": {
            "symbol": "BTCUSDT",
            "catalyst_summary": "Fallback",
            "bull_case": ["Quant only"],
            "bear_case": ["No LLM"],
            "invalidation_trigger": "Stop",
            "conviction_score": 3,
            "risk_flags": ["NO_FRESH_NEWS"],
            "status": "fallback_no_key",
            "model_used": "gemini-4-hydrogen",
        },
    }
    msg = build_trade_plan_flex(pick)
    bubble = msg["contents"]
    badge_box = bubble["header"]["contents"][0]["contents"][0]
    assert badge_box["backgroundColor"] == "#F59E0B"
    assert badge_box["contents"][0]["text"] == "WAIT PULLBACK"

    texts = _collect_texts(bubble)
    assert "Technical setup only (Catalyst unavailable)" in texts


def test_line_push_client_graceful_dry_run() -> None:
    with LinePushClient(channel_access_token="") as client:
        assert client.is_dry_run is True
        result = client.push_messages("U123456", [{"type": "text", "text": "hello"}])
        assert result["status"] == "dry_run"
        assert result["message_count"] == 1


def test_dispatch_skips_invalidated_gap_and_logs_audit() -> None:
    http_called = False

    def _fail_if_called(_request: httpx.Request) -> httpx.Response:
        nonlocal http_called
        http_called = True
        raise AssertionError("LINE API must not be called for INVALIDATED_GAP")

    db = _FakeNotifDB()
    cfg = Settings(
        _env_file=None,
        line_channel_access_token="real-token-123",
        line_target_user_id="U999999",
    )
    pick = {
        "id": "pick-inv-1",
        "symbol": "NVDA",
        "market": "US",
        "gap_status": "INVALIDATED_GAP",
    }

    result = dispatch_pick_line_alert(
        pick,
        settings=cfg,
        db=db,
        demo_mode=False,
        transport=httpx.MockTransport(_fail_if_called),
    )

    assert http_called is False
    assert result["status"] == "skipped_invalidated_gap"
    assert len(db.logs) == 1
    assert db.logs[0]["status"] == "skipped_invalidated_gap"
    assert db.logs[0]["pick_id"] == "pick-inv-1"


def test_dispatch_live_push_and_demo_mode_dry_run() -> None:
    captured: list[dict[str, Any]] = []

    def _line_ok(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == LINE_PUSH_URL
        assert request.headers.get("authorization") == "Bearer live-line-token"
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={})

    cfg = Settings(
        _env_file=None,
        line_channel_access_token="live-line-token",
        line_target_user_id="U1234567890",
    )
    pick = {
        "id": "pick-ok-1",
        "symbol": "NVDA",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 68.5,
        "entry_low": 134.2,
        "entry_high": 136.0,
        "stop_loss": 129.5,
        "target_price": 152.25,
        "rr_ratio": 2.5,
        "gap_status": "ACTIONABLE",
        "gap_pct": 0.005,
        "live_price_at_check": 136.68,
        "effective_rr": 2.17,
    }

    # 1) Live mode with credentials -> real POST to LINE push API
    db_live = _FakeNotifDB()
    res_live = dispatch_pick_line_alert(
        pick,
        settings=cfg,
        db=db_live,
        demo_mode=False,
        transport=httpx.MockTransport(_line_ok),
    )
    assert res_live["status"] == "sent"
    assert len(captured) == 1
    assert captured[0]["to"] == "U1234567890"
    assert captured[0]["messages"][0]["type"] == "flex"
    assert db_live.logs[0]["status"] == "sent"

    # 2) demo_mode=True even with credentials -> stays dry_run, no HTTP call
    db_demo = _FakeNotifDB()
    res_demo = dispatch_pick_line_alert(
        pick,
        settings=cfg,
        db=db_demo,
        demo_mode=True,
        transport=httpx.MockTransport(_line_ok),
    )
    assert res_demo["status"] == "dry_run"
    assert len(captured) == 1  # unchanged!
    assert db_demo.logs[0]["status"] == "dry_run"

    # 3) Missing credentials -> stays dry_run, no HTTP call
    cfg_empty = Settings(
        _env_file=None,
        line_channel_access_token="",
        line_target_user_id="",
    )
    res_empty = dispatch_pick_line_alert(
        pick,
        settings=cfg_empty,
        db=None,
        demo_mode=False,
        transport=httpx.MockTransport(_line_ok),
    )
    assert res_empty["status"] == "dry_run"
    assert len(captured) == 1


def test_list_picks_endpoint_includes_phase3_fields_and_null_backcompat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy_row = {
        "id": "pick-legacy",
        "symbol": "AAPL",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 65.0,
        "entry_low": 200.0,
        "entry_high": 202.0,
        "stop_loss": 195.0,
        "target_price": 219.5,
        "rr_ratio": 2.5,
        "catalyst_summary": "Legacy pick",
        "status": "pending",
    }

    class _Query:
        def select(self, *_args: Any) -> _Query:
            return self

        def eq(self, *_args: Any) -> _Query:
            return self

        def order(self, *_args: Any, **_kwargs: Any) -> _Query:
            return self

        def limit(self, *_args: Any) -> _Query:
            return self

        def execute(self) -> Any:
            return type("_Resp", (), {"data": [legacy_row]})()

    class _FakeDB:
        def table(self, _name: str) -> _Query:
            return _Query()

    monkeypatch.setattr(picks_module, "get_supabase_admin", lambda: _FakeDB())

    client = TestClient(app)
    resp = client.get("/api/picks")
    assert resp.status_code == 200
    picks = resp.json()["picks"]
    assert len(picks) == 1
    p = picks[0]
    assert p["symbol"] == "AAPL"
    assert p["catalyst_report"] is None
    assert p["gap_status"] is None
    assert p["gap_pct"] is None
    assert p["live_price_at_check"] is None
    assert p["effective_rr"] is None
    assert "calculation_trace" in p
    assert p["calculation_trace"]["regime"] is None
    assert p["calculation_trace"]["technical"]["planned_rr"] == 2.5
