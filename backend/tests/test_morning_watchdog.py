from __future__ import annotations

import ast
from datetime import date, datetime, timezone
import io
import json
from pathlib import Path
import re
import sys
from typing import Any
import urllib.error
import urllib.parse

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import morning_watchdog as wd  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "backend" / "scripts" / "morning_watchdog.py"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "kairo-morning-watchdog.yml"
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")

# Thu 2026-12-24 01:00:00 UTC = Thu 2026-12-24 08:00:00 BKK (target US session: Wed 2026-12-23)
REGULAR_THU_UTC = datetime(2026, 12, 24, 1, 0, 0, tzinfo=timezone.utc)


class _FakeHTTPResponse:
    def __init__(self, payload: Any, status: int = 200) -> None:
        self.status = status
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        self._buf = io.BytesIO(raw.encode("utf-8"))

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self) -> "_FakeHTTPResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_mock_urlopen(
    table_responses: dict[str, list[dict[str, Any]]],
    *,
    line_status: int = 200,
    line_raise: Exception | None = None,
    recorded_requests: list[dict[str, Any]] | None = None,
):
    """Build a fake `urllib.request.urlopen` honoring PostgREST offset/limit pagination."""

    def _fake_urlopen(req: Any, timeout: float = 10.0) -> _FakeHTTPResponse:
        url = req.full_url
        method = req.get_method()
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        body = req.data.decode("utf-8") if req.data else None

        if recorded_requests is not None:
            recorded_requests.append(
                {
                    "method": method,
                    "url": url,
                    "path": parsed.path,
                    "query": query,
                    "body": body,
                }
            )

        if url == wd.LINE_PUSH_URL:
            assert method == "POST"
            if line_raise is not None:
                raise line_raise
            return _FakeHTTPResponse({"sentMessages": []}, status=line_status)

        assert method == "GET", f"Supabase requests must be strictly GET, got {method}"
        table = parsed.path.rsplit("/", 1)[-1]
        rows = list(table_responses.get(table, []))

        if "offset" in query or "limit" in query:
            offset = int(query.get("offset", ["0"])[0])
            limit = int(query.get("limit", [str(len(rows) or 1000)])[0])
            rows = rows[offset : offset + limit]

        return _FakeHTTPResponse(rows, status=200)

    return _fake_urlopen


