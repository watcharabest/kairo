from __future__ import annotations

import ast
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "backend" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_office_roundtable as rt
from app.core.config import Settings

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def test_config_enforces_flash_lite_only_for_office() -> None:
    cfg = Settings(
        gemini_office_models="gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash,gemini-helium,gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    )
    assert cfg.resolved_gemini_office_models == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]
    fallback_cfg = Settings(gemini_office_models="gemini-4-hydrogen,gemini-3.8-flash")
    assert fallback_cfg.resolved_gemini_office_models == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]


def test_roundtable_client_pacing_and_429_fallback() -> None:
    calls: list[str] = []
    slept: list[float] = []
    now = {"t": 100.0}

    def fake_clock() -> float:
        return now["t"]

    def fake_sleep(sec: float) -> None:
        slept.append(sec)
        now["t"] += sec

    class FakeModels:
        def generate_content(self, *, model: str, contents: str, config: object):
            calls.append(model)
            if model == "gemini-3.5-flash-lite":
                raise RuntimeError("429 RESOURCE_EXHAUSTED quota hit")
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "mood": "CAUTIOUS",
                        "topic": "Gate 2 Discipline",
                        "short_bubble": "SPY GATE 2 WAIT",
                        "journal_text": "Holding FCD 4.50% until SPY EMA30 clears EMA90.",
                    }
                )
            )

    fake_client = SimpleNamespace(models=FakeModels())
    client = rt.OfficeFlashLiteClient(
        api_key="test-key",
        models=["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"],
        min_interval_sec=4.6,
        client=fake_client,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
    )
    parsed, model_used, degraded = client.generate_json(
        prompt="Status check",
        system_instruction="Observer only.",
    )
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    assert model_used == "gemini-3.1-flash-lite"
    assert degraded is False
    assert parsed is not None
    assert slept and slept[0] >= 4.5


def test_roundtable_client_fail_open_when_both_429_or_missing_key() -> None:
    no_key_client = rt.OfficeFlashLiteClient(api_key="")
    parsed, model_used, degraded = no_key_client.generate_json(
        prompt="hello",
        system_instruction="observer",
    )
    assert parsed is None
    assert model_used == "deterministic_template"
    assert degraded is True

    class Always429Models:
        def generate_content(self, **kwargs):
            raise RuntimeError("HTTP 429 rate limit")

    always_429 = rt.OfficeFlashLiteClient(
        api_key="test",
        client=SimpleNamespace(models=Always429Models()),
        min_interval_sec=4.5,
        sleep_fn=lambda _: None,
    )
    parsed2, model_used2, degraded2 = always_429.generate_json(
        prompt="hello",
        system_instruction="observer",
    )
    assert parsed2 is None
    assert model_used2 == "deterministic_template"
    assert degraded2 is True


def test_build_roundtable_rows_shape_and_zero_emoji() -> None:
    rows = rt.build_roundtable_rows(
        session_date="2026-12-28",
        slot="POST_SCAN",
        personas=rt.DEFAULT_PERSONAS,
        reflections_by_agent={
            "gatekeeper": [
                {
                    "symbol": "MDT",
                    "mistake_category": "TIME_DECAY",
                    "reflection_text": "Exit stagnant trades to avoid dead capital.",
                }
            ]
        },
        metrics={
            "desk_status": "CASH",
            "universe_count": 722,
            "spy_close": 700.0,
            "spy_ema90": 710.0,
            "radar_symbols": ["NVDA", "MSFT"],
            "haa_risk_on": False,
        },
        llm_client=None,
        use_llm=False,
    )
    thoughts = [r for r in rows if r["entry_type"] == "THOUGHT"]
    debates = [r for r in rows if r["entry_type"] == "DEBATE"]
    assert len(thoughts) == 8
    assert len(debates) == 3
    for row in rows:
        assert len(row["short_bubble"]) <= 34
        assert not EMOJI_RE.search(row["short_bubble"])
        assert not EMOJI_RE.search(row["journal_text"])
        assert row["mood"] in rt.VALID_MOODS


def test_build_reflection_rows_scoring_and_anon_key_guard() -> None:
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    mem_rows = [
        {
            "id": "mem-1",
            "symbol": "MDT",
            "asset_class": "US",
            "mistake_category": "TIME_DECAY",
            "lesson_summary": "Avoid stagnant short trades.",
            "pnl_r": -0.45,
            "created_at": "2026-12-25T00:00:00Z",
        },
        {
            "id": "mem-crypto",
            "symbol": "BTCUSDT",
            "asset_class": "CRYPTO",
            "mistake_category": "FAKEOUT",
            "lesson_summary": "Should be ignored.",
            "pnl_r": -1.0,
            "created_at": "2026-12-25T00:00:00Z",
        },
    ]
    refs = rt.build_reflection_rows_from_memory(mem_rows, now_utc=now)
    assert len(refs) == 1
    assert refs[0]["symbol"] == "MDT"
    assert refs[0]["importance_score"] == 8
    assert 0.8 <= refs[0]["recency_weight"] <= 1.0

    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256"}').decode().rstrip("=")
    pay = base64.urlsafe_b64encode(json.dumps({"role": "anon"}).encode()).decode().rstrip("=")
    with pytest.raises(RuntimeError, match="FAIL-FAST"):
        rt.assert_not_anon_supabase_key(f"{hdr}.{pay}.sig")


def test_migration_016_and_script_ast_isolation() -> None:
    mig = REPO_ROOT / "supabase" / "migrations" / "016_kairo_v110_living_minds.sql"
    assert mig.is_file()
    raw = mig.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    sql = raw.decode("utf-8")
    assert not EMOJI_RE.search(sql)
    assert "DROP TABLE" not in sql.upper()
    assert "TRUNCATE TABLE" not in sql.upper()
    for tbl in ("kairo_agent_personas", "kairo_agent_reflections", "kairo_office_roundtable"):
        assert tbl in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql

    script = SCRIPTS_DIR / "run_office_roundtable.py"
    tree = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "app.engine" not in alias.name
                assert "skills_rd" not in alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert "app.engine" not in mod
            assert "skills_rd" not in mod


def test_gatekeeper_dynamic_gate1_pass_gate2_lock_copy() -> None:
    thought = rt._deterministic_thought(
        "gatekeeper",
        {
            "desk_status": "CASH",
            "universe_count": 722,
            "spy_close": 740.23,
            "spy_ema20": 738.00,
            "spy_ema30": 736.50,
            "spy_ema90": 737.76,
            "radar_symbols": [],
            "haa_risk_on": False,
        },
        None,
    )
    assert thought["short_bubble"] == "G1 PASS | G2 LOCK"
    assert "Gate 1 (Close > EMA20) PASSED" in thought["journal_text"]
    assert "Gate 2 (EMA30 <= EMA90) remains locked" in thought["journal_text"]
