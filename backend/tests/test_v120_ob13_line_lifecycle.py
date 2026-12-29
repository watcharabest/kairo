from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings, get_settings
from app.engine.us_conviction_desk import USDeskExitDecision
from app.main import app
from app.routers import us_desk as us_desk_router
from app.services.line_client import (
    LINE_PUSH_URL,
    dispatch_entry_confirmed_line_alert,
    dispatch_exit_trigger_line_alert,
    dispatch_pick_line_alert,
    dispatch_position_closed_line_alert,
)
from app.services.line_flex import (
    build_entry_confirmed_flex,
    build_exit_trigger_flex,
    build_position_closed_flex,
    build_trade_plan_flex,
)
from app.services.us_desk_service import (
    check_us_desk_exits,
    close_us_desk_position,
    confirm_us_desk_entry,
)
from tests.test_v080_wave1 import _FakeDB

EMOJI_PATTERN = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def _collect_actions(node: Any) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if isinstance(node.get("action"), dict):
            actions.append(node["action"])
        for val in node.values():
            actions.extend(_collect_actions(val))
    elif isinstance(node, list):
        for item in node:
            actions.extend(_collect_actions(item))
    return actions


def _assert_zero_emojis(payload: Any) -> None:
    serialized = json.dumps(payload, ensure_ascii=False)
    assert EMOJI_PATTERN.findall(serialized) == []


def test_build_trade_plan_flex_desk_uri_and_clipboard_schema() -> None:
    pick = {
        "symbol": "AAPL",
        "market": "US",
        "strategy_name": "R5 Calm Pullback",
        "entry_low": 220.0,
        "entry_high": 222.5,
        "stop_loss": 212.4,
        "target_price": 241.5,
        "rr_ratio": 2.5,
        "gap_status": "ACTIONABLE",
    }
    msg = build_trade_plan_flex(pick, frontend_url="https://kairo.app/")
    _assert_zero_emojis(msg)
    assert msg["type"] == "flex"
    assert msg["contents"]["styles"]["header"]["backgroundColor"] == "#09090B"

    actions = _collect_actions(msg["contents"])
    clip_actions = [a for a in actions if a.get("type") == "clipboard"]
    uri_actions = [a for a in actions if a.get("type") == "uri"]

    assert clip_actions == [
        {"type": "clipboard", "label": "Copy Ticker", "clipboardText": "AAPL"},
        {"type": "clipboard", "label": "Copy SL", "clipboardText": "212.40"},
        {"type": "clipboard", "label": "Copy TP", "clipboardText": "241.50"},
    ]
    assert len(uri_actions) == 1
    assert uri_actions[0]["label"] == "Open Desk to Confirm"
    assert uri_actions[0]["uri"] == "https://kairo.app/desk?symbol=AAPL&action=confirm"


def test_build_entry_confirmed_flex_schema_and_clipboard_actions() -> None:
    pos = {
        "id": "pos-1",
        "symbol": "NVDA",
        "actual_entry_price": 166.0,
        "shares": 1.1084,
        "notional_usd": 184.0,
        "stop_loss": 158.0,
        "target_price": 186.0,
        "time_stop_date": "2026-07-07",
        "time_stop_trading_days": 25,
    }
    msg = build_entry_confirmed_flex(pos, frontend_url="https://kairo.app")
    _assert_zero_emojis(msg)

    assert msg["type"] == "flex"
    assert "ENTRY CONFIRMED" in msg["altText"]
    assert "NVDA" in msg["altText"]
    bubble = msg["contents"]
    assert bubble["header"]["contents"][0]["contents"][0]["backgroundColor"] == "#10B981"

    actions = _collect_actions(bubble)
    clip_actions = [a for a in actions if a.get("type") == "clipboard"]
    uri_actions = [a for a in actions if a.get("type") == "uri"]
    assert clip_actions == [
        {"type": "clipboard", "label": "Copy SL", "clipboardText": "158.00"},
        {"type": "clipboard", "label": "Copy TP", "clipboardText": "186.00"},
    ]
    assert uri_actions[0]["uri"] == "https://kairo.app/desk?symbol=NVDA"