def _green_table_fixtures() -> dict[str, list[dict[str, Any]]]:
    return {
        "kairo_bot_runs": [
            {
                "id": "run-us-001",
                "market": "US",
                "status": "completed",
                "summary": {
                    "fetch_errors": 0,
                    "funnel": {"scanned": 40, "candidates": 3},
                    "investment_committee": {"evaluated": 4},
                    "us_desk": {"persisted": True, "desk_status": "ACTIVE"},
                },
                "started_at": "2026-12-23T14:47:00+00:00",
                "finished_at": "2026-12-23T14:49:10+00:00",
            }
        ],
        "kairo_us_desk_scans": [
            {
                "id": "scan-001",
                "scan_date": "2026-12-23",
                "desk_status": "ACTIVE",
                "cash_gate_reason": "SPY trend confirmed",
                "spy_close": 605.0,
                "spy_ema20": 600.0,
                "spy_ema30": 595.0,
                "spy_ema90": 580.0,
                "spy_roc20": 0.032,
                "macro_regime_score": 82.0,
                "candidates_count": 3,
                "created_at": "2026-12-23T14:49:00+00:00",
            }
        ],
        "kairo_us_desk_positions": [
            {
                "id": "pos-001",
                "symbol": "NVDA",
                "status": "OPEN",
                "entry_date": "2026-12-18",
                "time_stop_date": "2027-01-26",
                "time_stop_trading_days": 25,
                "actual_entry_price": 135.0,
                "stop_loss": 128.0,
                "target_price": 150.0,
                "exit_signal_reason": None,
                "exit_signal_at": None,
                "exit_alert_sent_at": None,
                "exit_alert_status": None,
                "exit_alert_error": None,
                "opened_at": "2026-12-18T15:00:00+00:00",
            }
        ],
        "kairo_shadow_ledger": [
            {
                "trade_id": "t-core-1",
                "tier": "SHADOW_CORE",
                "sleeve_code": "S1_CORE",
                "symbol": "AAPL",
                "asset_class": "US",
                "event_type": "OPEN",
                "side": "LONG",
                "price": 240.0,
                "stop_loss": 230.0,
                "target_price": 260.0,
                "breakeven_armed": False,
                "created_at": "2026-12-22T15:00:00+00:00",
            },
            {
                "trade_id": "t-lab-1",
                "tier": "SHADOW_LAB",
                "sleeve_code": "L1_LAB",
                "symbol": "MSFT",
                "asset_class": "US",
                "event_type": "OPEN",
                "side": "LONG",
                "price": 430.0,
                "stop_loss": 415.0,
                "target_price": 455.0,
                "breakeven_armed": False,
                "created_at": "2026-12-22T15:00:00+00:00",
            },
        ],
        "kairo_risk_state": [
            {
                "id": 1,
                "kill_switch_active": False,
                "kill_switch_reason": None,
                "triggered_at": None,
                "updated_at": "2026-12-23T14:49:00+00:00",
            }
        ],
        "kairo_agent_memory": [
            {
                "id": "mem-1",
                "created_at": "2026-12-24T00:15:00+00:00",
                "ledger_tier": "SHADOW_CORE",
                "sleeve_code": "S1_CORE",
                "symbol": "AAPL",
                "rule_source": "LLM_TIER1",
                "model_used": "gemini-3.5-flash-lite",
            },
            {
                "id": "mem-2",
                "created_at": "2026-12-24T00:20:00+00:00",
                "ledger_tier": "SHADOW_LAB",
                "sleeve_code": "L1_LAB",
                "symbol": "MSFT",
                "rule_source": "DETERMINISTIC",
                "model_used": None,
            },
        ],
        "kairo_bot_logs": [
            {
                "id": 101,
                "run_id": "run-us-001",
                "level": "INFO",
                "stage": "us_desk_scan",
                "message": "US Desk scan complete",
                "meta": {"sleeve_code": "US_DESK_U1_US_TREND_CONT", "llm_calls": 0},
                "created_at": "2026-12-23T14:49:00+00:00",
            }
        ],
    }


def test_holiday_and_weekend_skip_logic() -> None:
    # Monday morning BKK -> target_us_date is Sunday (weekend skip)
    mon_bkk = datetime(2026, 12, 28, 1, 0, 0, tzinfo=timezone.utc)
    target, expected, reason = wd.expected_us_scan_session(mon_bkk)
    assert target == date(2026, 12, 27)
    assert expected is False
    assert reason is not None and "weekend" in reason

    # Saturday morning after Christmas 2026 (Fri 2026-12-25 observed NYSE holiday)
    sat_after_xmas = datetime(2026, 12, 26, 1, 0, 0, tzinfo=timezone.utc)
    target, expected, reason = wd.expected_us_scan_session(sat_after_xmas)
    assert target == date(2026, 12, 25)
    assert expected is False
    assert reason is not None and "NYSE holiday" in reason

    # Observed holidays across 2026-2028
    assert not wd.is_nyse_trading_day(date(2026, 4, 3))
    assert not wd.is_nyse_trading_day(date(2027, 7, 5))
    assert not wd.is_nyse_trading_day(date(2028, 11, 23))

    # Full scan check skips cleanly with 0 US runs on a holiday
    chk = wd.evaluate_scans_check([], sat_after_xmas)
    assert chk.status == "SKIPPED"
    assert chk.pointers == []


