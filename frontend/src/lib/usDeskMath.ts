export const US_DESK_SLEEVE_CODE = "US_DESK_U1_US_TREND_CONT";
export const DIME_FEE_RATE_PER_SIDE = 0.001605; // 0.15% + 7% VAT
export const DIME_MIN_SHARE_PRICE_USD = 6.67;
export const SL_ATR_MULT = 2.0;
export const TP_ATR_MULT = 5.0; // 2.5R, BE_OFF pure 3-exit
export const DEFAULT_TIME_STOP_TRADING_DAYS = 25;
export const DEFAULT_SLOT_USD = 184.0;
export const DEFAULT_RISK_CAP_PCT = 0.06;
export const MAX_CHASE_WARN_PCT = 0.03;
export const FCD_ANNUAL_RATE = 0.045;
export const FCD_25TD_HURDLE_PCT = ((1 + FCD_ANNUAL_RATE) ** (25 / 252) - 1) * 100;

export interface TimeMachineMcSnapshot {
  status: string;
  n_replays?: number;
  horizon_td?: number;
  fee_rt_pct?: number;
  tp_hit_prob?: number;
  sl_hit_prob?: number;
  time_stop_prob?: number;
  win_prob?: number;
  beats_fcd_prob?: number;
  expected_net_return_pct?: number;
  median_net_return_pct?: number;
  expected_r?: number;
  fcd_hurdle_pct?: number;
}

export interface EdgarCatalystsSnapshot {
  status: string;
  lookback_days?: number;
  recent_8k_count?: number;
  recent_form4_count?: number;
  discretionary_buy_insiders_count?: number;
  discretionary_buy_total_usd?: number;
  cluster_buy_signal?: boolean;
  error?: string | null;
}

export interface EnrichmentSnapshotRow {
  id?: string;
  as_of_date: string;
  symbol: string;
  ohlcv_provider?: string;
  edgar_catalysts?: EdgarCatalystsSnapshot | null;
  time_machine_mc?: TimeMachineMcSnapshot | null;
}

export interface HaaSleeveSnapshotRow {
  id?: string;
  as_of_date: string;
  sleeve_code: string;
  is_month_end_rebalance: boolean;
  canary_symbol: string;
  canary_score_13612u: number | null;
  canary_risk_on: boolean;
  etf_scores: Record<string, number | null>;
  target_weights: Record<string, number>;
  fcd_cash_weight: number;
  fcd_annual_rate: number;
  rt_fee_rate: number;
  rationale: string;
}

export interface USDeskBlockedCandidate {
  symbol: string;
  earnings_date: string;
  trading_days_to_earnings: number;
  session?: string | null;
  source?: string | null;
  reason: string;
}

export interface USDeskScanRow {
  id: string;
  run_id: string | null;
  scan_date: string;
  sleeve_code: string;
  ranker_code?: string;
  desk_status: "ACTIVE" | "CASH";
  cash_gate_reason: string;
  spy_close: number | null;
  spy_ema20: number | null;
  spy_ema30: number | null;
  spy_ema90: number | null;
  spy_roc20: number | null;
  macro_regime_score: number;
  universe_count: number;
  eligible_count: number;
  candidates_count: number;
  earnings_shield_enabled?: boolean;
  earnings_shield_window_td?: number;
  earnings_shield_source?: string;
  earnings_shield_blocked_count?: number;
  earnings_shield_blocked?: USDeskBlockedCandidate[];
  created_at: string;
}

export interface USDeskCandidateRow {
  id: string;
  scan_id: string;
  scan_date: string;
  sleeve_code: string;
  rank: number;
  symbol: string;
  close_price: number;
  atr14: number;
  atr_pct: number;
  rsi14: number;
  vol_ratio: number;
  rs_60: number;
  planned_entry: number;
  planned_sl: number;
  planned_tp: number;
  stop_dist_pct: number;
  conviction_score: number;
  macro_regime_score: number;
  stock_volume_score: number;
  tie_breaker_score: number;
  suggested_notional_usd: number;
  suggested_shares: number;
  suggested_risk_usd: number;
  radar_only?: boolean;
  execution_status?: string;
  indicators?: Record<string, number | string | boolean | null>;
}

