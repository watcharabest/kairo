from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

import httpx
import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_ken_bridge as bridge  # noqa: E402


FIXED_NOW = datetime(2026, 4, 20, 12, 30, 0, tzinfo=timezone.utc)
REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_shadow_trade(
    *,
    trade_id: str,
    tier: str,
    sleeve_code: str,
    realized_pnl: float,
    realized_r: float,
    mfe_r: float = 1.0,
    mae_r: float = -0.3,
    created_at_open: str = "2026-04-19T10:00:00+00:00",
    created_at_close: str = "2026-04-20T08:00:00+00:00",
) -> list[dict]:
    ev_type = "CLOSE_TP" if realized_pnl > 0 else "CLOSE_SL"
    return [
        {
            "trade_id": trade_id,
            "tier": tier,
            "sleeve_code": sleeve_code,
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 1.0,
            "price": 100.0,
            "initial_stop_loss": 95.0,
            "created_at": created_at_open,
        },
        {
            "trade_id": trade_id,
            "tier": tier,
            "sleeve_code": sleeve_code,
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "event_type": ev_type,
            "side": "LONG",
            "quantity": 1.0,
            "price": 105.0 if realized_pnl > 0 else 95.0,
            "realized_pnl": realized_pnl,
            "realized_r": realized_r,
            "mfe_r": mfe_r,
            "mae_r": mae_r,
            "created_at": created_at_close,
        },
    ]


