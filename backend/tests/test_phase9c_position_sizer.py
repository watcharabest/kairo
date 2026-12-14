from __future__ import annotations

import pytest

from app.engine.position_sizer import (
    apply_execution_costs,
    calculate_position_size,
    get_round_trip_fee_buffer,
)


def test_calculate_position_size_us_risk_based_and_capped() -> None:
    # Equity $10,000, 1% risk = $100. Entry $100, SL $95 -> stop_distance = $5 -> qty = 20
    # Notional = 20 * 100 = $2,000 == 20% cap
    res = calculate_position_size(
        equity=10000.0,
        entry_price=100.0,
        stop_loss=95.0,
        risk_pct=0.01,
        max_position_pct=0.20,
        asset_class="US",
    )
    assert res["quantity"] == 20.0
    assert res["notional_value"] == 2000.0
    assert res["risk_amount"] == 100.0
    assert res["risk_pct_actual"] == pytest.approx(0.01, rel=1e-4)
    assert res["stop_distance_pct"] == pytest.approx(0.05, rel=1e-4)

    # Tight stop ($100 entry, $99 SL -> raw qty 100 -> $10,000 notional) must cap at 20% ($2,000 -> qty 20)
    capped = calculate_position_size(
        equity=10000.0,
        entry_price=100.0,
        stop_loss=99.0,
        risk_pct=0.01,
        max_position_pct=0.20,
        asset_class="US",
    )
    assert capped["quantity"] == 20.0
    assert capped["notional_value"] <= 2000.0
    assert capped["risk_amount"] == 20.0
    assert capped["risk_pct_actual"] == pytest.approx(0.002, rel=1e-4)


def test_calculate_position_size_crypto_fractional_precision() -> None:
    # Equity $10,000, 1% risk = $100. BTC entry $80,000, SL $76,000 -> stop = $4,000 -> qty = 0.025
    # Notional = 0.025 * 80,000 = $2,000 (<= 20% cap)
    res = calculate_position_size(
        equity=10000.0,
        entry_price=80000.0,
        stop_loss=76000.0,
        risk_pct=0.01,
        max_position_pct=0.20,
        asset_class="CRYPTO",
    )
    assert res["quantity"] == 0.025
    assert res["notional_value"] == 2000.0
    assert res["risk_amount"] == 100.0
    assert res["stop_distance_pct"] == pytest.approx(0.05, rel=1e-4)


def test_calculate_position_size_zero_stop_and_invalid_guards() -> None:
    zero_stop = calculate_position_size(
        equity=10000.0,
        entry_price=150.0,
        stop_loss=150.0,
    )
    assert zero_stop["quantity"] == 0.0
    assert zero_stop["notional_value"] == 0.0
    assert zero_stop["risk_amount"] == 0.0

    neg_equity = calculate_position_size(
        equity=-500.0,
        entry_price=100.0,
        stop_loss=95.0,
    )
    assert neg_equity["quantity"] == 0.0

    zero_price = calculate_position_size(
        equity=10000.0,
        entry_price=0.0,
        stop_loss=95.0,
    )
    assert zero_price["quantity"] == 0.0


def test_apply_execution_costs_us_and_crypto() -> None:
    # US BUY: 0.05% slippage, $0 fee
    us_buy = apply_execution_costs(price=100.0, side="BUY", asset_class="US", quantity=10.0)
    assert us_buy["fill_price"] == pytest.approx(100.05, rel=1e-6)
    assert us_buy["fee_usd"] == 0.0
    assert us_buy["slippage_usd"] == pytest.approx(0.5, rel=1e-6)

    # US SELL: 0.05% adverse slippage, $0 fee
    us_sell = apply_execution_costs(price=100.0, side="SELL", asset_class="US", quantity=10.0)
    assert us_sell["fill_price"] == pytest.approx(99.95, rel=1e-6)
    assert us_sell["fee_usd"] == 0.0
    assert us_sell["slippage_usd"] == pytest.approx(0.5, rel=1e-6)

    # CRYPTO BUY: 0.08% slippage, 0.10% taker fee
    cr_buy = apply_execution_costs(price=1000.0, side="BUY", asset_class="CRYPTO", quantity=2.0)
    assert cr_buy["fill_price"] == pytest.approx(1000.8, rel=1e-6)
    assert cr_buy["slippage_usd"] == pytest.approx(1.6, rel=1e-6)
    assert cr_buy["fee_usd"] == pytest.approx(2.0016, rel=1e-6)

    # CRYPTO SELL: 0.08% adverse slippage, 0.10% taker fee
    cr_sell = apply_execution_costs(price=1000.0, side="SELL", asset_class="CRYPTO", quantity=2.0)
    assert cr_sell["fill_price"] == pytest.approx(999.2, rel=1e-6)
    assert cr_sell["slippage_usd"] == pytest.approx(1.6, rel=1e-6)
    assert cr_sell["fee_usd"] == pytest.approx(1.9984, rel=1e-6)

    assert get_round_trip_fee_buffer("US") == pytest.approx(0.0010, rel=1e-6)
    assert get_round_trip_fee_buffer("CRYPTO") == pytest.approx(0.0030, rel=1e-6)

    with pytest.raises(ValueError):
        apply_execution_costs(price=0.0, side="BUY")

    with pytest.raises(ValueError):
        apply_execution_costs(price=100.0, side="HOLD")