def test_full_green_path_silent_line_and_step_summary(tmp_path: Path) -> None:
    summary_file = tmp_path / "step_summary.md"
    recorded: list[dict[str, Any]] = []
    opener = _make_mock_urlopen(_green_table_fixtures(), recorded_requests=recorded)

    env = {
        "SUPABASE_URL": "https://example.supabase.co/",
        "SUPABASE_SERVICE_ROLE_KEY": "sb-service-secret",
        "LINE_CHANNEL_ACCESS_TOKEN": "line-token-secret",
        "LINE_TARGET_USER_ID": "U1234567890",
        "GITHUB_STEP_SUMMARY": str(summary_file),
    }

    rc = wd.main([], env=env, now_utc=REGULAR_THU_UTC, urlopen_fn=opener)
    assert rc == 0

    # Strictly read-only GETs; LINE must NOT be called when ALL GREEN
    assert all(r["method"] == "GET" for r in recorded)
    assert not any(r["url"] == wd.LINE_PUSH_URL for r in recorded)

    md = summary_file.read_text(encoding="utf-8")
    assert "ALL GREEN" in md
    assert "NVDA OPEN (3/25td)" in md
    assert "SPY Close vs EMA20=+5.00 (+0.83%)" in md
    assert not EMOJI_RE.search(md)


def test_shadow_ledger_pagination_and_profitable_zombie_skip() -> None:
    # Build 1,005 closed trades + 1 old profitable open trade + 1 old price-unavailable trade
    rows: list[dict[str, Any]] = []
    for i in range(1005):
        tid = f"closed-{i}"
        rows.append(
            {
                "trade_id": tid,
                "tier": "SHADOW_LAB",
                "sleeve_code": "L1",
                "symbol": "AMD",
                "asset_class": "US",
                "event_type": "OPEN",
                "side": "LONG",
                "price": 100.0,
                "created_at": "2026-12-01T15:00:00+00:00",
            }
        )
        rows.append(
            {
                "trade_id": tid,
                "tier": "SHADOW_LAB",
                "sleeve_code": "L1",
                "symbol": "AMD",
                "asset_class": "US",
                "event_type": "CLOSE_TP",
                "side": "LONG",
                "price": 110.0,
                "created_at": "2026-12-02T15:00:00+00:00",
            }
        )

    # Opened Dec 10 (> 168h + >=2 NYSE sessions by Dec 24), in profit -> NOT Zombie
    rows.append(
        {
            "trade_id": "open-profit",
            "tier": "SHADOW_CORE",
            "sleeve_code": "S1",
            "symbol": "META",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "price": 500.0,
            "breakeven_armed": True,
            "created_at": "2026-12-10T15:00:00+00:00",
        }
    )
    # Opened Dec 10, price unavailable -> watch item, NOT ACTION REQUIRED
    rows.append(
        {
            "trade_id": "open-noprice",
            "tier": "SHADOW_CORE",
            "sleeve_code": "S1",
            "symbol": "ORCL",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "price": 170.0,
            "breakeven_armed": False,
            "created_at": "2026-12-10T15:00:00+00:00",
        }
    )

    fixtures = _green_table_fixtures()
    fixtures["kairo_shadow_ledger"] = rows
    fixtures["kairo_trade_picks"] = [
        {
            "symbol": "META",
            "last_watched_price": 525.0,
            "last_watched_at": "2026-12-23T19:00:00+00:00",
            "created_at": "2026-12-23T15:00:00+00:00",
        }
    ]

    recorded: list[dict[str, Any]] = []
    client = wd.SupabaseReadOnlyClient(
        "https://example.supabase.co",
        "key",
        urlopen_fn=_make_mock_urlopen(fixtures, recorded_requests=recorded),
    )
    report = wd.run_watchdog(client, now_utc=REGULAR_THU_UTC)
    assert report.verdict == "ALL GREEN"

    # Confirm pagination requested multiple pages of kairo_shadow_ledger
    shadow_offsets = [
        int(r["query"]["offset"][0])
        for r in recorded
        if r["path"].endswith("/kairo_shadow_ledger")
    ]
    assert shadow_offsets == [0, 1000, 2000]
    shadow_chk = report.checks[2]
    assert "zombies=0" in shadow_chk.summary
    assert "profitable_over_168h=1" in shadow_chk.summary
    assert "ORCL" in shadow_chk.summary