export interface USDeskPositionRow {
  id: string;
  candidate_id: string | null;
  sleeve_code: string;
  symbol: string;
  status: "OPEN" | "EXIT_SIGNALED" | "CLOSED";
  signal_close_price: number;
  actual_entry_price: number;
  entry_gap_pct: number;
  chase_warning: boolean;
  atr14_at_entry: number;
  stop_loss: number;
  target_price: number;
  notional_usd: number;
  shares: number;
  entry_date: string;
  time_stop_date: string;
  time_stop_trading_days: number;
  exit_signal_reason: "TP_HIT" | "SL_HIT" | "TIME_STOP_25TD" | null;
  exit_signal_price: number | null;
  exit_signal_at: string | null;
  exit_alert_sent_at: string | null;
  exit_alert_status: string | null;
  actual_exit_price: number | null;
  actual_exit_date: string | null;
  used_free_quota_leg: boolean;
  dime_fee_usd: number | null;
  realized_pnl_usd: number | null;
  realized_pnl_pct: number | null;
  realized_r: number | null;
  close_reason: string | null;
  note: string | null;
  opened_at: string;
  closed_at: string | null;
}

const NYSE_HOLIDAYS: Record<number, Set<string>> = {
  2026: new Set([
    "2026-01-01",
    "2026-01-19",
    "2026-02-16",
    "2026-04-03",
    "2026-05-25",
    "2026-06-19",
    "2026-07-03",
    "2026-09-07",
    "2026-11-26",
    "2026-12-25",
  ]),
  2027: new Set([
    "2027-01-01",
    "2027-01-18",
    "2027-02-15",
    "2027-03-26",
    "2027-05-31",
    "2027-06-18",
    "2027-07-05",
    "2027-09-06",
    "2027-11-25",
    "2027-12-24",
  ]),
  2028: new Set([
    "2028-01-17",
    "2028-02-21",
    "2028-04-14",
    "2028-05-29",
    "2028-06-19",
    "2028-07-04",
    "2028-09-04",
    "2028-11-23",
    "2028-12-25",
  ]),
};

function toIsoUtc(d: Date): string {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function isNyseTradingDayIso(isoDate: string): boolean {
  const parts = isoDate.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return false;
  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const wd = d.getUTCDay();
  if (wd === 0 || wd === 6) return false;
  const hols = NYSE_HOLIDAYS[parts[0]];
  if (hols && hols.has(toIsoUtc(d))) return false;
  return true;
}

export function addUsTradingDaysIso(
  entryDateIso: string,
  tradingDays = DEFAULT_TIME_STOP_TRADING_DAYS
): string {
  const parts = entryDateIso.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) {
    return entryDateIso;
  }
  const cur = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  let remaining = Math.max(0, Math.floor(tradingDays));
  while (remaining > 0) {
    cur.setUTCDate(cur.getUTCDate() + 1);
    if (isNyseTradingDayIso(toIsoUtc(cur))) {
      remaining -= 1;
    }
  }
  return toIsoUtc(cur);
}

export function countUsTradingDaysHeld(entryDateIso: string, todayIso?: string): number {
  const startParts = entryDateIso.slice(0, 10).split("-").map(Number);
  const endStr = todayIso ? todayIso.slice(0, 10) : toIsoUtc(new Date());
  const endParts = endStr.split("-").map(Number);
  if (
    startParts.length !== 3 ||
    endParts.length !== 3 ||
    startParts.some((n) => !Number.isFinite(n)) ||
    endParts.some((n) => !Number.isFinite(n))
  ) {
    return 0;
  }
  const cur = new Date(Date.UTC(startParts[0], startParts[1] - 1, startParts[2]));
  const end = new Date(Date.UTC(endParts[0], endParts[1] - 1, endParts[2]));
  if (end <= cur) return 0;
  let count = 0;
  while (cur < end) {
    cur.setUTCDate(cur.getUTCDate() + 1);
    if (isNyseTradingDayIso(toIsoUtc(cur))) {
      count += 1;
    }
  }
  return count;
}

