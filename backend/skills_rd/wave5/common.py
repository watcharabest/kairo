from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

# Hard economic constants (KKP Dime! USD FCD & round-trip friction)
FEE_GRID_RT: tuple[float, ...] = (0.00421, 0.0050, 0.0060)
BASELINE_RT_FEE: float = 0.00421
FCD_ANNUAL_RATE: float = 0.045
FCD_DAILY_RATE: float = (1.0 + FCD_ANNUAL_RATE) ** (1.0 / 252.0) - 1.0

# Walk-forward date boundaries
IS_START: str = "2013-01-01"
IS_END: str = "2021-12-31"
OOS_START: str = "2022-01-01"
STRESS_2022_START: str = "2022-01-01"
STRESS_2022_END: str = "2022-12-31"


def side_cost_from_rt(rt_fee: float) -> float:
    """Convert round-trip fee fraction to exact per-side multiplicative cost."""
    return float(rt_fee) / 2.0


def compute_spy_2state_gate(spy_df: pd.DataFrame) -> pd.Series:
    """Return boolean Series where True == ACTIVE (locked Kairo v0.10.1 2-State SPY Gate).

    ACTIVE when SPY Close > EMA20 AND SPY EMA30 > EMA90.
    CASH otherwise.
    """
    c = spy_df["close"].astype(float)
    ema20 = c.ewm(span=20, adjust=False).mean()
    ema30 = c.ewm(span=30, adjust=False).mean()
    ema90 = c.ewm(span=90, adjust=False).mean()
    return ((c > ema20) & (ema30 > ema90)).fillna(False)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    p = max(1e-12, min(1.0 - 1e-12, p))
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    )


def compute_dsr(daily_rets: np.ndarray, *, n_trials: int = 6) -> float:
    """Compute Deflated Sharpe Ratio (Bailey & Lopez de Prado) using pure math stdlib."""
    arr = np.asarray(daily_rets, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 30:
        return 0.0
    std = float(np.std(arr, ddof=1))
    if std <= 1e-12:
        return 0.0
    mean = float(np.mean(arr))
    sr = mean / std
    z = (arr - mean) / std
    skew = float(np.mean(z**3))
    kurt = float(np.mean(z**4))
    emc = 0.5772156649015329
    m = max(2, int(n_trials))
    sr_star = math.sqrt(1.0 / max(1, n - 1)) * (
        (1.0 - emc) * _norm_ppf(1.0 - 1.0 / m)
        + emc * _norm_ppf(1.0 - 1.0 / (m * math.e))
    )
    denom_sq = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr**2)
    if denom_sq <= 1e-12:
        return 0.0
    z_stat = ((sr - sr_star) * math.sqrt(n - 1)) / math.sqrt(denom_sq)
    return round(_norm_cdf(z_stat), 4)


def slice_window(eq: pd.Series, start: str, end: str | None = None) -> pd.Series:
    """Slice equity curve [start, end] inclusive and re-normalize to 1.0 at window start."""
    s = eq.dropna().sort_index()
    if s.empty:
        return s
    mask = s.index >= start
    if end is not None:
        mask = mask & (s.index <= end)
    sub = s.loc[mask]
    if sub.empty:
        return sub
    base = float(sub.iloc[0])
    if base <= 0.0 or not math.isfinite(base):
        return sub
    return sub / base