def test_action_required_triggers_line_alert_and_all_four_failure_modes(
    tmp_path: Path,
) -> None:
    fixtures = _green_table_fixtures()
    # 1. Scan failure: fetch_errors = 2, funnel missing
    fixtures["kairo_bot_runs"][0]["summary"]["fetch_errors"] = 2
    fixtures["kairo_bot_runs"][0]["summary"].pop("funnel")
    # 2. US Desk: 2 active positions + stuck exit alert
    fixtures["kairo_us_desk_positions"].append(
        {
            "id": "pos-002",
            "symbol": "PLTR",
            "status": "EXIT_SIGNALED",
            "entry_date": "2026-12-16",
            "time_stop_trading_days": 25,
            "exit_signal_at": "2026-12-23T15:00:00+00:00",
            "exit_alert_sent_at": None,
            "exit_alert_status": "failed",
            "exit_alert_error": "LINE timeout",
        }
    )
    # 3. Shadow Ledger: 9 SHADOW_LAB open + 1 confirmed unprofitable zombie
    fixtures["kairo_shadow_ledger"] = [
        {
            "trade_id": f"lab-{i}",
            "tier": "SHADOW_LAB",
            "sleeve_code": "L1",
            "symbol": f"SYM{i}",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "price": 100.0,
            "breakeven_armed": False,
            "created_at": "2026-12-22T15:00:00+00:00",
        }
        for i in range(9)
    ] + [
        {
            "trade_id": "zombie-1",
            "tier": "SHADOW_CORE",
            "sleeve_code": "S1",
            "symbol": "TSLA",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "LONG",
            "price": 300.0,
            "breakeven_armed": False,
            "created_at": "2026-12-10T15:00:00+00:00",
        }
    ]
    fixtures["kairo_trade_picks"] = [
        {
            "symbol": "TSLA",
            "last_watched_price": 285.0,
            "last_watched_at": "2026-12-23T20:00:00+00:00",
            "created_at": "2026-12-23T15:00:00+00:00",
        }
    ]
    # 4. Risk state kill switch + SHADOW_LAB & US_DESK LLM leaks + Tier-2 quota exceeded
    fixtures["kairo_risk_state"][0]["kill_switch_active"] = True
    fixtures["kairo_risk_state"][0]["kill_switch_reason"] = "max_drawdown"
    fixtures["kairo_bot_runs"][0]["started_at"] = "2026-12-24T00:30:00+00:00"
    fixtures["kairo_bot_runs"][0]["summary"]["investment_committee"] = {"evaluated": 60}
    fixtures["kairo_agent_memory"].extend(
        [
            {
                "id": "leak-lab",
                "created_at": "2026-12-24T00:25:00+00:00",
                "ledger_tier": "SHADOW_LAB",
                "sleeve_code": "L1",
                "symbol": "SYM1",
                "rule_source": "LLM_TIER1",
                "model_used": "gemini-3.5-flash-lite",
            },
            {
                "id": "leak-desk",
                "created_at": "2026-12-24T00:26:00+00:00",
                "ledger_tier": "OPERATOR",
                "sleeve_code": "US_DESK_U1_US_TREND_CONT",
                "symbol": "NVDA",
                "rule_source": "DETERMINISTIC",
                "model_used": "gemini-3.5-flash-lite",
            },
        ]
    )

    summary_file = tmp_path / "summary_fail.md"
    recorded: list[dict[str, Any]] = []
    opener = _make_mock_urlopen(fixtures, recorded_requests=recorded)

    env = {
        "SUPABASE_URL": "https://example.supabase.co",
        "SUPABASE_ANON_KEY": "sb-anon-secret",
        "LINE_CHANNEL_ACCESS_TOKEN": "line-token-secret",
        "LINE_TARGET_USER_ID": "U1234567890",
        "GITHUB_STEP_SUMMARY": str(summary_file),
    }

    rc = wd.main([], env=env, now_utc=REGULAR_THU_UTC, urlopen_fn=opener)
    assert rc == 1

    # LINE alert MUST be sent once when ACTION REQUIRED
    line_calls = [r for r in recorded if r["url"] == wd.LINE_PUSH_URL]
    assert len(line_calls) == 1
    payload = json.loads(line_calls[0]["body"])
    assert payload["to"] == "U1234567890"
    alert_text = payload["messages"][0]["text"]
    assert "ACTION REQUIRED" in alert_text
    assert not EMOJI_RE.search(alert_text)

    md = summary_file.read_text(encoding="utf-8")
    assert "ACTION REQUIRED" in md
    assert "TSLA" in md
    assert "PLTR" in md
    assert "max_drawdown" in md
    assert not EMOJI_RE.search(md)