export function computeCapRiskSizing(
  entryPrice: number,
  stopLoss: number,
  slotUsd = DEFAULT_SLOT_USD,
  riskCapPct = DEFAULT_RISK_CAP_PCT
): { notionalUsd: number; shares: number; riskUsd: number; stopDistPct: number } {
  if (
    !Number.isFinite(entryPrice) ||
    !Number.isFinite(stopLoss) ||
    entryPrice <= 0 ||
    stopLoss <= 0 ||
    stopLoss >= entryPrice ||
    slotUsd <= 0
  ) {
    return { notionalUsd: 0, shares: 0, riskUsd: 0, stopDistPct: 0 };
  }
  const stopDistPct = (entryPrice - stopLoss) / entryPrice;
  const notionalUsd = Math.min(slotUsd, (slotUsd * riskCapPct) / stopDistPct);
  const shares = notionalUsd / entryPrice;
  const riskUsd = notionalUsd * stopDistPct;
  return {
    notionalUsd: Number(notionalUsd.toFixed(2)),
    shares: Number(shares.toFixed(6)),
    riskUsd: Number(riskUsd.toFixed(2)),
    stopDistPct: Number(stopDistPct.toFixed(6)),
  };
}

export function previewConfirmedFill(params: {
  actualEntryPrice: number;
  signalClosePrice: number;
  atr14: number;
  entryDateIso: string;
  slotUsd?: number;
}) {
  const { actualEntryPrice, signalClosePrice, atr14, entryDateIso } = params;
  const slotUsd = params.slotUsd ?? DEFAULT_SLOT_USD;
  if (!Number.isFinite(actualEntryPrice) || actualEntryPrice <= 0 || !Number.isFinite(atr14) || atr14 <= 0) {
    return null;
  }
  const stopLoss = actualEntryPrice - SL_ATR_MULT * atr14;
  if (stopLoss <= 0) return null;
  const targetPrice = actualEntryPrice + TP_ATR_MULT * atr14;
  const entryGapPct =
    signalClosePrice > 0 ? ((actualEntryPrice - signalClosePrice) / signalClosePrice) * 100 : 0;
  const chaseWarning =
    signalClosePrice > 0 &&
    (actualEntryPrice > signalClosePrice * (1 + MAX_CHASE_WARN_PCT) ||
      actualEntryPrice < signalClosePrice - 1.5 * atr14);
  const timeStopDate = addUsTradingDaysIso(entryDateIso, DEFAULT_TIME_STOP_TRADING_DAYS);
  const sizing = computeCapRiskSizing(actualEntryPrice, stopLoss, slotUsd, DEFAULT_RISK_CAP_PCT);

  return {
    stopLoss: Number(stopLoss.toFixed(2)),
    targetPrice: Number(targetPrice.toFixed(2)),
    entryGapPct: Number(entryGapPct.toFixed(2)),
    chaseWarning,
    timeStopDate,
    sizing,
  };
}

export function previewClosePnl(params: {
  entryPrice: number;
  exitPrice: number;
  shares: number;
  stopLoss: number;
  usedFreeQuotaLeg: boolean;
}) {
  const { entryPrice, exitPrice, shares, stopLoss, usedFreeQuotaLeg } = params;
  if (
    !Number.isFinite(entryPrice) ||
    !Number.isFinite(exitPrice) ||
    !Number.isFinite(shares) ||
    entryPrice <= 0 ||
    exitPrice <= 0 ||
    shares <= 0
  ) {
    return null;
  }
  const entryNotional = entryPrice * shares;
  const exitNotional = exitPrice * shares;
  const entryFee = usedFreeQuotaLeg ? 0 : entryNotional * DIME_FEE_RATE_PER_SIDE;
  const exitFee = exitNotional * DIME_FEE_RATE_PER_SIDE;
  const totalFee = entryFee + exitFee;
  const grossPnl = (exitPrice - entryPrice) * shares;
  const netPnl = grossPnl - totalFee;
  const netPct = entryNotional > 0 ? (netPnl / entryNotional) * 100 : 0;
  const riskUsd = (entryPrice - stopLoss) * shares;
  const realizedR = riskUsd > 0 ? netPnl / riskUsd : 0;
  return {
    feeUsd: Number(totalFee.toFixed(2)),
    netPnlUsd: Number(netPnl.toFixed(2)),
    netPnlPct: Number(netPct.toFixed(2)),
    realizedR: Number(realizedR.toFixed(2)),
  };
}

export type UsMarketSession = "PRE_MARKET" | "REGULAR" | "AFTER_HOURS" | "CLOSED";

