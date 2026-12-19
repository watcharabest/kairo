"use client";

import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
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

  // Pure Supabase read-only hydration (ZERO Railway wakeups on passive load)
  const loadFromSupabase = useCallback(async () => {
    if (demoMode) {
      const fx = buildDemoFixtures(demoMode);
      setLatestScan(fx.scanActive);
      setCandidates(fx.candidates);
      setActivePosition(fx.activePosition);
      setClosedPositions(fx.closedPositions);
      setMigrationPending(false);
      setLoading(false);
      return;
    }

    const supabase = getSupabaseClient();
    if (!supabase) {
      setLoading(false);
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
        if (msg.toLowerCase().includes("does not exist") || msg.includes("42P01") || msg.includes("PGRST205")) {
          setMigrationPending(true);
        }
        setLoading(false);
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
    }
  }, [demoMode]);

  useEffect(() => {
    void loadFromSupabase();
    if (demoMode) return;
    const supabase = getSupabaseClient();
    if (!supabase) return;

    const channel = supabase
      .channel("kairo-us-desk-live")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_scans" },
        () => void loadFromSupabase()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_candidates" },
        () => void loadFromSupabase()
      )
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_us_desk_positions" },
        () => void loadFromSupabase()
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

  return (
    <div className="space-y-4 overflow-x-hidden">
      {/* Header Row */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
            {US_DESK_SLEEVE_CODE} | BE_OFF PURE 3-EXIT
          </p>
          <h1 className="mt-0.5 text-lg font-semibold tracking-tight text-[#FAFAFA]">
            US Spot LONG Conviction Desk
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <label className="flex min-h-[40px] items-center gap-2 rounded border border-[#27272A] bg-[#111114] px-3 sm:min-h-[34px]">
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
              Slot ($)
            </span>
            <input
              type="number"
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
            onClick={() => void loadFromSupabase()}
            className="min-h-[40px] rounded border border-[#27272A] bg-[#18181B] px-3 font-mono text-[11px] font-medium text-[#A1A1AA] transition-colors duration-150 hover:text-[#FAFAFA] active:scale-[0.97] sm:min-h-[34px]"
          >
            REFRESH
          </button>
        </div>
      </div>

      {statusBanner && (
        <div
          role="status"
          className="flex items-center justify-between rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-4 py-2.5 font-mono text-xs text-[#10B981]"
        >
          <span>{statusBanner}</span>
          <button
            type="button"
            onClick={() => setStatusBanner(null)}
            className="ml-3 text-[10px] uppercase tracking-wider text-[#A1A1AA] hover:text-[#FAFAFA]"
          >
            DISMISS
          </button>
        </div>
      )}

      {migrationPending && (
        <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-4 py-3 font-mono text-xs text-[#F59E0B]">
          Migration 012 (`kairo_us_desk_*`) is not yet applied on Supabase. Apply `supabase/migrations/012_kairo_v090_us_conviction_desk.sql` to activate live data, or preview UI states via `?demo=active`, `?demo=cash`, or `?demo=open`.
        </div>
      )}

      {/* 1. Desk Regime Banner */}
      <section
        aria-label="Desk Regime Status"
        className={`rounded-lg border p-4 ${
          isCash
            ? "border-amber-500/35 bg-[#111114]"
            : "border-[#27272A] bg-[#111114]"
        }`}
      >
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="min-w-0 space-y-1">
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
                  className={`h-1.5 w-1.5 rounded-full ${
                    isCash
                      ? "bg-[#F59E0B]"
                      : latestScan
                        ? "bg-[#10B981]"
                        : "bg-zinc-600"
                  }`}
                />
                {loading ? "LOADING" : latestScan ? latestScan.desk_status : "STANDBY"}
              </span>
              <span className="font-mono text-[11px] tabular-nums text-[#71717A]">
                Scan Date: {latestScan?.scan_date ?? "--"}
              </span>
              <span className="font-mono text-[10px] uppercase tracking-wider text-[#52525B]">
                Zero-Wakeup Supabase Live Read
              </span>
            </div>
            <p className="text-xs text-[#A1A1AA]">
              {latestScan?.cash_gate_reason ??
                "Waiting for the next US Daily Scan (Mon-Fri 14:47 UTC) to publish ranked Spot LONG candidates."}
            </p>
            {isCash && (
              <p className="font-mono text-[11px] font-medium text-[#F59E0B]">
                DIRECTIVE: Hold USD cash in Dime! FCD. Zero actionable entries permitted until SPY recovers above EMA20 and EMA30 &gt; EMA90.
              </p>
            )}
          </div>

          <div className="grid shrink-0 grid-cols-2 gap-2 font-mono text-xs tabular-nums sm:grid-cols-4">
            <MetricTile label="SPY Close" value={latestScan?.spy_close != null ? `$${latestScan.spy_close.toFixed(2)}` : "--"} />
            <MetricTile label="EMA20 / 30" value={latestScan?.spy_ema20 != null && latestScan?.spy_ema30 != null ? `${latestScan.spy_ema20.toFixed(1)}/${latestScan.spy_ema30.toFixed(1)}` : "--"} />
            <MetricTile label="SPY EMA90" value={latestScan?.spy_ema90 != null ? `$${latestScan.spy_ema90.toFixed(2)}` : "--"} />
            <MetricTile label="Macro Score" value={latestScan ? `${latestScan.macro_regime_score.toFixed(1)} / 18` : "--"} />
          </div>
        </div>
      </section>

      {/* 2. Active 1-Slot Position Card */}
      <section aria-label="Active 1-Slot Position" className="rounded-lg border border-[#27272A] bg-[#111114] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
              Active 1-Slot Position
            </span>
            <span
              className={`rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                activePosition
                  ? activePosition.status === "EXIT_SIGNALED"
                    ? "border-rose-500/40 bg-rose-500/10 text-[#F43F5E]"
                    : "border-cyan-500/40 bg-cyan-500/10 text-[#22D3EE]"
                  : "border-[#27272A] bg-[#18181B] text-[#71717A]"
              }`}
            >
              {activePosition
                ? activePosition.exit_signal_reason ?? "MONITORING"
                : "FLAT / SLOT READY"}
            </span>
          </div>

          {activePosition && (
            <button
              type="button"
              onClick={() => setShowCloseModal(true)}
              className="min-h-[40px] rounded bg-zinc-100 px-3.5 font-mono text-xs font-semibold text-zinc-950 transition-opacity duration-150 hover:opacity-90 active:scale-[0.97] sm:min-h-[34px]"
            >
              Mark Sold / Close
            </button>
          )}
        </div>

        {activePosition ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2.5 font-mono text-xs tabular-nums sm:grid-cols-3 lg:grid-cols-6">
              <MetricTile label="Symbol" value={activePosition.symbol} accent="text-[#FAFAFA]" />
              <MetricTile label="Actual Fill" value={`$${activePosition.actual_entry_price.toFixed(2)}`} />
              <MetricTile
                label="Allocated / Shares"
                value={`$${activePosition.notional_usd.toFixed(2)} (${activePosition.shares.toFixed(4)})`}
              />
              <MetricTile label="SL (-2.0 ATR)" value={`$${activePosition.stop_loss.toFixed(2)}`} accent="text-[#F43F5E]" />
              <MetricTile label="TP (+5.0 ATR)" value={`$${activePosition.target_price.toFixed(2)}`} accent="text-[#10B981]" />
              <MetricTile
                label="Time-Stop (25TD)"
                value={activePosition.time_stop_date}
                accent="text-[#F59E0B]"
              />
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between font-mono text-[11px] tabular-nums text-[#A1A1AA]">
                <span>
                  Holding Progress: {tradingDaysHeld} / {activePosition.time_stop_trading_days} US trading days (Entry {activePosition.entry_date})
                </span>
                <span>{progressPct}%</span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#18181B]">
                <div
                  className={`h-full transition-[width] duration-200 ${
                    progressPct >= 90 ? "bg-[#F59E0B]" : "bg-[#22D3EE]"
                  }`}
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          </div>
        ) : (
          <p className="text-xs text-[#71717A]">
            No active Conviction Desk position. Select one candidate below to confirm your actual Dime! fill price and arm automated TP / SL / 25-trading-day LINE exit alerts.
          </p>
        )}
      </section>

      {/* 3. Ranked Conviction Board */}
      <section aria-label="Ranked Conviction Board" className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-4 py-3">
          <div>
            <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
              Ranked Conviction Board (V2_REGIME_VOL_ONLY)
            </h2>
            <p className="mt-0.5 text-xs text-[#A1A1AA]">
              CAP_RISK_6PCT sizing on ${slotUsd.toFixed(0)} slot | US equities price &gt;= $6.67 | Max 1 open position at a time.
            </p>
          </div>
          {slotBusy && (
            <span className="rounded border border-amber-500/35 bg-amber-500/10 px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wider text-[#F59E0B]">
              1-Slot Locked ({activePosition?.symbol})
            </span>
          )}
        </div>

        {candidates.length === 0 ? (
          <div className="px-4 py-8 text-center text-xs text-[#71717A]">
            {isCash
              ? "Desk is in CASH regime. No Spot LONG candidates emitted today."
              : "No US Spot LONG candidates qualified in the latest scan."}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[780px] border-collapse text-left font-mono text-xs tabular-nums">
              <thead className="bg-[#18181B] text-[10px] uppercase tracking-wider text-[#71717A]">
                <tr>
                  <th className="px-3.5 py-2.5">Rank</th>
                  <th className="px-3 py-2.5">Symbol</th>
                  <th className="px-3 py-2.5">Score (Macro / Vol)</th>
                  <th className="px-3 py-2.5 text-right">Close</th>
                  <th className="px-3 py-2.5 text-right">ATR%</th>
                  <th className="px-3 py-2.5 text-right">SL / TP (2.5R)</th>
                  <th className="px-3 py-2.5 text-right">CAP_RISK_6PCT</th>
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
                      <td className="px-3 py-3 font-semibold text-[#FAFAFA]">
                        {cand.symbol}
                      </td>
                      <td className="px-3 py-3">
                        <span className="font-semibold text-[#10B981]">
                          {cand.conviction_score.toFixed(1)}
                        </span>
                        <span className="ml-2 text-[10px] text-[#71717A]">
                          M:{cand.macro_regime_score.toFixed(1)} / V:{cand.stock_volume_score.toFixed(1)}
                        </span>
                      </td>
                      <td className="px-3 py-3 text-right text-[#FAFAFA]">
                        ${cand.close_price.toFixed(2)}
                      </td>
                      <td className="px-3 py-3 text-right text-[#A1A1AA]">
                        {cand.atr_pct.toFixed(2)}%
                      </td>
                      <td className="px-3 py-3 text-right">
                        <span className="text-[#F43F5E]">${cand.planned_sl.toFixed(2)}</span>
                        <span className="mx-1 text-[#52525B]">/</span>
                        <span className="text-[#10B981]">${cand.planned_tp.toFixed(2)}</span>
                      </td>
                      <td className="px-3 py-3 text-right">
                        <span className="text-[#FAFAFA]">${sizing.notionalUsd.toFixed(2)}</span>
                        <span className="block text-[10px] text-[#71717A]">
                          {sizing.shares.toFixed(4)} sh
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
                          className="min-h-[36px] rounded bg-zinc-100 px-3 font-mono text-[11px] font-semibold text-zinc-950 transition-opacity duration-150 hover:opacity-90 active:scale-[0.97] disabled:cursor-not-allowed disabled:bg-[#18181B] disabled:text-[#52525B]"
                        >
                          {slotBusy ? "Slot Busy" : "Confirm Fill"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* 4. Closed Desk Ledger */}
      <section aria-label="Closed Conviction Desk Ledger" className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]">
        <div className="border-b border-[#27272A] px-4 py-3">
          <h2 className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
            Closed Desk Ledger ({closedPositions.length})
          </h2>
        </div>

        {closedPositions.length === 0 ? (
          <div className="px-4 py-6 text-center text-xs text-[#71717A]">
            No closed Conviction Desk trades yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] border-collapse text-left font-mono text-xs tabular-nums">
              <thead className="bg-[#18181B] text-[10px] uppercase tracking-wider text-[#71717A]">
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
                      <td className="px-3.5 py-2.5 font-semibold text-[#FAFAFA]">{pos.symbol}</td>
                      <td className="px-3 py-2.5 text-[#A1A1AA]">
                        ${pos.actual_entry_price.toFixed(2)} -&gt; ${pos.actual_exit_price?.toFixed(2) ?? "--"}
                      </td>
                      <td className="px-3 py-2.5 text-[#71717A]">
                        {pos.entry_date} to {pos.actual_exit_date ?? "--"} ({held}td)
                      </td>
                      <td className="px-3 py-2.5 text-[#A1A1AA]">
                        {pos.close_reason ?? "CLOSED"}
                      </td>
                      <td className="px-3 py-2.5 text-right text-[#A1A1AA]">
                        ${(pos.dime_fee_usd ?? 0).toFixed(2)}
                        {pos.used_free_quota_leg ? " (FQ)" : ""}
                      </td>
                      <td
                        className={`px-3.5 py-2.5 text-right font-semibold ${
                          netUsd >= 0 ? "text-[#10B981]" : "text-[#F43F5E]"
                        }`}
                      >
                        {netUsd >= 0 ? "+" : ""}${netUsd.toFixed(2)} ({netPct >= 0 ? "+" : ""}{netPct.toFixed(2)}%)
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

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
              `Locked 1-slot: ${pos.symbol} @ $${pos.actual_entry_price.toFixed(2)} | SL $${pos.stop_loss.toFixed(2)} | TP $${pos.target_price.toFixed(2)} | Time-Stop ${pos.time_stop_date}`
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
              `Closed ${closedPos.symbol}: Net ${(closedPos.realized_pnl_usd ?? 0) >= 0 ? "+" : ""}$${(closedPos.realized_pnl_usd ?? 0).toFixed(2)}. 1-slot is now free.`
            );
          }}
        />
      )}
    </div>
  );
}

function MetricTile({
  label,
  value,
  accent = "text-[#FAFAFA]",
}: {
  label: string;
  value: string;
  accent?: string;
}) {
  return (
    <div className="rounded border border-[#27272A] bg-[#18181B] px-2.5 py-2">
      <span className="block font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
        {label}
      </span>
      <span className={`font-mono text-xs font-semibold tabular-nums ${accent}`}>
        {value}
      </span>
    </div>
  );
}

export default function DeskPage() {
  return (
    <Suspense
      fallback={
        <div className="rounded-lg border border-[#27272A] bg-[#111114] p-6 font-mono text-xs text-[#71717A]">
          Loading US Conviction Desk...
        </div>
      }
    >
      <USConvictionDeskContent />
    </Suspense>
  );
}
