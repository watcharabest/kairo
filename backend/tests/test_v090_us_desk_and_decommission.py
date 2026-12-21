from __future__ import annotations

from datetime import date, datetime, timezone
import re
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings, get_settings
from app.engine.rules.shadow_lab import collect_shadow_lab_candidates
from app.engine.universe_screener import screen_market_watchlist
from app.engine.us_calendar import (
    add_us_trading_days,
    count_us_trading_days_between,
    get_nyse_holidays,
    is_nyse_trading_day,
    is_us_market_hours_utc,
)
from app.engine.us_conviction_desk import (
    DIME_FEE_RATE_PER_SIDE,
    US_DESK_SLEEVE_CODE,
    compute_cap_risk_sizing,
    compute_confirmed_entry_levels,
    compute_dime_realized_pnl,
    evaluate_us_desk_cash_gate,
    evaluate_us_desk_exit,
    evaluate_us_desk_universe,
)
from app.main import app
from app.routers import us_desk as us_desk_router
from app.services import us_desk_service
from app.services.us_desk_service import (
    build_us_desk_exit_line_text,
    check_us_desk_exits,
    close_us_desk_position,
    confirm_us_desk_entry,
    get_us_desk_status,
    persist_us_desk_scan,
)
from tests.test_v080_wave1 import _FakeDB


def _make_uptrend_bars(n: int = 120, *, start: float = 100.0, step: float = 0.45, range_pct: float = 0.025, vol: float = 1_000_000.0, last_vol_mult: float = 1.4) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    price = start
    for i in range(n):
        # Gentle zigzag uptrend so RSI(14) lands realistically in ~55-65 (not 100.0)
        delta = step * (1.8 if i % 3 != 2 else -1.5)
        close = max(1.0, price + delta)
        half_r = close * range_pct * 0.5
        v = vol * last_vol_mult if i == n - 1 else vol
        bars.append(
            {
                "timestamp": f"2026-06-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": round(price, 4),
                "high": round(max(price, close) + half_r, 4),
                "low": round(min(price, close) - half_r, 4),
                "close": round(close, 4),
                "volume": v,
            }
        )
        price = close
    return bars


def _make_downtrend_bars(n: int = 120, *, start: float = 550.0, step: float = -1.2) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    price = start
    for i in range(n):
        close = max(10.0, price + step)
        bars.append(
            {
                "timestamp": f"2026-06-{(i % 28) + 1:02d}T00:00:00+00:00",
                "open": round(close + 0.5, 4),
                "high": round(close + 2.0, 4),
                "low": round(close - 2.0, 4),
                "close": round(close, 4),
                "volume": 1_000_000.0,
            }
        )
        price = close
    return bars


def test_nyse_calendar_25_trading_days_and_holidays() -> None:
    # 2026-2028 explicit holidays must be non-trading days
    assert date(2026, 7, 3) in get_nyse_holidays(2026)  # Independence Day observed Fri
    assert date(2027, 12, 24) in get_nyse_holidays(2027)  # Christmas observed Fri
    assert date(2028, 4, 14) in get_nyse_holidays(2028)  # Good Friday
    assert not is_nyse_trading_day(date(2026, 11, 26))  # Thanksgiving
    assert not is_nyse_trading_day(date(2026, 11, 28))  # Saturday

    # 25 trading days from 2026-11-16 skips Thanksgiving (Nov 26) & weekends
    target = add_us_trading_days(date(2026, 11, 16), 25)
    assert is_nyse_trading_day(target)
    assert count_us_trading_days_between(date(2026, 11, 16), target) == 25
    assert (target - date(2026, 11, 16)).days > 34

    # Market hours UTC check
    assert is_us_market_hours_utc(datetime(2026, 6, 10, 15, 0, tzinfo=timezone.utc)) is True
    assert is_us_market_hours_utc(datetime(2026, 6, 13, 15, 0, tzinfo=timezone.utc)) is False  # Saturday


