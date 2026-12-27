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
    monkeypatch.setattr(bridge, "_load_dotenv_if_present", lambda: None)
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


def test_resolve_release_version_reads_main_py(monkeypatch):
    monkeypatch.delenv("KAIRO_RELEASE_VERSION", raising=False)
    assert bridge.resolve_release_version() == "v0.10.1"


def test_fail_fast_rejects_empty_supabase_snapshot_and_anon_jwt():
    import base64

    with pytest.raises(RuntimeError, match="FAIL-FAST"):
        bridge.validate_telemetry_snapshot(
            {"paper_events": [], "shadow_events": [], "memory_rows": [], "bot_runs": []}
        )

    # Explicit override allowed for bootstrap
    bridge.validate_telemetry_snapshot(
        {"paper_events": [], "shadow_events": [], "memory_rows": [], "bot_runs": []},
        allow_empty=True,
    )

    def _make_jwt(role: str) -> str:
        hdr = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
        pay = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
        return f"{hdr}.{pay}.sig"

    with pytest.raises(RuntimeError, match="role='anon'"):
        bridge._assert_not_anon_supabase_key(_make_jwt("anon"))

    bridge._assert_not_anon_supabase_key(_make_jwt("service_role"))
    bridge._assert_not_anon_supabase_key("sb_secret_opaque_key")


def test_sync_sheets_refuses_zero_overwrite_when_prior_history_nonzero():
    write_calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            write_calls.append((request.method, str(request.url)))
        if request.method == "GET" and "Overview_Daily" in str(request.url):
            prior_row = [
                "2026-12-18", "v0.8.1",
                0, 0, 0, 0, 0,
                26, 15, 0, 0, -12.34,
                6, 11, 1.48, 0.54, 2.24,
                26, 3, 0, "2026-12-18T12:00:00+00:00",
            ]
            return httpx.Response(
                200,
                json={"values": [bridge.OVERVIEW_DAILY_HEADERS, prior_row]},
            )
        return httpx.Response(200, json={})

    zero_payloads = bridge.build_telemetry_payloads(
        paper_events=[],
        shadow_events=[],
        memory_rows=[],
        bot_runs=[],
        now=FIXED_NOW,
    )
    with pytest.raises(RuntimeError, match="FAIL-FAST"):
        bridge.sync_sheets_telemetry(
            sheet_id="sheet-123",
            access_token="tok-abc",
            payloads=zero_payloads,
            transport=httpx.MockTransport(handler),
        )
    assert write_calls == []