def test_build_telemetry_payloads_overview_sleeves_taxonomy_and_lessons():
    # OPERATOR: 1 open, 2 closed (1 LONG win, 1 SHORT loss with fallback realized_r)
    paper_events = [
        {
            "trade_id": "op-open-1",
            "strategy_name": "EMA_PULLBACK",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 10.0,
            "price": 50.0,
            "initial_stop_loss": 45.0,
            "created_at": "2026-04-20T01:00:00+00:00",
        },
        {
            "trade_id": "op-win-1",
            "strategy_name": "EMA_PULLBACK",
            "event_type": "OPEN",
            "side": "LONG",
            "quantity": 10.0,
            "price": 100.0,
            "initial_stop_loss": 90.0,
            "created_at": "2026-04-18T01:00:00+00:00",
        },
        {
            "trade_id": "op-win-1",
            "strategy_name": "EMA_PULLBACK",
            "event_type": "CLOSE_TP",
            "side": "LONG",
            "quantity": 10.0,
            "price": 120.0,
            "realized_pnl": 200.0,
            "created_at": "2026-04-19T01:00:00+00:00",
        },
        {
            "trade_id": "op-short-loss-1",
            "strategy_name": "EMA_PULLBACK_SHORT",
            "event_type": "OPEN",
            "side": "SHORT",
            "quantity": 2.0,
            "price": 100.0,
            "initial_stop_loss": 110.0,
            "created_at": "2026-04-18T02:00:00+00:00",
        },
        {
            "trade_id": "op-short-loss-1",
            "strategy_name": "EMA_PULLBACK_SHORT",
            "event_type": "CLOSE_SL",
            "side": "SHORT",
            "quantity": 2.0,
            "price": 110.0,
            "realized_pnl": -20.0,
            "created_at": "2026-04-19T02:00:00+00:00",
        },
    ]

    # SHADOW_CORE: 3 closed (< 10 => CALIBRATING)
    shadow_events: list[dict] = []
    for i in range(3):
        shadow_events.extend(
            _make_shadow_trade(
                trade_id=f"core-{i}",
                tier="SHADOW_CORE",
                sleeve_code="EMA_PULLBACK",
                realized_pnl=100.0,
                realized_r=1.0,
                mfe_r=1.4,
                mae_r=-0.2,
            )
        )

    # SHADOW_LAB:
    # - LAB_CRYPTO_MR_4H: 10 closed, avg_r = +0.50 => HEALTHY
    for i in range(10):
        shadow_events.extend(
            _make_shadow_trade(
                trade_id=f"lab-mr-{i}",
                tier="SHADOW_LAB",
                sleeve_code="LAB_CRYPTO_MR_4H",
                realized_pnl=50.0,
                realized_r=0.5,
                mfe_r=0.9,
                mae_r=-0.25,
            )
        )
    # - LAB_NEAR_MISS: 10 closed, avg_r = 0.0 => WATCH
    for i in range(10):
        win = i < 5
        shadow_events.extend(
            _make_shadow_trade(
                trade_id=f"lab-nm-{i}",
                tier="SHADOW_LAB",
                sleeve_code="LAB_NEAR_MISS",
                realized_pnl=50.0 if win else -50.0,
                realized_r=1.0 if win else -1.0,
                mfe_r=0.8,
                mae_r=-0.6,
            )
        )
    # - LAB_BEAR_BREAKDOWN: 10 closed, avg_r = -0.50 => DEGRADED
    for i in range(10):
        shadow_events.extend(
            _make_shadow_trade(
                trade_id=f"lab-bb-{i}",
                tier="SHADOW_LAB",
                sleeve_code="LAB_BEAR_BREAKDOWN",
                realized_pnl=-50.0,
                realized_r=-0.5,
                mfe_r=0.2,
                mae_r=-0.9,
            )
        )

    # 65 memory rows to verify Recent_Lessons 50-row cap + Failure_Taxonomy counts
    memory_rows: list[dict] = []
    for idx in range(65):
        cat = bridge.FAILURE_TAXONOMY_CATEGORIES[idx % len(bridge.FAILURE_TAXONOMY_CATEGORIES)]
        tier = "SHADOW_LAB" if idx % 2 == 0 else "SHADOW_CORE"
        memory_rows.append(
            {
                "created_at": f"2026-04-20T00:{idx // 60:02d}:{idx % 60:02d}+00:00",
                "ledger_tier": tier,
                "sleeve_code": "LAB_CRYPTO_MR_4H" if tier == "SHADOW_LAB" else "EMA_PULLBACK",
                "symbol": "ETHUSDT",
                "asset_class": "CRYPTO",
                "outcome": "WIN" if cat == "GOOD_EXECUTION" else "LOSS",
                "mistake_category": cat,
                "rule_source": "LLM_TIER1" if idx < 2 else "DETERMINISTIC",
                "pnl_r": 1.0 if cat == "GOOD_EXECUTION" else -0.5,
                "mfe_r": 1.2,
                "mae_r": -0.4,
                "lesson_summary": f"Lesson #{idx}",
            }
        )

    bot_runs = [
        {
            "started_at": "2026-04-20T04:00:00+00:00",
            "summary": {"investment_committee": {"evaluated": 3}},
        },
        {
            "started_at": "2026-04-19T04:00:00+00:00",
            "summary": {"investment_committee": {"evaluated": 5}},
        },
    ]

    payloads = bridge.build_telemetry_payloads(
        paper_events=paper_events,
        shadow_events=shadow_events,
        memory_rows=memory_rows,
        bot_runs=bot_runs,
        release_version="v0.8.0",
        now=FIXED_NOW,
    )

    # 1. Overview_Daily (21 columns)
    ov_headers = payloads["Overview_Daily"]["headers"]
    ov_row = payloads["Overview_Daily"]["row"]
    assert len(ov_headers) == 21
    assert len(ov_row) == 21
    ov_dict = dict(zip(ov_headers, ov_row))
    assert ov_dict["date_utc"] == "2026-04-20"
    assert ov_dict["release_version"] == "v0.8.0"
    assert ov_dict["operator_open"] == 1
    assert ov_dict["operator_closed"] == 2
    assert ov_dict["operator_win_rate"] == 0.5
    assert ov_dict["operator_pf"] == 10.0  # 200 / 20
    # op-win-1 R = 200 / ((100-90)*10) = +2.0; op-short-loss-1 R = -20 / ((110-100)*2) = -1.0
    assert ov_dict["operator_net_r"] == 1.0
    assert ov_dict["shadow_core_closed"] == 3
    assert ov_dict["shadow_lab_closed"] == 30
    assert ov_dict["memory_lessons_total"] == 65
    assert ov_dict["tier2_llm_calls_today"] == 3
    assert ov_dict["tier1_llm_calls_today"] == 8  # 2*3 + 2 LLM_TIER1 memory rows

    # 2. Sleeve_Performance health badges
    sleeve_headers = payloads["Sleeve_Performance"]["headers"]
    sleeve_by_key = {
        (row[0], row[1]): dict(zip(sleeve_headers, row))
        for row in payloads["Sleeve_Performance"]["rows"]
    }
    assert sleeve_by_key[("SHADOW_CORE", "EMA_PULLBACK")]["health_status"] == "CALIBRATING"
    assert sleeve_by_key[("SHADOW_LAB", "LAB_CRYPTO_MR_4H")]["health_status"] == "HEALTHY"
    assert sleeve_by_key[("SHADOW_LAB", "LAB_NEAR_MISS")]["health_status"] == "WATCH"
    assert sleeve_by_key[("SHADOW_LAB", "LAB_BEAR_BREAKDOWN")]["health_status"] == "DEGRADED"
    assert sleeve_by_key[("SHADOW_LAB", "LAB_CRYPTO_MR_4H")]["avg_mfe_r"] == 0.9
    assert sleeve_by_key[("SHADOW_LAB", "LAB_CRYPTO_MR_4H")]["avg_mae_r"] == -0.25

    # 3. Failure_Taxonomy always has all 9 canonical categories
    tax_rows = payloads["Failure_Taxonomy"]["rows"]
    assert len(tax_rows) == 9
    assert [r[0] for r in tax_rows] == list(bridge.FAILURE_TAXONOMY_CATEGORIES)
    assert sum(r[1] for r in tax_rows) == 65

    # 4. Recent_Lessons capped at 50 newest rows
    recent_rows = payloads["Recent_Lessons"]["rows"]
    assert len(recent_rows) == 50
    assert recent_rows[0][-1] == "Lesson #64"


