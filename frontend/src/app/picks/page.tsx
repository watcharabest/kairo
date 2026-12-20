"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { motion } from "motion/react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Layers,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import {
  AnimatedNumber,
  SNAPPY_SPRING,
  STAGGER_CONTAINER,
  STAGGER_ITEM,
} from "@/components/motion";
import { PickCandleChart } from "@/components/PickCandleChart";
import { PickPriceBar } from "@/components/PickPriceBar";
import { ShapDriversChart } from "@/components/ShapDriversChart";
import { InvestmentCommitteePanel } from "@/components/InvestmentCommitteePanel";
import { copyTextToClipboard, formatPickBriefForKen } from "@/lib/kenBrief";
import { getApiBaseUrl, getSupabaseClient } from "@/lib/supabase";
import type {
  CatalystContext,
  FeatureContribution,
  GapStatus,
  LivePickStatus,
  LiveTelemetryResponse,
  MacroRegimeTelemetry,
  Market,
  MetaTier,
  PickStatus,
  TradePick,
} from "@/lib/types";

type MarketFilter = "ALL" | Market;
type StatusFilter = "pending" | "approved" | "all";

function priceFormat(val: number | null | undefined): {
  minimumFractionDigits: number;
  maximumFractionDigits: number;
} {
  const num = val !== null && val !== undefined ? Number(val) : Number.NaN;
  const decimals = Number.isFinite(num) && Math.abs(num) < 10 ? 4 : 2;
  return {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  };
}

function formatPrice(val: number | null | undefined): string {
  if (val === null || val === undefined) return "--";
  const num = Number(val);
  if (!Number.isFinite(num)) return "--";
  const decimals = num < 10 ? 4 : 2;
  return num.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatGapPct(val: number | null | undefined): string {
  if (val === null || val === undefined) return "--";
  const num = Number(val) * 100;
  if (!Number.isFinite(num)) return "--";
  const sign = num > 0 ? "+" : "";
  return `${sign}${num.toFixed(2)}%`;
}

function formatShortTimestamp(iso: string | null | undefined): string {
  if (!iso) return "--";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function statusPillMeta(status: PickStatus): { label: string; dot: string } {
  switch (status) {
    case "approved":
      return { label: "Approved", dot: "bg-kairo-positive" };
    case "alerted":
      return { label: "Alerted", dot: "bg-kairo-positive" };
    case "rejected":
      return { label: "Rejected", dot: "bg-kairo-negative" };
    case "invalidated":
      return { label: "Invalidated", dot: "bg-kairo-negative" };
    case "skipped_gap":
      return { label: "Skipped Gap", dot: "bg-kairo-caution" };
    case "archived":
      return { label: "Archived", dot: "bg-[#71717A]" };
    case "expired":
      return { label: "Expired", dot: "bg-[#71717A]" };
    default:
      return { label: "Pending", dot: "bg-kairo-caution" };
  }
}

function liveStatusBadgeMeta(
  status: LivePickStatus | null | undefined
): { label: string; className: string; dotClass: string; priceClass: string } {
  switch (status) {
    case "IN_ZONE":
      return {
        label: "IN ENTRY ZONE",
        className:
          "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive",
        dotClass: "bg-kairo-positive",
        priceClass: "text-kairo-positive",
      };
    case "ABOVE_ZONE":
      return {
        label: "ABOVE ZONE",
        className: "border-kairo-info/35 bg-kairo-info/10 text-kairo-info",
        dotClass: "bg-kairo-info",
        priceClass: "text-kairo-info",
      };
    case "BELOW_ZONE":
      return {
        label: "BELOW ZONE",
        className: "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution",
        dotClass: "bg-kairo-caution",
        priceClass: "text-kairo-caution",
      };
    case "INVALIDATED":
      return {
        label: "INVALIDATED - SL BROKEN",
        className: "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative",
        dotClass: "bg-kairo-negative",
        priceClass: "text-kairo-negative",
      };
    default:
      return {
        label: "LIVE PRICE N/A",
        className: "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary",
        dotClass: "bg-[#71717A]",
        priceClass: "text-kairo-ink",
      };
  }
}

function gapBadgeMeta(status: GapStatus): { label: string; className: string } {
  switch (status) {
    case "ACTIONABLE":
      return {
        label: "ACTIONABLE",
        className:
          "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive",
      };
    case "WAIT_PULLBACK":
      return {
        label: "WAIT PULLBACK",
        className:
          "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution",
      };
    case "INVALIDATED_GAP":
      return {
        label: "INVALIDATED GAP",
        className:
          "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative",
      };
    default:
      return {
        label: "PRICE N/A",
        className:
          "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary",
      };
  }
}

function isShortPick(pick: TradePick): boolean {
  if ((pick.side ?? "").toUpperCase() === "SHORT") return true;
  const reportSide = (pick.catalyst_report as { side?: unknown } | null)?.side;
  if (typeof reportSide === "string" && reportSide.toUpperCase() === "SHORT") {
    return true;
  }
  const code = (pick.strategy ?? "").toUpperCase();
  const nameLower = (pick.strategy_name ?? "").toLowerCase();
  if (code.includes("SHORT") || nameLower.includes("short")) return true;
  const sl = Number(pick.stop_loss);
  const entryHigh = Number(pick.entry_high);
  return Number.isFinite(sl) && Number.isFinite(entryHigh) && sl > entryHigh;
}

function resolveReferencePrice(
  pick: TradePick,
  indicators: Record<string, number | string | null> | null,
  plannedEntry: number | null | undefined
): number | null {
  const candidates: Array<unknown> = [
    pick.live_price_at_check,
    pick.calculation_trace?.gap?.live_price,
    indicators?.close,
    indicators?.Close,
    pick.last_watched_price,
    plannedEntry,
  ];
  for (const val of candidates) {
    if (val === null || val === undefined) continue;
    const num = Number(val);
    if (Number.isFinite(num) && num > 0) return num;
  }
  return null;
}

function strategyBadgeMeta(pick: TradePick): {
  label: string;
  className: string;
} {
  const code = (pick.strategy ?? "").toUpperCase();
  const nameLower = (pick.strategy_name ?? "").toLowerCase();
  if (code === "VOLATILITY_SQUEEZE" || nameLower.includes("squeeze")) {
    return {
      label: "VOL SQUEEZE",
      className: "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution",
    };
  }
  if (isShortPick(pick)) {
    return {
      label: "EMA SHORT",
      className: "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative",
    };
  }
  return {
    label: "EMA PULLBACK",
    className: "border-kairo-info/30 bg-kairo-info/10 text-kairo-info",
  };
}

function metaBadgeClass(tier: MetaTier | null | undefined): string {
  switch (tier) {
    case "HIGH":
      return "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";
    case "MEDIUM":
      return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
    default:
      return "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary";
  }
}

function ClipboardIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      className={className}
      aria-hidden="true"
    >
      <rect x="5" y="2.5" width="6" height="2.5" rx="0.75" />
      <path
        d="M5 3.75H3.75A1.25 1.25 0 0 0 2.5 5v8.25A1.25 1.25 0 0 0 3.75 14.5h8.5a1.25 1.25 0 0 0 1.25-1.25V5a1.25 1.25 0 0 0-1.25-1.25H11"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function RefreshSvgIcon({
  spinning = false,
  className = "h-3.5 w-3.5",
}: {
  spinning?: boolean;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      className={`${className} ${spinning ? "animate-spin" : ""}`}
      aria-hidden="true"
    >
      <path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.65" strokeLinecap="round" />
      <path
        d="M13.5 3.5v2.75H10.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function CrosshairIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      className={className}
      aria-hidden="true"
    >
      <circle cx="8" cy="8" r="4.5" />
      <path
        d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2"
        strokeLinecap="round"
      />
    </svg>
  );
}

function CandlestickIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      className={className}
      aria-hidden="true"
    >
      <path d="M4.5 2v2.5M4.5 10.5V14" strokeLinecap="round" />
      <rect x="3" y="4.5" width="3" height="6" rx="0.5" />
      <path d="M11.5 2v3.5M11.5 11.5V14" strokeLinecap="round" />
      <rect x="10" y="5.5" width="3" height="6" rx="0.5" />
    </svg>
  );
}

