"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { RefreshCw } from "lucide-react";
import { ClosePositionModal, ConfirmFillModal } from "@/components/desk/DeskModals";
import { getSupabaseClient } from "@/lib/supabase";
import {
  DEFAULT_RISK_CAP_PCT,
  DEFAULT_SLOT_USD,
  DEFAULT_TIME_STOP_TRADING_DAYS,
  US_DESK_SLEEVE_CODE,
  computeCapRiskSizing,
  countUsTradingDaysHeld,
  type USDeskCandidateRow,
  type USDeskPositionRow,
  type USDeskScanRow,
} from "@/lib/usDeskMath";

const SLOT_STORAGE_KEY = "kairo_us_desk_slot_usd";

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
    universe_count: 35,
    eligible_count: 35,
    candidates_count: mode === "cash" ? 0 : 3,
    created_at: "2026-12-18T14:47:12Z",
  };

  const candidates: USDeskCandidateRow[] =
    mode === "cash"
      ? []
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

  return { scanActive, candidates, activePosition, closedPositions };
}

function USConvictionDeskContent() {
  const searchParams = useSearchParams();
  const demoParam = searchParams.get("demo");
  const demoMode =
    demoParam === "active" || demoParam === "cash" || demoParam === "open"
      ? demoParam
      : null;

  const [slotUsd, setSlotUsd] = useState<number>(DEFAULT_SLOT_USD);
  const [latestScan, setLatestScan] = useState<USDeskScanRow | null>(null);
  const [candidates, setCandidates] = useState<USDeskCandidateRow[]>([]);
  const [activePosition, setActivePosition] = useState<USDeskPositionRow | null>(null);
  const [closedPositions, setClosedPositions] = useState<USDeskPositionRow[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [migrationPending, setMigrationPending] = useState<boolean>(false);
  const [confirmCandidate, setConfirmCandidate] = useState<USDeskCandidateRow | null>(null);
  const [showCloseModal, setShowCloseModal] = useState<boolean>(false);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);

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

  const handleSlotChange = (raw: string) => {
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
        const [scansRes, posRes] = await Promise.all([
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
      .subscribe();

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [demoMode, loadFromSupabase]);

  const isCash = latestScan?.desk_status === "CASH";
  const slotBusy = activePosition !== null;
  const tradingDaysHeld = activePosition
    ? countUsTradingDaysHeld(activePosition.entry_date)
    : 0;
  const progressPct = Math.min(
    100,
    Math.round((tradingDaysHeld / (activePosition?.time_stop_trading_days || 25)) * 100)
  );

  // Pure display-level 2-gate distance telemetry (zero ranker math mutation)
  const spyClose = latestScan?.spy_close ?? null;
  const spyEma20 = latestScan?.spy_ema20 ?? null;
  const spyEma30 = latestScan?.spy_ema30 ?? null;
  const spyEma90 = latestScan?.spy_ema90 ?? null;

  const hasFastGate = spyClose !== null && spyEma20 !== null && spyEma20 > 0;
  const fastPass = hasFastGate ? spyClose > spyEma20 : false;
  const fastDiffUsd = hasFastGate ? spyClose - spyEma20 : 0;
  const fastDiffPct = hasFastGate ? (fastDiffUsd / spyEma20) * 100 : 0;

  const hasMacroGate = spyEma30 !== null && spyEma90 !== null && spyEma90 > 0;
  const macroPass = hasMacroGate ? spyEma30 > spyEma90 : false;
  const macroDiffUsd = hasMacroGate ? spyEma30 - spyEma90 : 0;
  const macroDiffPct = hasMacroGate ? (macroDiffUsd / spyEma90) * 100 : 0;

  const macroScore = latestScan?.macro_regime_score ?? 0;
  const macroScoreRatio = Math.max(0, Math.min(1, macroScore / 18));

  let directiveHeadline = "Waiting for Latest US Daily Scan";
  let directiveDetail =
    "Next scheduled scan runs Mon–Fri at 14:47 UTC to evaluate SPY trend gates and rank Spot LONG setups.";

  if (latestScan) {
    if (isCash) {
      directiveHeadline = "Hold USD in Dime! FCD";
      if (!macroPass && fastPass) {
        directiveDetail = `Short-term momentum recovered, waiting for SPY EMA30 to reclaim EMA90 (${formatUsd(Math.abs(macroDiffUsd))} / ${Math.abs(macroDiffPct).toFixed(2)}% gap) before new entries.`;
      } else if (macroPass && !fastPass) {
        directiveDetail = `Long-term trend intact, waiting for SPY Close to reclaim EMA20 (${formatUsd(Math.abs(fastDiffUsd))} / ${Math.abs(fastDiffPct).toFixed(2)}% gap) before new entries.`;
      } else {
        directiveDetail =
          "Both SPY trend gates are below threshold. Wait in USD cash until Close > EMA20 and EMA30 > EMA90.";
      }
    } else if (slotBusy && activePosition) {
      directiveHeadline = `Buy Mode Active — 1-Slot Held (${activePosition.symbol})`;
      directiveDetail =
        "Your 1-slot budget is occupied. Monitor active stop-loss, target, and 25-day time-stop alerts below.";
    } else {
      directiveHeadline = "Buy Mode Active — Review Top Ranked Candidate";
      directiveDetail =
        "Both SPY trend gates are bullish. Review Rank #1 sizing and confirm your actual Dime! fill price.";
    }
  }

  const slotBadgeLabel = activePosition
    ? activePosition.exit_signal_reason
      ? formatExitReason(activePosition.exit_signal_reason)
      : "Monitoring Exits"
    : "Slot Open";

  return (
    <div className="space-y-4 overflow-x-hidden">
      {/* Header Row */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
            US Equities · 1-Slot Swing · 2.5R Target · 25-Day Max Hold
          </p>
          <h1 className="mt-0.5 text-balance text-lg font-semibold tracking-tight text-[#FAFAFA]">
            US Spot LONG Conviction Desk
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <label className="flex min-h-[44px] flex-1 items-center justify-between gap-2 rounded-md border border-[#27272A] bg-[#111114] px-3 transition-colors duration-150 focus-within:border-[#22D3EE] focus-within:ring-2 focus-within:ring-[#22D3EE]/30 sm:min-h-[36px] sm:flex-initial">
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
              Slot ($)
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
              className="w-20 bg-transparent text-right font-mono text-sm font-semibold tabular-nums text-[#FAFAFA] focus:outline-none"
            />
          </label>
          <button
            type="button"
            disabled={refreshing}
            onClick={() => void loadFromSupabase(true)}
            className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 rounded-md border border-[#27272A] bg-[#18181B] px-3.5 font-mono text-xs font-medium text-[#FAFAFA] transition-[color,border-color,transform] duration-150 hover:border-[#3F3F46] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:opacity-60 sm:min-h-[36px]"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
            />
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {statusBanner && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-4 py-2.5 font-mono text-xs text-[#10B981]"
        >
          <span className="min-w-0 break-words">{statusBanner}</span>
          <button
            type="button"
            onClick={() => setStatusBanner(null)}
            className="min-h-[36px] shrink-0 rounded px-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] transition-colors duration-150 hover:text-[#FAFAFA] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE]"
          >
            Dismiss
          </button>
        </div>
      )}

      {migrationPending && (
        <div
          role="alert"
          className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 font-mono text-xs text-[#F59E0B]"
        >
          Conviction Desk tables are not yet available on Supabase. Apply migration{" "}
          <code translate="no">012_kairo_v090_us_conviction_desk.sql</code> or preview states via{" "}
          <code translate="no">?demo=active</code>, <code translate="no">?demo=cash</code>, or{" "}
          <code translate="no">?demo=open</code>.
        </div>
      )}

      {/* 1. Action-First 3-Second Regime Banner */}
      <section
        aria-label="Desk Regime Status"
        className={`rounded-lg border bg-[#111114] p-4 ${
          isCash ? "border-amber-500/35" : "border-[#27272A]"
        }`}
      >
        <div className="space-y-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider ${
                    isCash
                      ? "border-amber-500/40 bg-amber-500/10 text-[#F59E0B]"
                      : latestScan
                        ? "border-emerald-500/40 bg-emerald-500/10 text-[#10B981]"
                        : "border-[#27272A] bg-[#18181B] text-[#A1A1AA]"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${
                      isCash
                        ? "bg-[#F59E0B]"
                        : latestScan
                          ? "bg-[#10B981]"
                          : "bg-zinc-600"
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
                <span className="font-mono text-[11px] tabular-nums text-[#A1A1AA]">
                  Scan {latestScan?.scan_date ?? "--"}
                </span>
                <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] text-[#71717A]">
                  Live via Supabase
                </span>
              </div>

              <p
                className={`text-sm font-semibold tracking-tight ${
                  isCash
                    ? "text-[#F59E0B]"
                    : latestScan
                      ? "text-[#10B981]"
                      : "text-[#FAFAFA]"
                }`}
              >
                {directiveHeadline}
              </p>
              <p className="max-w-2xl text-xs leading-relaxed text-[#A1A1AA]">
                {directiveDetail}
              </p>
            </div>

            {/* 2-Gate Readiness Strip */}
            <div className="grid shrink-0 grid-cols-2 gap-2 lg:w-[340px]">
              <GateCard
                gateLabel="Gate 1"
                condition="Close > EMA20"
                passed={fastPass}
                ready={hasFastGate}
                gapText={
                  hasFastGate
                    ? `${formatSignedUsd(fastDiffUsd)} (${formatSignedPct(fastDiffPct)})`
                    : "--"
                }
              />
              <GateCard
                gateLabel="Gate 2"
                condition="EMA30 > EMA90"
                passed={macroPass}
                ready={hasMacroGate}
                gapText={
                  hasMacroGate
                    ? `${formatSignedUsd(macroDiffUsd)} (${formatSignedPct(macroDiffPct)})`
                    : "--"
                }
              />
            </div>
          </div>

          {/* 4 Consistent Price & Score Tiles */}
          <div className="grid grid-cols-2 gap-2 font-mono tabular-nums sm:grid-cols-4">
            <MetricTile
              label="SPY Close"
              value={spyClose !== null ? formatUsd(spyClose) : "--"}
              subtext={
                hasFastGate
                  ? `vs EMA20 ${formatSignedPct(fastDiffPct)}`
                  : undefined
              }
              subtextTone={
                hasFastGate
                  ? fastPass
                    ? "text-[#10B981]"
                    : "text-[#F59E0B]"
                  : "text-[#71717A]"
              }
            />
            <MetricTile
              label="EMA20 / EMA30"
              value={
                spyEma20 !== null && spyEma30 !== null
                  ? `${formatUsd(spyEma20)} / ${formatUsd(spyEma30)}`
                  : "--"
              }
              subtext="Short & mid trend"
            />
            <MetricTile
              label="SPY EMA90"
              value={spyEma90 !== null ? formatUsd(spyEma90) : "--"}
              subtext={
                hasMacroGate
                  ? `EMA30 ${formatSignedUsd(macroDiffUsd)}`
                  : undefined
              }
              subtextTone={
                hasMacroGate
                  ? macroPass
                    ? "text-[#10B981]"
                    : "text-[#F59E0B]"
                  : "text-[#71717A]"
              }
            />
            <div
              title="Macro tailwind weighting for candidate ranking (0–18): EMA30/90 spread 0–10, Close > EMA20 0–4, 20d momentum 0–4. Activation requires both trend gates above."
              className="min-w-0 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-2"
            >
              <div className="flex items-center justify-between gap-1">
                <span className="truncate font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
                  Macro Score
                </span>
                <span className="font-mono text-[9px] text-[#52525B]">0–18</span>
              </div>
              <span className="block font-mono text-xs font-semibold tabular-nums text-[#FAFAFA]">
                {latestScan ? `${macroScore.toFixed(1)} / 18` : "--"}
              </span>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#09090B]">
                <div
                  className={`h-full w-full origin-left rounded-full transition-transform duration-200 ${
                    isCash ? "bg-[#F59E0B]" : "bg-[#10B981]"
                  }`}
                  style={{ transform: `scaleX(${macroScoreRatio})` }}
                />
              </div>
              <span className="mt-1 block truncate font-sans text-[10px] text-[#71717A]">
                Ranker tailwind (0–18)
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* 2. Active 1-Slot Position Card */}
      <section
        aria-label="Active 1-Slot Position"
        className="rounded-lg border border-[#27272A] bg-[#111114] p-4"
      >
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#A1A1AA]">
              Active 1-Slot Position
            </h2>
            <span
              className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                activePosition
                  ? activePosition.status === "EXIT_SIGNALED"
                    ? "border-rose-500/40 bg-rose-500/10 text-[#F43F5E]"
                    : "border-cyan-500/40 bg-cyan-500/10 text-[#22D3EE]"
                  : "border-[#27272A] bg-[#18181B] text-[#A1A1AA]"
              }`}
            >
              {slotBadgeLabel}
            </span>
          </div>

          {activePosition && (
            <button
              type="button"
              onClick={() => setShowCloseModal(true)}
              className="min-h-[44px] rounded-md bg-zinc-100 px-3.5 font-mono text-xs font-semibold text-zinc-950 transition-[opacity,transform] duration-150 hover:opacity-90 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[36px]"
            >
              Mark Sold / Close
            </button>
          )}
        </div>

        {activePosition ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2 font-mono text-xs tabular-nums sm:grid-cols-3 lg:grid-cols-6">
              <div className="min-w-0 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-2">
                <span className="block font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
                  Symbol
                </span>
                <span
                  translate="no"
                  className="font-mono text-xs font-semibold text-[#FAFAFA]"
                >
                  {activePosition.symbol}
                </span>
              </div>
              <MetricTile
                label="Actual Fill"
                value={formatUsd(activePosition.actual_entry_price)}
              />
              <MetricTile
                label="Allocated / Shares"
                value={`${formatUsd(activePosition.notional_usd)}`}
                subtext={`${activePosition.shares.toFixed(4)} sh`}
              />
              <MetricTile
                label="Stop-Loss (-2 ATR)"
                value={formatUsd(activePosition.stop_loss)}
                accent="text-[#F43F5E]"
              />
              <MetricTile
                label="Target (+5 ATR)"
                value={formatUsd(activePosition.target_price)}
                accent="text-[#10B981]"
              />
              <MetricTile
                label="Time-Stop (25td)"
                value={activePosition.time_stop_date}
                accent="text-[#F59E0B]"
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tabular-nums text-[#A1A1AA]">
                <span>
                  Holding {tradingDaysHeld} / {activePosition.time_stop_trading_days} US trading
                  days (Entry {activePosition.entry_date})
                </span>
                <span>{progressPct}%</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#18181B]">
                <div
                  className={`h-full w-full origin-left rounded-full transition-transform duration-200 ${
                    progressPct >= 90 ? "bg-[#F59E0B]" : "bg-[#22D3EE]"
                  }`}
                  style={{ transform: `scaleX(${Math.max(0, Math.min(1, progressPct / 100))})` }}
                />
              </div>
            </div>
          </div>
        ) : (
          <p className="text-xs leading-relaxed text-[#A1A1AA]">
            {isCash
              ? "Flat and protected. Your slot stays idle in USD until SPY clears both trend gates and the Conviction Board re-opens."
              : "Slot is open. Pick a ranked candidate below, confirm your actual Dime! fill price, and arm automatic stop-loss, target, and 25-day LINE alerts."}
          </p>
        )}
      </section>

      {/* 3. Ranked Buy Candidates */}
      <section
        aria-label="Ranked Buy Candidates"
        className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-4 py-3">
          <div>
            <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#A1A1AA]">
              Ranked Buy Candidates
            </h2>
            <p className="mt-0.5 text-xs text-[#71717A]">
              Regime + Volume ranker · 6% max risk cap on {formatUsd(slotUsd)} slot · Price &gt;=
              $6.67 · Max 1 open position
            </p>
          </div>
          {slotBusy && (
            <span className="rounded border border-amber-500/35 bg-amber-500/10 px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider text-[#F59E0B]">
              1-Slot Locked ({activePosition?.symbol})
            </span>
          )}
        </div>

        {candidates.length === 0 ? (
          <div className="px-4 py-8 text-center text-xs text-[#A1A1AA]">
            {isCash
              ? "Cash regime active — no Spot LONG buy candidates emitted today."
              : "No US Spot LONG candidates qualified in the latest scan."}
          </div>
        ) : (
          <>
            {/* Mobile Candidate Cards (Zero Horizontal Clipping on 390px) */}
            <div className="divide-y divide-[#27272A] md:hidden">
              {candidates.map((cand) => {
                const sizing = computeCapRiskSizing(
                  cand.close_price,
                  cand.planned_sl,
                  slotUsd,
                  DEFAULT_RISK_CAP_PCT
                );
                return (
                  <article key={cand.id} className="space-y-3 p-4">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[11px] font-semibold tabular-nums text-[#A1A1AA]">
                          #{cand.rank}
                        </span>
                        <div className="min-w-0">
                          <span
                            translate="no"
                            className="block font-mono text-base font-bold text-[#FAFAFA]"
                          >
                            {cand.symbol}
                          </span>
                          <span className="font-mono text-xs tabular-nums text-[#A1A1AA]">
                            Close {formatUsd(cand.close_price)}
                          </span>
                        </div>
                      </div>
                      <span className="shrink-0 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-xs font-semibold tabular-nums text-[#10B981]">
                        Score {cand.conviction_score.toFixed(1)}
                      </span>
                    </div>

                    <div className="grid grid-cols-3 gap-2 rounded-md border border-[#27272A] bg-[#18181B] p-2.5 font-mono text-xs tabular-nums">
                      <div className="min-w-0">
                        <span className="block font-sans text-[10px] text-[#71717A]">
                          Stop-Loss
                        </span>
                        <span className="font-semibold text-[#F43F5E]">
                          {formatUsd(cand.planned_sl)}
                        </span>
                      </div>
                      <div className="min-w-0">
                        <span className="block font-sans text-[10px] text-[#71717A]">
                          Target 2.5R
                        </span>
                        <span className="font-semibold text-[#10B981]">
                          {formatUsd(cand.planned_tp)}
                        </span>
                      </div>
                      <div className="min-w-0 text-right">
                        <span className="block font-sans text-[10px] text-[#71717A]">
                          Order Size
                        </span>
                        <span className="font-semibold text-[#FAFAFA]">
                          {formatUsd(sizing.notionalUsd)}
                        </span>
                        <span className="block text-[10px] text-[#71717A]">
                          {sizing.shares.toFixed(4)} sh
                        </span>
                      </div>
                    </div>

                    <p className="font-mono text-[11px] tabular-nums text-[#71717A]">
                      ATR {cand.atr_pct.toFixed(2)}% · Risk {formatUsd(sizing.riskUsd)} · Macro{" "}
                      {cand.macro_regime_score.toFixed(1)}/18 · Vol{" "}
                      {cand.stock_volume_score.toFixed(1)}/12
                    </p>

                    <button
                      type="button"
                      disabled={slotBusy}
                      onClick={() => setConfirmCandidate(cand)}
                      className="min-h-[44px] w-full rounded-md bg-zinc-100 px-3 font-mono text-xs font-semibold text-zinc-950 transition-[opacity,transform] duration-150 hover:opacity-90 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:cursor-not-allowed disabled:bg-[#18181B] disabled:text-[#71717A]"
                    >
                      {slotBusy
                        ? `1-Slot Locked (${activePosition?.symbol})`
                        : "Confirm Fill"}
                    </button>
                  </article>
                );
              })}
            </div>

            {/* Desktop Table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[760px] border-collapse text-left font-mono text-xs tabular-nums">
                <thead className="bg-[#18181B] text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                  <tr>
                    <th className="px-3.5 py-2.5">Rank</th>
                    <th className="px-3 py-2.5">Symbol</th>
                    <th className="px-3 py-2.5">Conviction</th>
                    <th className="px-3 py-2.5 text-right">Close</th>
                    <th className="px-3 py-2.5 text-right">ATR%</th>
                    <th className="px-3 py-2.5 text-right">Stop / Target (2.5R)</th>
                    <th className="px-3 py-2.5 text-right">Order Size (6% Cap)</th>
                    <th className="px-3.5 py-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#27272A]">
                  {candidates.map((cand) => {
                    const sizing = computeCapRiskSizing(
                      cand.close_price,
                      cand.planned_sl,
                      slotUsd,
                      DEFAULT_RISK_CAP_PCT
                    );
                    return (
                      <tr
                        key={cand.id}
                        className="transition-colors duration-150 hover:bg-[#18181B]/70"
                      >
                        <td className="px-3.5 py-3 font-semibold text-[#A1A1AA]">
                          #{cand.rank}
                        </td>
                        <td
                          translate="no"
                          className="px-3 py-3 font-semibold text-[#FAFAFA]"
                        >
                          {cand.symbol}
                        </td>
                        <td className="px-3 py-3">
                          <span className="font-semibold text-[#10B981]">
                            {cand.conviction_score.toFixed(1)}
                          </span>
                          <span className="ml-2 text-[10px] text-[#71717A]">
                            Macro {cand.macro_regime_score.toFixed(1)} · Vol{" "}
                            {cand.stock_volume_score.toFixed(1)}
                          </span>
                        </td>
                        <td className="px-3 py-3 text-right text-[#FAFAFA]">
                          {formatUsd(cand.close_price)}
                        </td>
                        <td className="px-3 py-3 text-right text-[#A1A1AA]">
                          {cand.atr_pct.toFixed(2)}%
                        </td>
                        <td className="px-3 py-3 text-right">
                          <span className="text-[#F43F5E]">{formatUsd(cand.planned_sl)}</span>
                          <span className="mx-1 text-[#52525B]">/</span>
                          <span className="text-[#10B981]">{formatUsd(cand.planned_tp)}</span>
                        </td>
                        <td className="px-3 py-3 text-right">
                          <span className="text-[#FAFAFA]">{formatUsd(sizing.notionalUsd)}</span>
                          <span className="block text-[10px] text-[#71717A]">
                            {sizing.shares.toFixed(4)} sh · Risk {formatUsd(sizing.riskUsd)}
                          </span>
                        </td>
                        <td className="px-3.5 py-3 text-right">
                          <button
                            type="button"
                            disabled={slotBusy}
                            title={
                              slotBusy
                                ? `Close ${activePosition?.symbol} before opening a new slot`
                                : `Confirm actual Dime! fill for ${cand.symbol}`
                            }
                            onClick={() => setConfirmCandidate(cand)}
                            className="min-h-[36px] rounded-md bg-zinc-100 px-3 font-mono text-[11px] font-semibold text-zinc-950 transition-[opacity,transform] duration-150 hover:opacity-90 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:cursor-not-allowed disabled:bg-[#18181B] disabled:text-[#71717A]"
                          >
                            {slotBusy ? "Slot Locked" : "Confirm Fill"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>

      {/* 4. Closed Desk Ledger */}
      <section
        aria-label="Closed Conviction Desk Ledger"
        className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
      >
        <div className="border-b border-[#27272A] px-4 py-3">
          <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#A1A1AA]">
            Closed Desk Ledger ({closedPositions.length})
          </h2>
        </div>

        {closedPositions.length === 0 ? (
          <div className="px-4 py-6 text-center text-xs text-[#71717A]">
            No closed Conviction Desk trades yet.
          </div>
        ) : (
          <>
            {/* Mobile Ledger Cards */}
            <div className="divide-y divide-[#27272A] md:hidden">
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
                        <span translate="no" className="font-semibold text-[#FAFAFA]">
                          {pos.symbol}
                        </span>
                        <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 text-[10px] text-[#A1A1AA]">
                          {formatExitReason(pos.close_reason)}
                        </span>
                      </div>
                      <span
                        className={`shrink-0 font-semibold ${
                          netUsd >= 0 ? "text-[#10B981]" : "text-[#F43F5E]"
                        }`}
                      >
                        {formatSignedUsd(netUsd)} ({formatSignedPct(netPct)})
                      </span>
                    </div>
                    <p className="text-[11px] text-[#71717A]">
                      {formatUsd(pos.actual_entry_price)} →{" "}
                      {pos.actual_exit_price != null ? formatUsd(pos.actual_exit_price) : "--"} ·{" "}
                      {held}td · Fee {formatUsd(pos.dime_fee_usd ?? 0)}
                      {pos.used_free_quota_leg ? " (Free Leg)" : ""}
                    </p>
                  </article>
                );
              })}
            </div>

            {/* Desktop Ledger Table */}
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[680px] border-collapse text-left font-mono text-xs tabular-nums">
                <thead className="bg-[#18181B] text-[10px] uppercase tracking-wider text-[#A1A1AA]">
                  <tr>
                    <th className="px-3.5 py-2.5">Symbol</th>
                    <th className="px-3 py-2.5">Entry / Exit</th>
                    <th className="px-3 py-2.5">Dates (Hold)</th>
                    <th className="px-3 py-2.5">Exit Reason</th>
                    <th className="px-3 py-2.5 text-right">Dime! Fee</th>
                    <th className="px-3.5 py-2.5 text-right">Net PnL</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#27272A]">
                  {closedPositions.map((pos) => {
                    const held = pos.actual_exit_date
                      ? countUsTradingDaysHeld(pos.entry_date, pos.actual_exit_date)
                      : 0;
                    const netUsd = pos.realized_pnl_usd ?? 0;
                    const netPct = pos.realized_pnl_pct ?? 0;
                    return (
                      <tr key={pos.id}>
                        <td
                          translate="no"
                          className="px-3.5 py-2.5 font-semibold text-[#FAFAFA]"
                        >
                          {pos.symbol}
                        </td>
                        <td className="px-3 py-2.5 text-[#A1A1AA]">
                          {formatUsd(pos.actual_entry_price)} →{" "}
                          {pos.actual_exit_price != null ? formatUsd(pos.actual_exit_price) : "--"}
                        </td>
                        <td className="px-3 py-2.5 text-[#71717A]">
                          {pos.entry_date} to {pos.actual_exit_date ?? "--"} ({held}td)
                        </td>
                        <td className="px-3 py-2.5 text-[#A1A1AA]">
                          {formatExitReason(pos.close_reason)}
                        </td>
                        <td className="px-3 py-2.5 text-right text-[#A1A1AA]">
                          {formatUsd(pos.dime_fee_usd ?? 0)}
                          {pos.used_free_quota_leg ? " (Free Leg)" : ""}
                        </td>
                        <td
                          className={`px-3.5 py-2.5 text-right font-semibold ${
                            netUsd >= 0 ? "text-[#10B981]" : "text-[#F43F5E]"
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
      </section>

      {/* Quiet Spec Traceability Footer */}
      <p
        translate="no"
        className="px-1 font-mono text-[10px] tracking-wide text-[#52525B]"
      >
        Engine: U1_US_TREND_CONT · Pure 3-Exit (SL -2 ATR / TP +5 ATR / 25td)
      </p>

      {confirmCandidate && (
        <ConfirmFillModal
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
          position={activePosition}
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
    </div>
  );
}

function GateCard({
  gateLabel,
  condition,
  passed,
  ready,
  gapText,
}: {
  gateLabel: string;
  condition: string;
  passed: boolean;
  ready: boolean;
  gapText: string;
}) {
  return (
    <div className="min-w-0 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-2 font-mono tabular-nums">
      <div className="flex items-center justify-between gap-1.5">
        <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
          {gateLabel}
        </span>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 text-[9px] font-semibold uppercase ${
            !ready
              ? "border-[#27272A] bg-[#111114] text-[#71717A]"
              : passed
                ? "border-emerald-500/35 bg-emerald-500/10 text-[#10B981]"
                : "border-amber-500/35 bg-amber-500/10 text-[#F59E0B]"
          }`}
        >
          {!ready ? "N/A" : passed ? "Pass" : "Wait"}
        </span>
      </div>
      <span className="mt-1 block text-[11px] font-medium text-[#FAFAFA]">
        {condition}
      </span>
      <span
        className={`mt-0.5 block text-[11px] font-semibold ${
          !ready ? "text-[#71717A]" : passed ? "text-[#10B981]" : "text-[#F59E0B]"
        }`}
      >
        {gapText}
      </span>
    </div>
  );
}

function MetricTile({
  label,
  value,
  subtext,
  accent = "text-[#FAFAFA]",
  subtextTone = "text-[#71717A]",
}: {
  label: string;
  value: string;
  subtext?: string;
  accent?: string;
  subtextTone?: string;
}) {
  return (
    <div className="min-w-0 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-2">
      <span className="block truncate font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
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
        <div className="rounded-lg border border-[#27272A] bg-[#111114] p-6 font-mono text-xs text-[#71717A]">
          Loading US Conviction Desk…
        </div>
      }
    >
      <USConvictionDeskContent />
    </Suspense>
  );
}