def summarize_equity_curve(
    eq: pd.Series,
    *,
    fcd_annual_rate: float = FCD_ANNUAL_RATE,
    spy_close: pd.Series | None = None,
    switches: float = 0.0,
    fee_drag_total_frac: float = 0.0,
    time_in_market_frac: float = 0.0,
    n_trials: int = 6,
) -> dict[str, Any]:
    """Compute standardized walk-forward performance metrics for an equity curve."""
    s = eq.dropna().sort_index()
    if len(s) < 2:
        return {
            "days": int(len(s)),
            "years": 0.0,
            "total_ret_pct": 0.0,
            "cagr_pct": 0.0,
            "fcd_cagr_pct": round(fcd_annual_rate * 100.0, 2),
            "net_alpha_vs_fcd_pct": round(-fcd_annual_rate * 100.0, 2),
            "max_dd_pct": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "dsr": 0.0,
            "switches_per_yr": 0.0,
            "annual_fee_drag_pct": 0.0,
            "time_in_market_pct": round(time_in_market_frac * 100.0, 2),
            "corr_spy": 0.0,
        }

    days = int(len(s))
    years = max(1e-6, (days - 1) / 252.0)
    total_mult = float(s.iloc[-1]) / max(1e-12, float(s.iloc[0]))
    total_ret_pct = (total_mult - 1.0) * 100.0
    cagr_pct = ((total_mult ** (1.0 / years)) - 1.0) * 100.0
    fcd_cagr_pct = fcd_annual_rate * 100.0
    net_alpha_vs_fcd_pct = cagr_pct - fcd_cagr_pct

    dd = (s / s.cummax()) - 1.0
    max_dd_pct = abs(float(dd.min())) * 100.0

    d_rets = s.pct_change().dropna()
    mean_d = float(d_rets.mean()) if len(d_rets) > 0 else 0.0
    std_d = float(d_rets.std(ddof=1)) if len(d_rets) > 1 else 0.0
    sharpe = (mean_d / std_d) * math.sqrt(252.0) if std_d > 1e-12 else 0.0

    downside = d_rets[d_rets < 0.0]
    if len(downside) > 0:
        downside_dev = math.sqrt(float(np.mean(np.square(downside.to_numpy()))))
        sortino = (mean_d / downside_dev) * math.sqrt(252.0) if downside_dev > 1e-12 else 0.0
    else:
        sortino = 0.0 if mean_d <= 0.0 else 99.99

    calmar = (cagr_pct / max_dd_pct) if max_dd_pct > 1e-6 else 0.0
    dsr = compute_dsr(d_rets.to_numpy(), n_trials=n_trials)

    corr_spy = 0.0
    if spy_close is not None and len(d_rets) > 20:
        spy_rets = spy_close.astype(float).reindex(s.index).pct_change().dropna()
        joined = pd.concat([d_rets, spy_rets], axis=1).dropna()
        if len(joined) > 20 and joined.iloc[:, 0].std() > 1e-12 and joined.iloc[:, 1].std() > 1e-12:
            corr_spy = float(joined.iloc[:, 0].corr(joined.iloc[:, 1]))

    return {
        "days": days,
        "years": round(years, 3),
        "total_ret_pct": round(total_ret_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "fcd_cagr_pct": round(fcd_cagr_pct, 2),
        "net_alpha_vs_fcd_pct": round(net_alpha_vs_fcd_pct, 2),
        "max_dd_pct": round(max_dd_pct, 2),
        "sharpe": round(sharpe, 2),
        "sortino": round(sortino, 2),
        "calmar": round(calmar, 2),
        "dsr": round(dsr, 4),
        "switches_per_yr": round(switches / years, 2),
        "annual_fee_drag_pct": round((fee_drag_total_frac * 100.0) / years, 2),
        "time_in_market_pct": round(time_in_market_frac * 100.0, 2),
        "corr_spy": round(corr_spy, 3),
    }


def compute_cash_slice_metrics(
    daily_rets: pd.Series,
    cash_mask: pd.Series,
    *,
    fcd_annual_rate: float = FCD_ANNUAL_RATE,
) -> dict[str, Any]:
    """Compound strategy returns specifically on days when Kairo 2-State SPY Gate is in CASH."""
    idx = daily_rets.index.intersection(cash_mask.index)
    r = daily_rets.reindex(idx)
    m = cash_mask.reindex(idx).fillna(False).astype(bool)
    cash_r = r.loc[m].dropna()
    n_days = int(len(cash_r))
    if n_days < 2:
        return {
            "cash_days": n_days,
            "ann_ret_pct": 0.0,
            "fcd_ann_pct": round(fcd_annual_rate * 100.0, 2),
            "excess_vs_fcd_pct": round(-fcd_annual_rate * 100.0, 2),
            "max_dd_pct": 0.0,
        }
    eq = (1.0 + cash_r).cumprod()
    yrs = max(1e-6, n_days / 252.0)
    ann_ret = ((float(eq.iloc[-1]) ** (1.0 / yrs)) - 1.0) * 100.0
    max_dd = abs(float(((eq / eq.cummax()) - 1.0).min())) * 100.0
    return {
        "cash_days": n_days,
        "ann_ret_pct": round(ann_ret, 2),
        "fcd_ann_pct": round(fcd_annual_rate * 100.0, 2),
        "excess_vs_fcd_pct": round(ann_ret - fcd_annual_rate * 100.0, 2),
        "max_dd_pct": round(max_dd, 2),
    }


def fee_breakeven_summary(rt_fee: float = BASELINE_RT_FEE, fcd_annual_rate: float = FCD_ANNUAL_RATE) -> dict[str, float]:
    """Verify exact calendar and trading days of FCD carry consumed by one round-trip trade."""
    cal_days = (rt_fee / fcd_annual_rate) * 365.0
    td_days = (rt_fee / fcd_annual_rate) * 252.0
    return {
        "rt_fee_pct": round(rt_fee * 100.0, 3),
        "fcd_annual_pct": round(fcd_annual_rate * 100.0, 2),
        "breakeven_calendar_days": round(cal_days, 1),
        "breakeven_trading_days": round(td_days, 1),
    }
