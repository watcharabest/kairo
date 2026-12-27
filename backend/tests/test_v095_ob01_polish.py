from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re

from app.core.config import Settings
from app.engine.us_conviction_desk import evaluate_us_desk_universe
from app.services.shadow_ledger import (
    get_open_shadow_positions,
    open_shadow_position,
    settle_shadow_positions,
)
from tests.test_v080_wave1 import _FakeDB

REPO_ROOT = Path(__file__).resolve().parents[2]
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def test_shadow_core_entries_frozen_by_default_while_settlement_and_lab_remain_active() -> None:
    """v0.9.5 OB-01: SHADOW_CORE new entries are frozen, existing open rows settle, SHADOW_LAB stays active."""
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.enable_shadow_ledger is True
    assert cfg.enable_shadow_core_entries is False
    assert cfg.enable_shadow_lab is True

    db = _FakeDB()
    short_plan = {
        "symbol": "CNC",
        "market": "US",
        "side": "SHORT",
        "trigger_price": 63.0,
        "stop_loss": 68.0,
        "target_price": 53.0,
        "rr_ratio": 2.0,
    }

    # 1. New SHADOW_CORE entry must be blocked when frozen
    blocked = open_shadow_position(
        db,
        tier="SHADOW_CORE",
        sleeve_code="EMA_PULLBACK_SHORT",
        plan=short_plan,
        run_id="run-v095",
        entry_context={"regime": "BEAR"},
        settings=cfg,
        live_price=62.5,
    )
    assert blocked is None
    assert get_open_shadow_positions(db, tier="SHADOW_CORE") == []

    # 2. SHADOW_LAB new entries remain unaffected
    lab_opened = open_shadow_position(
        db,
        tier="SHADOW_LAB",
        sleeve_code="LAB_BEAR_BREAKDOWN",
        plan={**short_plan, "symbol": "AMD"},
        run_id="run-v095",
        entry_context={"regime": "BEAR"},
        settings=cfg,
        live_price=62.5,
    )
    assert lab_opened is not None
    assert len(get_open_shadow_positions(db, tier="SHADOW_LAB")) == 1

    # 3. Pre-existing OPEN SHADOW_CORE position still settles naturally while frozen
    db.tables["kairo_shadow_ledger"].append(
        {
            "trade_id": "pre-existing-core-1",
            "run_id": "run-prior",
            "pick_id": None,
            "tier": "SHADOW_CORE",
            "sleeve_code": "EMA_PULLBACK_SHORT",
            "symbol": "JBL",
            "asset_class": "US",
            "event_type": "OPEN",
            "side": "SHORT",
            "quantity": 10.0,
            "price": 100.0,
            "stop_loss": 105.0,
            "initial_stop_loss": 105.0,
            "target_price": 90.0,
            "breakeven_armed": False,
            "entry_fee_usd": 0.1,
            "slippage_usd": 0.05,
            "entry_context": {"regime": "BEAR"},
            "created_at": "2026-12-20T00:00:00+00:00",
        }
    )
    summary = settle_shadow_positions(
        db,
        market="US",
        candles_by_symbol={
            "JBL": [
                {
                    "timestamp": "2026-12-22T00:00:00+00:00",
                    "open": 100.0,
                    "high": 106.0,
                    "low": 99.0,
                    "close": 105.5,
                }
            ]
        },
        current_regime="BEAR",
        now=datetime(2026, 12, 22, 21, 0, tzinfo=timezone.utc),
        settings=cfg,
    )
    assert summary["core_settled"] == 1
    assert get_open_shadow_positions(db, tier="SHADOW_CORE") == []


def test_us_desk_cash_scan_records_configured_universe_count() -> None:
    """CASH scans preserve configured U1_BASELINE universe size instead of reporting 0."""
    # Downtrend SPY candles so EMA30 <= EMA90 -> CASH
    spy_candles = [
        {
            "timestamp": f"2026-01-{(i % 28) + 1:02d}T00:00:00+00:00",
            "open": 600.0 - i * 0.5,
            "high": 601.0 - i * 0.5,
            "low": 599.0 - i * 0.5,
            "close": 600.0 - i * 0.5,
            "volume": 50_000_000,
        }
        for i in range(110)
    ]
    res = evaluate_us_desk_universe(
        {},
        spy_candles,
        scan_date="2026-12-24",
        configured_universe_count=35,
    )
    assert res.desk_status == "CASH"
    assert res.universe_count == 35
    assert res.eligible_count == 0
    assert res.candidates == []


def test_readme_workflow_and_workspace_rules_hygiene() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    workflow = (REPO_ROOT / ".github" / "workflows" / "kairo-scan.yml").read_text(encoding="utf-8")
    rules = (REPO_ROOT / "WORKSPACE_RULES.md").read_text(encoding="utf-8")

    # Zero emojis across all three docs/configs
    assert not EMOJI_RE.search(readme)
    assert not EMOJI_RE.search(workflow)
    assert not EMOJI_RE.search(rules)

    # README covers core architecture, v0.9.4 engine, and deployment stack
    assert "U1_US_TREND_CONT" in readme
    assert "R5_CALM_PULLBACK_COMPOSITE" in readme
    assert "09 Earnings Shield" in readme
    assert "Vercel" in readme and "Railway" in readme and "Supabase" in readme

    # Workflow includes NYSE holiday skip guard returning clean exit 0
    assert "Check NYSE trading day" in workflow
    assert "should_run == 'true'" in workflow
    assert "Christmas Day" in workflow

    # Workspace rules include Shared Outbox Protocol
    assert "Shared Outbox Protocol (Ken -> Antigravity)" in rules
    assert "--pull-outbox" in rules
