from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd

from skills_rd.wave5.cand2_haa_simple import simulate_haa_variant
from skills_rd.wave5.cand3_vix_breadth import simulate_vix_bridge
from skills_rd.wave5.cand4_edgar_form4 import (
    acceptance_to_entry_date,
    backtest_cluster_events,
    detect_cluster_buy_events,
    parse_form4_xml,
)
from skills_rd.wave5.common import FCD_DAILY_RATE, fee_breakeven_summary


def _make_daily_df(dates: list[str], opens: list[float], closes: list[float]) -> pd.DataFrame:
    arr_o = np.asarray(opens, dtype=float)
    arr_c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": arr_o,
            "high": np.maximum(arr_o, arr_c) * 1.01,
            "low": np.minimum(arr_o, arr_c) * 0.99,
            "close": arr_c,
            "volume": 1_000_000.0,
        },
        index=dates,
    )


def test_wave5_zero_app_engine_imports_ast() -> None:
    wave5_dir = Path(__file__).resolve().parent
    py_files = sorted(wave5_dir.glob("*.py"))
    assert len(py_files) >= 5
    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app.engine") or alias.name == "app":
                        violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("app.engine") or mod == "app":
                    violations.append(f"{path.name}: from {mod}")
    assert violations == []


def test_fee_breakeven_matches_mandate() -> None:
    be = fee_breakeven_summary(0.00421, 0.045)
    assert be["breakeven_calendar_days"] == 34.1
    assert be["breakeven_trading_days"] == 23.6


def test_haa_fcd_cash_compounding_and_fee_monotonicity() -> None:
    dates = pd.bdate_range("2020-01-01", periods=360).strftime("%Y-%m-%d").tolist()
    # Flat TIP forces 100% defensive USD FCD when 13612U <= 0
    tip_down = np.linspace(120.0, 100.0, len(dates))
    etfs = {
        "TIP": _make_daily_df(dates, tip_down, tip_down),
        "SPY": _make_daily_df(dates, np.linspace(300.0, 420.0, len(dates)), np.linspace(300.0, 420.0, len(dates))),
        "QQQ": _make_daily_df(dates, np.linspace(200.0, 320.0, len(dates)), np.linspace(200.0, 320.0, len(dates))),
        "GLD": _make_daily_df(dates, np.linspace(150.0, 180.0, len(dates)), np.linspace(150.0, 180.0, len(dates))),
        "DBC": _make_daily_df(dates, np.linspace(15.0, 22.0, len(dates)), np.linspace(15.0, 22.0, len(dates))),
    }
    sim = simulate_haa_variant(etfs, top_k=1, pos_filter=True, cash_only=False, rt_fee=0.00421, start_date=dates[260])
    eq = sim["history"]["equity"]
    # Pure FCD days compound at FCD_DAILY_RATE with zero fees
    expected_mult = (1.0 + FCD_DAILY_RATE) ** len(eq)
    assert abs(float(eq.iloc[-1]) - expected_mult) < 1e-4

    # Offensive mode: fee monotonicity (0.421% > 0.50% > 0.60% ending equity)
    tip_up = np.linspace(100.0, 130.0, len(dates))
    etfs["TIP"] = _make_daily_df(dates, tip_up, tip_up)
    e_421 = simulate_haa_variant(etfs, top_k=1, pos_filter=True, cash_only=False, rt_fee=0.00421, start_date=dates[260])["history"]["equity"].iloc[-1]
    e_500 = simulate_haa_variant(etfs, top_k=1, pos_filter=True, cash_only=False, rt_fee=0.0050, start_date=dates[260])["history"]["equity"].iloc[-1]
    e_600 = simulate_haa_variant(etfs, top_k=1, pos_filter=True, cash_only=False, rt_fee=0.0060, start_date=dates[260])["history"]["equity"].iloc[-1]
    assert e_421 > e_500 > e_600