@pytest.mark.parametrize(
    ("reason", "expected_color", "est_usd", "est_r"),
    [
        ("TP_HIT", "#10B981", 21.85, 2.45),
        ("SL_HIT", "#F43F5E", -9.25, -1.04),
        ("TIME_STOP_25TD", "#F59E0B", 4.10, 0.46),
    ],
)
def test_build_exit_trigger_flex_color_coding(
    reason: str,
    expected_color: str,
    est_usd: float,
    est_r: float,
) -> None:
    pos = {
        "id": "pos-exit-1",
        "symbol": "CAT",
        "actual_entry_price": 300.0,
        "stop_loss": 284.0,
        "target_price": 340.0,
        "time_stop_date": "2026-07-08",
    }
    decision = USDeskExitDecision(
        should_alert=True,
        exit_reason=reason,
        trigger_price=340.5 if reason == "TP_HIT" else 283.5,
        est_pnl_usd=est_usd,
        est_pnl_pct=11.88 if est_usd > 0 else -5.03,
        est_r=est_r,
    )
    msg = build_exit_trigger_flex(pos, decision, frontend_url="https://kairo.app")
    _assert_zero_emojis(msg)

    assert reason in msg["altText"]
    bubble = msg["contents"]
    pill_box = bubble["header"]["contents"][0]["contents"][0]
    assert pill_box["backgroundColor"] == expected_color
    assert reason in pill_box["contents"][0]["text"]

    actions = _collect_actions(bubble)
    assert {"type": "clipboard", "label": "Copy Ticker", "clipboardText": "CAT"} in actions
    assert any(
        a.get("type") == "uri"
        and a.get("uri") == "https://kairo.app/desk?symbol=CAT&action=close"
        for a in actions
    )


def test_build_position_closed_flex_win_and_loss() -> None:
    win_pos = {
        "id": "pos-win",
        "symbol": "MSFT",
        "actual_entry_price": 400.0,
        "actual_exit_price": 440.0,
        "entry_date": "2026-06-01",
        "actual_exit_date": "2026-06-15",
        "realized_pnl_usd": 18.12,
        "realized_pnl_pct": 9.85,
        "realized_r": 2.41,
        "dime_fee_usd": 0.28,
        "used_free_quota_leg": True,
        "close_reason": "TP_HIT",
    }
    win_msg = build_position_closed_flex(win_pos, frontend_url="https://kairo.app")
    _assert_zero_emojis(win_msg)
    assert win_msg["contents"]["header"]["contents"][0]["contents"][0]["backgroundColor"] == "#10B981"
    assert "POSITION CLOSED" in win_msg["altText"]
    assert "+$18.12" in win_msg["altText"]
    assert "TP_HIT" in win_msg["altText"]

    loss_pos = {
        **win_pos,
        "actual_exit_price": 384.0,
        "realized_pnl_usd": -7.80,
        "realized_pnl_pct": -4.24,
        "realized_r": -1.04,
        "close_reason": "SL_HIT",
    }
    loss_msg = build_position_closed_flex(loss_pos, frontend_url="https://kairo.app")
    _assert_zero_emojis(loss_msg)
    assert loss_msg["contents"]["header"]["contents"][0]["contents"][0]["backgroundColor"] == "#F43F5E"
    assert "-$7.80" in loss_msg["altText"]


def test_cash_regime_radar_only_blocks_buy_line_alert() -> None:
    called = False

    def _forbid(_req: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("BUY LINE alert MUST NEVER fire in CASH regime")

    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        line_channel_access_token="live-tok",
        line_target_user_id="U12345",
    )
    db = _FakeDB()
    for pick in (
        {"id": "p-1", "symbol": "NVDA", "radar_only": True, "execution_status": "BLOCKED_BY_GATE_2"},
        {"id": "p-2", "symbol": "AAPL", "desk_status": "CASH"},
    ):
        res = dispatch_pick_line_alert(
            pick,
            settings=cfg,
            db=db,
            transport=httpx.MockTransport(_forbid),
        )
        assert res["status"] == "skipped_cash_regime"

    assert called is False
    logs = db.tables.get("kairo_notification_logs", [])
    assert len(logs) == 2
    assert all(r["status"] == "skipped_cash_regime" for r in logs)


