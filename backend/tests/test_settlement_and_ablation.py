from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services.settlement import evaluate_position_settlement
from scripts.walk_forward_backtest import (
    find_realistic_entry_fill,
    run_exit_ablation,
    run_walk_forward_backtest,
    simulate_trade_with_variant,
)


def test_short_live_price_and_time_stop_symmetry() -> None:
    sl_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        live_price=105.5,
        apply_costs=False,
        side="SHORT",
    )
    assert sl_res.should_settle is True
    assert sl_res.exit_reason == "SL_HIT"
    assert sl_res.realized_pnl == -50.0
    assert sl_res.realized_r == -1.0

    tp_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        live_price=89.5,
        apply_costs=False,
        side="SHORT",
    )
    assert tp_res.should_settle is True
    assert tp_res.exit_reason == "TP_HIT"
    assert tp_res.realized_pnl == 100.0
    assert tp_res.realized_r == 2.0

    opened = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ts_res = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        live_price=101.0,
        opened_at=opened.isoformat(),
        now=opened + timedelta(hours=80),
        max_hold_hours=72.0,
        apply_costs=False,
        side="SHORT",
    )
    assert ts_res.should_settle is True
    assert ts_res.exit_reason == "TIME_STOP"
    assert ts_res.realized_pnl == -10.0


def test_gap_through_sl_fill_long_and_short() -> None:
    long_gap = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=95.0,
        target_price=112.5,
        quantity=10.0,
        candles=[{"timestamp": "2026-01-02T00:00:00+00:00", "open": 91.0, "high": 93.0, "low": 90.0, "close": 92.0}],
        apply_costs=False,
        side="LONG",
    )
    assert long_gap.should_settle is True
    assert long_gap.exit_reason == "SL_HIT"
    assert long_gap.exit_price == 91.0
    assert long_gap.realized_pnl == -90.0
    assert long_gap.realized_r == -1.8

    short_gap = evaluate_position_settlement(
        entry_price=100.0,
        stop_loss=105.0,
        target_price=90.0,
        quantity=10.0,
        candles=[{"timestamp": "2026-01-02T00:00:00+00:00", "open": 108.0, "high": 109.0, "low": 106.0, "close": 107.0}],
        apply_costs=False,
        side="SHORT",
    )
    assert short_gap.should_settle is True
    assert short_gap.exit_reason == "SL_HIT"
    assert short_gap.exit_price == 108.0
    assert short_gap.realized_pnl == -80.0
    assert short_gap.realized_r == -1.6


def test_find_realistic_entry_fill_no_phantom_fills() -> None:
    candles = [
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5},
        {"open": 104.0, "high": 106.0, "low": 103.0, "close": 105.0},  # above entry_high=100
        {"open": 99.5, "high": 102.0, "low": 98.0, "close": 101.0},   # opens below entry_high -> fills at 99.5
        {"open": 101.0, "high": 103.0, "low": 100.0, "close": 102.0},
    ]
    fill = find_realistic_entry_fill(
        signal_idx=0,
        side="LONG",
        entry_low=98.0,
        entry_high=100.0,
        stop_loss=95.0,
        candles=candles,
    )
    assert fill == (2, 99.5)

    # Unfilled if price never trades down to entry_high
    unfilled = find_realistic_entry_fill(
        signal_idx=0,
        side="LONG",
        entry_low=94.0,
        entry_high=95.0,
        stop_loss=90.0,
        candles=candles,
    )
    assert unfilled is None


def test_partial_1r_and_trail_1r_math() -> None:
    base_dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    candles = [
        {"timestamp": (base_dt + timedelta(days=0)).isoformat(), "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0},
        {"timestamp": (base_dt + timedelta(days=1)).isoformat(), "open": 100.0, "high": 106.0, "low": 99.5, "close": 105.0},  # +1.2R
        {"timestamp": (base_dt + timedelta(days=2)).isoformat(), "open": 105.0, "high": 105.5, "low": 100.0, "close": 100.5},  # hits BE
    ]
    tr_p, exit_p = simulate_trade_with_variant(
        symbol="SPY",
        market="US",
        side="LONG",
        window=0,
        entry_idx=0,
        raw_entry=100.0,
        fill_entry=100.0,
        entry_fee=0.0,
        entry_slip=0.0,
        sl=95.0,
        tp=112.5,
        qty=10.0,
        candles=candles,
        variant="A3_PARTIAL_1R",
    )
    assert exit_p == 2
    assert tr_p["diagnostic_exit_reason"] == "PARTIAL_BE"
    assert tr_p["realized_r"] > 0.4

    # Trailing stop: reaches +1.6R (high=108 -> trail SL=103), then stops at 103 (+0.6R)
    candles_trail = [
        {"timestamp": (base_dt + timedelta(days=0)).isoformat(), "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0},
        {"timestamp": (base_dt + timedelta(days=1)).isoformat(), "open": 101.0, "high": 108.0, "low": 100.5, "close": 107.0},
        {"timestamp": (base_dt + timedelta(days=2)).isoformat(), "open": 106.0, "high": 106.5, "low": 102.5, "close": 103.0},
    ]
    tr_t, exit_t = simulate_trade_with_variant(
        symbol="SPY",
        market="US",
        side="LONG",
        window=0,
        entry_idx=0,
        raw_entry=100.0,
        fill_entry=100.0,
        entry_fee=0.0,
        entry_slip=0.0,
        sl=95.0,
        tp=112.5,
        qty=10.0,
        candles=candles_trail,
        variant="A4_TRAIL_1R",
    )
    assert exit_t == 2
    assert tr_t["diagnostic_exit_reason"] == "TRAIL_STOP"
    assert tr_t["realized_r"] > 0.5


def test_zero_dropped_trades_and_ablation_synthetic() -> None:
    rep = run_walk_forward_backtest(
        symbols=["SYN_US", "SYN_CRYPTO-USD"],
        years=2,
        train_days=140,
        test_days=90,
        synthetic=True,
        diagnostic=True,
    )
    assert rep["diagnostic"]["overall_summary"]["unsettled_dropped_trades"] == 0

    ablation = run_exit_ablation(
        symbols=["SYN_US"],
        years=2,
        train_days=140,
        test_days=90,
        synthetic=True,
    )
    assert len(ablation["comparison"]) == 5
    assert ablation["best_variant"] in {r["variant"] for r in ablation["comparison"]}
