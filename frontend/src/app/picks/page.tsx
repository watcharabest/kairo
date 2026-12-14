"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Layers,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import { getApiBaseUrl, getSupabaseClient } from "@/lib/supabase";
import type {
  GapStatus,
  Market,
  MetaTier,
  PickStatus,
  TradePick,
} from "@/lib/types";

type MarketFilter = "ALL" | Market;
type StatusFilter = "pending" | "approved" | "all";

function formatPrice(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  const num = Number(val);
  if (!Number.isFinite(num)) return "—";
  const decimals = num < 10 ? 4 : 2;
  return num.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatGapPct(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  const num = Number(val) * 100;
  if (!Number.isFinite(num)) return "—";
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(2)}%`;
}

function statusPillMeta(status: PickStatus): { label: string; dot: string } {
  switch (status) {
    case "approved":
      return { label: "Approved", dot: "bg-[#10B981]" };
    case "alerted":
      return { label: "Alerted", dot: "bg-[#10B981]" };
    case "rejected":
      return { label: "Rejected", dot: "bg-[#F43F5E]" };
    case "skipped_gap":
      return { label: "Skipped Gap", dot: "bg-[#F59E0B]" };
    default:
      return { label: "Pending", dot: "bg-[#F59E0B]" };
  }
}

function gapBadgeMeta(status: GapStatus): { label: string; className: string } {
  switch (status) {
    case "ACTIONABLE":
      return {
        label: "ACTIONABLE",
        className:
          "border-emerald-500/30 bg-emerald-950/30 text-[#10B981]",
      };
    case "WAIT_PULLBACK":
      return {
        label: "WAIT PULLBACK",
        className:
          "border-amber-500/30 bg-amber-950/30 text-[#F59E0B]",
      };
    case "INVALIDATED_GAP":
      return {
        label: "INVALIDATED GAP",
        className:
          "border-rose-500/30 bg-rose-950/30 text-[#F43F5E]",
      };
    default:
      return {
        label: "PRICE N/A",
        className:
          "border-[#27272A] bg-[#18181B] text-[#A1A1AA]",
      };
  }
}

function metaBadgeClass(tier: MetaTier | null | undefined): string {
  switch (tier) {
    case "HIGH":
      return "border-emerald-500/30 bg-emerald-950/30 text-[#10B981]";
    case "MEDIUM":
      return "border-amber-500/30 bg-amber-950/30 text-[#F59E0B]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#A1A1AA]";
  }
}

export default function PicksPage() {
  const [picks, setPicks] = useState<TradePick[]>([]);
  const [marketFilter, setMarketFilter] = useState<MarketFilter>("ALL");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [symbolFilter, setSymbolFilter] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [expandedBreakdown, setExpandedBreakdown] = useState<
    Record<string, boolean>
  >({});
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const sym = params.get("symbol")?.trim().toUpperCase();
    if (sym) {
      setSymbolFilter(sym);
      setStatusFilter("all");
    }
  }, []);

  const loadPicks = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) return;

    const { data, error: queryError } = await supabase
      .from("kairo_trade_picks")
      .select("*")
      .order("created_at", { ascending: false })
      .limit(100);

    if (queryError) {
      setError(queryError.message);
      return;
    }
    if (data) {
      setPicks(data as TradePick[]);
    }
  }, []);

  useEffect(() => {
    void loadPicks();

    const supabase = getSupabaseClient();
    if (!supabase) return;

    const channel = supabase
      .channel("kairo-picks")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_trade_picks" },
        () => {
          void loadPicks();
        }
      )
      .subscribe();

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [loadPicks]);

  const filteredPicks = useMemo(() => {
    return picks.filter((pick) => {
      if (symbolFilter && pick.symbol.toUpperCase() !== symbolFilter) {
        return false;
      }
      if (marketFilter !== "ALL" && pick.market !== marketFilter) return false;
      if (statusFilter !== "all" && pick.status !== statusFilter) return false;
      return true;
    });
  }, [picks, marketFilter, statusFilter, symbolFilter]);

  function toggleBreakdown(pickId: string) {
    setExpandedBreakdown((prev) => ({ ...prev, [pickId]: !prev[pickId] }));
  }

  async function handleAction(pickId: string, action: "approve" | "reject") {
    setBusyId(pickId);
    setError(null);
    setFeedback(null);

    try {
      const res = await fetch(
        `${getApiBaseUrl()}/api/picks/${pickId}/${action}`,
        { method: "POST" }
      );
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`HTTP ${res.status}: ${detail || res.statusText}`);
      }

      const nextStatus: PickStatus =
        action === "approve" ? "approved" : "rejected";
      setPicks((prev) =>
        prev.map((p) => (p.id === pickId ? { ...p, status: nextStatus } : p))
      );
      setFeedback(
        action === "approve"
          ? "Pick approved and LINE Flex alert dispatched."
          : "Pick marked as rejected."
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-5 overflow-x-hidden">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-[#FAFAFA]">
            Trade Picks
          </h1>
          <p className="mt-0.5 text-xs text-[#A1A1AA]">
            Validated setups (R:R ≥ 1:2.0) with full 5-stage Glass-Box
            calculation transparency.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadPicks()}
          className="inline-flex w-fit items-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-1.5 text-xs text-[#A1A1AA] transition-colors hover:text-[#FAFAFA]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Sync Picks
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#27272A] pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1 rounded-lg border border-[#27272A] bg-[#111113] p-1">
            {(["ALL", "US", "CRYPTO"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMarketFilter(m)}
                className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                  marketFilter === m
                    ? "bg-zinc-100 text-zinc-950"
                    : "text-[#A1A1AA] hover:text-[#FAFAFA]"
                }`}
              >
                {m}
              </button>
            ))}
          </div>

          {symbolFilter && (
            <button
              type="button"
              onClick={() => setSymbolFilter(null)}
              className="inline-flex items-center gap-1 rounded-full border border-amber-500/30 bg-amber-950/30 px-2.5 py-1 font-mono text-[11px] font-medium text-[#F59E0B] hover:bg-amber-950/50"
            >
              Symbol: {symbolFilter}
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex items-center gap-1 rounded-lg border border-[#27272A] bg-[#111113] p-1">
          {(["pending", "approved", "all"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors ${
                statusFilter === st
                  ? "bg-[#18181B] text-[#FAFAFA]"
                  : "text-[#71717A] hover:text-[#A1A1AA]"
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-lg border border-rose-500/30 bg-rose-950/30 px-3.5 py-2.5 text-xs text-[#F43F5E]"
        >
          {error}
        </div>
      )}

      {feedback && (
        <div
          aria-live="polite"
          className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3.5 py-2.5 text-xs text-[#10B981]"
        >
          {feedback}
        </div>
      )}

      {filteredPicks.length === 0 ? (
        <div className="rounded-xl border border-[#27272A] bg-[#111113] px-5 py-12 text-center">
          <p className="text-sm font-medium text-[#FAFAFA]">
            No trade picks match this filter
          </p>
          <p className="mt-1 text-xs text-[#71717A]">
            Run a US or Crypto scan from Monitor, or switch status filter to
            All.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filteredPicks.map((pick) => {
            const pill = statusPillMeta(pick.status);
            const gapBadge = pick.gap_status
              ? gapBadgeMeta(pick.gap_status)
              : null;
            const report = pick.catalyst_report ?? null;
            const trace = report?.calculation_trace ?? null;
            const regime = trace?.regime ?? null;
            const indicators = trace?.technical?.indicators ?? null;
            const metaThreshold = trace?.meta?.threshold ?? 0.55;
            const netRR =
              pick.effective_rr != null
                ? Number(pick.effective_rr)
                : Number(pick.rr_ratio);
            const riskAmt = Number(pick.entry_high) - Number(pick.stop_loss);
            const rewardAmt =
              Number(pick.target_price) - Number(pick.entry_high);
            const metaPct =
              pick.meta_prob != null
                ? Math.max(0, Math.min(100, Math.round(Number(pick.meta_prob) * 100)))
                : null;
            const isExpanded =
              expandedBreakdown[pick.id] ??
              Boolean(
                symbolFilter &&
                  pick.symbol.toUpperCase() === symbolFilter
              );
            const isBusy = busyId === pick.id;
            const isPending = pick.status === "pending";

            return (
              <article
                key={pick.id}
                className="min-w-0 divide-y divide-[#27272A]/80 rounded-xl border border-[#27272A] bg-[#111113] px-4 transition-colors duration-150 hover:border-zinc-700 sm:px-5"
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-3 py-4">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <h2 className="font-mono text-base font-semibold text-[#FAFAFA]">
                        {pick.symbol}
                      </h2>
                      <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#A1A1AA]">
                        {pick.market}
                      </span>
                      <span className="inline-flex items-center gap-1 rounded-full border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[10px] font-medium text-[#A1A1AA]">
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${pill.dot}`}
                        />
                        {pill.label}
                      </span>
                      {gapBadge && (
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide ${gapBadge.className}`}
                        >
                          {gapBadge.label}
                        </span>
                      )}
                      {metaPct !== null && (
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${metaBadgeClass(
                            pick.meta_tier
                          )}`}
                        >
                          ML {metaPct}%
                        </span>
                      )}
                    </div>
                    <p className="mt-1 truncate text-xs text-[#A1A1AA]">
                      {pick.strategy_name}
                      {report?.status === "ok"
                        ? ` · AI ${report.conviction_score}/5`
                        : ""}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-col items-end gap-1 font-mono tabular-nums">
                    <span
                      className={`rounded-md border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-xs font-semibold ${
                        netRR >= 1.5 ? "text-[#10B981]" : "text-[#F59E0B]"
                      }`}
                    >
                      1:{netRR.toFixed(2)}
                    </span>
                    <span className="text-[10px] text-[#71717A]">
                      {pick.effective_rr != null ? "Net R:R" : "Plan R:R"}
                    </span>
                  </div>
                </div>

                {/* Core Quant Plan Metrics */}
                <div className="grid grid-cols-3 gap-2 py-3.5 font-mono tabular-nums sm:gap-3">
                  <div className="min-w-0">
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Entry Zone
                    </p>
                    <p className="mt-1 truncate text-xs font-semibold text-[#FAFAFA]">
                      {formatPrice(pick.entry_low)}–
                      {formatPrice(pick.entry_high)}
                    </p>
                  </div>
                  <div className="min-w-0">
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Stop-Loss
                    </p>
                    <p className="mt-1 text-xs font-semibold text-[#F43F5E]">
                      {formatPrice(pick.stop_loss)}
                    </p>
                  </div>
                  <div className="min-w-0">
                    <p className="font-sans text-[11px] text-[#71717A]">
                      Target
                    </p>
                    <p className="mt-1 text-xs font-semibold text-[#10B981]">
                      {formatPrice(pick.target_price)}
                    </p>
                  </div>
                </div>

                {/* High-level Summary + 5-Stage Glass-Box Breakdown Drawer */}
                <div className="space-y-2.5 py-3.5">
                  <p className="text-xs leading-relaxed text-[#A1A1AA]">
                    {report?.status === "ok" && report.catalyst_summary
                      ? report.catalyst_summary
                      : pick.catalyst_summary ||
                        "Rule-based setup passed risk gate."}
                  </p>

                  <div className="rounded-lg border border-[#27272A] bg-[#18181B]/60">
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      onClick={() => toggleBreakdown(pick.id)}
                      className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left transition-colors hover:bg-[#18181B]"
                    >
                      <span className="inline-flex min-w-0 items-center gap-1.5 text-xs font-medium text-[#FAFAFA]">
                        <Layers className="h-3.5 w-3.5 shrink-0 text-[#F59E0B]" />
                        <span className="truncate">
                          Pipeline &amp; Calculation Breakdown
                        </span>
                      </span>
                      <ChevronDown
                        className={`h-3.5 w-3.5 shrink-0 text-[#71717A] transition-transform duration-150 ${
                          isExpanded ? "rotate-180" : ""
                        }`}
                      />
                    </button>

                    {isExpanded && (
                      <div className="divide-y divide-[#27272A]/70 border-t border-[#27272A] px-3 text-xs">
                        {/* Stage 1: Macro Regime Gate */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
                              1. Macro Regime Gate
                            </p>
                            <span
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                                regime?.regime === "BULL"
                                  ? "border-emerald-500/30 bg-emerald-950/30 text-[#10B981]"
                                  : regime?.regime === "BEAR"
                                    ? "border-rose-500/30 bg-rose-950/30 text-[#F43F5E]"
                                    : "border-[#27272A] bg-[#111113] text-[#71717A]"
                              }`}
                            >
                              {regime?.regime ?? "N/A"}
                            </span>
                          </div>
                          <div className="grid grid-cols-3 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Benchmark
                              </span>
                              <span className="text-[#FAFAFA]">
                                {regime?.benchmark ??
                                  (pick.market === "CRYPTO"
                                    ? "BTCUSDT"
                                    : "SPY")}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                EMA30
                              </span>
                              <span className="text-[#FAFAFA]">
                                {formatPrice(regime?.ema30)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                EMA90
                              </span>
                              <span className="text-[#FAFAFA]">
                                {formatPrice(regime?.ema90)}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* Stage 2: Technical Setup Math */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
                              2. Technical Setup Math
                            </p>
                            <span className="font-mono text-[10px] text-[#F59E0B] tabular-nums">
                              Planned 1:{Number(pick.rr_ratio).toFixed(2)}
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0 rounded border border-[#27272A]/80 bg-[#111113] px-2 py-1.5">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Risk (Entry − SL)
                              </span>
                              <span className="text-[#F43F5E]">
                                {riskAmt > 0 ? formatPrice(riskAmt) : "—"}
                              </span>
                            </div>
                            <div className="min-w-0 rounded border border-[#27272A]/80 bg-[#111113] px-2 py-1.5">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Reward (TP − Entry)
                              </span>
                              <span className="text-[#10B981]">
                                {rewardAmt > 0 ? formatPrice(rewardAmt) : "—"}
                              </span>
                            </div>
                          </div>
                          {indicators &&
                            Object.keys(indicators).length > 0 && (
                              <div className="flex flex-wrap gap-1.5 pt-1 font-mono text-[10px] tabular-nums">
                                {Object.entries(indicators).map(([k, v]) => (
                                  <span
                                    key={k}
                                    className="rounded border border-[#27272A] bg-[#111113] px-1.5 py-0.5 text-[#D4D4D8]"
                                  >
                                    {k}:{" "}
                                    {typeof v === "number"
                                      ? formatPrice(v)
                                      : String(v ?? "—")}
                                  </span>
                                ))}
                              </div>
                            )}
                        </div>

                        {/* Stage 3: Market-Open Gap Guardrail */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
                              3. Market-Open Gap Guardrail
                            </p>
                            <span className="font-mono text-[10px] text-[#A1A1AA]">
                              {pick.gap_status ?? "N/A"}
                            </span>
                          </div>
                          <div className="grid grid-cols-3 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Live Price
                              </span>
                              <span className="text-[#FAFAFA]">
                                {formatPrice(pick.live_price_at_check)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Gap %
                              </span>
                              <span
                                className={
                                  pick.gap_status === "INVALIDATED_GAP"
                                    ? "text-[#F43F5E]"
                                    : pick.gap_status === "WAIT_PULLBACK"
                                      ? "text-[#F59E0B]"
                                      : "text-[#10B981]"
                                }
                              >
                                {formatGapPct(pick.gap_pct)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-[#71717A]">
                                Eff. R:R
                              </span>
                              <span
                                className={
                                  pick.effective_rr != null &&
                                  Number(pick.effective_rr) >= 1.5
                                    ? "text-[#10B981]"
                                    : "text-[#F59E0B]"
                                }
                              >
                                {pick.effective_rr != null
                                  ? `1:${Number(pick.effective_rr).toFixed(2)}`
                                  : "—"}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* Stage 4: ML Meta-Labeling */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
                              4. ML Meta-Labeling (LightGBM)
                            </p>
                            <span
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${metaBadgeClass(
                                pick.meta_tier
                              )}`}
                            >
                              {metaPct !== null
                                ? `${metaPct}% · ${pick.meta_tier ?? "SCORED"}`
                                : "N/A"}
                            </span>
                          </div>
                          <div className="space-y-1">
                            <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-[#27272A]">
                              <div
                                className={`h-full rounded-full ${
                                  metaPct !== null &&
                                  metaPct >= Math.round(metaThreshold * 100)
                                    ? "bg-[#10B981]"
                                    : "bg-[#F59E0B]"
                                }`}
                                style={{ width: `${metaPct ?? 0}%` }}
                              />
                            </div>
                            <p className="font-mono text-[10px] text-[#71717A] tabular-nums">
                              Threshold: {Math.round(metaThreshold * 100)}% ·
                              Rule Win Prob: {Number(pick.win_prob).toFixed(1)}%
                            </p>
                          </div>
                        </div>

                        {/* Stage 5: AI Catalyst Reasoning */}
                        <div className="space-y-2.5 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
                              <Sparkles className="h-3 w-3 text-[#F59E0B]" />
                              5. AI Catalyst Reasoning
                            </p>
                            {report?.status === "ok" ? (
                              <span className="rounded border border-emerald-500/30 bg-emerald-950/30 px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-[#10B981]">
                                Conviction {report.conviction_score}/5
                              </span>
                            ) : (
                              <span className="rounded border border-[#27272A] bg-[#111113] px-1.5 py-0.5 text-[10px] text-[#71717A]">
                                Technical Only
                              </span>
                            )}
                          </div>

                          {report ? (
                            <div className="space-y-2.5">
                              {Array.isArray(report.risk_flags) &&
                                report.risk_flags.length > 0 && (
                                  <div className="flex flex-wrap gap-1">
                                    {report.risk_flags.map((flag) => (
                                      <span
                                        key={flag}
                                        className="rounded border border-[#27272A] bg-[#111113] px-1.5 py-0.5 font-mono text-[9px] text-[#A1A1AA]"
                                      >
                                        {flag}
                                      </span>
                                    ))}
                                  </div>
                                )}

                              <p className="break-words leading-relaxed text-[#D4D4D8]">
                                {report.catalyst_summary}
                              </p>

                              {Array.isArray(report.bull_case) &&
                                report.bull_case.length > 0 && (
                                  <div>
                                    <p className="text-[10px] font-semibold uppercase tracking-wider text-[#10B981]">
                                      + Bullish Factors
                                    </p>
                                    <ul className="mt-1 space-y-1 text-[#D4D4D8]">
                                      {report.bull_case.map((item, idx) => (
                                        <li
                                          key={idx}
                                          className="flex items-start gap-1.5"
                                        >
                                          <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[#10B981]" />
                                          <span className="min-w-0 break-words leading-relaxed">
                                            {item}
                                          </span>
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}

                              {Array.isArray(report.bear_case) &&
                                report.bear_case.length > 0 && (
                                  <div>
                                    <p className="text-[10px] font-semibold uppercase tracking-wider text-[#F43F5E]">
                                      − Bearish Risks
                                    </p>
                                    <ul className="mt-1 space-y-1 text-[#D4D4D8]">
                                      {report.bear_case.map((item, idx) => (
                                        <li
                                          key={idx}
                                          className="flex items-start gap-1.5"
                                        >
                                          <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-[#F43F5E]" />
                                          <span className="min-w-0 break-words leading-relaxed">
                                            {item}
                                          </span>
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}

                              {report.invalidation_trigger && (
                                <div className="rounded-md border border-amber-500/30 bg-amber-950/20 px-2.5 py-2">
                                  <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-[#F59E0B]">
                                    <AlertTriangle className="h-3 w-3 shrink-0" />
                                    Invalidation Trigger
                                  </p>
                                  <p className="mt-1 break-words leading-relaxed text-[#FAFAFA]">
                                    {report.invalidation_trigger}
                                  </p>
                                </div>
                              )}
                            </div>
                          ) : (
                            <p className="text-[#71717A]">
                              No AI catalyst report recorded for this pick.
                            </p>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* Footer Actions */}
                <div className="flex items-center justify-between gap-2 py-3.5">
                  {isPending ? (
                    <>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleAction(pick.id, "approve")}
                        className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-2 text-xs font-semibold text-zinc-950 transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {isBusy ? "Sending..." : "Approve → LINE Alert"}
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleAction(pick.id, "reject")}
                        className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-2 text-xs font-medium text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <X className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    </>
                  ) : (
                    <div className="flex w-full items-center justify-between text-xs text-[#71717A]">
                      <span className="inline-flex items-center gap-1.5">
                        <Check className="h-3.5 w-3.5 text-[#10B981]" />
                        Decision recorded ({pill.label})
                      </span>
                      <span className="font-mono text-[11px] tabular-nums">
                        {new Date(pick.created_at).toLocaleDateString("en-GB")}
                      </span>
                    </div>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