def test_us_desk_cash_gate_and_frozen_u1_evaluation() -> None:
    spy_bear = _make_downtrend_bars(120)
    gate_bear = evaluate_us_desk_cash_gate(spy_bear)
    assert gate_bear.desk_status == "CASH"
    assert gate_bear.allow_entries is False

    res_cash = evaluate_us_desk_universe({"AAPL": _make_uptrend_bars(120)}, spy_bear)
    assert res_cash.desk_status == "CASH"
    assert res_cash.candidates == []

    # Mildly rising SPY so strong stocks have positive RS_60
    spy_bull = _make_uptrend_bars(120, start=480.0, step=0.25, range_pct=0.012)
    uni = {
        "PENNY": _make_uptrend_bars(120, start=2.0, step=0.02, range_pct=0.03),   # filtered < $6.67
        "LOWATR": _make_uptrend_bars(120, start=100.0, step=0.45, range_pct=0.005),  # filtered ATR% < 1.5%
        "CALM": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.020, last_vol_mult=1.2),  # calmer ATR%
        "NOISY": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.040, last_vol_mult=1.4),  # higher ATR%
    }
    res_bull = evaluate_us_desk_universe(uni, spy_bull, slot_usd=184.0, risk_cap_pct=0.06)
    assert res_bull.desk_status == "ACTIVE"
    assert res_bull.ranker_code == "R5_CALM_PULLBACK_COMPOSITE"
    syms = [c.symbol for c in res_bull.candidates]
    assert "PENNY" not in syms
    assert "LOWATR" not in syms
    assert syms[0] == "CALM"  # Lower ATR% / calmer pullback wins Rank #1 under R5 tie-break
    assert res_bull.candidates[0].sleeve_code == US_DESK_SLEEVE_CODE
    assert res_bull.candidates[0].conviction_score == pytest.approx(50.0)
    assert res_bull.candidates[0].tie_breaker_score < res_bull.candidates[-1].tie_breaker_score


def test_cap_risk_6pct_sizing_and_confirmed_entry_levels() -> None:
    sizing = compute_cap_risk_sizing(entry_price=100.0, stop_loss=90.0, slot_usd=184.0, risk_cap_pct=0.06)
    # stop_dist = 10%, 6% risk cap on $184 = $11.04 -> notional = $110.40
    assert sizing["notional_usd"] == pytest.approx(110.40, abs=0.01)
    assert sizing["risk_usd"] == pytest.approx(11.04, abs=0.01)

    levels = compute_confirmed_entry_levels(
        actual_entry_price=104.0,
        signal_close_price=100.0,
        atr14=2.5,
        entry_date=date(2026, 6, 1),
    )
    assert levels.chase_warning is True  # +4% gap > 3% warn
    assert levels.entry_gap_pct == pytest.approx(4.0, abs=0.01)
    assert levels.stop_loss == pytest.approx(99.0, abs=0.01)   # 104 - 2*2.5
    assert levels.target_price == pytest.approx(116.5, abs=0.01)  # 104 + 5*2.5 (2.5R)
    assert count_us_trading_days_between(date(2026, 6, 1), date.fromisoformat(levels.time_stop_date)) == 25


def test_dime_realized_pnl_and_free_quota_toggle() -> None:
    paid = compute_dime_realized_pnl(entry_price=100.0, exit_price=110.0, shares=1.84, stop_loss=95.0, used_free_quota_leg=False)
    freeq = compute_dime_realized_pnl(entry_price=100.0, exit_price=110.0, shares=1.84, stop_loss=95.0, used_free_quota_leg=True)
    expected_saved = 100.0 * 1.84 * DIME_FEE_RATE_PER_SIDE
    assert freeq["dime_fee_usd"] < paid["dime_fee_usd"]
    assert freeq["realized_pnl_usd"] - paid["realized_pnl_usd"] == pytest.approx(expected_saved, abs=0.01)


def test_1slot_lifecycle_line_alerts_idempotency_and_zero_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeDB()
    cfg = Settings(_env_file=None, line_channel_access_token="tok-test", line_target_user_id="U123")  # type: ignore[call-arg]

    # 1. Zero-fetch when flat (0 OPEN positions)
    def _fail_fetch(*_args: Any, **_kwargs: Any) -> dict[Any, Any]:
        raise AssertionError("Price fetcher must NOT be called when 0 OPEN positions exist!")

    monkeypatch.setattr(us_desk_service, "fetch_latest_prices_batch", _fail_fetch)
    flat_check = check_us_desk_exits(db, settings=cfg)
    assert flat_check["checked"] == 0
    assert flat_check["alerted"] == 0
    assert flat_check["zero_fetch"] is True

    # 2. Confirm Entry via service
    spy_bull = _make_uptrend_bars(120, start=480.0, step=0.25, range_pct=0.012)
    scan_res = evaluate_us_desk_universe({"NVDA": _make_uptrend_bars(120, start=100.0, step=0.55, range_pct=0.028)}, spy_bull)
    persist_us_desk_scan(db, run_id="run-1", scan_result=scan_res)

    opened = confirm_us_desk_entry(
        db,
        symbol="NVDA",
        actual_entry_price=166.0,
        signal_close_price=165.0,
        atr14=4.0,
        entry_date=date(2026, 6, 1),
        settings=cfg,
    )
    pos = opened["position"]
    pos_id = str(pos["id"])
    assert pos["status"] == "OPEN"
    assert pos["stop_loss"] == pytest.approx(158.0, abs=0.01)
    assert pos["target_price"] == pytest.approx(186.0, abs=0.01)

    # Strict 1-slot lock rejects second position
    with pytest.raises(us_desk_service.USDeskSlotBusyError):
        confirm_us_desk_entry(db, symbol="AAPL", actual_entry_price=200.0, atr14=4.0, settings=cfg)

    # 3. 3-exit alert (TP_HIT) + idempotency + zero emojis
    sent_payloads: list[str] = []

    def _mock_line(request: httpx.Request) -> httpx.Response:
        sent_payloads.append(request.content.decode("utf-8"))
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(_mock_line)
    res1 = check_us_desk_exits(db, settings=cfg, live_prices={"NVDA": 187.5}, transport=transport)
    assert res1["checked"] == 1
    assert res1["alerted"] == 1
    assert len(sent_payloads) == 1
    emoji_pat = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    assert emoji_pat.findall(sent_payloads[0]) == []
    assert "TP_HIT" in sent_payloads[0]

    # Second run must NOT resend duplicate alert
    res2 = check_us_desk_exits(db, settings=cfg, live_prices={"NVDA": 190.0}, transport=transport)
    assert res2["checked"] == 0
    assert res2["alerted"] == 0
    assert len(sent_payloads) == 1

    # 4. Close position frees the 1-slot
    closed = close_us_desk_position(db, position_id=pos_id, actual_exit_price=187.0, used_free_quota_leg=True)
    assert closed["position"]["status"] == "CLOSED"
    assert closed["pnl"]["realized_pnl_usd"] > 0.0
    status = get_us_desk_status(db)
    assert status["active_position"] is None
    assert len(status["closed_positions"]) == 1