def test_vix_bridge_causal_t_plus_1_open_fill() -> None:
    dates = pd.bdate_range("2022-01-03", periods=80).strftime("%Y-%m-%d").tolist()
    spy_o = [400.0] * len(dates)
    spy_c = [400.0] * len(dates)
    # Jump SPY open on day 12 (the t+1 open after signal at day 11 close)
    spy_o[12] = 420.0
    spy_c[12] = 420.0
    for i in range(13, len(dates)):
        spy_o[i] = 420.0
        spy_c[i] = 420.0

    vix = [18.0] * len(dates)
    vix3m = [20.0] * len(dates)
    vix[10] = 25.0  # ratio = 1.25 -> armed at day 10 close
    vix[11] = 19.0  # ratio = 0.95 -> cross below 1.0 at day 11 close -> fill day 12 open (420.0)

    etfs = {
        "SPY": _make_daily_df(dates, spy_o, spy_c),
        "QQQ": _make_daily_df(dates, spy_o, spy_c),
        "^VIX": _make_daily_df(dates, vix, vix),
        "^VIX3M": _make_daily_df(dates, vix3m, vix3m),
        "RSP": _make_daily_df(dates, [150.0] * len(dates), [150.0] * len(dates)),
    }
    sim = simulate_vix_bridge(
        etfs,
        target_symbol="SPY",
        cross_threshold=1.00,
        exit_mode="fixed",
        hold_td=21,
        use_breadth_filter=False,
        breadth_table=None,
        rt_fee=0.00421,
        start_date=dates[2],
    )
    assert len(sim["trades"]) == 1
    assert sim["trades"][0]["entry_date"] == dates[12]
    # Because fill happens at 420 open (not 400 close), net return on flat 420 series is strictly negative (-RT fee)
    assert sim["trades"][0]["net_ret_pct"] < 0.0


def test_form4_xml_parsing_10b51_filter_and_acceptance_date_rule() -> None:
    xml_sample = """<?xml version="1.0"?>
    <ownershipDocument>
      <aff10b5One>0</aff10b5One>
      <reportingOwner>
        <reportingOwnerId><rptOwnerName>JANE DOE</rptOwnerName></reportingOwnerId>
      </reportingOwner>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <transactionDate><value>2024-03-01</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>1000</value></transactionShares>
            <transactionPricePerShare><value>150.0</value></transactionPricePerShare>
          </transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction>
          <transactionDate><value>2024-03-01</value></transactionDate>
          <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>500</value></transactionShares>
            <transactionPricePerShare><value>150.0</value></transactionPricePerShare>
          </transactionAmounts>
          <footnoteId id="F1"/>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
      <footnotes>
        <footnote id="F1">Transaction effected pursuant to a Rule 10b5-1 trading plan.</footnote>
      </footnotes>
    </ownershipDocument>
    """
    txs = parse_form4_xml(
        xml_sample,
        symbol="TEST",
        acceptance_datetime="2024-03-05T21:30:00+00:00",
        accession_number="0001-24-000001",
    )
    assert len(txs) == 2
    assert txs[0]["is_10b5_1"] is False
    assert txs[0]["notional_usd"] == 150_000.0
    assert txs[1]["is_10b5_1"] is True

    # Strictly next trading day after US/Eastern acceptance date
    trading_days = ["2024-03-01", "2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07"]
    assert acceptance_to_entry_date("2024-03-05T21:30:00+00:00", trading_days) == "2024-03-06"
    # Even 00:30 UTC on Mar 6 is Mar 5 19:30 EST -> next trading day is Mar 6
    assert acceptance_to_entry_date("2024-03-06T00:30:00+00:00", trading_days) == "2024-03-06"

    # Cluster buy filter rejects 10b5-1 and enforces >= 2 distinct insiders
    txs_with_second = [
        txs[0],
        {
            **txs[0],
            "insider_name": "JOHN SMITH",
            "acceptance_datetime": "2024-03-06T18:00:00+00:00",
            "notional_usd": 120_000.0,
        },
        txs[1],
    ]
    ev_100k = detect_cluster_buy_events(txs_with_second, min_insiders=2, min_total_usd=100_000.0)
    assert len(ev_100k) == 1
    assert ev_100k[0]["total_notional_usd"] == 270_000.0
    assert ev_100k[0]["earliest_trans_date"] == "2024-03-01"

    dates_bt = pd.bdate_range("2024-02-26", periods=60).strftime("%Y-%m-%d").tolist()
    eq = {"TEST": _make_daily_df(dates_bt, [100.0] * len(dates_bt), [100.0] * len(dates_bt))}
    spy = _make_daily_df(dates_bt, [500.0] * len(dates_bt), [500.0] * len(dates_bt))
    res = backtest_cluster_events(ev_100k, eq, spy, hold_td=42, rt_fee=0.00421)
    assert res["n_trades"] == 1
    assert res["sample_trades"][0]["entry_date"] == "2024-03-07"
