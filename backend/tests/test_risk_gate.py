from app.engine.risk_gate import validate_trade_plan


def test_risk_gate_accepts_valid_plan() -> None:
    plan = {
        "entry_low": 100.0,
        "entry_high": 102.0,
        "stop_loss": 96.0,
        "target_price": 117.0,
        "rr_ratio": 2.5,
    }
    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is True
    assert reason == "passed"


def test_risk_gate_rejects_rr_below_minimum() -> None:
    plan = {
        "entry_low": 100.0,
        "entry_high": 102.0,
        "stop_loss": 96.0,
        "target_price": 110.0,  # reward=8, risk=6 -> R:R = 1.33 < 2.0
        "rr_ratio": 1.33,
    }
    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is False
    assert "below minimum" in reason


def test_risk_gate_rejects_invalid_price_hierarchy() -> None:
    plan = {
        "entry_low": 100.0,
        "entry_high": 102.0,
        "stop_loss": 101.0,  # invalid: stop_loss >= entry_low
        "target_price": 120.0,
        "rr_ratio": 3.0,
    }
    passed, reason = validate_trade_plan(plan, min_rr=2.0)
    assert passed is False
    assert "hierarchy" in reason


def test_risk_gate_rejects_missing_fields() -> None:
    passed, reason = validate_trade_plan({"entry_low": 100.0}, min_rr=2.0)
    assert passed is False
    assert "Missing" in reason
