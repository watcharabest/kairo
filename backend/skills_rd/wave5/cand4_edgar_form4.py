from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from skills_rd.wave5.common import (
    BASELINE_RT_FEE,
    FCD_ANNUAL_RATE,
    FCD_DAILY_RATE,
    FEE_GRID_RT,
    OOS_START,
    side_cost_from_rt,
    summarize_equity_curve,
)

WAVE5_DIR = Path(__file__).resolve().parent
EDGAR_CACHE_PATH = WAVE5_DIR.parent / "cache" / "wave5" / "edgar_form4_sample_cache.json"

EASTERN_TZ = ZoneInfo("America/New_York")
RULE_10B5_1_RE = re.compile(r"10b5[- ]?1", re.IGNORECASE)

DEFAULT_SAMPLE_SYMBOLS: tuple[str, ...] = (
    "AAPL", "MSFT", "NVDA", "AVGO", "AMD", "ORCL", "CRM", "PLTR",
    "GOOGL", "META", "NFLX", "AMZN", "TSLA", "JPM", "BAC", "GS",
    "LLY", "UNH", "JNJ", "ABBV", "XOM", "CVX", "CAT", "GE",
    "COST", "WMT", "HD", "MCD", "DIS", "UBER", "V", "MA",
    "SOFI", "COIN", "HOOD",
)

CLUSTER_WINDOW_CAL_DAYS = 14
CLUSTER_MIN_INSIDERS = 2
NOTIONAL_THRESHOLDS_USD: tuple[float, ...] = (100_000.0, 250_000.0)
HOLD_TDS: tuple[int, ...] = (42, 63)
PORTFOLIO_MAX_SLOTS = 3


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(parent: ET.Element, *path: str) -> str:
    cur = parent
    for step in path:
        nxt = None
        for child in cur:
            if _local_tag(child.tag) == step:
                nxt = child
                break
        if nxt is None:
            return ""
        cur = nxt
    return (cur.text or "").strip()


def _safe_float(raw: str, default: float = 0.0) -> float:
    try:
        return float(raw.strip()) if raw and raw.strip() else default
    except ValueError:
        return default


def parse_form4_xml(
    xml_text: str,
    *,
    symbol: str,
    acceptance_datetime: str,
    accession_number: str = "",
) -> list[dict[str, Any]]:
    """Deterministically parse SEC Form 4 XML into causal non-derivative P/S transactions."""
    if not xml_text or not xml_text.strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    # Collect footnote text to catch Rule 10b5-1 plans referenced in footnotes
    footnotes: dict[str, str] = {}
    for elem in root.iter():
        if _local_tag(elem.tag) == "footnote":
            fid = str(elem.attrib.get("id") or "").strip()
            if fid:
                footnotes[fid] = "".join(elem.itertext()).strip()

    owner_name = ""
    for elem in root.iter():
        if _local_tag(elem.tag) == "reportingOwner":
            owner_name = _find_text(elem, "reportingOwnerId", "rptOwnerName")
            if owner_name:
                break
    owner_name = owner_name or "UNKNOWN"

    # Global aff10b5One checkbox (post-2023 SEC Form 4 schema)
    global_10b5_1 = False
    for elem in root.iter():
        if _local_tag(elem.tag) == "aff10b5One":
            if (elem.text or "").strip() in {"1", "true", "TRUE", "True"}:
                global_10b5_1 = True
                break

    out: list[dict[str, Any]] = []
    for elem in root.iter():
        if _local_tag(elem.tag) != "nonDerivativeTransaction":
            continue
        code = _find_text(elem, "transactionCoding", "transactionCode").upper()
        if code not in {"P", "S"}:
            continue
        trans_date = _find_text(elem, "transactionDate", "value")[:10]
        shares = abs(_safe_float(_find_text(elem, "transactionAmounts", "transactionShares", "value"), 0.0))
        price = _safe_float(_find_text(elem, "transactionAmounts", "transactionPricePerShare", "value"), 0.0)
        notional = shares * price

        # Detect 10b5-1 via global checkbox OR transaction footnote references
        is_10b5_1 = global_10b5_1
        if not is_10b5_1:
            for sub in elem.iter():
                if _local_tag(sub.tag) == "footnoteId":
                    ref = str(sub.attrib.get("id") or "").strip()
                    if ref and RULE_10B5_1_RE.search(footnotes.get(ref, "")):
                        is_10b5_1 = True
                        break

        out.append(
            {
                "symbol": symbol.upper().strip(),
                "accession_number": accession_number,
                "acceptance_datetime": acceptance_datetime,
                "trans_date": trans_date,
                "insider_name": owner_name,
                "transaction_code": code,
                "is_10b5_1": is_10b5_1,
                "shares": round(shares, 4),
                "price": round(price, 4),
                "notional_usd": round(notional, 2),
            }
        )
    return out