function ExternalLinkSvg({ className = "h-3 w-3" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M6.5 3.5H3.75A1.25 1.25 0 0 0 2.5 4.75v7.5A1.25 1.25 0 0 0 3.75 13.5h7.5a1.25 1.25 0 0 0 1.25-1.25V9.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M9.5 2.5h4v4M13.5 2.5L7.5 8.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function formatHeadlineDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
  }).format(d);
}

function earningsBadgeMeta(ctx: CatalystContext): {
  label: string;
  className: string;
} {
  if (ctx.is_earnings_blackout) {
    const days = ctx.days_until_earnings ?? 0;
    return {
      label: `EARNINGS BLACKOUT (${days}d)`,
      className: "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative",
    };
  }
  if (ctx.next_earnings_date && ctx.days_until_earnings !== null) {
    return {
      label: `EARNINGS IN ${ctx.days_until_earnings}d (${ctx.next_earnings_date})`,
      className: "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution",
    };
  }
  return {
    label: "NO NEAR EARNINGS",
    className: "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary",
  };
}

export default function PicksPage() {
  const [picks, setPicks] = useState<TradePick[]>([]);
  const [macroRegime, setMacroRegime] = useState<MacroRegimeTelemetry | null>(
    null
  );
  const [marketFilter, setMarketFilter] = useState<MarketFilter>("US");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("pending");
  const [symbolFilter, setSymbolFilter] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [isRefreshingPrices, setIsRefreshingPrices] = useState<boolean>(false);
  const [lastPriceSyncAt, setLastPriceSyncAt] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedChart, setExpandedChart] = useState<Record<string, boolean>>(
    {}
  );
  const [expandedBreakdown, setExpandedBreakdown] = useState<
    Record<string, boolean>
  >({});
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const sym = params.get("symbol")?.trim().toUpperCase();
    if (sym) {
      setSymbolFilter(sym);
      setStatusFilter("all");
    }
  }, []);

  const loadMacroRegime = useCallback(async () => {
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/telemetry/live`, {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!res.ok) return;
      const payload = (await res.json()) as LiveTelemetryResponse;
      if (payload?.macro_regime) {
        setMacroRegime(payload.macro_regime);
      }
    } catch {
      // Non-blocking: Ken brief gracefully falls back to per-pick trace regime
    }
  }, []);

  const loadPicks = useCallback(async (opts?: { silent?: boolean }) => {
    const silent = Boolean(opts?.silent);
    if (!silent) {
      setIsRefreshingPrices(true);
    }
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/picks?limit=100`, {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
      });

      if (res.ok) {
        const payload = (await res.json()) as { picks?: TradePick[] };
        if (Array.isArray(payload.picks)) {
          setPicks(payload.picks);
          setLastPriceSyncAt(new Date().toISOString());
          setError(null);
          return;
        }
      }

      if (silent) return;

      // Fallback to direct Supabase read if backend is waking/unavailable
      const supabase = getSupabaseClient();
      if (!supabase) {
        throw new Error(`Backend HTTP ${res.status} and Supabase unavailable`);
      }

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
        setError(
          "Live price engine is syncing; displaying stored Supabase picks."
        );
      }
    } catch (err) {
      if (silent) return;
      const supabase = getSupabaseClient();
      if (supabase) {
        const { data } = await supabase
          .from("kairo_trade_picks")
          .select("*")
          .order("created_at", { ascending: false })
          .limit(100);
        if (data) {
          setPicks(data as TradePick[]);
          setError(
            "Live price engine unreachable; displaying stored Supabase picks."
          );
          return;
        }
      }
      setError(
        err instanceof Error ? err.message : "Failed to load trade picks"
      );
    } finally {
      if (!silent) {
        setIsRefreshingPrices(false);
      }
    }
  }, []);

  const loadSupabaseBaseline = useCallback(async (): Promise<TradePick[]> => {
    const supabase = getSupabaseClient();
    if (!supabase) return [];
    const [picksRes, runsRes] = await Promise.all([
      supabase
        .from("kairo_trade_picks")
        .select("*")
        .eq("market", "US")
        .order("created_at", { ascending: false })
        .limit(100),
      supabase
        .from("kairo_bot_runs")
        .select("market, summary")
        .eq("market", "US")
        .order("started_at", { ascending: false })
        .limit(10),
    ]);
    let loadedRows: TradePick[] = [];
    if (picksRes.error) {
      setError(picksRes.error.message);
    } else if (picksRes.data) {
      loadedRows = picksRes.data as TradePick[];
      setPicks(loadedRows);
      setError(null);
    }
    if (runsRes.data) {
      const nextRegime: MacroRegimeTelemetry = { us: null, crypto: null };
      for (const r of runsRes.data as Array<{
        market?: string;
        summary?: Record<string, unknown>;
      }>) {
        const mkt = String(r.market ?? "").toUpperCase();
        const reg = r.summary?.regime as MacroRegimeTelemetry["us"] | undefined;
        if (mkt === "US" && !nextRegime.us && reg) nextRegime.us = reg;
      }
      setMacroRegime(nextRegime);
    }
    return loadedRows;
  }, []);

  useEffect(() => {
    // Zero-wakeup passive load: hydrate strictly from Supabase + Realtime.
    // Railway live quote refresh runs only on explicit button click.
    void loadSupabaseBaseline();

    const supabase = getSupabaseClient();
    if (!supabase) return;

    const channel = supabase
      .channel("kairo-picks")
      .on(
        "postgres_changes",
        { event: "*", schema: "public", table: "kairo_trade_picks" },
        () => {
          void loadSupabaseBaseline();
        }
      )
      .subscribe();

    return () => {
      void supabase.removeChannel(channel);
    };
  }, [loadSupabaseBaseline]);

  const filteredPicks = useMemo(() => {
    return picks.filter((pick) => {
      if (symbolFilter && pick.symbol.toUpperCase() !== symbolFilter) {
        return false;
      }
      if (pick.market === "CRYPTO") return false;
      if (marketFilter !== "ALL" && pick.market !== marketFilter) return false;
      if (statusFilter !== "all" && pick.status !== statusFilter) return false;
      return true;
    });
  }, [picks, marketFilter, statusFilter, symbolFilter]);

  function toggleBreakdown(pickId: string) {
    setExpandedBreakdown((prev) => ({ ...prev, [pickId]: !prev[pickId] }));
  }

  function toggleChart(pickId: string) {
    setExpandedChart((prev) => ({ ...prev, [pickId]: !prev[pickId] }));
  }

  async function handleCopyForKen(pick: TradePick) {
    const brief = formatPickBriefForKen(pick, macroRegime);
    const ok = await copyTextToClipboard(brief);
    if (!ok) {
      setError("Clipboard access denied by browser.");
      return;
    }
    setCopiedId(pick.id);
    if (copyTimerRef.current !== null) {
      clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = setTimeout(() => {
      setCopiedId((prev) => (prev === pick.id ? null : prev));
    }, 2000);
  }

  async function handleAction(
    pickId: string,
    action: "approve" | "reject" | "cancel"
  ) {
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
        action === "approve"
          ? "approved"
          : action === "cancel"
            ? "archived"
            : "rejected";
      setPicks((prev) =>
        prev.map((p) => (p.id === pickId ? { ...p, status: nextStatus } : p))
      );
      setFeedback(
        action === "approve"
          ? "Pick approved. Sniper Watch (15m auto-poll) and LINE alert pipeline armed."
          : action === "cancel"
            ? "Sniper Watch stopped. Pick archived and removed from 15m LINE monitoring."
            : "Pick marked as rejected."
      );
      void loadPicks();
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
          <h1 className="text-lg font-semibold tracking-tight text-kairo-ink">
            Trade Picks
          </h1>
          <p className="mt-0.5 text-xs text-kairo-ink-secondary">
            Live-priced setups (R:R &gt;= 1:2.0) with Sniper Watch 15m LINE
            monitoring and 5-stage Glass-Box transparency.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {lastPriceSyncAt && (
            <span className="font-mono text-[10px] tabular-nums text-kairo-ink-muted">
              LIVE SYNC {formatShortTimestamp(lastPriceSyncAt)}
            </span>
          )}
          <motion.button
            type="button"
            disabled={isRefreshingPrices}
            onClick={() => {
              void loadPicks();
              void loadMacroRegime();
            }}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3.5 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-kairo-ink transition-colors hover:border-kairo-border-strong hover:bg-kairo-border/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-[34px] sm:w-fit sm:py-1.5"
          >
            <RefreshSvgIcon spinning={isRefreshingPrices} />
            {isRefreshingPrices ? "Refreshing…" : "Refresh Live Prices"}
          </motion.button>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-kairo-border pb-3">
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <span className="inline-flex min-h-[30px] items-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-card px-3 py-1 font-mono text-[11px] font-semibold uppercase tracking-wider text-kairo-info">
            <span className="h-1.5 w-1.5 rounded-full bg-kairo-positive" aria-hidden="true" />
            US Equities Only
          </span>

          {symbolFilter && (
            <button
              type="button"
              onClick={() => setSymbolFilter(null)}
              className="inline-flex items-center gap-1 rounded-full border border-kairo-caution/35 bg-kairo-caution/10 px-2.5 py-1 font-mono text-[11px] font-medium text-kairo-caution hover:bg-kairo-caution/10"
            >
              Symbol: {symbolFilter}
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="grid w-full grid-cols-3 items-center gap-1 rounded-lg border border-kairo-border bg-kairo-card p-1 sm:flex sm:w-auto">
          {(["pending", "approved", "all"] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`relative min-h-[40px] rounded-md px-3 py-1 text-xs font-medium capitalize transition-colors sm:min-h-[30px] ${
                statusFilter === st
                  ? "text-kairo-ink"
                  : "text-kairo-ink-muted hover:text-kairo-ink-secondary"
              }`}
            >
              {statusFilter === st && (
                <motion.span
                  layoutId="picks-status-filter-pill"
                  transition={SNAPPY_SPRING}
                  className="absolute inset-0 rounded-md bg-kairo-elevated"
                  aria-hidden="true"
                />
              )}
              <span className="relative z-10">{st}</span>
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          aria-live="polite"
          className="rounded-lg border border-kairo-negative/35 bg-kairo-negative/10 px-3.5 py-2.5 text-xs text-kairo-negative"
        >
          {error}
        </div>
      )}

      {feedback && (
        <div
          aria-live="polite"
          className="rounded-lg border border-kairo-positive/35 bg-kairo-positive/10 px-3.5 py-2.5 text-xs text-kairo-positive"
        >
          {feedback}
        </div>
      )}

      {filteredPicks.length === 0 ? (
        <div className="rounded-xl border border-kairo-border bg-kairo-card px-5 py-12 text-center">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
            QUEUE STANDBY
          </p>
          <p className="mt-1.5 text-sm font-medium text-kairo-ink">
            No trade picks match this filter
          </p>
          <p className="mx-auto mt-1 max-w-md text-xs text-kairo-ink-muted">
            Run a US patrol from Monitor, or reset active filters to
            inspect archived and approved setups.
          </p>
          {(marketFilter !== "ALL" ||
            statusFilter !== "all" ||
            symbolFilter !== null) && (
            <motion.button
              type="button"
              onClick={() => {
                setMarketFilter("ALL");
                setStatusFilter("all");
                setSymbolFilter(null);
              }}
              whileTap={{ scale: 0.97 }}
              transition={SNAPPY_SPRING}
              className="mt-4 inline-flex min-h-[40px] items-center justify-center rounded-lg border border-kairo-border bg-kairo-elevated px-4 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-kairo-ink transition-colors hover:border-kairo-border-strong hover:bg-kairo-border"
            >
              SHOW ALL PICKS
            </motion.button>
          )}
        </div>
      ) : (
        <motion.div
          key={`${marketFilter}-${statusFilter}-${symbolFilter ?? "all"}`}
          variants={STAGGER_CONTAINER}
          initial="hidden"
          animate="visible"
          className="grid grid-cols-1 gap-4 md:grid-cols-2"
        >
          {filteredPicks.map((pick) => {
            const pill = statusPillMeta(pick.status);
            const livePrice = pick.current_price ?? null;
            const isShort = isShortPick(pick);
            const slBreached =
              livePrice !== null &&
              Number.isFinite(Number(livePrice)) &&
              (isShort
                ? Number(livePrice) >= Number(pick.stop_loss)
                : Number(livePrice) <= Number(pick.stop_loss));
            const isSlBroken =
              pick.live_status === "INVALIDATED" ||
              pick.status === "invalidated" ||
              slBreached;

            const report = pick.catalyst_report ?? null;
            const trace =
              pick.calculation_trace ?? report?.calculation_trace ?? null;
            const regime = trace?.regime ?? null;
            const indicators = trace?.technical?.indicators ?? null;
            const referencePrice = resolveReferencePrice(
              pick,
              indicators,
              trace?.gap?.planned_entry
            );

            const effectiveLiveStatus: LivePickStatus = isSlBroken
              ? "INVALIDATED"
              : pick.live_status ?? "UNKNOWN";
            const isSnapshotOnly =
              livePrice === null && referencePrice !== null && !isSlBroken;
            const liveBadge = isSnapshotOnly
              ? {
                  label: "SCAN SNAPSHOT",
                  className: "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary",
                  dotClass: "bg-[#71717A]",
                  priceClass: "text-kairo-ink",
                }
              : liveStatusBadgeMeta(effectiveLiveStatus);
            const hasDistancePct =
              (effectiveLiveStatus === "ABOVE_ZONE" ||
                effectiveLiveStatus === "BELOW_ZONE") &&
              pick.distance_to_entry_pct !== null &&
              pick.distance_to_entry_pct !== undefined &&
              Number.isFinite(Number(pick.distance_to_entry_pct));

            // Safety Guardrail: NEVER show an emerald ACTIONABLE badge when SL is broken or is_actionable is false
            const rawGapBadge = pick.gap_status
              ? gapBadgeMeta(pick.gap_status)
              : null;
            const showGapBadge =
              rawGapBadge !== null &&
              !(
                pick.gap_status === "ACTIONABLE" &&
                (isSlBroken || pick.is_actionable === false)
              );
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
                ? Math.max(
                    0,
                    Math.min(100, Math.round(Number(pick.meta_prob) * 100))
                  )
                : null;
            const isExpanded =
              expandedBreakdown[pick.id] ??
              Boolean(
                symbolFilter &&
                  pick.symbol.toUpperCase() === symbolFilter
              );
            const isChartOpen = Boolean(expandedChart[pick.id]);
            const catalystCtx = pick.catalyst_context ?? null;
            const metaContribs: FeatureContribution[] = Array.isArray(
              trace?.meta?.feature_contributions
            )
              ? trace.meta.feature_contributions
              : [];
            const isBusy = busyId === pick.id;
            const isPending = pick.status === "pending";
            const isApproved = pick.status === "approved";
            const isCopied = copiedId === pick.id;

            return (
              <motion.article
                key={pick.id}
                variants={STAGGER_ITEM}
                className={`min-w-0 divide-y divide-kairo-border/80 rounded-xl border border-l-2 bg-kairo-card px-4 transition-colors duration-150 sm:px-5 ${
                  isSlBroken
                    ? "border-kairo-negative/35 border-l-[#F43F5E] hover:border-kairo-negative/35"
                    : isShort
                      ? "border-kairo-border border-l-[#F43F5E]/85 hover:border-kairo-border-strong"
                      : effectiveLiveStatus === "IN_ZONE"
                        ? "border-kairo-positive/35 border-l-[#10B981] hover:border-kairo-positive/35"
                        : "border-kairo-border border-l-[#10B981]/80 hover:border-kairo-border-strong"
                }`}
              >
                {/* Header: 2-Second Scan Anchor */}
                <div className="space-y-2 py-4">
                  <div className="flex items-start justify-between gap-2.5">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <h2
                          translate="no"
                          className="font-mono text-base font-bold tracking-tight text-kairo-ink"
                        >
                          {pick.symbol}
                        </h2>
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-bold tracking-wider ${
                            isShort
                              ? "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative"
                              : "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                          }`}
                        >
                          {isShort ? "SHORT" : "LONG"}
                        </span>
                        <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 font-mono text-[10px] font-medium text-kairo-ink-secondary">
                          {pick.market}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium ${strategyBadgeMeta(pick).className}`}
                        >
                          {strategyBadgeMeta(pick).label}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full border border-kairo-border bg-kairo-elevated px-2 py-0.5 text-[10px] font-medium text-kairo-ink-secondary">
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${pill.dot}`}
                          />
                          {pill.label}
                        </span>
                      </div>
                      <p className="mt-1 truncate text-xs text-kairo-ink-muted">
                        {pick.strategy_name}
                        {report?.status === "ok"
                          ? ` | AI ${report.conviction_score}/5`
                          : ""}
                      </p>
                    </div>

                    <div className="flex shrink-0 flex-col items-end gap-1 font-mono tabular-nums">
                      <div className="flex items-center gap-1.5">
                        <motion.button
                          type="button"
                          aria-expanded={isChartOpen}
                          onClick={() => toggleChart(pick.id)}
                          whileTap={{ scale: 0.97 }}
                          transition={SNAPPY_SPRING}
                          className={`inline-flex min-h-[40px] items-center gap-1 rounded-md border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider transition-colors sm:min-h-[32px] ${
                            isChartOpen
                              ? "border-kairo-info/35 bg-kairo-info/10 text-kairo-info"
                              : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary hover:border-kairo-border-strong hover:text-kairo-ink"
                          }`}
                        >
                          <CandlestickIcon className="h-3 w-3" />
                          CHART
                        </motion.button>
                        <span
                          className={`rounded-md border border-kairo-border bg-kairo-elevated px-2 py-1 text-xs font-semibold ${
                            netRR >= 1.5 ? "text-kairo-positive" : "text-kairo-caution"
                          }`}
                        >
                          <AnimatedNumber
                            value={netRR}
                            prefix="1:"
                            format={{
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            }}
                            flashOnChange={false}
                          />
                        </span>
                      </div>
                      <span className="text-[10px] text-kairo-ink-muted">
                        {pick.effective_rr != null ? "Net R:R" : "Plan R:R"}
                      </span>
                    </div>
                  </div>

                  {/* Secondary Signal Strip */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide tabular-nums ${liveBadge.className}`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${liveBadge.dotClass}`}
                      />
                      {hasDistancePct ? (
                        <span className="inline-flex items-baseline gap-1">
                          <AnimatedNumber
                            value={Number(pick.distance_to_entry_pct)}
                            format={{
                              minimumFractionDigits: 1,
                              maximumFractionDigits: 1,
                              signDisplay: "exceptZero",
                            }}
                            suffix="%"
                            flashOnChange
                          />
                          <span>{liveBadge.label}</span>
                        </span>
                      ) : (
                        liveBadge.label
                      )}
                    </span>
                    {showGapBadge && rawGapBadge && (
                      <span
                        className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide ${rawGapBadge.className}`}
                      >
                        {rawGapBadge.label}
                      </span>
                    )}
                    {metaPct !== null && (
                      <span
                        className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${metaBadgeClass(
                          pick.meta_tier
                        )}`}
                      >
                        <AnimatedNumber
                          value={metaPct}
                          prefix="ML "
                          suffix="%"
                          format={{ maximumFractionDigits: 0 }}
                          flashOnChange={false}
                        />
                      </span>
                    )}
                  </div>
                </div>

                {/* Live Price + Core Quant Plan Metrics */}
                <div className="grid grid-cols-2 gap-3 py-3.5 font-mono tabular-nums sm:grid-cols-4">
                  <div className="min-w-0 rounded-lg border border-kairo-border bg-kairo-canvas px-2.5 py-2">
                    <p className="font-sans text-[10px] font-medium uppercase tracking-wider text-kairo-ink-muted">
                      {livePrice !== null ? "Live Price" : "Scan Close"}
                    </p>
                    <AnimatedNumber
                      value={
                        livePrice !== null
                          ? Number(livePrice)
                          : referencePrice !== null
                            ? Number(referencePrice)
                            : null
                      }
                      prefix="$"
                      format={priceFormat(livePrice ?? referencePrice)}
                      flashOnChange={livePrice !== null}
                      className={`mt-1 text-sm font-bold ${liveBadge.priceClass}`}
                    />
                  </div>
                  <div className="min-w-0 rounded-lg border border-kairo-border/80 bg-kairo-canvas/70 px-2.5 py-2 sm:border-0 sm:bg-transparent sm:px-0 sm:py-1">
                    <p className="font-sans text-[11px] text-kairo-ink-muted">
                      Entry Zone
                    </p>
                    <p className="mt-1 truncate text-xs font-semibold text-kairo-ink">
                      <AnimatedNumber
                        value={Number(pick.entry_low)}
                        format={priceFormat(pick.entry_low)}
                        flashOnChange={false}
                      />
                      -
                      <AnimatedNumber
                        value={Number(pick.entry_high)}
                        format={priceFormat(pick.entry_high)}
                        flashOnChange={false}
                      />
                    </p>
                  </div>
                  <div className="min-w-0 rounded-lg border border-kairo-border/80 bg-kairo-canvas/70 px-2.5 py-2 sm:border-0 sm:bg-transparent sm:px-0 sm:py-1">
                    <p className="font-sans text-[11px] text-kairo-ink-muted">
                      Stop-Loss
                    </p>
                    <p className="mt-1 text-xs font-semibold text-kairo-negative">
                      <AnimatedNumber
                        value={Number(pick.stop_loss)}
                        format={priceFormat(pick.stop_loss)}
                        flashOnChange={false}
                      />
                    </p>
                  </div>
                  <div className="min-w-0 rounded-lg border border-kairo-border/80 bg-kairo-canvas/70 px-2.5 py-2 sm:border-0 sm:bg-transparent sm:px-0 sm:py-1">
                    <p className="font-sans text-[11px] text-kairo-ink-muted">
                      Target
                    </p>
                    <p className="mt-1 text-xs font-semibold text-kairo-positive">
                      <AnimatedNumber
                        value={Number(pick.target_price)}
                        format={priceFormat(pick.target_price)}
                        flashOnChange={false}
                      />
                    </p>
                  </div>
                </div>

                {/* 3-Second Visual Price Ladder (Symmetric LONG & SHORT) */}
                <div className="py-3">
                  <PickPriceBar
                    isShort={isShort}
                    stopLoss={Number(pick.stop_loss)}
                    entryLow={Number(pick.entry_low)}
                    entryHigh={Number(pick.entry_high)}
                    targetPrice={Number(pick.target_price)}
                    livePrice={livePrice !== null ? Number(livePrice) : null}
                    referencePrice={referencePrice}
                    liveStatus={effectiveLiveStatus}
                    distanceToEntryPct={pick.distance_to_entry_pct}
                    isSlBroken={isSlBroken}
                  />
                </div>

                {/* Lazy-Loaded TradingView Lightweight Charts v5 */}
                {isChartOpen && (
                  <div className="py-3">
                    <PickCandleChart
                      symbol={pick.symbol}
                      market={pick.market}
                      entryLow={Number(pick.entry_low)}
                      entryHigh={Number(pick.entry_high)}
                      stopLoss={Number(pick.stop_loss)}
                      targetPrice={Number(pick.target_price)}
                    />
                  </div>
                )}

                {/* Catalyst & Earnings Context (Finnhub) */}
                {catalystCtx &&
                  (pick.market === "US" ||
                    catalystCtx.news_headlines.length > 0 ||
                    catalystCtx.next_earnings_date !== null) && (
                    <div className="space-y-2 py-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-muted">
                          Catalyst &amp; Earnings
                        </span>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wide ${
                            earningsBadgeMeta(catalystCtx).className
                          }`}
                        >
                          {earningsBadgeMeta(catalystCtx).label}
                        </span>
                      </div>

                      {catalystCtx.news_headlines.length > 0 && (
                        <ul className="space-y-1.5">
                          {catalystCtx.news_headlines.slice(0, 3).map((item, idx) => {
                            const dateLabel = formatHeadlineDate(
                              item.datetime_utc
                            );
                            return (
                              <li
                                key={`${item.url || item.headline}-${idx}`}
                                className="flex items-start justify-between gap-2 rounded-md border border-kairo-border/70 bg-kairo-canvas px-2.5 py-1.5 text-[11px]"
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-1.5 font-mono text-[10px] text-kairo-ink-muted">
                                    <span className="truncate font-medium text-kairo-info">
                                      {item.source}
                                    </span>
                                    {dateLabel && (
                                      <span className="shrink-0 tabular-nums">
                                        {dateLabel}
                                      </span>
                                    )}
                                  </div>
                                  {item.url ? (
                                    <a
                                      href={item.url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="mt-0.5 inline-flex items-start gap-1 break-words leading-snug text-[#D4D4D8] transition-colors hover:text-kairo-ink"
                                    >
                                      <span className="line-clamp-2">{item.headline}</span>
                                      <ExternalLinkSvg className="mt-0.5 h-3 w-3 shrink-0 text-kairo-ink-muted" />
                                    </a>
                                  ) : (
                                    <p className="mt-0.5 line-clamp-2 break-words leading-snug text-[#D4D4D8]">
                                      {item.headline}
                                    </p>
                                  )}
                                </div>
                              </li>
                            );
                          })}
                        </ul>
                      )}
                    </div>
                  )}

                {/* Sniper Watch Status Strip (Approved / Alerted / Invalidated) */}
                {(isApproved ||
                  pick.status === "alerted" ||
                  Boolean(pick.invalidated_at)) && (
                  <div className="py-2.5">
                    {pick.invalidated_at ? (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-kairo-negative/35 bg-kairo-negative/10 px-3 py-2 font-mono text-[11px] text-kairo-negative">
                        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wide">
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          SNIPER WATCH INVALIDATED (SL HIT)
                        </span>
                        <span className="tabular-nums text-rose-300/80">
                          {formatShortTimestamp(pick.invalidated_at)}
                        </span>
                      </div>
                    ) : pick.entry_alert_sent_at ? (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-kairo-positive/35 bg-kairo-positive/10 px-3 py-2 font-mono text-[11px] text-kairo-positive">
                        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wide">
                          <Check className="h-3.5 w-3.5 shrink-0" />
                          LINE ENTRY ALERT SENT
                        </span>
                        <span className="tabular-nums text-emerald-300/80">
                          {formatShortTimestamp(pick.entry_alert_sent_at)}
                        </span>
                      </div>
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-kairo-info/35 bg-kairo-info/10 px-3 py-2 font-mono text-[11px] text-kairo-info">
                        <span className="inline-flex items-center gap-1.5 font-semibold uppercase tracking-wide">
                          <CrosshairIcon className="h-3.5 w-3.5 shrink-0" />
                          SNIPER WATCH ACTIVE (15m AUTO-POLL)
                        </span>
                        {pick.last_watched_price != null && (
                          <span className="tabular-nums text-kairo-ink-secondary">
                            Last: {formatPrice(pick.last_watched_price)}
                            {pick.last_watched_at
                              ? ` · ${formatShortTimestamp(pick.last_watched_at)}`
                              : ""}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* High-level Summary + 5-Stage Glass-Box Breakdown Drawer */}
                <div className="space-y-2.5 py-3.5">
                  <p className="text-xs leading-relaxed text-kairo-ink-secondary">
                    {report?.status === "ok" && report.catalyst_summary
                      ? report.catalyst_summary
                      : pick.catalyst_summary ||
                        "Rule-based setup passed risk gate."}
                  </p>

                  <div className="rounded-lg border border-kairo-border bg-kairo-elevated/60">
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      onClick={() => toggleBreakdown(pick.id)}
                      className="flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left transition-colors hover:bg-kairo-elevated"
                    >
                      <span className="inline-flex min-w-0 items-center gap-1.5 text-xs font-medium text-kairo-ink">
                        <Layers className="h-3.5 w-3.5 shrink-0 text-kairo-caution" />
                        <span className="truncate">
                          Pipeline &amp; Calculation Breakdown
                        </span>
                      </span>
                      <ChevronDown
                        className={`h-3.5 w-3.5 shrink-0 text-kairo-ink-muted transition-transform duration-150 ${
                          isExpanded ? "rotate-180" : ""
                        }`}
                      />
                    </button>

                    {isExpanded && (
                      <div className="divide-y divide-kairo-border/70 border-t border-kairo-border px-3 text-xs">
                        {/* Stage 1: Macro Regime Gate */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
                              1. Macro Regime Gate
                            </p>
                            <span
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                                regime?.regime === "BULL"
                                  ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                                  : regime?.regime === "BEAR"
                                    ? "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative"
                                    : "border-kairo-border bg-kairo-card text-kairo-ink-muted"
                              }`}
                            >
                              {regime?.regime ?? "N/A"}
                            </span>
                          </div>
                          <div className="grid grid-cols-3 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Benchmark
                              </span>
                              <span className="text-kairo-ink">
                                {regime?.benchmark ??
                                  (pick.market === "CRYPTO"
                                    ? "BTCUSDT"
                                    : "SPY")}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                EMA30
                              </span>
                              <span className="text-kairo-ink">
                                {formatPrice(regime?.ema30)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                EMA90
                              </span>
                              <span className="text-kairo-ink">
                                {formatPrice(regime?.ema90)}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* Stage 2: Technical Setup Math */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
                              2. Technical Setup Math
                            </p>
                            <span className="font-mono text-[10px] text-kairo-caution tabular-nums">
                              Planned 1:{Number(pick.rr_ratio).toFixed(2)}
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0 rounded border border-kairo-border/80 bg-kairo-card px-2 py-1.5">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Risk (Entry - SL)
                              </span>
                              <span className="text-kairo-negative">
                                {riskAmt > 0 ? formatPrice(riskAmt) : "--"}
                              </span>
                            </div>
                            <div className="min-w-0 rounded border border-kairo-border/80 bg-kairo-card px-2 py-1.5">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Reward (TP - Entry)
                              </span>
                              <span className="text-kairo-positive">
                                {rewardAmt > 0 ? formatPrice(rewardAmt) : "--"}
                              </span>
                            </div>
                          </div>
                          {indicators &&
                            Object.keys(indicators).length > 0 && (
                              <div className="flex flex-wrap gap-1.5 pt-1 font-mono text-[10px] tabular-nums">
                                {Object.entries(indicators).map(([k, v]) => (
                                  <span
                                    key={k}
                                    className="rounded border border-kairo-border bg-kairo-card px-1.5 py-0.5 text-[#D4D4D8]"
                                  >
                                    {k}:{" "}
                                    {typeof v === "number"
                                      ? formatPrice(v)
                                      : String(v ?? "--")}
                                  </span>
                                ))}
                              </div>
                            )}
                        </div>

                        {/* Stage 3: Market-Open Gap Guardrail */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
                              3. Market-Open Gap Guardrail
                            </p>
                            <span className="font-mono text-[10px] text-kairo-ink-secondary">
                              {pick.gap_status ?? "N/A"}
                            </span>
                          </div>
                          <div className="grid grid-cols-3 gap-2 font-mono text-[11px] tabular-nums">
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Check Price
                              </span>
                              <span className="text-kairo-ink">
                                {formatPrice(pick.live_price_at_check)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Gap %
                              </span>
                              <span
                                className={
                                  pick.gap_status === "INVALIDATED_GAP"
                                    ? "text-kairo-negative"
                                    : pick.gap_status === "WAIT_PULLBACK"
                                      ? "text-kairo-caution"
                                      : "text-kairo-positive"
                                }
                              >
                                {formatGapPct(pick.gap_pct)}
                              </span>
                            </div>
                            <div className="min-w-0">
                              <span className="block font-sans text-[10px] text-kairo-ink-muted">
                                Eff. R:R
                              </span>
                              <span
                                className={
                                  pick.effective_rr != null &&
                                  Number(pick.effective_rr) >= 1.5
                                    ? "text-kairo-positive"
                                    : "text-kairo-caution"
                                }
                              >
                                {pick.effective_rr != null
                                  ? `1:${Number(pick.effective_rr).toFixed(2)}`
                                  : "--"}
                              </span>
                            </div>
                          </div>
                        </div>

                        {/* Stage 4: ML Meta-Labeling */}
                        <div className="space-y-1.5 py-3">
                          <div className="flex items-center justify-between gap-2">
                            <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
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
                            <div className="relative h-1.5 w-full overflow-hidden rounded-full bg-kairo-border">
                              <div
                                className={`h-full rounded-full ${
                                  metaPct !== null &&
                                  metaPct >= Math.round(metaThreshold * 100)
                                    ? "bg-kairo-positive"
                                    : "bg-kairo-caution"
                                }`}
                                style={{ width: `${metaPct ?? 0}%` }}
                              />
                            </div>
                            <p className="font-mono text-[10px] text-kairo-ink-muted tabular-nums">
                              Threshold: {Math.round(metaThreshold * 100)}% ·
                              Rule Win Prob: {Number(pick.win_prob).toFixed(1)}%
                            </p>
                          </div>
                          {metaContribs.length > 0 && (
                            <div className="pt-2">
                              <ShapDriversChart
                                contributions={metaContribs}
                                baseValue={trace?.meta?.shap_base_value ?? null}
                                compact
                              />
                            </div>
                          )}
                        </div>

                        {/* Stage 5: AI Catalyst Reasoning */}
                        <div className="space-y-2.5 py-3">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
                              <Sparkles className="h-3 w-3 text-kairo-caution" />
                              5. AI Catalyst Reasoning
                            </p>
                            {report?.status === "ok" ? (
                              <span className="rounded border border-kairo-positive/35 bg-kairo-positive/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums text-kairo-positive">
                                Conviction {report.conviction_score}/5
                              </span>
                            ) : (
                              <span className="rounded border border-kairo-border bg-kairo-card px-1.5 py-0.5 text-[10px] text-kairo-ink-muted">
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
                                        className="rounded border border-kairo-border bg-kairo-card px-1.5 py-0.5 font-mono text-[9px] text-kairo-ink-secondary"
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
                                    <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-positive">
                                      + Bullish Factors
                                    </p>
                                    <ul className="mt-1 space-y-1 text-[#D4D4D8]">
                                      {report.bull_case.map((item, idx) => (
                                        <li
                                          key={idx}
                                          className="flex items-start gap-1.5"
                                        >
                                          <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-kairo-positive" />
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
                                    <p className="text-[10px] font-semibold uppercase tracking-wider text-kairo-negative">
                                      - Bearish Risks
                                    </p>
                                    <ul className="mt-1 space-y-1 text-[#D4D4D8]">
                                      {report.bear_case.map((item, idx) => (
                                        <li
                                          key={idx}
                                          className="flex items-start gap-1.5"
                                        >
                                          <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-kairo-negative" />
                                          <span className="min-w-0 break-words leading-relaxed">
                                            {item}
                                          </span>
                                        </li>
                                      ))}
                                    </ul>
                                  </div>
                                )}

                              {report.invalidation_trigger && (
                                <div className="rounded-md border border-kairo-caution/35 bg-kairo-caution/10 px-2.5 py-2">
                                  <p className="inline-flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-kairo-caution">
                                    <AlertTriangle className="h-3 w-3 shrink-0" />
                                    Invalidation Trigger
                                  </p>
                                  <p className="mt-1 break-words leading-relaxed text-kairo-ink">
                                    {report.invalidation_trigger}
                                  </p>
                                </div>
                              )}
                            </div>
                          ) : (
                            <p className="text-kairo-ink-muted">
                              No AI catalyst report recorded for this pick.
                            </p>
                          )}
                        </div>
                      </div>
                    )}
                    {isExpanded && (
                      <div className="mt-3">
                        <InvestmentCommitteePanel
                          committee={
                            report?.investment_committee ??
                            pick.calculation_trace?.investment_committee ??
                            null
                          }
                        />
                      </div>
                    )}
                  </div>
                </div>

                {/* Footer Actions */}
                {isPending ? (
                  <div className="flex flex-col gap-2 py-3.5 sm:flex-row sm:items-center sm:justify-between">
                    <motion.button
                      type="button"
                      disabled={isBusy || isSlBroken}
                      onClick={() => void handleAction(pick.id, "approve")}
                      whileTap={isBusy || isSlBroken ? undefined : { scale: 0.97 }}
                      transition={SNAPPY_SPRING}
                      title={
                        isSlBroken
                          ? "Cannot approve: live price broke stop-loss"
                          : "Approve pick and hand off to 15m LINE Sniper Watch"
                      }
                      className={`inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed sm:order-2 sm:min-h-[40px] sm:flex-1 ${
                        isSlBroken
                          ? "border border-kairo-negative/35 bg-kairo-negative/10 font-mono text-[11px] uppercase tracking-wide text-kairo-negative opacity-75"
                          : "bg-kairo-btn-primary text-kairo-btn-primary-ink hover:opacity-90 disabled:opacity-50"
                      }`}
                    >
                      {isSlBroken ? (
                        <>
                          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                          SL BROKEN - LOCKED
                        </>
                      ) : (
                        <>
                          <Send className="h-3.5 w-3.5 shrink-0" />
                          {isBusy ? "Arming…" : "Approve & Sniper Watch"}
                        </>
                      )}
                    </motion.button>

                    <div className="grid grid-cols-2 gap-2 sm:contents">
                      <motion.button
                        type="button"
                        onClick={() => void handleCopyForKen(pick)}
                        whileTap={{ scale: 0.97 }}
                        transition={SNAPPY_SPRING}
                        className={`inline-flex min-h-[40px] items-center justify-center gap-1.5 rounded-lg border px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider transition-colors sm:order-1 ${
                          isCopied
                            ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                            : "border-kairo-border bg-kairo-elevated text-[#D4D4D8] hover:border-kairo-border-strong hover:text-kairo-ink"
                        }`}
                        title="Copy structured decision packet for Ken"
                      >
                        {isCopied ? (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            COPIED
                          </>
                        ) : (
                          <>
                            <ClipboardIcon className="h-3.5 w-3.5" />
                            COPY FOR KEN
                          </>
                        )}
                      </motion.button>

                      <motion.button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void handleAction(pick.id, "reject")}
                        whileTap={{ scale: 0.97 }}
                        transition={SNAPPY_SPRING}
                        className="inline-flex min-h-[40px] items-center justify-center gap-1 rounded-lg border border-kairo-border bg-kairo-elevated px-3 py-2 text-xs font-medium text-kairo-ink-secondary transition-colors hover:border-kairo-border-strong hover:text-kairo-ink disabled:cursor-not-allowed disabled:opacity-50 sm:order-3"
                      >
                        <X className="h-3.5 w-3.5 shrink-0" />
                        Reject
                      </motion.button>
                    </div>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2 py-3.5 sm:flex-row sm:items-center sm:justify-between">
                    <div
                      className={
                        isApproved
                          ? "grid grid-cols-2 gap-2 sm:flex sm:items-center"
                          : "flex items-center"
                      }
                    >
                      <motion.button
                        type="button"
                        onClick={() => void handleCopyForKen(pick)}
                        whileTap={{ scale: 0.97 }}
                        transition={SNAPPY_SPRING}
                        className={`inline-flex min-h-[40px] items-center justify-center gap-1.5 rounded-lg border px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider transition-colors ${
                          isCopied
                            ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                            : "border-kairo-border bg-kairo-elevated text-[#D4D4D8] hover:border-kairo-border-strong hover:text-kairo-ink"
                        }`}
                        title="Copy structured decision packet for Ken"
                      >
                        {isCopied ? (
                          <>
                            <Check className="h-3.5 w-3.5" />
                            COPIED
                          </>
                        ) : (
                          <>
                            <ClipboardIcon className="h-3.5 w-3.5" />
                            COPY FOR KEN
                          </>
                        )}
                      </motion.button>

                      {isApproved && (
                        <motion.button
                          type="button"
                          disabled={isBusy}
                          onClick={() => void handleAction(pick.id, "cancel")}
                          whileTap={isBusy ? undefined : { scale: 0.97 }}
                          transition={SNAPPY_SPRING}
                          title="Stop 15m LINE Sniper Watch and archive this pick"
                          className="inline-flex min-h-[40px] items-center justify-center gap-1.5 rounded-lg border border-kairo-negative/35 bg-kairo-elevated px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-rose-300 transition-colors hover:border-kairo-negative/35 hover:bg-kairo-negative/10 hover:text-kairo-negative disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          <X className="h-3.5 w-3.5 shrink-0" />
                          {isBusy ? "Stopping…" : "STOP WATCH"}
                        </motion.button>
                      )}
                    </div>

                    <div className="flex flex-1 items-center justify-between gap-3 text-xs text-kairo-ink-muted sm:justify-end">
                      <span className="inline-flex items-center gap-1.5">
                        {pick.status === "approved" ||
                        pick.status === "alerted" ? (
                          <Check className="h-3.5 w-3.5 text-kairo-positive" />
                        ) : (
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${pill.dot}`}
                          />
                        )}
                        {pill.label}
                      </span>
                      <span className="font-mono text-[11px] tabular-nums">
                        {new Date(pick.created_at).toLocaleDateString("en-GB")}
                      </span>
                    </div>
                  </div>
                )}
              </motion.article>
            );
          })}
        </motion.div>
      )}
    </div>
  );
}