def test_line_alert_fail_open_when_unset_or_network_error(tmp_path: Path) -> None:
    fixtures = _green_table_fixtures()
    fixtures["kairo_risk_state"][0]["kill_switch_active"] = True
    summary_file = tmp_path / "summary_fail_open.md"

    # Case 1: LINE secrets unset -> fail-open (still writes summary & returns 1 cleanly)
    recorded_unset: list[dict[str, Any]] = []
    rc1 = wd.main(
        [],
        env={
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_ANON_KEY": "sb-anon-secret",
            "GITHUB_STEP_SUMMARY": str(summary_file),
        },
        now_utc=REGULAR_THU_UTC,
        urlopen_fn=_make_mock_urlopen(fixtures, recorded_requests=recorded_unset),
    )
    assert rc1 == 1
    assert not any(r["url"] == wd.LINE_PUSH_URL for r in recorded_unset)
    assert "ACTION REQUIRED" in summary_file.read_text(encoding="utf-8")

    # Case 2: LINE API throws network error -> fail-open (no unhandled exception)
    rc2 = wd.main(
        [],
        env={
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_ANON_KEY": "sb-anon-secret",
            "LINE_CHANNEL_ACCESS_TOKEN": "line-token-secret",
            "LINE_TARGET_USER_ID": "U1234567890",
        },
        now_utc=REGULAR_THU_UTC,
        urlopen_fn=_make_mock_urlopen(
            fixtures,
            line_raise=urllib.error.URLError("line down"),
        ),
    )
    assert rc2 == 1


def test_fail_fast_missing_env_or_http_error(capsys: pytest.CaptureFixture[str]) -> None:
    # Missing env vars
    rc = wd.main([], env={}, now_utc=REGULAR_THU_UTC)
    assert rc == 1
    out = capsys.readouterr().out
    assert "ACTION REQUIRED" in out
    assert "SUPABASE_URL" in out

    # HTTP 401 from Supabase
    def _raise_401(req: Any, timeout: float = 10.0) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 401, "Unauthorized", {}, io.BytesIO(b"Invalid API key")
        )

    rc_401 = wd.main(
        ["--no-line-alert"],
        env={
            "SUPABASE_URL": "https://example.supabase.co",
            "SUPABASE_ANON_KEY": "super-secret-value-must-not-leak",
        },
        now_utc=REGULAR_THU_UTC,
        urlopen_fn=_raise_401,
    )
    assert rc_401 == 1
    out_401 = capsys.readouterr().out
    assert "ACTION REQUIRED" in out_401
    assert "HTTP 401" in out_401
    assert "super-secret-value-must-not-leak" not in out_401


def test_guardrails_stdlib_only_zero_emojis_zero_railway_and_workflow_contract() -> None:
    script_text = SCRIPT_PATH.read_text(encoding="utf-8")
    workflow_text = WORKFLOW_PATH.read_text(encoding="utf-8")

    # Zero emojis
    assert not EMOJI_RE.search(script_text)
    assert not EMOJI_RE.search(workflow_text)

    # Pure Python stdlib imports only
    tree = ast.parse(script_text)
    stdlib = sys.stdlib_module_names
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                assert root_mod in stdlib, f"Non-stdlib import detected: {root_mod}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            root_mod = node.module.split(".")[0]
            assert root_mod in stdlib, f"Non-stdlib import detected: {root_mod}"

    # Zero Railway wakeups or backend calls
    for forbidden in ("KAIRO_API_URL", "/api/cron", "/jobs/watch-approved", "railway.app"):
        assert forbidden not in script_text
        assert forbidden not in workflow_text

    # Workflow schedule & manual dispatch contract
    assert 'cron: "0 1 * * 1-5"' in workflow_text
    assert "workflow_dispatch:" in workflow_text
    assert "python3 backend/scripts/morning_watchdog.py" in workflow_text
    assert "pip install" not in workflow_text