def test_sync_sheets_telemetry_upserts_existing_row_and_replaces_tables():
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "GET" and "Overview_Daily" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "values": [
                        bridge.OVERVIEW_DAILY_HEADERS,
                        ["2026-04-20", "v0.8.0"],
                    ]
                },
            )
        return httpx.Response(200, json={"updatedCells": 1})

    payloads = bridge.build_telemetry_payloads(
        paper_events=[],
        shadow_events=[],
        memory_rows=[],
        bot_runs=[],
        now=FIXED_NOW,
    )
    res = bridge.sync_sheets_telemetry(
        sheet_id="sheet-123",
        access_token="tok-abc",
        payloads=payloads,
        transport=httpx.MockTransport(handler),
    )

    assert res["status"] == "ok"
    assert res["overview_action"] == "updated_row_2"
    assert any(
        m == "PUT" and "Overview_Daily!A2:U2" in url for m, url in calls
    )
    assert any(
        m == "POST" and "Sleeve_Performance!A2:M:clear" in url for m, url in calls
    )
    assert any(
        m == "POST" and "Failure_Taxonomy!A2:I:clear" in url for m, url in calls
    )
    assert any(
        m == "POST" and "Recent_Lessons!A2:K:clear" in url for m, url in calls
    )


def test_sync_sheets_telemetry_appends_when_date_missing():
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.method == "GET" and "Overview_Daily" in str(request.url):
            return httpx.Response(
                200,
                json={"values": [bridge.OVERVIEW_DAILY_HEADERS, ["2026-04-19", "v0.8.0"]]},
            )
        return httpx.Response(200, json={"updates": {"updatedRows": 1}})

    payloads = bridge.build_telemetry_payloads(
        paper_events=[],
        shadow_events=[],
        memory_rows=[],
        bot_runs=[],
        now=FIXED_NOW,
    )
    res = bridge.sync_sheets_telemetry(
        sheet_id="sheet-123",
        access_token="tok-abc",
        payloads=payloads,
        transport=httpx.MockTransport(handler),
    )
    assert res["overview_action"] == "appended_row"
    assert any(
        m == "POST" and "Overview_Daily!A1:U1:append" in url for m, url in calls
    )