def test_append_doc_sync_log_targets_section6_table_and_never_touches_section3():
    batch_updates: list[dict] = []
    get_calls = {"n": 0}

    def _build_doc(*, with_new_row: bool) -> dict:
        sec6_rows = [
            {"tableCells": [{"content": [{"startIndex": 9200}]}, {"content": [{"startIndex": 9210}]}, {"content": [{"startIndex": 9220}]}, {"content": [{"startIndex": 9230}]}]},
        ]
        if with_new_row:
            sec6_rows.append(
                {"tableCells": [{"content": [{"startIndex": 9300}]}, {"content": [{"startIndex": 9310}]}, {"content": [{"startIndex": 9320}]}, {"content": [{"startIndex": 9330}]}]}
            )
        return {
            "body": {
                "content": [
                    {
                        "startIndex": 1,
                        "endIndex": 50,
                        "paragraph": {
                            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                            "elements": [{"textRun": {"content": "See the Sync Log in Section 6 below.\n"}}],
                        },
                    },
                    {
                        "startIndex": 2949,
                        "endIndex": 2996,
                        "paragraph": {
                            "paragraphStyle": {"namedStyleType": "HEADING_1"},
                            "elements": [{"textRun": {"content": "Section 3: Production Stack & Resource Budgets\n"}}],
                        },
                    },
                    {
                        "startIndex": 2998,
                        "endIndex": 4790,
                        "table": {
                            "tableRows": [
                                {"tableCells": [{"content": [{"startIndex": 3000}]}, {"content": [{"startIndex": 3010}]}]}
                            ]
                        },
                    },
                    {
                        "startIndex": 8155,
                        "endIndex": 8220,
                        "paragraph": {
                            "paragraphStyle": {"namedStyleType": "HEADING_1"},
                            "elements": [{"textRun": {"content": "Section 6: Ken <-> Antigravity Shared Bridge Protocol (Sync Log)\n"}}],
                        },
                    },
                    {
                        "startIndex": 9168,
                        "endIndex": 9177,
                        "paragraph": {
                            "paragraphStyle": {"namedStyleType": "HEADING_2"},
                            "elements": [{"textRun": {"content": "Sync Log\n"}}],
                        },
                    },
                    {
                        "startIndex": 9182,
                        "endIndex": 11240,
                        "table": {"tableRows": sec6_rows},
                    },
                ]
            }
        }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            get_calls["n"] += 1
            return httpx.Response(200, json=_build_doc(with_new_row=get_calls["n"] >= 2))
        body = json.loads(request.content.decode("utf-8"))
        batch_updates.append(body)
        return httpx.Response(200, json={"replies": []})

    res = bridge.append_doc_sync_log(
        doc_id="doc-999",
        access_token="tok-abc",
        milestone="v0.8.2 Bridge Hardening",
        summary="Added fail-fast guards and Section 6 table targeting.",
        author="Antigravity (Local)",
        now=FIXED_NOW,
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "ok"
    assert res["mode"] == "table_row"
    assert res["table_start_index"] == 9182  # Strictly Section 6 table, NOT Section 3 (2998)
    assert len(batch_updates) == 2

    # First batchUpdate inserts a row below the last row of Section 6 table
    ins_row = batch_updates[0]["requests"][0]["insertTableRow"]
    assert ins_row["tableCellLocation"]["tableStartLocation"]["index"] == 9182
    assert ins_row["insertBelow"] is True

    # Second batchUpdate fills the 4 columns in descending index order (9330 -> 9320 -> 9310 -> 9300)
    text_reqs = batch_updates[1]["requests"]
    assert [r["insertText"]["location"]["index"] for r in text_reqs] == [9330, 9320, 9310, 9300]
    assert [r["insertText"]["text"] for r in text_reqs] == [
        "Added fail-fast guards and Section 6 table targeting.",
        "v0.8.2 Bridge Hardening",
        "Antigravity (Local)",
        "2026-04-20",
    ]


def test_append_doc_sync_log_aborts_cleanly_when_anchor_missing():
    batch_calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "body": {
                        "content": [
                            {
                                "startIndex": 1,
                                "endIndex": 40,
                                "paragraph": {
                                    "paragraphStyle": {"namedStyleType": "HEADING_1"},
                                    "elements": [{"textRun": {"content": "Section 3: Production Stack\n"}}],
                                },
                            }
                        ]
                    }
                },
            )
        batch_calls["n"] += 1
        return httpx.Response(200, json={})

    with pytest.raises(ValueError, match="Sync Log heading anchor not found"):
        bridge.append_doc_sync_log(
            doc_id="doc-999",
            access_token="tok-abc",
            milestone="v0.8.2",
            summary="Should abort.",
            now=FIXED_NOW,
            transport=httpx.MockTransport(handler),
        )
    assert batch_calls["n"] == 0


def test_update_doc_baseline_version_scopes_to_section_1_only():
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "body": {
                        "content": [
                            {
                                "startIndex": 1,
                                "endIndex": 40,
                                "paragraph": {
                                    "paragraphStyle": {"namedStyleType": "HEADING_1"},
                                    "elements": [{"startIndex": 1, "endIndex": 40, "textRun": {"content": "Section 1: Current Baseline\n"}}],
                                },
                            },
                            {
                                "startIndex": 40,
                                "endIndex": 80,
                                "paragraph": {
                                    "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                                    "elements": [{"startIndex": 40, "endIndex": 80, "textRun": {"content": "Active release: v0.9.1 (live)\n"}}],
                                },
                            },
                            {
                                "startIndex": 80,
                                "endIndex": 120,
                                "paragraph": {
                                    "paragraphStyle": {"namedStyleType": "HEADING_1"},
                                    "elements": [{"startIndex": 80, "endIndex": 120, "textRun": {"content": "Section 2: Architecture\n"}}],
                                },
                            },
                            {
                                "startIndex": 120,
                                "endIndex": 160,
                                "paragraph": {
                                    "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                                    "elements": [{"startIndex": 120, "endIndex": 160, "textRun": {"content": "Historical note v0.9.1 must stay.\n"}}],
                                },
                            },
                        ]
                    }
                },
            )
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={})

    res = bridge.update_doc_baseline_version(
        doc_id="doc-123",
        access_token="tok-xyz",
        release_version="v0.9.3",
        transport=httpx.MockTransport(handler),
    )
    assert res["updated_count"] == 1
    assert len(captured) == 1
    reqs = captured[0]["requests"]
    assert reqs[0]["deleteContentRange"]["range"] == {"startIndex": 56, "endIndex": 62}
    assert reqs[1]["insertText"] == {"location": {"index": 56}, "text": "v0.9.3"}