def test_time_stop_25td_exit_and_alert_text() -> None:
    pos = {
        "symbol": "CAT",
        "actual_entry_price": 300.0,
        "stop_loss": 284.0,
        "target_price": 340.0,
        "shares": 0.6,
        "time_stop_date": "2026-07-08",
    }
    dec_hold = evaluate_us_desk_exit(pos, live_price=305.0, current_date_et=date(2026, 7, 7))
    assert dec_hold.should_alert is False

    dec_ts = evaluate_us_desk_exit(pos, live_price=305.0, current_date_et=date(2026, 7, 8))
    assert dec_ts.should_alert is True
    assert dec_ts.exit_reason == "TIME_STOP_25TD"
    txt = build_us_desk_exit_line_text(pos, dec_ts)
    assert "TIME_STOP_25TD" in txt
    assert "CAT" in txt
    assert "Actual Entry: $300.00" in txt


def test_crypto_decommission_invariants(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.enable_crypto_market is False

    # Screener returns decommissioned without touching network
    scr = screen_market_watchlist("CRYPTO", settings=cfg)
    assert scr.screener_mode == "decommissioned"
    assert scr.symbols == []

    # Shadow lab returns [] for CRYPTO
    assert collect_shadow_lab_candidates({}, market="CRYPTO", regime="BULL", radar_candidates=[]) == []

    # FastAPI routes return 410 Gone for CRYPTO
    client = TestClient(app)
    r_candles = client.get("/api/market/candles?symbol=BTCUSDT&market=CRYPTO")
    assert r_candles.status_code == 410

    secret = get_settings().cron_secret
    headers = {"X-CRON-SECRET": secret} if secret else {}
    r_jobs = client.post("/jobs/scan", json={"market": "CRYPTO"}, headers=headers)
    assert r_jobs.status_code == 410

    # US Desk status endpoint works cleanly
    monkeypatch.setattr(us_desk_router, "get_supabase_admin", lambda: _FakeDB())
    r_status = client.get("/api/us-desk/status")
    assert r_status.status_code == 200
    assert r_status.json()["sleeve_code"] == US_DESK_SLEEVE_CODE

    # Mutation endpoints MUST enforce X-Cron-Secret (401 without secret)
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, cron_secret="desk-secret")  # type: ignore[call-arg]
    try:
        r_unauth_entry = client.post(
            "/api/us-desk/positions/confirm-entry",
            json={"symbol": "CAT", "actual_entry_price": 380.0, "atr14": 9.0},
        )
        assert r_unauth_entry.status_code == 401

        r_unauth_close = client.post(
            "/api/us-desk/positions/pos-1/close",
            json={"actual_exit_price": 400.0},
        )
        assert r_unauth_close.status_code == 401

        r_auth_entry = client.post(
            "/api/us-desk/positions/confirm-entry",
            headers={"X-Cron-Secret": "desk-secret"},
            json={"symbol": "CAT", "actual_entry_price": 380.0, "signal_close_price": 378.0, "atr14": 9.0},
        )
        assert r_auth_entry.status_code == 200
    finally:
        app.dependency_overrides.pop(get_settings, None)