def test_append_doc_sync_log_inserts_after_sync_log_heading():
    captured_body: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "body": {
                        "content": [
                            {
                                "endIndex": 15,
                                "paragraph": {
                                    "elements": [{"textRun": {"content": "Kairo Baseline\n"}}]
                                },
                            },
                            {
                                "endIndex": 25,
                                "paragraph": {
                                    "elements": [{"textRun": {"content": "Sync Log\n"}}]
                                },
                            },
                            {"endIndex": 40, "paragraph": {"elements": []}},
                        ]
                    }
                },
            )
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"replies": []})

    res = bridge.append_doc_sync_log(
        doc_id="doc-999",
        access_token="tok-abc",
        milestone="v0.8.0",
        summary="Deployed Shadow Lab & Mistake Forensics",
        now=FIXED_NOW,
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "ok"
    assert res["insert_index"] == 25
    req = captured_body["requests"][0]["insertText"]
    assert req["location"]["index"] == 25
    assert "v0.8.0: Deployed Shadow Lab & Mistake Forensics" in req["text"]


def test_cli_dry_run_and_skip_if_unconfigured(monkeypatch, capsys):
    # 1. doc-log --dry-run
    rc = bridge.main(
        ["--mode", "doc-log", "--milestone", "v0.8.0", "--summary", "Dry test", "--dry-run"]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dry_run"] is True
    assert "v0.8.0: Dry test" in out["entry"]

    # 2. telemetry --dry-run with mocked Supabase snapshot
    monkeypatch.setattr(
        bridge,
        "fetch_supabase_snapshot",
        lambda: {
            "paper_events": [],
            "shadow_events": [],
            "memory_rows": [],
            "bot_runs": [],
        },
    )
    rc2 = bridge.main(["--mode", "telemetry", "--dry-run"])
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["dry_run"] is True
    assert len(out2["payloads"]["Failure_Taxonomy"]["rows"]) == 9

    # 3. telemetry --skip-if-unconfigured returns 0 when secrets absent
    monkeypatch.delenv("KEN_BRIDGE_SHEET_ID", raising=False)
    monkeypatch.delenv("KEN_BRIDGE_SA_JSON_B64", raising=False)
    monkeypatch.delenv("KEN_BRIDGE_SA_JSON_PATH", raising=False)
    rc3 = bridge.main(["--mode", "telemetry", "--skip-if-unconfigured"])
    assert rc3 == 0


def test_bridge_security_and_hygiene():
    script_text = (REPO_ROOT / "backend" / "scripts" / "sync_ken_bridge.py").read_text(
        encoding="utf-8"
    )
    workflow_text = (
        REPO_ROOT / ".github" / "workflows" / "kairo-ken-bridge.yml"
    ).read_text(encoding="utf-8")
    gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")

    # Zero Railway URLs or wakeups
    assert "railway.app" not in script_text.lower()
    assert "railway.app" not in workflow_text.lower()
    assert "sniper-preflight" not in script_text.lower()

    # Zero emojis
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    assert not emoji_re.search(script_text)
    assert not emoji_re.search(workflow_text)

    # .gitignore protects Service Account JSON keys
    assert "*service-account*.json" in gitignore_text
    assert "*.sa.json" in gitignore_text


def test_load_service_account_info_unpadded_quoted_and_raw_json(monkeypatch):
    import base64

    sa_payload = {"type": "service_account", "client_email": "kairo@example.iam.gserviceaccount.com"}
    raw_json = json.dumps(sa_payload)
    b64_padded = base64.b64encode(raw_json.encode("utf-8")).decode("ascii")
    b64_unpadded = b64_padded.rstrip("=")

    monkeypatch.delenv("KEN_BRIDGE_SA_JSON_PATH", raising=False)

    # 1. Unpadded Base64
    monkeypatch.setenv("KEN_BRIDGE_SA_JSON_B64", b64_unpadded)
    assert bridge.load_service_account_info() == sa_payload

    # 2. Quoted + whitespace/newline wrapped Base64
    wrapped = f'  "{b64_unpadded[:12]}\n  {b64_unpadded[12:]}"  '
    monkeypatch.setenv("KEN_BRIDGE_SA_JSON_B64", wrapped)
    assert bridge.load_service_account_info() == sa_payload

    # 3. Raw JSON fallback
    monkeypatch.setenv("KEN_BRIDGE_SA_JSON_B64", f"  {raw_json}  ")
    assert bridge.load_service_account_info() == sa_payload


def test_breakeven_exits_do_not_skew_win_rate_or_pf():
    events = [
        {
            "trade_id": "be-1",
            "tier": "SHADOW_CORE",
            "sleeve_code": "EMA_PULLBACK_SHORT",
            "symbol": "SOLUSDT",
            "asset_class": "CRYPTO",
            "event_type": "OPEN",
            "side": "SHORT",
            "quantity": 1.0,
            "price": 100.0,
            "initial_stop_loss": 105.0,
            "created_at": "2026-04-19T10:00:00+00:00",
        },
        {
            "trade_id": "be-1",
            "tier": "SHADOW_CORE",
            "sleeve_code": "EMA_PULLBACK_SHORT",
            "symbol": "SOLUSDT",
            "asset_class": "CRYPTO",
            "event_type": "CLOSE_SL",
            "side": "SHORT",
            "quantity": 1.0,
            "price": 99.98,
            "breakeven_armed": True,
            "realized_pnl": 0.20,
            "realized_r": 0.0044,
            "mfe_r": 1.096,
            "mae_r": 0.0,
            "created_at": "2026-04-20T08:00:00+00:00",
        },
        *_make_shadow_trade(
            trade_id="loss-1",
            tier="SHADOW_CORE",
            sleeve_code="EMA_PULLBACK_SHORT",
            realized_pnl=-50.0,
            realized_r=-1.0,
        ),
    ]
    payloads = bridge.build_telemetry_payloads(
        paper_events=[],
        shadow_events=events,
        memory_rows=[],
        bot_runs=[],
        now=FIXED_NOW,
    )
    ov = dict(zip(payloads["Overview_Daily"]["headers"], payloads["Overview_Daily"]["row"]))
    assert ov["shadow_core_closed"] == 2
    assert ov["shadow_core_win_rate"] == 0.0
    assert ov["shadow_core_pf"] == 0.0