def test_pull_outbox_and_update_task_status():
    captured_updates: list[dict] = []

    sample_doc = {
        "body": {
            "content": [
                {
                    "startIndex": 1,
                    "endIndex": 30,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "HEADING_1"},
                        "elements": [{"startIndex": 1, "endIndex": 30, "textRun": {"content": "Section 6: Sync Log\n"}}],
                    },
                },
                {
                    "startIndex": 30,
                    "endIndex": 92,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "HEADING_1"},
                        "elements": [{"startIndex": 30, "endIndex": 92, "textRun": {"content": "Section 7: Ken -> Antigravity Outbox (Active Execution Queue)\n"}}],
                    },
                },
                {
                    "startIndex": 92,
                    "endIndex": 165,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "HEADING_2"},
                        "elements": [{"startIndex": 92, "endIndex": 165, "textRun": {"content": "Task OB-01 | Priority: P0 | Status: READY | Target: v0.9.5\n"}}],
                    },
                },
                {
                    "startIndex": 165,
                    "endIndex": 210,
                    "paragraph": {
                        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
                        "elements": [{"startIndex": 165, "endIndex": 210, "textRun": {"content": "Scope: Fix EMA90 and freeze SHADOW_CORE.\n"}}],
                    },
                },
            ]
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=sample_doc)
        captured_updates.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"replies": []})

    outbox_md = bridge.pull_doc_outbox(
        doc_id="doc-outbox",
        access_token="tok-abc",
        transport=httpx.MockTransport(handler),
    )
    assert "Section 7: Ken -> Antigravity Outbox" in outbox_md
    assert "Task OB-01 | Priority: P0 | Status: READY | Target: v0.9.5" in outbox_md
    assert "Section 6: Sync Log" not in outbox_md

    res = bridge.update_outbox_task_status(
        doc_id="doc-outbox",
        access_token="tok-abc",
        task_id="OB-01",
        new_status="IN_PROGRESS",
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "ok"
    assert res["previous_status"] == "READY"
    assert res["new_status"] == "IN_PROGRESS"
    assert res["changed"] is True
    assert len(captured_updates) == 1
    reqs = captured_updates[0]["requests"]
    assert reqs[0]["deleteContentRange"]["range"] == {"startIndex": 128, "endIndex": 133}
    assert reqs[1]["insertText"] == {"location": {"index": 128}, "text": "IN_PROGRESS"}


def test_cli_pull_outbox_prints_section_7(monkeypatch, capsys):
    monkeypatch.setattr(bridge, "_load_dotenv_if_present", lambda: None)
    monkeypatch.setenv("KEN_BRIDGE_DOC_ID", "doc-123")
    monkeypatch.setattr(bridge, "load_service_account_info", lambda: {"type": "service_account"})
    monkeypatch.setattr(bridge, "get_google_access_token", lambda sa: "tok-123")
    monkeypatch.setattr(bridge, "pull_doc_outbox", lambda **kw: "# Section 7\n## Task OB-01 | Status: READY")

    rc = bridge.main(["--pull-outbox"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Task OB-01 | Status: READY" in out


def _pb_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_tag_int(field_num: int, val: int) -> bytes:
    return _pb_varint((field_num << 3) | 0) + _pb_varint(val)


def _pb_tag_bytes(field_num: int, payload: bytes) -> bytes:
    return _pb_varint((field_num << 3) | 2) + _pb_varint(len(payload)) + payload


def _build_gen_metadata_pb(
    *,
    uncached: int,
    output: int,
    cache_write: int,
    cache_read: int,
    model: str,
    response_id: str,
    started_at_sec: int | None = None,
    step_idx: int | None = None,
    api_provider: int = 1,
) -> bytes:
    usage = (
        _pb_tag_int(2, uncached)
        + _pb_tag_int(3, output)
        + _pb_tag_int(4, cache_write)
        + _pb_tag_int(5, cache_read)
        + _pb_tag_int(6, api_provider)
        + _pb_tag_bytes(11, response_id.encode("utf-8"))
    )
    chat = _pb_tag_bytes(4, usage) + _pb_tag_bytes(21, model.encode("utf-8"))
    if started_at_sec is not None:
        stamp = _pb_tag_int(1, started_at_sec)
        csm = _pb_tag_bytes(4, stamp)
        chat += _pb_tag_bytes(9, csm)
    top = _pb_tag_bytes(1, chat)
    if step_idx is not None:
        top += _pb_tag_int(2, step_idx)
    return top


def test_collect_ide_usage_stats_parses_quota_and_sqlite_dedup(tmp_path):
    import os
    import sqlite3

    quota_file = tmp_path / "quota-history.json"
    quota_file.write_text(
        json.dumps(
            {
                "version": 1,
                "accounts": {
                    "acct_test": {
                        "pools": {
                            "Gemini Models": {
                                "5h": {"last": {"at": 1798384330, "pct": 820}},
                                "weekly": {"last": {"at": 1798384330, "pct": 858}},
                            },
                            "Claude and GPT models": {
                                "5h": {"last": {"at": 1798384330, "pct": 1000}},
                                "weekly": {"last": {"at": 1798384330, "pct": 945}},
                            },
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    now_dt = datetime(2026, 12, 27, 15, 0, 0, tzinfo=timezone.utc)
    today_sec = int(now_dt.timestamp())
    three_days_ago_sec = today_sec - 3 * 86400
    twenty_days_ago_sec = today_sec - 20 * 86400

    db1 = conv_dir / "conv_old.db"
    c1 = sqlite3.connect(db1)
    c1.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
    c1.execute("CREATE TABLE steps (idx INTEGER PRIMARY KEY, metadata BLOB)")
    # Older record dated via steps.metadata fallback
    step_meta = _pb_tag_bytes(1, _pb_tag_int(1, twenty_days_ago_sec))
    c1.execute("INSERT INTO steps (idx, metadata) VALUES (?, ?)", (1, step_meta))
    c1.execute(
        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
        (
            0,
            _build_gen_metadata_pb(
                uncached=1000,
                output=500,
                cache_write=0,
                cache_read=2500,
                model="Gemini 4 Neon",
                response_id="resp-dup",
                step_idx=1,
            ),
        ),
    )
    c1.execute(
        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
        (
            1,
            _build_gen_metadata_pb(
                uncached=200,
                output=300,
                cache_write=100,
                cache_read=400,
                model="Claude Opus",
                response_id="resp-old",
                started_at_sec=twenty_days_ago_sec,
            ),
        ),
    )
    c1.commit()
    c1.close()

    db2 = conv_dir / "conv_new.db"
    c2 = sqlite3.connect(db2)
    c2.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
    # Fuller duplicate of resp-dup (wins dedup: total 10000 > 4000)
    c2.execute(
        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
        (
            0,
            _build_gen_metadata_pb(
                uncached=2000,
                output=1000,
                cache_write=0,
                cache_read=7000,
                model="Gemini 4 Neon",
                response_id="resp-dup",
                started_at_sec=three_days_ago_sec,
            ),
        ),
    )
    c2.execute(
        "INSERT INTO gen_metadata (idx, data) VALUES (?, ?)",
        (
            1,
            _build_gen_metadata_pb(
                uncached=500,
                output=500,
                cache_write=0,
                cache_read=4000,
                model="Gemini 4 Helium",
                response_id="resp-today",
                started_at_sec=today_sec,
            ),
        ),
    )
    c2.commit()
    c2.close()
    os.utime(db1, (today_sec - 1000, today_sec - 1000))
    os.utime(db2, (today_sec, today_sec))

    stats = bridge.collect_ide_usage_stats(
        quota_path=quota_file,
        conversations_dir=conv_dir,
        now=now_dt,
    )
    assert stats is not None
    m = stats["metrics"]
    assert m["today_tokens"] == 5000
    assert m["week_tokens"] == 15000
    assert m["month_tokens"] == 16000
    assert m["all_time_tokens"] == 16000
    assert m["total_requests"] == 3
    assert m["gemini_5h_pct"] == 82.0
    assert m["gemini_weekly_pct"] == 85.8
    assert m["claude_5h_pct"] == 100.0
    assert m["claude_weekly_pct"] == 94.5
    assert m["latest_chat_tokens"] == 15000
    assert m["latest_chat_reqs"] == 2
    assert m["conversations_scanned"] == 2
    assert "Gemini 4 Neon (62.5%" in m["model_breakdown_summary"]
    assert len(stats["row"]) == len(bridge.IDE_USAGE_STATS_HEADERS)


def test_cli_ide_usage_skips_gracefully_when_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bridge, "_load_dotenv_if_present", lambda: None)
    monkeypatch.setenv("AGY_CAPSULE_QUOTA_PATH", str(tmp_path / "missing-quota.json"))
    monkeypatch.setenv("AGY_CAPSULE_CONVERSATIONS_DIR", str(tmp_path / "missing-convs"))
    rc = bridge.main(["--mode", "ide-usage"])
    assert rc == 0
    assert "skipped" in capsys.readouterr().out.lower()


def test_sync_sheets_ide_usage_creates_tab_writes_headers_and_appends():
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append((request.method, url))
        if request.method == "GET" and "fields=sheets.properties.title" in url:
            return httpx.Response(200, json={"sheets": [{"properties": {"title": "Overview_Daily"}}]})
        if request.method == "POST" and url.endswith(":batchUpdate"):
            return httpx.Response(200, json={"replies": [{}]})
        if request.method == "GET" and "IDE_Usage_Stats!A1:N1" in url:
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"updates": {"updatedRows": 1}})

    row = ["2026-12-27T15:00:00+00:00", 5000, 15000, 16000, 16000, 3, 82.0, 85.8, 100.0, 94.5, "Gemini 4 Neon (62.5%, 0.01M)", 15000, 2, 2]
    res = bridge.sync_sheets_ide_usage(
        sheet_id="sheet-123",
        access_token="tok-abc",
        usage_row=row,
        transport=httpx.MockTransport(handler),
    )
    assert res["status"] == "ok"
    assert res["tab"] == "IDE_Usage_Stats"
    assert res["created_tab"] is True
    assert any(m == "POST" and u.endswith(":batchUpdate") for m, u in calls)
    assert any(m == "PUT" and "IDE_Usage_Stats!A1:N1" in u for m, u in calls)
    assert any(m == "POST" and "IDE_Usage_Stats!A1:N1:append" in u for m, u in calls)


def test_cli_set_outbox_status_triggers_best_effort_ide_usage_hook(monkeypatch, capsys):
    monkeypatch.setattr(bridge, "_load_dotenv_if_present", lambda: None)
    monkeypatch.setenv("KEN_BRIDGE_DOC_ID", "doc-123")
    monkeypatch.setenv("KEN_BRIDGE_SHEET_ID", "sheet-123")
    monkeypatch.setattr(bridge, "load_service_account_info", lambda: {"type": "service_account"})
    monkeypatch.setattr(bridge, "get_google_access_token", lambda sa: "tok-123")
    monkeypatch.setattr(
        bridge,
        "update_outbox_task_status",
        lambda **kw: {"status": "ok", "task_id": "OB-03", "new_status": "DONE", "changed": True},
    )
    hook_called = {"n": 0}

    def _fake_hook(**kw):
        hook_called["n"] += 1
        return {"status": "ok", "tab": "IDE_Usage_Stats"}

    monkeypatch.setattr(bridge, "_try_best_effort_ide_usage_sync", _fake_hook)
    rc = bridge.main(["--set-outbox-status", "--task", "OB-03", "--status", "DONE"])
    assert rc == 0
    assert hook_called["n"] == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ide_usage_sync"]["tab"] == "IDE_Usage_Stats"
