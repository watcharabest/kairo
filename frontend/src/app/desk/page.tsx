"use client";

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AnimatePresence, motion } from "motion/react";
import { RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { ClosePositionModal, ConfirmFillModal } from "@/components/desk/DeskModals";
import { EnrichmentBadges } from "@/components/desk/EnrichmentBadges";
import { PositionTrackBar } from "@/components/desk/PositionTrackBar";
import { SpyTrendSparkline } from "@/components/desk/SpyTrendSparkline";
import { AnimatedNumber, STAGGER_CONTAINER, STAGGER_ITEM } from "@/components/motion";
import { useLiveMarketQuotes } from "@/hooks/useLiveMarketQuotes";
import { getSupabaseClient } from "@/lib/supabase";
import {
  DEFAULT_RISK_CAP_PCT,
  DEFAULT_SLOT_USD,
  DEFAULT_TIME_STOP_TRADING_DAYS,
  US_DESK_SLEEVE_CODE,
  computeCapRiskSizing,
  countUsTradingDaysHeld,
  previewClosePnl,
  type EnrichmentSnapshotRow,
  type HaaSleeveSnapshotRow,
  type SpySeriesPoint,
  type USDeskCandidateRow,
  type USDeskPositionRow,
  type USDeskScanRow,
} from "@/lib/usDeskMath";

const SLOT_STORAGE_KEY = "kairo_us_desk_slot_usd";
const SLOT_PRESETS = [150, 184, 250, 500] as const;
const CONFIGURED_US_DESK_UNIVERSE_SIZE = 722;
const US_DESK_UNIVERSE_LABEL = "U2_EXPANDED_ATR2";

function formatUsd(val: number): string {
  return `$${val.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatSignedUsd(val: number): string {
  const sign = val > 0 ? "+" : val < 0 ? "-" : "";
  return `${sign}${formatUsd(Math.abs(val))}`;
}

function formatSignedPct(val: number, decimals = 2): string {
  const sign = val > 0 ? "+" : val < 0 ? "-" : "";
  return `${sign}${Math.abs(val).toFixed(decimals)}%`;
}

function formatExitReason(reason: string | null | undefined): string {
  switch (String(reason ?? "").toUpperCase()) {
    case "TP_HIT":
      return "Take Profit";
    case "SL_HIT":
      return "Stop Loss";
    case "TIME_STOP_25TD":
      return "25-Day Time Stop";
    case "MANUAL_CLOSE":
      return "Manual Close";
    default:
      return "Closed";
  }
}

function buildDemoSpySeries(
  spyClose: number,
  ema20End: number,
  ema30End: number,
  ema90End: number,
  mode: "active" | "cash" | "open"
): SpySeriesPoint[] {
  const points: SpySeriesPoint[] = [];
  const total = 60;
  const startClose = mode === "cash" ? spyClose + 16 : spyClose - 24;
  const startEma20 = mode === "cash" ? ema20End + 11 : ema20End - 19;
  const startEma30 = mode === "cash" ? ema30End + 8 : ema30End - 16;
  const startEma90 = ema90End - 9;

  for (let i = 0; i < total; i += 1) {
    const t = i / (total - 1);
    const wave =
      Math.sin(i * 0.34) * (mode === "cash" ? 3.2 : 2.6) +
      Math.cos(i * 0.19) * 1.4;
    const damp = 1 - Math.pow(t, 3);
    const d = new Date(Date.UTC(2026, 8, 25 + Math.round(i * 1.42)));
    points.push({
      date: d.toISOString().slice(0, 10),
      close: Number((startClose + (spyClose - startClose) * t + wave * damp).toFixed(2)),
      ema20: Number((startEma20 + (ema20End - startEma20) * t + wave * 0.32 * damp).toFixed(2)),
      ema30: Number((startEma30 + (ema30End - startEma30) * t + wave * 0.2 * damp).toFixed(2)),
      ema90: Number((startEma90 + (ema90End - startEma90) * t).toFixed(2)),
    });
  }
  return points;
}

function buildDemoFixtures(mode: "active" | "cash" | "open") {
  const scanActive: USDeskScanRow = {
    id: "demo-scan-1",
    run_id: "demo-run-1",
    scan_date: "2026-12-18",
    sleeve_code: US_DESK_SLEEVE_CODE,
    desk_status: mode === "cash" ? "CASH" : "ACTIVE",
    cash_gate_reason:
      mode === "cash"
        ? "SPY CASH: Close (582.10) <= EMA20 (589.40); short-term trend rollover, hold USD in Dime! FCD."
        : "SPY ACTIVE: EMA30 (585.20) > EMA90 (568.10) and Close (596.40) > EMA20 (589.80).",
    spy_close: mode === "cash" ? 582.1 : 596.4,
    spy_ema20: mode === "cash" ? 589.4 : 589.8,
    spy_ema30: 585.2,
    spy_ema90: 568.1,
    spy_roc20: mode === "cash" ? -0.012 : 0.024,
    macro_regime_score: mode === "cash" ? 5.4 : 11.5,
    universe_count: CONFIGURED_US_DESK_UNIVERSE_SIZE,
    eligible_count: mode === "cash" ? 412 : 412,
    candidates_count: mode === "cash" ? 0 : 3,
    ranker_code: "R5_CALM_PULLBACK_COMPOSITE",
    earnings_shield_enabled: true,
    earnings_shield_window_td: 5,
    earnings_shield_source: mode === "cash" ? "standby_cash" : "finnhub_bulk",
    earnings_shield_blocked_count: mode === "cash" ? 0 : 1,
    earnings_shield_blocked:
      mode === "cash"
        ? []
        : [
            {
              symbol: "NVDA",
              earnings_date: "2026-12-23",
              trading_days_to_earnings: 3,
              session: "amc",
              source: "finnhub_bulk",
              reason: "Earnings on 2026-12-23 (3 US trading days away <= K=5 shield)",
            },
          ],
    created_at: "2026-12-18T14:47:12Z",
  };

  const candidates: USDeskCandidateRow[] =
    mode === "cash"
      ? [
          {
            id: "demo-radar-1",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 1,
            symbol: "CAT",
            close_price: 382.5,
            atr14: 9.8,
            atr_pct: 2.56,
            rsi14: 61.2,
            vol_ratio: 1.42,
            rs_60: 0.084,
            planned_entry: 382.5,
            planned_sl: 362.9,
            planned_tp: 431.5,
            stop_dist_pct: 0.0512,
            conviction_score: 88.5,
            macro_regime_score: 5.4,
            stock_volume_score: 12.0,
            tie_breaker_score: -0.62,
            suggested_notional_usd: 184,
            suggested_shares: 0.481046,
            suggested_risk_usd: 9.43,
            radar_only: true,
            execution_status: "BLOCKED_BY_GATE_2",
            indicators: { radar_only: true, execution_status: "BLOCKED_BY_GATE_2" },
          },
          {
            id: "demo-radar-2",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 2,
            symbol: "AVGO",
            close_price: 218.4,
            atr14: 7.9,
            atr_pct: 3.62,
            rsi14: 58.6,
            vol_ratio: 1.18,
            rs_60: 0.062,
            planned_entry: 218.4,
            planned_sl: 202.6,
            planned_tp: 257.9,
            stop_dist_pct: 0.0723,
            conviction_score: 74.2,
            macro_regime_score: 5.4,
            stock_volume_score: 12.0,
            tie_breaker_score: -0.78,
            suggested_notional_usd: 152.61,
            suggested_shares: 0.698764,
            suggested_risk_usd: 11.04,
            radar_only: true,
            execution_status: "BLOCKED_BY_GATE_2",
            indicators: { radar_only: true, execution_status: "BLOCKED_BY_GATE_2" },
          },
          {
            id: "demo-radar-3",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 3,
            symbol: "AMZN",
            close_price: 224.0,
            atr14: 5.2,
            atr_pct: 2.32,
            rsi14: 56.4,
            vol_ratio: 0.96,
            rs_60: 0.041,
            planned_entry: 224.0,
            planned_sl: 213.6,
            planned_tp: 250.0,
            stop_dist_pct: 0.0464,
            conviction_score: 68.1,
            macro_regime_score: 5.4,
            stock_volume_score: 12.0,
            tie_breaker_score: -0.84,
            suggested_notional_usd: 184,
            suggested_shares: 0.821429,
            suggested_risk_usd: 8.54,
            radar_only: true,
            execution_status: "BLOCKED_BY_GATE_2",
            indicators: { radar_only: true, execution_status: "BLOCKED_BY_GATE_2" },
          },
        ]
      : [
          {
            id: "demo-cand-1",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 1,
            symbol: "CAT",
            close_price: 382.5,
            atr14: 9.8,
            atr_pct: 2.56,
            rsi14: 61.2,
            vol_ratio: 1.42,
            rs_60: 0.084,
            planned_entry: 382.5,
            planned_sl: 362.9,
            planned_tp: 431.5,
            stop_dist_pct: 0.0512,
            conviction_score: 78.33,
            macro_regime_score: 11.5,
            stock_volume_score: 12.0,
            tie_breaker_score: 60.6,
            suggested_notional_usd: 184,
            suggested_shares: 0.481046,
            suggested_risk_usd: 9.43,
          },
          {
            id: "demo-cand-2",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 2,
            symbol: "AVGO",
            close_price: 218.4,
            atr14: 7.9,
            atr_pct: 3.62,
            rsi14: 58.6,
            vol_ratio: 1.18,
            rs_60: 0.062,
            planned_entry: 218.4,
            planned_sl: 202.6,
            planned_tp: 257.9,
            stop_dist_pct: 0.0723,
            conviction_score: 78.33,
            macro_regime_score: 11.5,
            stock_volume_score: 12.0,
            tie_breaker_score: 51.3,
            suggested_notional_usd: 152.61,
            suggested_shares: 0.698764,
            suggested_risk_usd: 11.04,
          },
          {
            id: "demo-cand-3",
            scan_id: "demo-scan-1",
            scan_date: "2026-12-18",
            sleeve_code: US_DESK_SLEEVE_CODE,
            rank: 3,
            symbol: "AMZN",
            close_price: 224.0,
            atr14: 5.2,
            atr_pct: 2.32,
            rsi14: 56.4,
            vol_ratio: 0.82,
            rs_60: 0.041,
            planned_entry: 224.0,
            planned_sl: 213.6,
            planned_tp: 250.0,
            stop_dist_pct: 0.0464,
            conviction_score: 70.53,
            macro_regime_score: 11.5,
            stock_volume_score: 9.66,
            tie_breaker_score: 39.2,
            suggested_notional_usd: 184,
            suggested_shares: 0.821429,
            suggested_risk_usd: 8.54,
          },
        ];

  const activePosition: USDeskPositionRow | null =
    mode === "open"
      ? {
          id: "demo-open-1",
          candidate_id: "demo-cand-1",
          sleeve_code: US_DESK_SLEEVE_CODE,
          symbol: "CAT",
          status: "OPEN",
          signal_close_price: 382.5,
          actual_entry_price: 384.0,
          entry_gap_pct: 0.39,
          chase_warning: false,
          atr14_at_entry: 9.8,
          stop_loss: 364.4,
          target_price: 433.0,
          notional_usd: 184.0,
          shares: 0.479167,
          entry_date: "2026-12-10",
          time_stop_date: "2027-01-19",
          time_stop_trading_days: DEFAULT_TIME_STOP_TRADING_DAYS,
          exit_signal_reason: null,
          exit_signal_price: null,
          exit_signal_at: null,
          exit_alert_sent_at: null,
          exit_alert_status: null,
          actual_exit_price: null,
          actual_exit_date: null,
          used_free_quota_leg: false,
          dime_fee_usd: null,
          realized_pnl_usd: null,
          realized_pnl_pct: null,
          realized_r: null,
          close_reason: null,
          note: "Filled at Dime! regular session open",
          opened_at: "2026-12-10T14:40:00Z",
          closed_at: null,
        }
      : null;

  const closedPositions: USDeskPositionRow[] = [
    {
      id: "demo-closed-1",
      candidate_id: null,
      sleeve_code: US_DESK_SLEEVE_CODE,
      symbol: "MSFT",
      status: "CLOSED",
      signal_close_price: 412.0,
      actual_entry_price: 412.5,
      entry_gap_pct: 0.12,
      chase_warning: false,
      atr14_at_entry: 8.2,
      stop_loss: 396.1,
      target_price: 453.5,
      notional_usd: 184.0,
      shares: 0.446061,
      entry_date: "2026-10-12",
      time_stop_date: "2026-11-16",
      time_stop_trading_days: 25,
      exit_signal_reason: "TP_HIT",
      exit_signal_price: 454.1,
      exit_signal_at: "2026-11-04T15:30:00Z",
      exit_alert_sent_at: "2026-11-04T15:30:02Z",
      exit_alert_status: "sent",
      actual_exit_price: 453.8,
      actual_exit_date: "2026-11-04",
      used_free_quota_leg: true,
      dime_fee_usd: 0.33,
      realized_pnl_usd: 18.09,
      realized_pnl_pct: 9.83,
      realized_r: 2.47,
      close_reason: "TP_HIT",
      note: null,
      opened_at: "2026-10-12T14:35:00Z",
      closed_at: "2026-11-04T15:42:00Z",
    },
  ];

  const demoSeries = buildDemoSpySeries(
    scanActive.spy_close ?? 596.4,
    scanActive.spy_ema20 ?? 589.8,
    scanActive.spy_ema30 ?? 585.2,
    scanActive.spy_ema90 ?? 568.1,
    mode
  );

  const enrichmentBySymbol: Record<string, EnrichmentSnapshotRow> = {
    CAT: {
      as_of_date: "2026-12-18",
      symbol: "CAT",
      ohlcv_provider: "yfinance",
      time_machine_mc: {
        status: "ok",
        n_replays: 10000,
        horizon_td: 25,
        fee_rt_pct: 0.421,
        tp_hit_prob: 0.41,
        sl_hit_prob: 0.28,
        time_stop_prob: 0.31,
        win_prob: 0.62,
        beats_fcd_prob: 0.57,
        expected_net_return_pct: 2.18,
        fcd_hurdle_pct: 0.4375,
      },
      edgar_catalysts: {
        status: "ok",
        recent_8k_count: 1,
        recent_form4_count: 3,
        discretionary_buy_insiders_count: 2,
        discretionary_buy_total_usd: 285000,
        cluster_buy_signal: true,
      },
    },
    AVGO: {
      as_of_date: "2026-12-18",
      symbol: "AVGO",
      ohlcv_provider: "yfinance",
      time_machine_mc: {
        status: "ok",
        n_replays: 10000,
        horizon_td: 25,
        fee_rt_pct: 0.421,
        tp_hit_prob: 0.36,
        sl_hit_prob: 0.34,
        time_stop_prob: 0.30,
        win_prob: 0.54,
        beats_fcd_prob: 0.49,
        expected_net_return_pct: 0.92,
        fcd_hurdle_pct: 0.4375,
      },
      edgar_catalysts: {
        status: "ok",
        recent_8k_count: 0,
        recent_form4_count: 1,
        discretionary_buy_insiders_count: 0,
        cluster_buy_signal: false,
      },
    },
    AMZN: {
      as_of_date: "2026-12-18",
      symbol: "AMZN",
      ohlcv_provider: "yfinance",
      time_machine_mc: {
        status: "ok",
        n_replays: 10000,
        horizon_td: 25,
        fee_rt_pct: 0.421,
        tp_hit_prob: 0.31,
        sl_hit_prob: 0.36,
        time_stop_prob: 0.33,
        win_prob: 0.48,
        beats_fcd_prob: 0.42,
        expected_net_return_pct: 0.19,
        fcd_hurdle_pct: 0.4375,
      },
      edgar_catalysts: {
        status: "ok",
        recent_8k_count: 0,
        recent_form4_count: 0,
        cluster_buy_signal: false,
      },
    },
  };

  const haaSleeve: HaaSleeveSnapshotRow =
    mode === "cash"
      ? {
          as_of_date: "2026-12-18",
          sleeve_code: "HAA_Top2_PosFilter",
          is_month_end_rebalance: false,
          canary_symbol: "TIP",
          canary_score_13612u: -0.0182,
          canary_risk_on: false,
          etf_scores: { SPY: -0.004, QQQ: -0.015, GLD: 0.142, DBC: -0.031 },
          target_weights: {},
          fcd_cash_weight: 1.0,
          fcd_annual_rate: 0.045,
          rt_fee_rate: 0.00421,
          rationale: "TIP canary 13612U (-1.82%) <= 0 -> 100% defensive native USD FCD 4.50% p.a.",
        }
      : {
          as_of_date: "2026-12-18",
          sleeve_code: "HAA_Top2_PosFilter",
          is_month_end_rebalance: false,
          canary_symbol: "TIP",
          canary_score_13612u: 0.0294,
          canary_risk_on: true,
          etf_scores: { SPY: 0.098, QQQ: 0.124, GLD: 0.156, DBC: -0.012 },
          target_weights: { GLD: 0.5, QQQ: 0.5 },
          fcd_cash_weight: 0.0,
          fcd_annual_rate: 0.045,
          rt_fee_rate: 0.00421,
          rationale: "TIP canary 13612U (+2.94%) > 0 -> target GLD 50%, QQQ 50% (PosFilter active).",
        };

  return { scanActive, candidates, activePosition, closedPositions, demoSeries, enrichmentBySymbol, haaSleeve };
}

function USConvictionDeskContent() {
  const searchParams = useSearchParams();
  const demoParam = searchParams.get("demo");
  const demoMode =
    demoParam === "active" || demoParam === "cash" || demoParam === "open"
      ? demoParam
      : null;
  const symbolParam = (searchParams.get("symbol") ?? "").toUpperCase().trim();
  const actionParam = (searchParams.get("action") ?? "").toLowerCase().trim();

  const [slotUsd, setSlotUsd] = useState<number>(DEFAULT_SLOT_USD);
  const [latestScan, setLatestScan] = useState<USDeskScanRow | null>(null);
  const [candidates, setCandidates] = useState<USDeskCandidateRow[]>([]);
  const [activePosition, setActivePosition] = useState<USDeskPositionRow | null>(null);
  const [closedPositions, setClosedPositions] = useState<USDeskPositionRow[]>([]);
  const [enrichmentBySymbol, setEnrichmentBySymbol] = useState<Record<string, EnrichmentSnapshotRow>>({});
  const [haaSleeve, setHaaSleeve] = useState<HaaSleeveSnapshotRow | null>(null);
  const [demoSeries, setDemoSeries] = useState<SpySeriesPoint[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [migrationPending, setMigrationPending] = useState<boolean>(false);
  const [confirmCandidate, setConfirmCandidate] = useState<USDeskCandidateRow | null>(null);
  const [showCloseModal, setShowCloseModal] = useState<boolean>(false);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [highlightedSymbol, setHighlightedSymbol] = useState<string | null>(null);
  const handledDeepLinkRef = useRef<string | null>(null);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(SLOT_STORAGE_KEY);
      if (saved) {
        const parsed = Number(saved);
        if (Number.isFinite(parsed) && parsed >= 10) {
          setSlotUsd(parsed);
        }
      }
    } catch {
      // Ignore storage access errors
    }
  }, []);

  const handleSlotChange = (raw: string | number) => {
    const val = Number(raw);
    if (Number.isFinite(val) && val > 0) {
      setSlotUsd(val);
      try {
        window.localStorage.setItem(SLOT_STORAGE_KEY, String(val));
      } catch {
        // Ignore storage write errors
      }
    }
  };

  // Pure Supabase read-only hydration (zero Railway wakeups on passive load)
  const loadFromSupabase = useCallback(
    async (isManual = false) => {
      if (isManual) setRefreshing(true);

      if (demoMode) {
        const fx = buildDemoFixtures(demoMode);
        setLatestScan(fx.scanActive);
        setCandidates(fx.candidates);
        setActivePosition(fx.activePosition);
        setClosedPositions(fx.closedPositions);
        setEnrichmentBySymbol(fx.enrichmentBySymbol);
        setHaaSleeve(fx.haaSleeve);
        setDemoSeries(fx.demoSeries);
        setMigrationPending(false);
        setLoading(false);
        if (isManual) setRefreshing(false);
        return;
      }

      const supabase = getSupabaseClient();
      if (!supabase) {
        setLoading(false);
        if (isManual) setRefreshing(false);
        return;
      }

      try {
        const [scansRes, posRes, enrichRes, haaRes] = await Promise.all([
          supabase
            .from("kairo_us_desk_scans")
            .select("*")
            .order("created_at", { ascending: false })
            .limit(1),
          supabase
            .from("kairo_us_desk_positions")
            .select("*")
            .order("opened_at", { ascending: false })
            .limit(30),
          supabase
            .from("kairo_enrichment_snapshots")
            .select("id,as_of_date,symbol,ohlcv_provider,edgar_catalysts,time_machine_mc")
            .order("as_of_date", { ascending: false })
            .limit(60),
          supabase
            .from("kairo_haa_sleeve_snapshots")
            .select("*")
            .order("as_of_date", { ascending: false })
            .limit(1),
        ]);

        if (scansRes.error || posRes.error) {
          const msg = `${scansRes.error?.message || ""} ${posRes.error?.message || ""}`;
          if (
            msg.toLowerCase().includes("does not exist") ||
            msg.includes("42P01") ||
            msg.includes("PGRST205")
          ) {
            setMigrationPending(true);
          }
          return;
        }

        const scan = scansRes.data?.[0] ? (scansRes.data[0] as USDeskScanRow) : null;
        setLatestScan(scan);
        setDemoSeries([]);
        setMigrationPending(false);

        if (scan?.id) {
          const candRes = await supabase
            .from("kairo_us_desk_candidates")
            .select("*")
            .eq("scan_id", scan.id)
            .order("rank", { ascending: true });
          setCandidates((candRes.data as USDeskCandidateRow[] | null) ?? []);
        } else {
          setCandidates([]);
        }

        const allPos = (posRes.data as USDeskPositionRow[] | null) ?? [];
        setActivePosition(
          allPos.find((p) => p.status === "OPEN" || p.status === "EXIT_SIGNALED") ?? null
        );
        setClosedPositions(allPos.filter((p) => p.status === "CLOSED"));

        if (!enrichRes.error && enrichRes.data) {
          const map: Record<string, EnrichmentSnapshotRow> = {};
          for (const row of enrichRes.data as EnrichmentSnapshotRow[]) {
            const sym = String(row.symbol || "").toUpperCase().trim();
            if (sym && !map[sym]) {
              map[sym] = row;
            }
          }
          setEnrichmentBySymbol(map);
        } else {
          setEnrichmentBySymbol({});
        }

        if (!haaRes.error && haaRes.data && haaRes.data.length > 0) {
          setHaaSleeve(haaRes.data[0] as HaaSleeveSnapshotRow);
        } else {
          setHaaSleeve(null);
        }
      } finally {
        setLoading(false);
        if (isManual) setRefreshing(false);
      }
    },
    [demoMode]
  );

  useEffect(() => {
    void loadFromSupabase(false);
    if (demoMode) return;
    const supabase = getSupabaseClient();
    if (!supabase) return;

    const channel = supabase
      .channel("kairo-us-desk-live")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_scans" },
        () => void loadFromSupabase(false)
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_candidates" },
        () => void loadFromSupabase(false)
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_positions" },
        () => void loadFromSupabase(false)
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_enrichment_snapshots" },
        () => void loadFromSupabase(false)
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_haa_sleeve_snapshots" },
        () => void loadFromSupabase(false)
      )
      .subscribe();

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [demoMode, loadFromSupabase]);

  const watchSymbols = useMemo(() => {
    const syms: string[] = ["SPY"];
    if (activePosition?.symbol) syms.push(activePosition.symbol);
    for (const c of candidates.slice(0, 6)) {
      syms.push(c.symbol);
    }
    return syms;
  }, [activePosition?.symbol, candidates]);

  const liveFeed = useLiveMarketQuotes({
    symbols: watchSymbols,
    includeSeries: true,
    enabled: !demoMode,
  });

  const handleManualRefresh = async () => {
    await Promise.all([
      loadFromSupabase(true),
      demoMode ? Promise.resolve() : liveFeed.refresh(),
    ]);
  };

  const spyLiveQuote = demoMode ? null : (liveFeed.quotes.SPY ?? null);
  const spyDisplayClose = spyLiveQuote?.price ?? latestScan?.spy_close ?? null;
  const spyChangeUsd = demoMode
    ? demoMode === "cash"
      ? -7.12
      : 5.84
    : spyLiveQuote?.change ?? null;
  const spyChangePct = demoMode
    ? demoMode === "cash"
      ? -1.21
      : 0.99
    : spyLiveQuote?.changePct ?? null;

  const sparklineSeries = demoMode ? demoSeries : liveFeed.spySeries;

  const isCash = latestScan?.desk_status === "CASH";
  const actionableCandidates = useMemo(
    () =>
      isCash
        ? []
        : candidates.filter(
            (c) => !c.radar_only && c.indicators?.radar_only !== true
          ),
    [candidates, isCash]
  );
  const radarPreviewCandidates = useMemo(
    () => (isCash ? candidates.slice(0, 5) : []),
    [candidates, isCash]
  );
  const hasCashRadarPreview = isCash && radarPreviewCandidates.length > 0;
  const boardCandidates = isCash ? radarPreviewCandidates : actionableCandidates;
  const slotBusy = activePosition !== null;

  // Deep-link handling for LINE Flex CTAs (/desk?symbol=<SYM>&action=confirm|close)
  useEffect(() => {
    if (loading || !symbolParam) return;
    const key = `${symbolParam}:${actionParam}:${demoMode ?? "live"}`;
    if (handledDeepLinkRef.current === key) return;

    if (
      actionParam === "close" &&
      activePosition &&
      activePosition.symbol.toUpperCase() === symbolParam
    ) {
      handledDeepLinkRef.current = key;
      setHighlightedSymbol(symbolParam);
      setShowCloseModal(true);
      return;
    }

    const matched = boardCandidates.find(
      (c) => c.symbol.toUpperCase() === symbolParam
    );
    handledDeepLinkRef.current = key;

    if (matched) {
      const upperSym = matched.symbol.toUpperCase();
      setHighlightedSymbol(upperSym);
      if (typeof document !== "undefined") {
        const nodes = document.querySelectorAll<HTMLElement>(
          `[data-desk-symbol="${upperSym}"]`
        );
        for (const el of Array.from(nodes)) {
          if (el.offsetParent !== null) {
            el.scrollIntoView({ behavior: "smooth", block: "center" });
            break;
          }
        }
      }
      if (actionParam === "confirm") {
        if (!isCash && !hasCashRadarPreview && !slotBusy) {
          setConfirmCandidate(matched);
        } else if (isCash || hasCashRadarPreview) {
          setStatusBanner(
            `CASH regime active: ${upperSym} is watchlist only (BLOCKED BY GATE 2).`
          );
        } else if (slotBusy) {
          setStatusBanner(
            `1-Slot locked by ${activePosition?.symbol}. Close it before confirming ${upperSym}.`
          );
        }
      }
    } else {
      setStatusBanner(
        `Deep link: ${symbolParam} is not in the latest scan candidates.`
      );
    }
  }, [
    actionParam,
    activePosition,
    boardCandidates,
    demoMode,
    hasCashRadarPreview,
    isCash,
    loading,
    slotBusy,
    symbolParam,
  ]);
  const tradingDaysHeld = activePosition
    ? countUsTradingDaysHeld(activePosition.entry_date)
    : 0;
  const progressPct = Math.min(
    100,
    Math.round((tradingDaysHeld / (activePosition?.time_stop_trading_days || 25)) * 100)
  );

  // Active position live price & unrealized PnL
  const activeLivePrice = activePosition
    ? demoMode === "open"
      ? 398.5
      : (liveFeed.quotes[activePosition.symbol.toUpperCase()]?.price ??
        activePosition.exit_signal_price ??
        activePosition.signal_close_price)
    : null;

  const activeUnrealized =
    activePosition && activeLivePrice !== null
      ? previewClosePnl({
          entryPrice: activePosition.actual_entry_price,
          exitPrice: activeLivePrice,
          shares: activePosition.shares,
          stopLoss: activePosition.stop_loss,
          usedFreeQuotaLeg: false,
        })
      : null;

  // Closed ledger aggregate summary
  const closedStats = useMemo(() => {
    const count = closedPositions.length;
    if (count === 0) return { netUsd: 0, wins: 0, winRate: 0 };
    let netUsd = 0;
    let wins = 0;
    for (const p of closedPositions) {
      const val = p.realized_pnl_usd ?? 0;
      netUsd += val;
      if (val > 0) wins += 1;
    }
    return { netUsd, wins, winRate: (wins / count) * 100 };
  }, [closedPositions]);

  // Display-level 2-gate distance telemetry (zero ranker math mutation)
  const spyEma20 = latestScan?.spy_ema20 ?? null;
  const spyEma30 = latestScan?.spy_ema30 ?? null;
  const spyEma90 = latestScan?.spy_ema90 ?? null;
  const authoritativeSpyEma = useMemo(
    () =>
      latestScan
        ? {
            ema20: spyEma20,
            ema30: spyEma30,
            ema90: spyEma90,
          }
        : null,
    [latestScan, spyEma20, spyEma30, spyEma90]
  );
  const configuredUniverseCount =
    latestScan && latestScan.universe_count >= CONFIGURED_US_DESK_UNIVERSE_SIZE
      ? latestScan.universe_count
      : CONFIGURED_US_DESK_UNIVERSE_SIZE;

  const hasFastGate = spyDisplayClose !== null && spyEma20 !== null && spyEma20 > 0;
  const fastPass = hasFastGate ? spyDisplayClose > spyEma20 : false;
  const fastDiffUsd = hasFastGate ? spyDisplayClose - spyEma20 : 0;
  const fastDiffPct = hasFastGate ? (fastDiffUsd / spyEma20) * 100 : 0;

  const hasMacroGate = spyEma30 !== null && spyEma90 !== null && spyEma90 > 0;
  const macroPass = hasMacroGate ? spyEma30 > spyEma90 : false;
  const macroDiffUsd = hasMacroGate ? spyEma30 - spyEma90 : 0;
  const macroDiffPct = hasMacroGate ? (macroDiffUsd / spyEma90) * 100 : 0;

  const macroScore = latestScan?.macro_regime_score ?? 0;
  const macroScoreRatio = Math.max(0, Math.min(1, macroScore / 18));
  const spyRoc20Pct =
    latestScan?.spy_roc20 !== null && latestScan?.spy_roc20 !== undefined
      ? latestScan.spy_roc20 * 100
      : null;

  let directiveHeadline = "Waiting for Latest US Daily Scan";
  let directiveDetail =
    "Next scheduled scan runs Mon–Fri at 14:47 UTC to evaluate SPY trend gates and rank Spot LONG setups.";

  if (latestScan) {
    if (isCash) {
      directiveHeadline = "Hold USD in Dime! FCD";
      if (!macroPass && fastPass) {
        directiveDetail = `Short-term momentum recovered. Waiting for SPY EMA30 to reclaim EMA90 (${formatUsd(Math.abs(macroDiffUsd))} / ${Math.abs(macroDiffPct).toFixed(2)}% gap) before opening new Spot LONG entries.`;
      } else if (macroPass && !fastPass) {
        directiveDetail = `Long-term trend intact. Waiting for SPY Close to reclaim EMA20 (${formatUsd(Math.abs(fastDiffUsd))} / ${Math.abs(fastDiffPct).toFixed(2)}% gap) before opening new entries.`;
      } else {
        directiveDetail =
          "Both SPY trend gates remain below threshold. Stay protected in USD cash until Close > EMA20 and EMA30 > EMA90.";
      }
    } else if (slotBusy && activePosition) {
      directiveHeadline = `Buy Mode Active — 1-Slot Held (${activePosition.symbol})`;
      directiveDetail =
        "Your 1-slot budget is occupied. Track live stop-loss cushion, target distance, and 25-day time-stop progress below.";
    } else {
      directiveHeadline = "Buy Mode Active — Review Rank #1 Setup";
      directiveDetail =
        "Both SPY trend gates are bullish. Review your risk-capped sizing below and confirm your actual Dime! fill price.";
    }
  }

  const slotBadgeLabel = activePosition
    ? activePosition.exit_signal_reason
      ? formatExitReason(activePosition.exit_signal_reason)
      : "Monitoring Exits"
    : "Slot Available";

  const maxRiskUsd = slotUsd * DEFAULT_RISK_CAP_PCT;
  const sessionInfo = liveFeed.session;
  const shieldEnabled = latestScan?.earnings_shield_enabled ?? true;
  const shieldWindowTd = latestScan?.earnings_shield_window_td ?? 5;
  const shieldBlockedList = Array.isArray(latestScan?.earnings_shield_blocked)
    ? latestScan.earnings_shield_blocked
    : [];
  const shieldBlockedCount =
    latestScan?.earnings_shield_blocked_count ?? shieldBlockedList.length;
  const quoteSourceBadge = demoMode
    ? "Demo Fixture"
    : liveFeed.source === "finnhub"
      ? "Finnhub Direct"
      : liveFeed.source === "mixed"
        ? "Finnhub + Supabase"
        : "Supabase Snapshot";

  return (
    <motion.div
      variants={STAGGER_CONTAINER}
      initial="hidden"
      animate="visible"
      className="space-y-4 overflow-x-hidden"
    >
      {/* Header Row */}
      <motion.div
        variants={STAGGER_ITEM}
        className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between"
      >
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-gold">
              US Equities · 1-Slot Swing · {US_DESK_UNIVERSE_LABEL}
            </span>
            <span
              data-testid="market-session-badge"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                sessionInfo.isOpen
                  ? "kairo-tone-positive"
                  : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full ${
                  sessionInfo.isOpen ? "bg-kairo-positive kairo-heartbeat" : "bg-kairo-ink-muted"
                }`}
              />
              {sessionInfo.label}
            </span>
            <span className="font-mono text-[10px] tabular-nums text-kairo-ink-muted">
              {sessionInfo.nyTimeLabel}
            </span>
            <span
              data-testid="earnings-shield-badge"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                !shieldEnabled
                  ? "border-kairo-border bg-kairo-elevated text-kairo-ink-muted"
                  : shieldBlockedCount > 0
                    ? "kairo-tone-caution"
                    : "kairo-tone-positive"
              }`}
            >
              {shieldBlockedCount > 0 ? (
                <ShieldAlert aria-hidden="true" className="h-3 w-3 shrink-0" />
              ) : (
                <ShieldCheck aria-hidden="true" className="h-3 w-3 shrink-0" />
              )}
              {shieldEnabled
                ? `09 EARNINGS SHIELD: ACTIVE (K=${shieldWindowTd} TD)${
                    shieldBlockedCount > 0 ? ` · ${shieldBlockedCount} BLOCKED` : ""
                  }`
                : "09 EARNINGS SHIELD: OFF"}
            </span>
          </div>
          <h1 className="text-balance text-xl font-semibold tracking-tight text-kairo-ink sm:text-2xl">
            US Spot LONG Conviction Desk
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="kairo-gold-pill rounded-full border px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider">
            {quoteSourceBadge}
          </span>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void handleManualRefresh()}
            className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-card px-3.5 font-mono text-xs font-medium text-kairo-ink transition-[color,border-color,transform] duration-150 hover:border-kairo-gold active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:opacity-60 sm:min-h-[36px]"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 text-kairo-gold ${refreshing ? "animate-spin" : ""}`}
            />
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </motion.div>

      {statusBanner && (
        <div
          role="status"
          aria-live="polite"
          className="kairo-tone-positive flex items-center justify-between gap-3 rounded-xl border px-4 py-2.5 font-mono text-xs"
        >
          <span className="min-w-0 break-words">{statusBanner}</span>
          <button
            type="button"
            onClick={() => setStatusBanner(null)}
            className="min-h-[36px] shrink-0 rounded px-2 text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary transition-colors duration-150 hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
          >
            Dismiss
          </button>
        </div>
      )}

      {migrationPending && (
        <div
          role="alert"
          className="kairo-tone-caution rounded-xl border px-4 py-3 font-mono text-xs"
        >
          Conviction Desk tables are not yet available on Supabase. Apply migration{" "}
          <code translate="no">012_kairo_v090_us_conviction_desk.sql</code> or preview states via{" "}
          <code translate="no">?demo=active</code>, <code translate="no">?demo=cash</code>, or{" "}
          <code translate="no">?demo=open</code>.
        </div>
      )}

      {/* BENTO ROW 1: Hero SPY Regime + Live Sparkline (7 cols) | 2-Gate Readiness (5 cols) */}
      <motion.div variants={STAGGER_ITEM} className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          aria-label="SPY Regime and Trend Sparkline"
          className={`kairo-bento-card rounded-xl p-4 sm:p-5 lg:col-span-7 ${
            isCash ? "border-kairo-caution/45" : "kairo-bento-featured"
          }`}
        >
          <div className="space-y-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                      isCash
                        ? "kairo-tone-caution"
                        : latestScan
                          ? "kairo-tone-positive"
                          : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
                    }`}
                  >
                    <span
                      aria-hidden="true"
                      className={`h-1.5 w-1.5 rounded-full ${
                        isCash
                          ? "bg-kairo-caution"
                          : latestScan
                            ? "bg-kairo-positive"
                            : "bg-kairo-ink-muted"
                      }`}
                    />
                    {loading
                      ? "Loading…"
                      : latestScan
                        ? isCash
                          ? "CASH — HOLD USD"
                          : "ACTIVE — BUY MODE"
                        : "STANDBY"}
                  </span>
                  <span className="font-mono text-[11px] tabular-nums text-kairo-ink-muted">
                    Scan {latestScan?.scan_date ?? "--"}
                  </span>
                </div>

                <p
                  className={`text-sm font-semibold tracking-tight sm:text-base ${
                    isCash
                      ? "text-kairo-caution"
                      : latestScan
                        ? "text-kairo-positive"
                        : "text-kairo-ink"
                  }`}
                >
                  {directiveHeadline}
                </p>
                <p className="max-w-xl text-xs leading-relaxed text-kairo-ink-secondary">
                  {directiveDetail}
                </p>
              </div>

              <div className="shrink-0 rounded-lg border border-kairo-border bg-kairo-elevated/60 px-3.5 py-2.5 sm:text-right">
                <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
                  <span translate="no">SPY</span> {spyLiveQuote?.source === "finnhub" ? "Last" : "Close"}
                </span>
                <div className="mt-0.5 text-2xl font-semibold tracking-tight text-kairo-ink">
                  <AnimatedNumber
                    value={spyDisplayClose}
                    prefix="$"
                    format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                    flashOnChange
                  />
                </div>
                {spyChangeUsd !== null && spyChangePct !== null ? (
                  <p
                    className={`font-mono text-[11px] font-semibold tabular-nums ${
                      spyChangeUsd >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                    }`}
                  >
                    {formatSignedUsd(spyChangeUsd)} ({formatSignedPct(spyChangePct)})
                  </p>
                ) : (
                  <p className="font-mono text-[10px] text-kairo-ink-muted">
                    Last session close
                  </p>
                )}
              </div>
            </div>

            <SpyTrendSparkline
              series={sparklineSeries}
              liveClose={spyDisplayClose}
              authoritativeEma={authoritativeSpyEma}
            />
          </div>
        </section>

        <section
          aria-label="2-Gate Readiness Telemetry"
          className="kairo-bento-card flex flex-col justify-between gap-4 rounded-xl p-4 sm:p-5 lg:col-span-5"
        >
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-secondary">
                2-Gate Activation Matrix
              </h2>
              <span className="font-mono text-[10px] uppercase tracking-wider text-kairo-gold">
                {fastPass && macroPass ? "2 / 2 Open" : fastPass || macroPass ? "1 / 2 Open" : "0 / 2 Open"}
              </span>
            </div>

            <GateGaugeCard
              gateLabel="Gate 1 · Fast Trend"
              condition="SPY Close > EMA20"
              passed={fastPass}
              ready={hasFastGate}
              diffPct={fastDiffPct}
              primaryValue={spyDisplayClose !== null ? formatUsd(spyDisplayClose) : "--"}
              thresholdValue={spyEma20 !== null ? formatUsd(spyEma20) : "--"}
              thresholdTestId="gate1-ema20"
              gapText={
                hasFastGate
                  ? `${formatSignedUsd(fastDiffUsd)} (${formatSignedPct(fastDiffPct)})`
                  : "--"
              }
            />

            <GateGaugeCard
              gateLabel="Gate 2 · Macro Regime"
              condition="SPY EMA30 > EMA90"
              passed={macroPass}
              ready={hasMacroGate}
              diffPct={macroDiffPct}
              primaryValue={spyEma30 !== null ? formatUsd(spyEma30) : "--"}
              thresholdValue={spyEma90 !== null ? formatUsd(spyEma90) : "--"}
              primaryTestId="gate2-ema30"
              thresholdTestId="gate2-ema90"
              gapText={
                hasMacroGate
                  ? `${formatSignedUsd(macroDiffUsd)} (${formatSignedPct(macroDiffPct)})`
                  : "--"
              }
            />
          </div>

          <div className="space-y-3 border-t border-kairo-border pt-3">
            <div title="Macro tailwind weighting for candidate ranking (0–18): EMA30/90 spread 0–10, Close > EMA20 0–4, 20d momentum 0–4.">
              <div className="flex items-center justify-between gap-2 font-mono text-[10px] uppercase tracking-wider">
                <span className="text-kairo-ink-secondary">Macro Score (Ranker Tailwind)</span>
                <span className="font-semibold tabular-nums text-kairo-ink">
                  {latestScan ? `${macroScore.toFixed(1)} / 18` : "--"}
                </span>
              </div>
              <div className="mt-1.5 h-2 w-full overflow-hidden rounded-full bg-kairo-elevated">
                <div
                  className="h-full w-full origin-left rounded-full transition-transform duration-300"
                  style={{
                    transform: `scaleX(${macroScoreRatio})`,
                    backgroundColor: isCash ? "var(--kairo-caution)" : "var(--kairo-positive)",
                  }}
                />
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2 font-mono tabular-nums">
              <div className="rounded-md border border-kairo-border bg-kairo-elevated/55 px-2.5 py-1.5">
                <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                  ROC20
                </span>
                <span
                  className={`text-xs font-semibold ${
                    spyRoc20Pct === null
                      ? "text-kairo-ink-muted"
                      : spyRoc20Pct >= 0
                        ? "text-kairo-positive"
                        : "text-kairo-negative"
                  }`}
                >
                  {spyRoc20Pct !== null ? formatSignedPct(spyRoc20Pct) : "--"}
                </span>
              </div>
              <div
                data-testid="desk-universe-stat"
                title={
                  isCash
                    ? hasCashRadarPreview
                      ? `${US_DESK_UNIVERSE_LABEL} (${configuredUniverseCount} liquid US equities) scanned in CASH radar-only preview mode`
                      : `${US_DESK_UNIVERSE_LABEL} (${configuredUniverseCount} liquid US equities) paused in CASH STANDBY`
                    : `${US_DESK_UNIVERSE_LABEL} (${configuredUniverseCount} liquid US equities, ADV >= $5M, Close >= $10, ATR% >= 2.0%)`
                }
                className="rounded-md border border-kairo-border bg-kairo-elevated/55 px-2.5 py-1.5"
              >
                <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                  Universe
                </span>
                {latestScan && isCash ? (
                  <span className="block text-[11px] font-semibold leading-tight text-kairo-ink">
                    {configuredUniverseCount} ·{" "}
                    <span className="text-kairo-caution">
                      {hasCashRadarPreview ? "RADAR SCAN" : "CASH STANDBY"}
                    </span>
                  </span>
                ) : (
                  <span className="text-xs font-semibold text-kairo-ink">
                    {latestScan ? `${latestScan.eligible_count}/${latestScan.universe_count}` : "--"}
                  </span>
                )}
              </div>
              <div
                data-testid="desk-setups-stat"
                className="rounded-md border border-kairo-border bg-kairo-elevated/55 px-2.5 py-1.5"
              >
                <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                  Setups
                </span>
                {latestScan && isCash ? (
                  <span className="block text-[11px] font-semibold leading-tight text-kairo-caution">
                    {hasCashRadarPreview
                      ? `${radarPreviewCandidates.length} ON DECK (CASH)`
                      : "PAUSED (CASH)"}
                  </span>
                ) : (
                  <span className="text-xs font-semibold text-kairo-gold">
                    {actionableCandidates.length}
                  </span>
                )}
              </div>
            </div>
          </div>
        </section>
      </motion.div>

      {/* BENTO ROW 2: Active 1-Slot Tile (8 cols) | Slot Budget & Control Tile (4 cols) */}
      <motion.div variants={STAGGER_ITEM} className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          aria-label="Active 1-Slot Position"
          className={`kairo-bento-card rounded-xl p-4 sm:p-5 lg:col-span-8 ${
            activePosition ? "kairo-bento-featured" : ""
          }`}
        >
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-secondary">
                Active 1-Slot Position
              </h2>
              <span
                className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                  activePosition
                    ? activePosition.status === "EXIT_SIGNALED"
                      ? "kairo-tone-negative"
                      : "kairo-tone-info"
                    : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
                }`}
              >
                {slotBadgeLabel}
              </span>
            </div>

            {activePosition && (
              <span className="font-mono text-[11px] tabular-nums text-kairo-ink-muted">
                Entry {activePosition.entry_date}
              </span>
            )}
          </div>

          {activePosition ? (
            <div className="space-y-4">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
                <div className="min-w-0">
                  <div className="flex items-baseline gap-2.5">
                    <span
                      translate="no"
                      className="font-mono text-2xl font-bold tracking-tight text-kairo-ink"
                    >
                      {activePosition.symbol}
                    </span>
                    <span className="font-mono text-sm font-semibold text-kairo-ink-secondary">
                      <AnimatedNumber
                        value={activeLivePrice}
                        prefix="$"
                        format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                        flashOnChange
                      />
                    </span>
                  </div>
                  <p className="mt-0.5 font-mono text-[11px] tabular-nums text-kairo-ink-muted">
                    {activePosition.shares.toFixed(4)} sh · {formatUsd(activePosition.notional_usd)} allocated
                  </p>
                </div>

                {activeUnrealized && (
                  <div className="rounded-lg border border-kairo-border bg-kairo-elevated/60 px-3.5 py-2 sm:text-right">
                    <span className="block font-mono text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                      Est. Net Unrealized PnL
                    </span>
                    <div
                      className={`font-mono text-lg font-semibold tabular-nums ${
                        activeUnrealized.netPnlUsd >= 0
                          ? "text-kairo-positive"
                          : "text-kairo-negative"
                      }`}
                    >
                      <AnimatedNumber
                        value={activeUnrealized.netPnlUsd}
                        format={{
                          style: "currency",
                          currency: "USD",
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                          signDisplay: "exceptZero",
                        }}
                        flashOnChange
                      />
                    </div>
                    <p
                      className={`font-mono text-[11px] font-semibold tabular-nums ${
                        activeUnrealized.netPnlUsd >= 0
                          ? "text-kairo-positive"
                          : "text-kairo-negative"
                      }`}
                    >
                      {formatSignedPct(activeUnrealized.netPnlPct)} ·{" "}
                      {activeUnrealized.realizedR >= 0 ? "+" : ""}
                      {activeUnrealized.realizedR.toFixed(2)}R
                    </p>
                  </div>
                )}
              </div>

              <PositionTrackBar
                stopLoss={activePosition.stop_loss}
                entryPrice={activePosition.actual_entry_price}
                targetPrice={activePosition.target_price}
                livePrice={activeLivePrice}
              />

              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums text-kairo-ink-secondary">
                  <span>
                    Holding {tradingDaysHeld} / {activePosition.time_stop_trading_days} US trading
                    days · Time-Stop {activePosition.time_stop_date}
                  </span>
                  <span>{progressPct}%</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-kairo-elevated">
                  <div
                    className="h-full w-full origin-left rounded-full transition-transform duration-300"
                    style={{
                      transform: `scaleX(${Math.max(0, Math.min(1, progressPct / 100))})`,
                      backgroundColor:
                        progressPct >= 90 ? "var(--kairo-caution)" : "var(--kairo-gold)",
                    }}
                  />
                </div>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              <p className="text-xs leading-relaxed text-kairo-ink-secondary">
                {isCash
                  ? "Flat and protected. Your slot stays idle in Dime! FCD USD until SPY clears both trend gates and the Conviction Board re-opens."
                  : "1-Slot is open and ready. Select a ranked candidate below, confirm your actual Dime! fill price, and arm automatic stop-loss, target, and 25-day LINE alerts."}
              </p>

              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <MetricTile label="Concurrency" value="1 Slot Max" subtext="Strict focus" />
                <MetricTile label="Stop-Loss" value="-2.0 ATR" subtext="Hard floor" accent="text-kairo-negative" />
                <MetricTile label="Target" value="+5.0 ATR" subtext="2.5R pure exit" accent="text-kairo-positive" />
                <MetricTile label="Time-Stop" value="25 td" subtext="US trading days" accent="text-kairo-gold" />
              </div>
            </div>
          )}
        </section>

        <section
          aria-label="Slot Budget and Execution Controls"
          className="kairo-bento-card flex flex-col justify-between gap-4 rounded-xl p-4 sm:p-5 lg:col-span-4"
        >
          {activePosition ? (
            <>
              <div className="space-y-3">
                <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-secondary">
                  Position Governance
                </h2>
                <div className="grid grid-cols-2 gap-2">
                  <MetricTile
                    label="Actual Fill"
                    value={formatUsd(activePosition.actual_entry_price)}
                  />
                  <MetricTile
                    label="Allocated"
                    value={formatUsd(activePosition.notional_usd)}
                    subtext={`${activePosition.shares.toFixed(4)} sh`}
                  />
                  <MetricTile
                    label="Stop-Loss"
                    value={formatUsd(activePosition.stop_loss)}
                    accent="text-kairo-negative"
                  />
                  <MetricTile
                    label="Target 2.5R"
                    value={formatUsd(activePosition.target_price)}
                    accent="text-kairo-positive"
                  />
                </div>
              </div>
              <button
                type="button"
                onClick={() => setShowCloseModal(true)}
                className="kairo-btn-primary min-h-[44px] w-full rounded-lg px-4 font-mono text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
              >
                Mark Sold / Close
              </button>
            </>
          ) : (
            <>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-secondary">
                    Dime! Slot Budget
                  </h2>
                  <span className="font-mono text-[10px] text-kairo-gold">
                    6% Risk Cap
                  </span>
                </div>

                <label className="flex min-h-[48px] items-center justify-between gap-2 rounded-lg border border-kairo-border bg-kairo-elevated/65 px-3.5 transition-colors duration-150 focus-within:border-kairo-gold focus-within:ring-2 focus-within:ring-kairo-gold/30">
                  <span className="font-mono text-[11px] uppercase tracking-wider text-kairo-ink-secondary">
                    Slot USD
                  </span>
                  <input
                    type="number"
                    name="slotBudgetUsd"
                    inputMode="decimal"
                    autoComplete="off"
                    spellCheck={false}
                    min="10"
                    step="1"
                    aria-label="Slot budget in USD"
                    value={slotUsd}
                    onChange={(e) => handleSlotChange(e.target.value)}
                    className="w-24 bg-transparent text-right font-mono text-lg font-semibold tabular-nums text-kairo-ink focus:outline-none"
                  />
                </label>

                <div className="grid grid-cols-4 gap-1.5">
                  {SLOT_PRESETS.map((preset) => {
                    const active = Math.round(slotUsd) === preset;
                    return (
                      <button
                        key={preset}
                        type="button"
                        onClick={() => handleSlotChange(preset)}
                        className={`min-h-[36px] rounded-md border font-mono text-[11px] font-semibold tabular-nums transition-[color,border-color,background-color,transform] duration-150 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold ${
                          active
                            ? "kairo-gold-pill"
                            : "border-kairo-border bg-kairo-elevated/50 text-kairo-ink-secondary hover:border-kairo-border-strong hover:text-kairo-ink"
                        }`}
                      >
                        ${preset}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="rounded-lg border border-kairo-border bg-kairo-elevated/55 px-3 py-2.5 font-mono text-[11px] tabular-nums">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-kairo-ink-muted">Max Loss Cap (6%)</span>
                  <span className="font-semibold text-kairo-negative">
                    -{formatUsd(maxRiskUsd)}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between gap-2">
                  <span className="text-kairo-ink-muted">Target Profit (2.5R)</span>
                  <span className="font-semibold text-kairo-positive">
                    +{formatUsd(maxRiskUsd * 2.5)}
                  </span>
                </div>
              </div>
            </>
          )}
        </section>
      </motion.div>

      {/* BENTO ROW 3: Ranked Conviction Board (or CASH Radar Preview On-Deck Watchlist) */}
      <motion.section
        variants={STAGGER_ITEM}
        aria-label={hasCashRadarPreview ? "On-Deck Watchlist Preview" : "Ranked Buy Candidates"}
        className={`kairo-bento-card overflow-hidden rounded-xl ${
          hasCashRadarPreview ? "border-kairo-caution/45" : ""
        }`}
      >
        <div
          className={`flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border px-4 py-3.5 sm:px-5 ${
            hasCashRadarPreview ? "bg-kairo-caution/5" : ""
          }`}
        >
          <div>
            <h2
              data-testid={hasCashRadarPreview ? "cash-radar-header" : "conviction-board-header"}
              className={`font-mono text-[10px] font-semibold uppercase tracking-[0.14em] ${
                hasCashRadarPreview ? "text-kairo-caution" : "text-kairo-ink-secondary"
              }`}
            >
              {hasCashRadarPreview
                ? "ON DECK — WATCHLIST ONLY (BLOCKED BY GATE 2)"
                : "Ranked Conviction Board"}
            </h2>
            <p className="mt-0.5 text-xs text-kairo-ink-muted">
              {hasCashRadarPreview
                ? `Read-only Top ${radarPreviewCandidates.length} preview from ${US_DESK_UNIVERSE_LABEL} (${configuredUniverseCount} US, ADV >= $5M, Close >= $10, ATR% >= 2.0%) · 0 actionable BUY signals while SPY is in CASH.`
                : `R5 Calm Pullback ranker · ${US_DESK_UNIVERSE_LABEL} (${configuredUniverseCount} US, ADV >= $5M, Close >= $10, ATR% >= 2.0%) · 09 Earnings Shield (K=${shieldWindowTd} td) · 6% max risk cap on ${formatUsd(slotUsd)} slot · Max 1 open position`}
            </p>
          </div>
          {hasCashRadarPreview ? (
            <span
              data-testid="cash-radar-badge"
              className="kairo-tone-caution rounded-full border px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider"
            >
              WATCHLIST ONLY · DO NOT BUY (CASH)
            </span>
          ) : (
            slotBusy && (
              <span className="kairo-tone-caution rounded-full border px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider">
                1-Slot Locked ({activePosition?.symbol})
              </span>
            )
          )}
        </div>

        {shieldEnabled && shieldBlockedList.length > 0 && (
          <div
            data-testid="earnings-shield-blocked-panel"
            className="kairo-tone-caution flex flex-col gap-2 border-b border-kairo-border px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between sm:px-5"
          >
            <div className="flex items-start gap-2 sm:items-center">
              <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 sm:mt-0" />
              <span className="font-mono text-[10px] font-semibold uppercase tracking-wider">
                Shielded from Ranking ({shieldBlockedList.length})
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px] tabular-nums">
              {shieldBlockedList.map((blk) => (
                <span
                  key={`${blk.symbol}-${blk.earnings_date}`}
                  className="inline-flex items-center gap-1.5 rounded-md border border-current/25 bg-kairo-card/70 px-2 py-0.5 text-kairo-ink"
                  title={blk.reason}
                >
                  <span translate="no" className="font-semibold">
                    {blk.symbol}
                  </span>
                  <span className="text-kairo-ink-secondary">
                    Earnings {blk.earnings_date} ({blk.trading_days_to_earnings} td)
                  </span>
                </span>
              ))}
            </div>
          </div>
        )}

        {boardCandidates.length === 0 ? (
          <div className="px-4 py-10 text-center text-xs text-kairo-ink-secondary">
            {isCash
              ? "Cash regime active — no Spot LONG buy candidates emitted today."
              : "No US Spot LONG candidates qualified in the latest scan."}
          </div>
        ) : (
          <>
            {/* Mobile Candidate Cards */}
            <div className="divide-y divide-kairo-border md:hidden">
              {boardCandidates.map((cand) => {
                const isTop = cand.rank === 1 && !hasCashRadarPreview;
                const isHighlighted = highlightedSymbol === cand.symbol.toUpperCase();
                const liveQ = demoMode ? null : liveFeed.quotes[cand.symbol.toUpperCase()];
                const refPrice = liveQ?.price ?? cand.close_price;
                const sizing = computeCapRiskSizing(
                  refPrice,
                  cand.planned_sl,
                  slotUsd,
                  DEFAULT_RISK_CAP_PCT
                );
                return (
                  <article
                    key={cand.id}
                    data-desk-symbol={cand.symbol.toUpperCase()}
                    className={`space-y-3 p-4 transition-colors ${
                      isHighlighted
                        ? "bg-kairo-elevated/50 ring-2 ring-inset ring-kairo-gold/80"
                        : hasCashRadarPreview
                          ? "opacity-90"
                          : isTop
                            ? "bg-kairo-elevated/35"
                            : ""
                    }`}
                    style={isTop ? { boxShadow: "inset 3px 0 0 var(--kairo-gold)" } : undefined}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span
                          className={`rounded-md border px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums ${
                            isTop
                              ? "kairo-gold-pill"
                              : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
                          }`}
                        >
                          #{cand.rank}
                        </span>
                        <div className="min-w-0">
                          <span
                            translate="no"
                            className="block font-mono text-base font-bold text-kairo-ink"
                          >
                            {cand.symbol}
                          </span>
                          <span className="inline-flex items-center gap-1.5 font-mono text-xs tabular-nums text-kairo-ink-secondary">
                            <AnimatedNumber
                              value={refPrice}
                              prefix="$"
                              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                              flashOnChange
                            />
                            {liveQ?.changePct !== null && liveQ?.changePct !== undefined && (
                              <span
                                className={
                                  liveQ.changePct >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                                }
                              >
                                ({formatSignedPct(liveQ.changePct, 1)})
                              </span>
                            )}
                          </span>
                        </div>
                      </div>
                      <span className="kairo-tone-positive shrink-0 rounded-full border px-2.5 py-0.5 font-mono text-xs font-semibold tabular-nums">
                        Score {cand.conviction_score.toFixed(1)}
                      </span>
                    </div>

                    <div className="grid grid-cols-3 gap-2 rounded-lg border border-kairo-border bg-kairo-elevated/65 p-2.5 font-mono text-xs tabular-nums">
                      <div className="min-w-0">
                        <span className="block font-sans text-[10px] text-kairo-ink-muted">
                          Stop-Loss
                        </span>
                        <span className="font-semibold text-kairo-negative">
                          {formatUsd(cand.planned_sl)}
                        </span>
                      </div>
                      <div className="min-w-0">
                        <span className="block font-sans text-[10px] text-kairo-ink-muted">
                          Target 2.5R
                        </span>
                        <span className="font-semibold text-kairo-positive">
                          {formatUsd(cand.planned_tp)}
                        </span>
                      </div>
                      <div className="min-w-0 text-right">
                        <span className="block font-sans text-[10px] text-kairo-ink-muted">
                          Order Size
                        </span>
                        <span className="font-semibold text-kairo-ink">
                          {formatUsd(sizing.notionalUsd)}
                        </span>
                        <span className="block text-[10px] text-kairo-ink-muted">
                          {sizing.shares.toFixed(4)} sh
                        </span>
                      </div>
                    </div>

                    <p className="font-mono text-[11px] tabular-nums text-kairo-ink-muted">
                      ATR {cand.atr_pct.toFixed(2)}% · Risk {formatUsd(sizing.riskUsd)} · Macro{" "}
                      {cand.macro_regime_score.toFixed(1)}/18 · Vol{" "}
                      {cand.stock_volume_score.toFixed(1)}/12
                    </p>

                    <EnrichmentBadges
                      enrichment={enrichmentBySymbol[cand.symbol.toUpperCase()] ?? null}
                      compact
                    />

                    {hasCashRadarPreview ? (
                      <span
                        data-testid={`radar-blocked-pill-${cand.symbol}`}
                        className="kairo-tone-caution flex min-h-[40px] w-full items-center justify-center rounded-lg border px-3 font-mono text-[11px] font-semibold uppercase tracking-wider"
                      >
                        DO NOT BUY (CASH)
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={slotBusy}
                        onClick={() => setConfirmCandidate(cand)}
                        className="kairo-btn-primary min-h-[44px] w-full rounded-lg px-3 font-mono text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:cursor-not-allowed disabled:bg-kairo-elevated disabled:text-kairo-ink-muted"
                      >
                        {slotBusy
                          ? `1-Slot Locked (${activePosition?.symbol})`
                          : "Confirm Fill"}
                      </button>
                    )}
                  </article>
                );
              })}
            </div>

            {/* Desktop Table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[800px] border-collapse text-left font-mono text-xs tabular-nums">
                <thead className="bg-kairo-elevated/80 text-[10px] uppercase tracking-wider text-kairo-ink-secondary">
                  <tr>
                    <th className="px-4 py-3">Rank</th>
                    <th className="px-3 py-3">Symbol</th>
                    <th className="px-3 py-3">Conviction</th>
                    <th className="px-3 py-3 text-right">Scan Close</th>
                    <th className="px-3 py-3 text-right">Live Quote</th>
                    <th className="px-3 py-3 text-right">ATR%</th>
                    <th className="px-3 py-3 text-right">Stop / Target (2.5R)</th>
                    <th className="px-3 py-3 text-right">Order Size (6% Cap)</th>
                    <th className="px-4 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-kairo-border">
                  {boardCandidates.map((cand) => {
                    const isTop = cand.rank === 1 && !hasCashRadarPreview;
                    const isHighlighted = highlightedSymbol === cand.symbol.toUpperCase();
                    const liveQ = demoMode ? null : liveFeed.quotes[cand.symbol.toUpperCase()];
                    const liveVal = liveQ?.price ?? cand.close_price;
                    const sizing = computeCapRiskSizing(
                      cand.close_price,
                      cand.planned_sl,
                      slotUsd,
                      DEFAULT_RISK_CAP_PCT
                    );
                    return (
                      <tr
                        key={cand.id}
                        data-desk-symbol={cand.symbol.toUpperCase()}
                        className={`transition-colors duration-150 hover:bg-kairo-elevated/55 ${
                          isHighlighted
                            ? "bg-kairo-elevated/50 ring-2 ring-inset ring-kairo-gold/80"
                            : hasCashRadarPreview
                              ? "opacity-90"
                              : isTop
                                ? "bg-kairo-elevated/25"
                                : ""
                        }`}
                        style={isTop ? { boxShadow: "inset 3px 0 0 var(--kairo-gold)" } : undefined}
                      >
                        <td className="px-4 py-3">
                          <span
                            className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold ${
                              isTop
                                ? "kairo-gold-pill"
                                : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
                            }`}
                          >
                            #{cand.rank}
                          </span>
                        </td>
                        <td
                          translate="no"
                          className="px-3 py-3 text-sm font-semibold text-kairo-ink"
                        >
                          <div>{cand.symbol}</div>
                          <div className="mt-1">
                            <EnrichmentBadges
                              enrichment={enrichmentBySymbol[cand.symbol.toUpperCase()] ?? null}
                              compact
                            />
                          </div>
                        </td>
                        <td className="px-3 py-3">
                          <span className="font-semibold text-kairo-positive">
                            {cand.conviction_score.toFixed(1)}
                          </span>
                          <span className="ml-2 text-[10px] text-kairo-ink-muted">
                            Macro {cand.macro_regime_score.toFixed(1)} · Vol{" "}
                            {cand.stock_volume_score.toFixed(1)}
                          </span>
                        </td>
                        <td className="px-3 py-3 text-right text-kairo-ink-secondary">
                          {formatUsd(cand.close_price)}
                        </td>
                        <td className="px-3 py-3 text-right">
                          <div className="font-semibold text-kairo-ink">
                            <AnimatedNumber
                              value={liveVal}
                              prefix="$"
                              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                              flashOnChange
                            />
                          </div>
                          {liveQ?.changePct !== null && liveQ?.changePct !== undefined && (
                            <span
                              className={`block text-[10px] ${
                                liveQ.changePct >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                              }`}
                            >
                              {formatSignedPct(liveQ.changePct)}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-3 text-right text-kairo-ink-secondary">
                          {cand.atr_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-3 text-right">
                          <span className="text-kairo-negative">{formatUsd(cand.planned_sl)}</span>
                          <span className="mx-1 text-kairo-ink-muted">/</span>
                          <span className="text-kairo-positive">{formatUsd(cand.planned_tp)}</span>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <span className="text-kairo-ink">{formatUsd(sizing.notionalUsd)}</span>
                          <span className="block text-[10px] text-kairo-ink-muted">
                            {sizing.shares.toFixed(4)} sh · Risk {formatUsd(sizing.riskUsd)}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          {hasCashRadarPreview ? (
                            <span
                              data-testid={`radar-blocked-desktop-${cand.symbol}`}
                              className="kairo-tone-caution inline-flex min-h-[32px] items-center rounded-md border px-2.5 font-mono text-[10px] font-semibold uppercase tracking-wider"
                            >
                              DO NOT BUY (CASH)
                            </span>
                          ) : (
                            <button
                              type="button"
                              disabled={slotBusy}
                              title={
                                slotBusy
                                  ? `Close ${activePosition?.symbol} before opening a new slot`
                                  : `Confirm actual Dime! fill for ${cand.symbol}`
                              }
                              onClick={() => setConfirmCandidate(cand)}
                              className="kairo-btn-primary min-h-[36px] rounded-md px-3 font-mono text-[11px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:cursor-not-allowed disabled:bg-kairo-elevated disabled:text-kairo-ink-muted"
                            >
                              {slotBusy ? "Slot Locked" : "Confirm Fill"}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </motion.section>

      {/* BENTO ROW 3.5: Orthogonal Wave 5 Winner Sleeve (HAA_Top2_PosFilter) */}
      <motion.section
        variants={STAGGER_ITEM}
        aria-label="Orthogonal Sleeve HAA_Top2_PosFilter"
        data-testid="haa-orthogonal-sleeve-card"
        className="kairo-bento-card rounded-xl p-4 sm:p-5"
      >
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-gold">
                Orthogonal Sleeve · Wave 5 Verified
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                  !haaSleeve
                    ? "border-kairo-border bg-kairo-elevated text-kairo-ink-muted"
                    : haaSleeve.canary_risk_on
                      ? "kairo-tone-positive"
                      : "kairo-tone-caution"
                }`}
              >
                {!haaSleeve
                  ? "Awaiting Snapshot"
                  : haaSleeve.canary_risk_on
                    ? "Risk-On"
                    : "Defensive FCD 4.50%"}
              </span>
            </div>
            <h2 className="font-mono text-sm font-semibold text-kairo-ink">
              HAA_Top2_PosFilter (TIP 13612U -&gt; Top 2 ETFs / USD FCD 4.50%)
            </h2>
            <p className="text-xs text-kairo-ink-muted">
              Monthly rebalance (t close -&gt; t+1 open) | 0.421% RT friction | Strictly isolated from locked SPY 2-State + R5 engine.
            </p>
          </div>
          {haaSleeve && (
            <span className="shrink-0 rounded-md border border-kairo-border bg-kairo-elevated px-2.5 py-1 font-mono text-[10px] tabular-nums text-kairo-ink-secondary">
              As of {haaSleeve.as_of_date}
            </span>
          )}
        </div>

        {!haaSleeve ? (
          <div className="mt-3 rounded-lg border border-kairo-border bg-kairo-elevated/45 px-3.5 py-3 font-mono text-xs text-kairo-ink-muted">
            No HAA sleeve snapshot persisted yet. Apply migration 015 and run the daily scan or POST /api/us-desk/haa-sleeve/evaluate.
          </div>
        ) : (
          <div className="mt-3 space-y-3">
            <div className="grid grid-cols-2 gap-2 font-mono tabular-nums sm:grid-cols-6">
              <div className="rounded-lg border border-kairo-border bg-kairo-elevated/60 px-2.5 py-2">
                <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                  TIP Canary
                </span>
                <span
                  className={`text-xs font-semibold ${
                    haaSleeve.canary_risk_on ? "text-kairo-positive" : "text-kairo-caution"
                  }`}
                >
                  {haaSleeve.canary_score_13612u !== null
                    ? `${haaSleeve.canary_score_13612u >= 0 ? "+" : ""}${(haaSleeve.canary_score_13612u * 100).toFixed(2)}%`
                    : "N/A"}
                </span>
              </div>
              {(["SPY", "QQQ", "GLD", "DBC"] as const).map((etf) => {
                const rawScore = haaSleeve.etf_scores?.[etf];
                const wt = Number(haaSleeve.target_weights?.[etf] ?? 0);
                return (
                  <div
                    key={etf}
                    className={`rounded-lg border px-2.5 py-2 ${
                      wt > 0
                        ? "border-kairo-gold/50 bg-kairo-elevated/90"
                        : "border-kairo-border bg-kairo-elevated/45"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-[10px] font-semibold text-kairo-ink">{etf}</span>
                      <span className="text-[10px] font-semibold text-kairo-gold">
                        {Math.round(wt * 100)}%
                      </span>
                    </div>
                    <span
                      className={`text-[10px] ${
                        rawScore === null || rawScore === undefined
                          ? "text-kairo-ink-muted"
                          : rawScore > 0
                            ? "text-kairo-positive"
                            : "text-kairo-negative"
                      }`}
                    >
                      {rawScore !== null && rawScore !== undefined
                        ? `${rawScore >= 0 ? "+" : ""}${(rawScore * 100).toFixed(2)}%`
                        : "N/A"}
                    </span>
                  </div>
                );
              })}
              <div className="rounded-lg border border-kairo-border bg-kairo-elevated/60 px-2.5 py-2">
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[10px] font-semibold text-kairo-ink">USD FCD</span>
                  <span className="text-[10px] font-semibold text-kairo-caution">
                    {Math.round((haaSleeve.fcd_cash_weight ?? 1) * 100)}%
                  </span>
                </div>
                <span className="text-[10px] text-kairo-ink-muted">
                  {(haaSleeve.fcd_annual_rate * 100).toFixed(2)}% p.a.
                </span>
              </div>
            </div>
            <p className="font-mono text-[11px] text-kairo-ink-secondary">
              {haaSleeve.rationale}
            </p>
          </div>
        )}
      </motion.section>

      {/* BENTO ROW 4: Closed Desk Ledger */}
      <motion.section
        variants={STAGGER_ITEM}
        aria-label="Closed Conviction Desk Ledger"
        className="kairo-bento-card overflow-hidden rounded-xl"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border px-4 py-3.5 sm:px-5">
          <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-secondary">
            Closed Desk Ledger ({closedPositions.length})
          </h2>
          {closedPositions.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] tabular-nums">
              <span className="rounded-full border border-kairo-border bg-kairo-elevated px-2.5 py-0.5 text-kairo-ink-secondary">
                Win Rate {closedStats.winRate.toFixed(0)}%
              </span>
              <span
                className={`rounded-full border px-2.5 py-0.5 font-semibold ${
                  closedStats.netUsd >= 0 ? "kairo-tone-positive" : "kairo-tone-negative"
                }`}
              >
                Net {formatSignedUsd(closedStats.netUsd)}
              </span>
            </div>
          )}
        </div>

        {closedPositions.length === 0 ? (
          <div className="px-4 py-7 text-center text-xs text-kairo-ink-muted">
            No closed Conviction Desk trades yet.
          </div>
        ) : (
          <>
            <div className="divide-y divide-kairo-border md:hidden">
              {closedPositions.map((pos) => {
                const held = pos.actual_exit_date
                  ? countUsTradingDaysHeld(pos.entry_date, pos.actual_exit_date)
                  : 0;
                const netUsd = pos.realized_pnl_usd ?? 0;
                const netPct = pos.realized_pnl_pct ?? 0;
                return (
                  <article key={pos.id} className="space-y-1.5 px-4 py-3 font-mono text-xs tabular-nums">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span translate="no" className="font-semibold text-kairo-ink">
                          {pos.symbol}
                        </span>
                        <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 text-[10px] text-kairo-ink-secondary">
                          {formatExitReason(pos.close_reason)}
                        </span>
                      </div>
                      <span
                        className={`shrink-0 font-semibold ${
                          netUsd >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                        }`}
                      >
                        {formatSignedUsd(netUsd)} ({formatSignedPct(netPct)})
                      </span>
                    </div>
                    <p className="text-[11px] text-kairo-ink-muted">
                      {formatUsd(pos.actual_entry_price)} →{" "}
                      {pos.actual_exit_price != null ? formatUsd(pos.actual_exit_price) : "--"} ·{" "}
                      {held}td · Fee {formatUsd(pos.dime_fee_usd ?? 0)}
                      {pos.used_free_quota_leg ? " (Free Leg)" : ""}
                    </p>
                  </article>
                );
              })}
            </div>

            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[680px] border-collapse text-left font-mono text-xs tabular-nums">
                <thead className="bg-kairo-elevated/80 text-[10px] uppercase tracking-wider text-kairo-ink-secondary">
                  <tr>
                    <th className="px-4 py-2.5">Symbol</th>
                    <th className="px-3 py-2.5">Entry / Exit</th>
                    <th className="px-3 py-2.5">Dates (Hold)</th>
                    <th className="px-3 py-2.5">Exit Reason</th>
                    <th className="px-3 py-2.5 text-right">Dime! Fee</th>
                    <th className="px-4 py-2.5 text-right">Net PnL</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-kairo-border">
                  {closedPositions.map((pos) => {
                    const held = pos.actual_exit_date
                      ? countUsTradingDaysHeld(pos.entry_date, pos.actual_exit_date)
                      : 0;
                    const netUsd = pos.realized_pnl_usd ?? 0;
                    const netPct = pos.realized_pnl_pct ?? 0;
                    return (
                      <tr key={pos.id} className="transition-colors duration-150 hover:bg-kairo-elevated/40">
                        <td translate="no" className="px-4 py-2.5 font-semibold text-kairo-ink">
                          {pos.symbol}
                        </td>
                        <td className="px-3 py-2.5 text-kairo-ink-secondary">
                          {formatUsd(pos.actual_entry_price)} →{" "}
                          {pos.actual_exit_price != null ? formatUsd(pos.actual_exit_price) : "--"}
                        </td>
                        <td className="px-3 py-2.5 text-kairo-ink-muted">
                          {pos.entry_date} to {pos.actual_exit_date ?? "--"} ({held}td)
                        </td>
                        <td className="px-3 py-2.5 text-kairo-ink-secondary">
                          {formatExitReason(pos.close_reason)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-kairo-ink-secondary">
                          {formatUsd(pos.dime_fee_usd ?? 0)}
                          {pos.used_free_quota_leg ? " (Free Leg)" : ""}
                        </td>
                        <td
                          className={`px-4 py-2.5 text-right font-semibold ${
                            netUsd >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                          }`}
                        >
                          {formatSignedUsd(netUsd)} ({formatSignedPct(netPct)})
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </motion.section>

      <p
        translate="no"
        className="px-1 font-mono text-[10px] tracking-wide text-kairo-ink-muted"
      >
        Engine: U1_US_TREND_CONT · {US_DESK_UNIVERSE_LABEL} · Pure 3-Exit (SL -2 ATR / TP +5 ATR / 25td)
      </p>

      <AnimatePresence>
        {confirmCandidate && (
          <ConfirmFillModal
            key="confirm-fill-modal"
            candidate={confirmCandidate}
            slotUsd={slotUsd}
            demoMode={Boolean(demoMode)}
            onClose={() => setConfirmCandidate(null)}
            onConfirmed={(pos) => {
              setActivePosition(pos);
              setConfirmCandidate(null);
              setStatusBanner(
                `Locked 1-slot: ${pos.symbol} at ${formatUsd(pos.actual_entry_price)} · SL ${formatUsd(pos.stop_loss)} · TP ${formatUsd(pos.target_price)} · Time-Stop ${pos.time_stop_date}`
              );
            }}
          />
        )}

        {showCloseModal && activePosition && (
          <ClosePositionModal
            key="close-position-modal"
            position={activePosition}
            initialExitPrice={activeLivePrice}
            demoMode={Boolean(demoMode)}
            onClose={() => setShowCloseModal(false)}
            onClosed={(closedPos) => {
              setActivePosition(null);
              setClosedPositions((prev) => [closedPos, ...prev]);
              setShowCloseModal(false);
              setStatusBanner(
                `Closed ${closedPos.symbol}: Net ${formatSignedUsd(closedPos.realized_pnl_usd ?? 0)}. 1-slot is now free.`
              );
            }}
          />
        )}
      </AnimatePresence>
    </motion.div>
  );
}

function GateGaugeCard({
  gateLabel,
  condition,
  passed,
  ready,
  diffPct,
  primaryValue,
  thresholdValue,
  primaryTestId,
  thresholdTestId,
  gapText,
}: {
  gateLabel: string;
  condition: string;
  passed: boolean;
  ready: boolean;
  diffPct: number;
  primaryValue: string;
  thresholdValue: string;
  primaryTestId?: string;
  thresholdTestId?: string;
  gapText: string;
}) {
  // Map [-4%, +4%] onto centered gauge fill
  const clamped = Math.max(-4, Math.min(4, diffPct));
  const posRatio = ready ? (clamped + 4) / 8 : 0.5;
  const barLeft = ready ? (clamped >= 0 ? 50 : posRatio * 100) : 50;
  const barWidth = ready ? Math.abs(posRatio * 100 - 50) : 0;

  return (
    <div className="min-w-0 space-y-2 rounded-lg border border-kairo-border bg-kairo-elevated/55 p-3 font-mono tabular-nums">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[10px] uppercase tracking-wider text-kairo-ink-muted">
          {gateLabel}
        </span>
        <span
          className={`shrink-0 rounded-full border px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${
            !ready
              ? "border-kairo-border bg-kairo-card text-kairo-ink-muted"
              : passed
                ? "kairo-tone-positive"
                : "kairo-tone-caution"
          }`}
        >
          {!ready ? "N/A" : passed ? "Pass" : "Wait"}
        </span>
      </div>

      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-semibold text-kairo-ink">{condition}</span>
        <span
          className={`text-[11px] font-semibold ${
            !ready ? "text-kairo-ink-muted" : passed ? "text-kairo-positive" : "text-kairo-caution"
          }`}
        >
          {gapText}
        </span>
      </div>

      <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-kairo-canvas">
        <span
          aria-hidden="true"
          className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-kairo-ink-muted/60"
        />
        {ready && barWidth > 0 && (
          <div
            className="absolute inset-y-0 rounded-full transition-[left,width] duration-300"
            style={{
              left: `${barLeft}%`,
              width: `${Math.max(2, barWidth)}%`,
              backgroundColor: passed ? "var(--kairo-positive)" : "var(--kairo-caution)",
            }}
          />
        )}
      </div>

      <div className="flex items-center justify-between gap-2 text-[10px] text-kairo-ink-muted">
        <span data-testid={primaryTestId}>{primaryValue}</span>
        <span data-testid={thresholdTestId}>Threshold {thresholdValue}</span>
      </div>
    </div>
  );
}

function MetricTile({
  label,
  value,
  subtext,
  accent = "text-kairo-ink",
  subtextTone = "text-kairo-ink-muted",
}: {
  label: string;
  value: string;
  subtext?: string;
  accent?: string;
  subtextTone?: string;
}) {
  return (
    <div className="min-w-0 rounded-lg border border-kairo-border bg-kairo-elevated/55 px-2.5 py-2">
      <span className="block truncate font-mono text-[9px] uppercase tracking-wider text-kairo-ink-muted">
        {label}
      </span>
      <span className={`block break-words font-mono text-xs font-semibold tabular-nums ${accent}`}>
        {value}
      </span>
      {subtext && (
        <span className={`mt-0.5 block truncate font-sans text-[10px] ${subtextTone}`}>
          {subtext}
        </span>
      )}
    </div>
  );
}

export default function DeskPage() {
  return (
    <Suspense
      fallback={
        <div className="kairo-bento-card rounded-xl p-6 font-mono text-xs text-kairo-ink-muted">
          Loading US Conviction Desk…
        </div>
      }
    >
      <USConvictionDeskContent />
    </Suspense>
  );
}