def test_confirm_exit_close_lifecycle_auto_dispatch_fail_open_and_dedupe() -> None:
    db = _FakeDB()
    cfg = Settings(
        _env_file=None,  # type: ignore[call-arg]
        line_channel_access_token="live-token",
        line_target_user_id="U9999",
    )
    pushed: list[dict[str, Any]] = []

    def _ok_line(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == LINE_PUSH_URL
        pushed.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={})

    def _err_line(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="LINE upstream outage")

    # 1. Confirm entry dispatches Entry Confirmed Receipt Flex + logs to kairo_notification_logs
    opened = confirm_us_desk_entry(
        db,
        symbol="NVDA",
        actual_entry_price=166.0,
        signal_close_price=165.0,
        atr14=4.0,
        entry_date=date(2026, 6, 1),
        settings=cfg,
        transport=httpx.MockTransport(_ok_line),
    )
    assert opened["line_delivery"]["status"] == "sent"
    assert len(pushed) == 1
    assert pushed[0]["messages"][0]["type"] == "flex"
    assert "ENTRY CONFIRMED" in pushed[0]["messages"][0]["altText"]

    # 2. Exit trigger dispatches Flex card + dedupes second invocation
    ex1 = check_us_desk_exits(
        db,
        settings=cfg,
        live_prices={"NVDA": 187.5},
        transport=httpx.MockTransport(_ok_line),
    )
    assert ex1["alerted"] == 1
    assert len(pushed) == 2
    assert pushed[1]["messages"][0]["type"] == "flex"
    assert "TP_HIT" in pushed[1]["messages"][0]["altText"]

    ex2 = check_us_desk_exits(
        db,
        settings=cfg,
        live_prices={"NVDA": 189.0},
        transport=httpx.MockTransport(_ok_line),
    )
    assert ex2["checked"] == 0
    assert ex2["alerted"] == 0
    assert len(pushed) == 2  # deduped, no spam

    # 3. Close position is fail-open even when LINE returns HTTP 500
    pos_id = str(opened["position"]["id"])
    closed = close_us_desk_position(
        db,
        position_id=pos_id,
        actual_exit_price=187.0,
        actual_exit_date=date(2026, 6, 15),
        used_free_quota_leg=True,
        settings=cfg,
        transport=httpx.MockTransport(_err_line),
    )
    assert closed["position"]["status"] == "CLOSED"
    assert closed["pnl"]["realized_pnl_usd"] > 0.0
    assert closed["line_delivery"]["status"] == "failed"

    # Audit logs recorded all 3 lifecycle events
    logs = db.tables.get("kairo_notification_logs", [])
    assert [r.get("event_type") for r in logs] == [
        "entry_confirmed",
        "exit_trigger",
        "position_closed",
    ]
    assert [r.get("status") for r in logs] == ["sent", "sent", "failed"]


def test_router_confirm_and_close_fail_open_on_line_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _FakeDB()
    monkeypatch.setattr(us_desk_router, "get_supabase_admin", lambda: db)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,  # type: ignore[call-arg]
        cron_secret="sec-120",
        line_channel_access_token="",
        line_target_user_id="",
    )
    try:
        client = TestClient(app)
        r_open = client.post(
            "/api/us-desk/positions/confirm-entry",
            headers={"X-Cron-Secret": "sec-120"},
            json={"symbol": "MSFT", "actual_entry_price": 420.0, "atr14": 8.0},
        )
        assert r_open.status_code == 200
        body_open = r_open.json()
        assert body_open["line_delivery"]["status"] == "dry_run"
        pos_id = body_open["position"]["id"]

        r_close = client.post(
            f"/api/us-desk/positions/{pos_id}/close",
            headers={"X-Cron-Secret": "sec-120"},
            json={"actual_exit_price": 460.0, "close_reason": "TP_HIT"},
        )
        assert r_close.status_code == 200
        assert r_close.json()["line_delivery"]["status"] == "dry_run"
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_migration_017_idempotent_and_zero_emoji() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    mig = repo_root / "supabase" / "migrations" / "017_kairo_v120_line_lifecycle_logs.sql"
    assert mig.exists()
    sql = mig.read_text(encoding="utf-8")
    assert EMOJI_PATTERN.findall(sql) == []
    assert "DROP NOT NULL" in sql
    assert "ADD COLUMN IF NOT EXISTS position_id" in sql
    assert "ADD COLUMN IF NOT EXISTS event_type" in sql
    assert "skipped_cash_regime" in sql