export interface UsMarketSessionInfo {
  session: UsMarketSession;
  isOpen: boolean;
  isRegularHours: boolean;
  label: string;
  shortLabel: string;
  nyDateIso: string;
  nyTimeLabel: string;
  pollIntervalMs: number | null;
}

export interface LiveQuoteEntry {
  symbol: string;
  price: number;
  change: number | null;
  changePct: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  prevClose: number | null;
  quoteTimeUtc: string | null;
  source: "finnhub" | "supabase";
}

export interface SpySeriesPoint {
  date: string;
  close: number;
  ema20: number | null;
  ema30: number | null;
  ema90: number | null;
}

export interface LiveQuotesResponse {
  status: "ok";
  generatedAt: string;
  finnhubConfigured: boolean;
  source: "finnhub" | "mixed" | "supabase";
  session: UsMarketSessionInfo;
  quotes: Record<string, LiveQuoteEntry>;
  spySeries: SpySeriesPoint[];
}

export function getUsMarketSession(now: Date = new Date()): UsMarketSessionInfo {
  let nyDateIso = toIsoUtc(now);
  let hour = 0;
  let minute = 0;

  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(now);

    const map: Record<string, string> = {};
    for (const p of parts) {
      map[p.type] = p.value;
    }
    if (map.year && map.month && map.day) {
      nyDateIso = `${map.year}-${map.month}-${map.day}`;
    }
    hour = Number(map.hour ?? 0);
    minute = Number(map.minute ?? 0);
  } catch {
    // Fallback to UTC if timezone formatting is unavailable
    hour = now.getUTCHours();
    minute = now.getUTCMinutes();
  }

  const normalizedHour = hour === 24 ? 0 : hour;
  const hh = String(normalizedHour).padStart(2, "0");
  const mm = String(minute).padStart(2, "0");
  const nyTimeLabel = `${hh}:${mm} ET`;
  const totalMinutes = normalizedHour * 60 + minute;

  if (!isNyseTradingDayIso(nyDateIso)) {
    return {
      session: "CLOSED",
      isOpen: false,
      isRegularHours: false,
      label: "MARKET CLOSED — LAST SESSION",
      shortLabel: "CLOSED",
      nyDateIso,
      nyTimeLabel,
      pollIntervalMs: null,
    };
  }

  if (totalMinutes >= 240 && totalMinutes < 570) {
    return {
      session: "PRE_MARKET",
      isOpen: true,
      isRegularHours: false,
      label: "PRE-MARKET LIVE",
      shortLabel: "PRE-MKT",
      nyDateIso,
      nyTimeLabel,
      pollIntervalMs: 10_000,
    };
  }

  if (totalMinutes >= 570 && totalMinutes < 960) {
    return {
      session: "REGULAR",
      isOpen: true,
      isRegularHours: true,
      label: "US MARKET LIVE",
      shortLabel: "LIVE",
      nyDateIso,
      nyTimeLabel,
      pollIntervalMs: 10_000,
    };
  }

  if (totalMinutes >= 960 && totalMinutes < 1200) {
    return {
      session: "AFTER_HOURS",
      isOpen: true,
      isRegularHours: false,
      label: "AFTER-HOURS LIVE",
      shortLabel: "AFTER-HRS",
      nyDateIso,
      nyTimeLabel,
      pollIntervalMs: 10_000,
    };
  }

  return {
    session: "CLOSED",
    isOpen: false,
    isRegularHours: false,
    label: "MARKET CLOSED — LAST SESSION",
    shortLabel: "CLOSED",
    nyDateIso,
    nyTimeLabel,
    pollIntervalMs: null,
  };
}

/**
 * SMA-seeded Exponential Moving Average matching backend/app/engine/rules/ema_pullback.py::compute_ema.
 * Indices before (period - 1) return null; index (period - 1) is the seed SMA.
 */
export function computeEmaSeries(values: number[], period: number): Array<number | null> {
  const out: Array<number | null> = new Array(values.length).fill(null);
  if (period <= 0 || values.length < period) {
    return out;
  }
  const k = 2.0 / (period + 1);
  let sum = 0;
  for (let i = 0; i < period; i += 1) {
    sum += values[i];
  }
  let prev = sum / period;
  out[period - 1] = prev;
  for (let i = period; i < values.length; i += 1) {
    const next = (values[i] - prev) * k + prev;
    out[i] = next;
    prev = next;
  }
  return out;
}