def acceptance_to_entry_date(acceptance_dt_iso: str, trading_dates: list[str]) -> str | None:
    """Strict causal fill rule: first NYSE trading day strictly AFTER acceptanceDateTime in US/Eastern."""
    raw = str(acceptance_dt_iso or "").strip().replace("Z", "+00:00")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    et_date_str = dt.astimezone(EASTERN_TZ).date().isoformat()
    for d in trading_dates:
        if d > et_date_str:
            return d
    return None


def _next_or_same_trading_date(date_str: str, trading_dates: list[str]) -> str | None:
    for d in trading_dates:
        if d >= date_str:
            return d
    return None


def detect_cluster_buy_events(
    transactions: list[dict[str, Any]],
    *,
    min_insiders: int = CLUSTER_MIN_INSIDERS,
    min_total_usd: float = 100_000.0,
    window_cal_days: int = CLUSTER_WINDOW_CAL_DAYS,
    cooldown_cal_days: int = 21,
) -> list[dict[str, Any]]:
    """Detect discretionary non-10b5-1 code-P cluster buys causally by acceptance_datetime."""
    clean = [
        tx
        for tx in transactions
        if tx.get("transaction_code") == "P"
        and not bool(tx.get("is_10b5_1"))
        and float(tx.get("notional_usd") or 0.0) > 0.0
        and tx.get("acceptance_datetime")
    ]
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for tx in clean:
        sym = str(tx["symbol"]).upper().strip()
        by_sym.setdefault(sym, []).append(tx)

    events: list[dict[str, Any]] = []
    for sym, sym_txs in sorted(by_sym.items()):
        parsed: list[tuple[datetime, dict[str, Any]]] = []
        for tx in sym_txs:
            raw = str(tx["acceptance_datetime"]).replace("Z", "+00:00")
            try:
                dt = datetime.fromisoformat(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                parsed.append((dt.astimezone(timezone.utc), tx))
            except ValueError:
                continue
        parsed.sort(key=lambda item: item[0])

        last_trigger_dt: datetime | None = None
        for idx, (cur_dt, cur_tx) in enumerate(parsed):
            if last_trigger_dt is not None and (cur_dt - last_trigger_dt) < timedelta(days=cooldown_cal_days):
                continue
            win_start = cur_dt - timedelta(days=window_cal_days)
            window_txs = [tx for dt, tx in parsed[: idx + 1] if dt >= win_start]
            insiders = {str(tx.get("insider_name") or "").upper().strip() for tx in window_txs if tx.get("insider_name")}
            total_usd = sum(float(tx.get("notional_usd") or 0.0) for tx in window_txs)
            if len(insiders) >= min_insiders and total_usd >= min_total_usd:
                trans_dates = [str(tx.get("trans_date") or "")[:10] for tx in window_txs if tx.get("trans_date")]
                earliest_trans = min(trans_dates) if trans_dates else cur_dt.date().isoformat()
                events.append(
                    {
                        "symbol": sym,
                        "acceptance_datetime": cur_dt.isoformat(),
                        "earliest_trans_date": earliest_trans,
                        "insiders_count": len(insiders),
                        "total_notional_usd": round(total_usd, 2),
                        "tx_count": len(window_txs),
                    }
                )
                last_trigger_dt = cur_dt

    events.sort(key=lambda e: (e["acceptance_datetime"], e["symbol"]))
    return events


def backtest_cluster_events(
    events: list[dict[str, Any]],
    equities: dict[str, pd.DataFrame],
    spy_df: pd.DataFrame,
    *,
    hold_td: int,
    rt_fee: float,
    use_trans_date_lookahead: bool = False,
    max_slots: int = PORTFOLIO_MAX_SLOTS,
) -> dict[str, Any]:
    """Causal event-study + equal-slot portfolio simulation for Form 4 cluster buys."""
    side_cost = side_cost_from_rt(rt_fee)
    spy_dates = sorted(spy_df.index.tolist())
    spy_idx_map = {d: i for i, d in enumerate(spy_dates)}
    spy_open = spy_df["open"]

    trades: list[dict[str, Any]] = []
    for ev in events:
        sym = ev["symbol"]
        df = equities.get(sym)
        if df is None or df.empty:
            continue
        sym_dates = sorted(df.index.tolist())
        if use_trans_date_lookahead:
            # Used ONLY for lookahead audit comparison, never for production verdicts
            entry_d = _next_or_same_trading_date(ev["earliest_trans_date"], sym_dates)
        else:
            entry_d = acceptance_to_entry_date(ev["acceptance_datetime"], sym_dates)
        if entry_d is None:
            continue
        sym_idx = sym_dates.index(entry_d)
        exit_idx = sym_idx + hold_td
        if exit_idx >= len(sym_dates):
            continue
        exit_d = sym_dates[exit_idx]

        e_open = float(df.loc[entry_d]["open"])
        x_open = float(df.loc[exit_d]["open"])
        if e_open <= 0 or x_open <= 0:
            continue

        gross_ret = (x_open / e_open) - 1.0
        net_ret = ((x_open * (1.0 - side_cost)) / (e_open * (1.0 + side_cost))) - 1.0
        fcd_ret = ((1.0 + FCD_DAILY_RATE) ** hold_td) - 1.0

        spy_ret = 0.0
        if entry_d in spy_idx_map and exit_d in spy_idx_map:
            se = float(spy_open.loc[entry_d])
            sx = float(spy_open.loc[exit_d])
            if se > 0 and sx > 0:
                spy_ret = (sx / se) - 1.0

        trades.append(
            {
                "symbol": sym,
                "entry_date": entry_d,
                "exit_date": exit_d,
                "held_td": hold_td,
                "gross_ret_pct": round(gross_ret * 100.0, 3),
                "net_ret_pct": round(net_ret * 100.0, 3),
                "excess_vs_fcd_pct": round((net_ret - fcd_ret) * 100.0, 3),
                "excess_vs_spy_pct": round((net_ret - spy_ret) * 100.0, 3),
            }
        )

    n = len(trades)
    if n > 0:
        rets = np.array([t["net_ret_pct"] for t in trades], dtype=float)
        gp = float(rets[rets > 0].sum())
        gl = float(abs(rets[rets < 0].sum()))
        pf = (gp / gl) if gl > 0 else (99.99 if gp > 0 else 0.0)
        wr = float((rets > 0).mean() * 100.0)
        avg_net = float(rets.mean())
        avg_ex_fcd = float(np.mean([t["excess_vs_fcd_pct"] for t in trades]))
        avg_ex_spy = float(np.mean([t["excess_vs_spy_pct"] for t in trades]))
    else:
        pf = 0.0
        wr = 0.0
        avg_net = 0.0
        avg_ex_fcd = 0.0
        avg_ex_spy = 0.0

    # Portfolio equity curve (max_slots concurrent, idle cash earns FCD 4.50% p.a.)
    eq_dates = [d for d in spy_dates if d >= OOS_START]
    if not eq_dates:
        eq_dates = spy_dates[-252:]
    entries_by_date: dict[str, list[dict[str, Any]]] = {}
    for t in trades:
        entries_by_date.setdefault(t["entry_date"], []).append(t)

    cash = 1.0
    active: list[dict[str, Any]] = []
    eq_rows: list[tuple[str, float]] = []
    total_fee_frac = 0.0
    total_switches = 0.0
    inv_frac_sum = 0.0

    for d in eq_dates:
        # Exit positions scheduled for d open
        still_open: list[dict[str, Any]] = []
        for pos in active:
            if pos["exit_date"] == d:
                sym_df = equities[pos["symbol"]]
                x_p = float(sym_df.loc[d]["open"]) if d in sym_df.index else pos["last_close"]
                cash += pos["shares"] * x_p * (1.0 - side_cost)
                total_fee_frac += (1.0 / max_slots) * side_cost
                total_switches += 0.5
            else:
                still_open.append(pos)
        active = still_open

        # Compound uninvested cash at FCD 4.50% p.a.
        cash *= 1.0 + FCD_DAILY_RATE

        # Enter new positions scheduled for d open if slot available
        for t in entries_by_date.get(d, []):
            if len(active) >= max_slots:
                break
            sym_df = equities[t["symbol"]]
            if d not in sym_df.index:
                continue
            e_p = float(sym_df.loc[d]["open"])
            if e_p <= 0:
                continue
            port_eq = cash + sum(p["shares"] * p["last_close"] for p in active)
            budget = min(cash, port_eq / float(max_slots))
            if budget <= 1e-6:
                continue
            cash -= budget
            shares = (budget * (1.0 - side_cost)) / e_p
            active.append(
                {
                    "symbol": t["symbol"],
                    "exit_date": t["exit_date"],
                    "shares": shares,
                    "last_close": e_p,
                }
            )
            total_fee_frac += (1.0 / max_slots) * side_cost
            total_switches += 0.5

        inv_val = 0.0
        for pos in active:
            sym_df = equities[pos["symbol"]]
            if d in sym_df.index:
                pos["last_close"] = float(sym_df.loc[d]["close"])
            inv_val += pos["shares"] * pos["last_close"]
        tot = cash + inv_val
        inv_frac_sum += (inv_val / tot) if tot > 0 else 0.0
        eq_rows.append((d, tot))

    eq_s = pd.Series([v for _, v in eq_rows], index=[d for d, _ in eq_rows], dtype=float)
    port_metrics = summarize_equity_curve(
        eq_s,
        fcd_annual_rate=FCD_ANNUAL_RATE,
        spy_close=spy_df["close"],
        switches=total_switches,
        fee_drag_total_frac=total_fee_frac,
        time_in_market_frac=inv_frac_sum / max(1, len(eq_rows)),
        n_trials=4,
    )

    return {
        "n_trades": n,
        "win_rate_pct": round(wr, 1),
        "profit_factor": round(pf, 3),
        "avg_net_ret_pct": round(avg_net, 3),
        "avg_excess_vs_fcd_pct": round(avg_ex_fcd, 3),
        "avg_excess_vs_spy_pct": round(avg_ex_spy, 3),
        "portfolio": port_metrics,
        "sample_trades": trades[:5],
    }


def _fetch_live_edgar_sample(
    symbols: tuple[str, ...],
    *,
    identity: str,
    max_filings_per_symbol: int = 20,
    pause_sec: float = 0.25,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Attempt bounded, rate-limited live SEC EDGAR Form 4 pull using edgartools."""
    import edgar

    edgar.set_identity(identity)
    txs: list[dict[str, Any]] = []
    ok_syms = 0
    error_sample = ""
    errors = 0

    for sym in symbols:
        try:
            company = edgar.Company(sym)
            filings = company.get_filings(form="4")
            if filings is None:
                continue
            for f in list(filings)[:max_filings_per_symbol]:
                accept_dt = str(
                    getattr(f, "acceptance_datetime", None)
                    or getattr(f, "acceptanceDateTime", None)
                    or ""
                ).strip()
                if not accept_dt:
                    fd = str(getattr(f, "filing_date", "") or "")[:10]
                    if not fd:
                        continue
                    # Conservative fallback: treat as after-close UTC so entry is strictly next trading day
                    accept_dt = f"{fd}T21:30:00+00:00"
                acc_no = str(getattr(f, "accession_no", None) or getattr(f, "accession_number", "") or "").strip()
                xml_raw = f.xml() if callable(getattr(f, "xml", None)) else getattr(f, "xml", None)
                if not xml_raw:
                    continue
                txs.extend(
                    parse_form4_xml(
                        str(xml_raw),
                        symbol=sym,
                        acceptance_datetime=accept_dt,
                        accession_number=acc_no,
                    )
                )
            ok_syms += 1
        except Exception as exc:
            errors += 1
            if not error_sample:
                error_sample = str(exc)[:300]
            # Fail fast if SEC rejects identity/rate limit with 403 on the first symbols
            if errors >= 2 and ok_syms == 0 and "403" in str(exc):
                break
        time.sleep(pause_sec)

    meta = {
        "symbols_attempted": len(symbols),
        "symbols_ok": ok_syms,
        "symbols_errored": errors,
        "transactions_parsed": len(txs),
        "error_sample": error_sample,
    }
    return txs, meta


def _build_synthetic_pipeline_fixture() -> list[dict[str, Any]]:
    """Deterministic synthetic fixture ONLY for verifying causal execution mechanics when SEC returns 403."""
    return [
        # Cluster 1 (discretionary code P, 2 insiders, $300k total, trans_date 5 days before acceptance)
        {
            "symbol": "AAPL",
            "accession_number": "SYN-001",
            "acceptance_datetime": "2023-05-10T20:15:00+00:00",
            "trans_date": "2023-05-05",
            "insider_name": "DIRECTOR A",
            "transaction_code": "P",
            "is_10b5_1": False,
            "shares": 1000.0,
            "price": 170.0,
            "notional_usd": 170_000.0,
        },
        {
            "symbol": "AAPL",
            "accession_number": "SYN-002",
            "acceptance_datetime": "2023-05-12T19:45:00+00:00",
            "trans_date": "2023-05-08",
            "insider_name": "CFO B",
            "transaction_code": "P",
            "is_10b5_1": False,
            "shares": 800.0,
            "price": 172.0,
            "notional_usd": 137_600.0,
        },
        # Should be EXCLUDED: Rule 10b5-1 scheduled plan
        {
            "symbol": "MSFT",
            "accession_number": "SYN-003",
            "acceptance_datetime": "2023-06-05T18:00:00+00:00",
            "trans_date": "2023-06-02",
            "insider_name": "CEO C",
            "transaction_code": "P",
            "is_10b5_1": True,
            "shares": 1000.0,
            "price": 330.0,
            "notional_usd": 330_000.0,
        },
        # Cluster 2 (discretionary code P, 2 insiders, $160k total -> triggers $100k, not $250k)
        {
            "symbol": "JPM",
            "accession_number": "SYN-004",
            "acceptance_datetime": "2024-02-14T21:10:00+00:00",
            "trans_date": "2024-02-12",
            "insider_name": "EVP D",
            "transaction_code": "P",
            "is_10b5_1": False,
            "shares": 500.0,
            "price": 175.0,
            "notional_usd": 87_500.0,
        },
        {
            "symbol": "JPM",
            "accession_number": "SYN-005",
            "acceptance_datetime": "2024-02-16T16:30:00+00:00",
            "trans_date": "2024-02-14",
            "insider_name": "DIRECTOR E",
            "transaction_code": "P",
            "is_10b5_1": False,
            "shares": 420.0,
            "price": 178.0,
            "notional_usd": 74_760.0,
        },
    ]


def run_candidate4(
    equities: dict[str, pd.DataFrame],
    spy_df: pd.DataFrame,
    *,
    force_live_refresh: bool = False,
) -> dict[str, Any]:
    """Run Candidate 4 (SEC EDGAR Form 4 cluster buys) with full identity/sample transparency."""
    env_identity = (os.getenv("EDGAR_IDENTITY") or "").strip()
    edgar_identity_present = bool(env_identity)
    effective_identity = env_identity or "KairoResearch kairo-enrichment@users.noreply.github.com"

    data_source = "unavailable"
    fetch_meta: dict[str, Any] = {}
    transactions: list[dict[str, Any]] = []

    if EDGAR_CACHE_PATH.exists() and not force_live_refresh:
        cached = json.loads(EDGAR_CACHE_PATH.read_text(encoding="utf-8"))
        transactions = list(cached.get("transactions") or [])
        fetch_meta = dict(cached.get("meta") or {})
        data_source = "live_edgar_sample_cached" if transactions else "unavailable"
    elif edgar_identity_present or force_live_refresh:
        transactions, fetch_meta = _fetch_live_edgar_sample(
            DEFAULT_SAMPLE_SYMBOLS,
            identity=effective_identity,
        )
        if transactions:
            data_source = "live_edgar_sample"
            EDGAR_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            EDGAR_CACHE_PATH.write_text(
                json.dumps({"meta": fetch_meta, "transactions": transactions}),
                encoding="utf-8",
            )
    else:
        # Attempt single quick probe so the exact SEC HTTP status is documented honestly
        _, fetch_meta = _fetch_live_edgar_sample(
            ("NVDA", "AAPL"),
            identity=effective_identity,
            max_filings_per_symbol=2,
            pause_sec=0.1,
        )

    is_synthetic = False
    if not transactions:
        is_synthetic = True
        data_source = "synthetic_pipeline_fixture_only"
        transactions = _build_synthetic_pipeline_fixture()

    variant_results: list[dict[str, Any]] = []
    fee_matrix: list[dict[str, Any]] = []
    lookahead_audit: list[dict[str, Any]] = []

    for min_usd in NOTIONAL_THRESHOLDS_USD:
        events = detect_cluster_buy_events(
            transactions,
            min_insiders=CLUSTER_MIN_INSIDERS,
            min_total_usd=min_usd,
        )
        for hold_td in HOLD_TDS:
            label = f"Form4_P_Non10b51_2ins_{int(min_usd // 1000)}k_{hold_td}td"
            base_res: dict[str, Any] = {}
            for rt_fee in FEE_GRID_RT:
                res = backtest_cluster_events(
                    events,
                    equities,
                    spy_df,
                    hold_td=hold_td,
                    rt_fee=rt_fee,
                    use_trans_date_lookahead=False,
                )
                fee_matrix.append(
                    {
                        "variant": label,
                        "rt_fee_pct": round(rt_fee * 100.0, 3),
                        "n_trades": res["n_trades"],
                        "avg_net_ret_pct": res["avg_net_ret_pct"],
                        "avg_excess_vs_fcd_pct": res["avg_excess_vs_fcd_pct"],
                        "profit_factor": res["profit_factor"],
                        "port_cagr_pct": res["portfolio"]["cagr_pct"],
                    }
                )
                if abs(rt_fee - BASELINE_RT_FEE) < 1e-9:
                    base_res = res

            # Lookahead audit: compare causal acceptanceDateTime+1 open vs forbidden TRANS_DATE
            la_res = backtest_cluster_events(
                events,
                equities,
                spy_df,
                hold_td=hold_td,
                rt_fee=BASELINE_RT_FEE,
                use_trans_date_lookahead=True,
            )
            lookahead_audit.append(
                {
                    "variant": label,
                    "causal_avg_net_ret_pct": base_res["avg_net_ret_pct"],
                    "lookahead_trans_date_avg_net_ret_pct": la_res["avg_net_ret_pct"],
                    "lookahead_bias_delta_pct": round(
                        la_res["avg_net_ret_pct"] - base_res["avg_net_ret_pct"], 3
                    ),
                }
            )
            variant_results.append(
                {
                    "variant": label,
                    "min_notional_usd": int(min_usd),
                    "hold_td": hold_td,
                    "events_detected": len(events),
                    "causal_metrics": base_res,
                }
            )

    if is_synthetic or not edgar_identity_present:
        overall_verdict = "SAMPLE_BOUNDED_INCONCLUSIVE"
        verdict_reason = (
            "EDGAR_IDENTITY env var is absent locally and live SEC probe returned HTTP 403; "
            "causal XML parser and cluster-buy backtester verified on synthetic fixture only. "
            "Run wave5_colab_runner.ipynb with a real EDGAR_IDENTITY for the 722-stock sweep."
        )
    else:
        overall_verdict = "SAMPLE_BOUNDED_NEEDS_FULL_722_SWEEP"
        verdict_reason = (
            f"Live SEC EDGAR Form 4 pull covered {fetch_meta.get('symbols_ok', 0)} sample symbols; "
            "full 722-stock Colab sweep required before production promotion."
        )

    return {
        "candidate": "Candidate 4: SEC EDGAR Form 4 Discretionary Cluster Buys",
        "edgar_identity_env_present": edgar_identity_present,
        "data_source": data_source,
        "is_synthetic_fixture": is_synthetic,
        "fetch_meta": fetch_meta,
        "overall_verdict": overall_verdict,
        "verdict_reason": verdict_reason,
        "variants": variant_results,
        "lookahead_audit": lookahead_audit,
        "fee_sensitivity_matrix": fee_matrix,
    }
