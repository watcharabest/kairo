from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.engine.gap_guardrail import evaluate_gap_guardrail
from app.engine.sniper_watch import evaluate_pick_live_status, resolve_pick_side
from app.engine.telemetry import extract_telemetry_event_from_log
from app.routers.jobs import open_paper_position_for_pick


def test_sniper_watch_short_symmetry() -> None:
    # ORCL Bear Pullback SHORT: Entry 103.61-107.65, SL 117.75, TP 75.33, Live 98.60 -> BELOW_ZONE (NOT INVALIDATED)
    orcl_below = evaluate_pick_live_status(
        current_price=98.60,
        entry_low=103.61,
        entry_high=107.65,
        stop_loss=117.75,
        target_price=75.33,
        side="SHORT",
    )
    assert orcl_below.live_status == "BELOW_ZONE"
    assert orcl_below.is_actionable is False

    # STX Bear Pullback SHORT: Entry 522.21-548.57, SL 614.46, Live 525.71 -> IN_ZONE (actionable)
    stx_in_zone = evaluate_pick_live_status(
        current_price=525.71,
        entry_low=522.21,
        entry_high=548.57,
        stop_loss=614.46,
        target_price=410.0,
    )
    assert stx_in_zone.live_status == "IN_ZONE"
    assert stx_in_zone.is_actionable is True

    # ORCL SHORT SL broken only when live >= stop_loss
    orcl_inv = evaluate_pick_live_status(
        current_price=118.00,
        entry_low=103.61,
        entry_high=107.65,
        stop_loss=117.75,
        target_price=75.33,
        side="SHORT",
    )
    assert orcl_inv.live_status == "INVALIDATED"
    assert orcl_inv.is_actionable is False

    # LONG symmetry preserved
    long_inv = evaluate_pick_live_status(
        current_price=94.50,
        entry_low=100.0,
        entry_high=102.0,
        stop_loss=95.0,
        target_price=115.0,
        side="LONG",
    )
    assert long_inv.live_status == "INVALIDATED"
    assert resolve_pick_side(entry_low=103.61, entry_high=107.65, stop_loss=117.75) == "SHORT"


def test_gap_guardrail_short_symmetry() -> None:
    act = evaluate_gap_guardrail(
        planned_entry=105.0,
        stop_loss=117.75,
        target_price=75.33,
        live_price=104.5,
        side="SHORT",
    )
    assert act.status == "ACTIONABLE"

    inv = evaluate_gap_guardrail(
        planned_entry=105.0,
        stop_loss=117.75,
        target_price=75.33,
        live_price=118.0,
        side="SHORT",
    )
    assert inv.status == "INVALIDATED_GAP"

    tp_hit = evaluate_gap_guardrail(
        planned_entry=105.0,
        stop_loss=117.75,
        target_price=75.33,
        live_price=74.0,
        side="SHORT",
    )
    assert tp_hit.status == "WAIT_PULLBACK"


def test_open_paper_position_target_anchor_fix(monkeypatch: Any) -> None:
    captured: list[dict[str, Any]] = []

    class _FakeAdapter:
        def get_account_equity(self) -> float:
            return 10000.0

        def place_order(self, **kwargs: Any) -> dict[str, Any]:
            captured.append(kwargs)
            return {
                "status": "filled",
                "fill_price": kwargs["price"],
                "entry_fee_usd": 0.0,
                "slippage_usd": 0.0,
            }

    monkeypatch.setattr("app.routers.jobs.fetch_risk_state", lambda _db: {"kill_switch_active": False})
    monkeypatch.setattr("app.routers.jobs.get_execution_adapter", lambda *a, **kw: _FakeAdapter())

    # Gap-down LONG fill near SL (entry=101, SL=100 -> risk=1, stored TP=125 -> 24R)
    # Target-Anchor Fix must re-anchor TP to 101 + 2.5 * 1 = 103.5
    open_paper_position_for_pick(
        db=object(),
        pick={
            "symbol": "SPY",
            "market": "US",
            "side": "LONG",
            "entry_low": 108.0,
            "entry_high": 110.0,
            "stop_loss": 100.0,
            "target_price": 135.0,
            "rr_ratio": 2.5,
        },
        entry_price=101.0,
        settings=Settings(),
    )
    assert len(captured) == 1
    assert captured[0]["side"] == "BUY"
    assert captured[0]["take_profit"] == 103.5


def test_legacy_bear_scan_complete_attributes_to_gatekeeper_reject() -> None:
    ev = extract_telemetry_event_from_log(
        {
            "run_id": "run-123",
            "level": "INFO",
            "stage": "scan_complete",
            "message": "SPY is BEAR - skipping long setups to protect capital.",
            "meta": {"regime_blocked": True, "market": "US"},
            "created_at": "2026-12-15T12:00:00+00:00",
        }
    )
    assert ev is not None
    assert ev.agent_id == "gatekeeper"
    assert ev.state == "REJECT"
