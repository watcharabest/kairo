"use client";

import { useCallback, useEffect, useState } from "react";
import { motion } from "motion/react";
import {
  AlertOctagon,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Unlock,
} from "lucide-react";
import {
  AnimatedNumber,
  SNAPPY_SPRING,
  STAGGER_CONTAINER,
  STAGGER_ITEM,
} from "@/components/motion";
import {
  getApiBaseUrl,
  getCronSecret,
  getSupabaseClient,
  isSupabaseConfigured,
} from "@/lib/supabase";
import { APP_VERSION } from "@/lib/version";
import type {
  HealthResponse,
  LedgerSummaryResponse,
  PaperLedgerEvent,
  PaperLedgerEventType,
  RiskState,
} from "@/lib/types";

function formatUsd(val: number): string {
  return val.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatPrice(val: number): string {
  const decimals = val < 10 ? 4 : 2;
  return val.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function eventBadgeStyle(eventType: PaperLedgerEventType): string {
  switch (eventType) {
    case "CLOSE_TP":
      return "border-emerald-500/30 bg-emerald-950/30 text-[#10B981]";
    case "CLOSE_SL":
      return "border-rose-500/30 bg-rose-950/30 text-[#F43F5E]";
    case "CLOSE_MANUAL":
    case "CLOSE_TIME_STOP":
      return "border-amber-500/30 bg-amber-950/30 text-[#F59E0B]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#FAFAFA]";
  }
}

export default function SettingsPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [checking, setChecking] = useState<boolean>(false);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [ledger, setLedger] = useState<LedgerSummaryResponse | null>(null);
  const [ledgerLoading, setLedgerLoading] = useState<boolean>(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);
  const [confirmToggle, setConfirmToggle] = useState<boolean>(false);
  const [togglingKillSwitch, setTogglingKillSwitch] = useState<boolean>(false);

  const checkHealth = useCallback(async () => {
    setChecking(true);
    setHealthError(null);
    const start = performance.now();
    try {
      const res = await fetch(`${getApiBaseUrl()}/health`, {
        cache: "no-store",
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = (await res.json()) as HealthResponse;
      setHealth(data);
      setLatencyMs(Math.round(performance.now() - start));
    } catch (err) {
      setHealth(null);
      setLatencyMs(null);
      setHealthError(
        err instanceof Error ? err.message : "Backend unreachable"
      );
    } finally {
      setChecking(false);
    }
  }, []);

  const loadLedger = useCallback(async () => {
    setLedgerLoading(true);
    setLedgerError(null);
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/ledger/summary`, {
        cache: "no-store",
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = (await res.json()) as LedgerSummaryResponse;
      setLedger(data);
    } catch (err) {
      setLedgerError(
        err instanceof Error ? err.message : "Failed to load paper ledger"
      );
    } finally {
      setLedgerLoading(false);
    }
  }, []);

  const loadLedgerFromSupabase = useCallback(async () => {
    const supabase = getSupabaseClient();
    if (!supabase) return;
    setLedgerLoading(true);
    setLedgerError(null);
    try {
      const [riskRes, ledgerRes] = await Promise.all([
        supabase.from("kairo_risk_state").select("*").limit(1),
        supabase
          .from("kairo_paper_ledger")
          .select("*")
          .order("created_at", { ascending: true }),
      ]);
      const riskRow = (riskRes.data?.[0] as RiskState | undefined) ?? {
        id: 1,
        starting_equity: 10000,
        max_drawdown_pct: 0.05,
        max_consecutive_losses: 3,
        kill_switch_active: false,
        kill_switch_reason: null,
        triggered_at: null,
        updated_at: null,
      };
      const events = (ledgerRes.data ?? []) as PaperLedgerEvent[];
      const openIds = new Set<string>();
      const openMap = new Map<string, PaperLedgerEvent>();
      let realizedPnl = 0;
      let totalClosed = 0;
      let wins = 0;
      let equity = Number(riskRow.starting_equity ?? 10000) || 10000;
      let peakEquity = equity;
      let streak = 0;
      for (const ev of events) {
        if (ev.event_type === "OPEN") {
          openIds.add(ev.trade_id);
          openMap.set(ev.trade_id, ev);
        } else {
          openIds.delete(ev.trade_id);
          openMap.delete(ev.trade_id);
          const pnl = Number(ev.realized_pnl ?? 0) || 0;
          realizedPnl += pnl;
          totalClosed += 1;
          if (pnl > 0) {
            wins += 1;
            streak = 0;
          } else if (pnl < 0) {
            streak += 1;
          }
          equity += pnl;
          if (equity > peakEquity) peakEquity = equity;
        }
      }
      const drawdownPct =
        peakEquity > 0 ? Math.max(0, (peakEquity - equity) / peakEquity) : 0;
      setLedger({
        status: "ok",
        risk_state: riskRow,
        metrics: {
          starting_equity: Number(riskRow.starting_equity ?? 10000) || 10000,
          current_equity: equity,
          peak_equity: peakEquity,
          realized_pnl: realizedPnl,
          drawdown_pct: drawdownPct,
          consecutive_losses: streak,
          total_closed_trades: totalClosed,
          open_positions_count: openIds.size,
          win_rate: totalClosed > 0 ? wins / totalClosed : 0,
        },
        open_trades: Array.from(openMap.values()),
        events: events.slice().reverse().slice(0, 50),
      });
    } catch (err) {
      setLedgerError(
        err instanceof Error ? err.message : "Failed to load paper ledger"
      );
    } finally {
      setLedgerLoading(false);
    }
  }, []);

  useEffect(() => {
    // Zero-wakeup passive load: hydrate strictly from Supabase.
    // Backend /health runs only when operator clicks Ping Backend.
    void loadLedgerFromSupabase();
  }, [loadLedgerFromSupabase]);

  async function handleKillSwitchConfirm() {
    if (!ledger) return;
    const nextActive = !ledger.risk_state.kill_switch_active;
    setTogglingKillSwitch(true);
    setLedgerError(null);
    try {
      const res = await fetch(`${getApiBaseUrl()}/api/ledger/kill-switch`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          active: nextActive,
          reason: nextActive
            ? "Manual emergency kill switch engaged from /settings."
            : "Manual unlock & resume from /settings.",
        }),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`HTTP ${res.status}: ${detail || res.statusText}`);
      }
      setConfirmToggle(false);
      await loadLedger();
    } catch (err) {
      setLedgerError(
        err instanceof Error ? err.message : "Kill switch update failed"
      );
    } finally {
      setTogglingKillSwitch(false);
    }
  }

  const supabaseReady = isSupabaseConfigured();
  const apiUrl = getApiBaseUrl();
  const cronConfigured = Boolean(getCronSecret());

  const riskState = ledger?.risk_state ?? null;
  const metrics = ledger?.metrics ?? null;
  const recentEvents = ledger?.events ?? [];
  const killSwitchActive = Boolean(riskState?.kill_switch_active);

  const checklist = [
    {
      label: "Supabase Browser URL & Anon Key",
      ready: supabaseReady,
      detail: supabaseReady
        ? "Configured"
        : "Set NEXT_PUBLIC_SUPABASE_* in .env.local",
    },
    {
      label: "Backend API Base URL",
      ready: Boolean(apiUrl),
      detail: apiUrl,
    },
    {
      label: "Cron Scan Header Secret",
      ready: cronConfigured,
      detail: cronConfigured
        ? "Configured"
        : "Optional locally (set NEXT_PUBLIC_CRON_SECRET)",
    },
    {
      label: "Backend Supabase Admin Client",
      ready: Boolean(health?.supabase_configured),
      detail: health
        ? health.supabase_configured
          ? "Connected"
          : "Unset (demo scan runs without DB persistence)"
        : "On-demand (click Ping Backend)",
    },
    {
      label: "LINE Flex Alert Delivery",
      ready: true,
      detail: "Graceful dry-run when LINE_CHANNEL_ACCESS_TOKEN is unset",
    },
  ];

  return (
    <div className="space-y-5 overflow-x-hidden">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-[#FAFAFA]">
          System &amp; Risk Controls
        </h1>
        <p className="mt-0.5 text-xs text-[#A1A1AA]">
          Hard portfolio kill switch, append-only paper trade ledger, and
          runtime readiness.
        </p>
      </div>

      {/* Phase 4: Risk Guard & Kill Switch Panel */}
      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111114] px-4 sm:px-5">
        <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            {killSwitchActive ? (
              <AlertOctagon className="h-4 w-4 shrink-0 text-[#F43F5E]" />
            ) : (
              <ShieldAlert className="h-4 w-4 shrink-0 text-[#10B981]" />
            )}
            <div>
              <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-[#FAFAFA]">
                Risk Guard &amp; Kill Switch
              </h2>
              <p className="mt-0.5 text-[11px] text-[#71717A]">
                Auto-locks scans &amp; paper opens on drawdown or losing streak
                breach.
              </p>
            </div>
          </div>

          <motion.button
            type="button"
            disabled={ledgerLoading}
            onClick={() => void loadLedger()}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:opacity-50 sm:min-h-[34px] sm:w-fit sm:py-1.5"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${ledgerLoading ? "animate-spin" : ""}`}
            />
            SYNC LEDGER
          </motion.button>
        </div>

        {/* Status Banner + Manual Toggle */}
        <div className="space-y-3 py-4">
          <div
            className={`flex flex-col gap-3 rounded-lg border px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between ${
              killSwitchActive
                ? "border-rose-500/40 bg-rose-950/30"
                : "border-emerald-500/30 bg-emerald-950/20"
            }`}
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${
                    killSwitchActive ? "bg-[#F43F5E]" : "bg-[#10B981]"
                  }`}
                />
                <span
                  className={`font-mono text-xs font-semibold tracking-wider ${
                    killSwitchActive ? "text-[#F43F5E]" : "text-[#10B981]"
                  }`}
                >
                  {killSwitchActive ? "KILL SWITCH ENGAGED" : "SYSTEM ARMED"}
                </span>
              </div>
              {killSwitchActive && riskState?.kill_switch_reason && (
                <p className="mt-1 break-words text-xs text-[#FAFAFA]">
                  {riskState.kill_switch_reason}
                </p>
              )}
              {!killSwitchActive && (
                <p className="mt-1 text-xs text-[#A1A1AA]">
                  Live scans and paper trade entries permitted within risk
                  limits.
                </p>
              )}
            </div>

            {!confirmToggle ? (
              <motion.button
                type="button"
                disabled={!ledger || togglingKillSwitch}
                onClick={() => setConfirmToggle(true)}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className={`inline-flex min-h-[40px] w-full shrink-0 items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-50 sm:w-fit ${
                  killSwitchActive
                    ? "bg-zinc-100 text-zinc-950 hover:bg-white"
                    : "border border-rose-500/40 bg-rose-950/50 text-[#F43F5E] hover:bg-rose-950/80"
                }`}
              >
                {killSwitchActive ? (
                  <>
                    <Unlock className="h-3.5 w-3.5" />
                    Unlock &amp; Resume Scanning
                  </>
                ) : (
                  <>
                    <Lock className="h-3.5 w-3.5" />
                    Engage Kill Switch
                  </>
                )}
              </motion.button>
            ) : (
              <div className="flex shrink-0 items-center gap-2">
                <motion.button
                  type="button"
                  disabled={togglingKillSwitch}
                  onClick={() => void handleKillSwitchConfirm()}
                  whileTap={{ scale: 0.97 }}
                  transition={SNAPPY_SPRING}
                  className={`min-h-[40px] rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-50 ${
                    killSwitchActive
                      ? "bg-[#10B981] text-zinc-950 hover:opacity-90"
                      : "bg-[#F43F5E] text-white hover:opacity-90"
                  }`}
                >
                  {togglingKillSwitch
                    ? "Saving…"
                    : killSwitchActive
                      ? "Confirm Unlock"
                      : "Confirm Lock"}
                </motion.button>
                <motion.button
                  type="button"
                  disabled={togglingKillSwitch}
                  onClick={() => setConfirmToggle(false)}
                  whileTap={{ scale: 0.97 }}
                  transition={SNAPPY_SPRING}
                  className="min-h-[40px] rounded-lg border border-[#27272A] bg-[#18181B] px-3.5 py-2 text-xs text-[#A1A1AA] hover:text-[#FAFAFA]"
                >
                  Cancel
                </motion.button>
              </div>
            )}
          </div>

          {ledgerError && (
            <p className="text-xs text-[#F43F5E]">{ledgerError}</p>
          )}
        </div>

        {/* 2x2 Portfolio Metrics Grid */}
        <motion.div
          variants={STAGGER_CONTAINER}
          initial="hidden"
          animate="visible"
          className="grid grid-cols-2 gap-3 py-4 font-mono tabular-nums lg:grid-cols-4"
        >
          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-[#27272A] bg-[#18181B] p-3"
          >
            <p className="font-sans text-[11px] text-[#71717A]">Paper Equity</p>
            <p className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              <AnimatedNumber
                value={metrics?.current_equity ?? null}
                prefix="$"
                format={{
                  minimumFractionDigits: 2,
                  maximumFractionDigits: 2,
                }}
                flashOnChange
              />
            </p>
            {metrics && (
              <p
                className={`mt-0.5 text-[11px] ${
                  metrics.realized_pnl >= 0
                    ? "text-[#10B981]"
                    : "text-[#F43F5E]"
                }`}
              >
                <AnimatedNumber
                  value={metrics.realized_pnl}
                  format={{
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                    signDisplay: "exceptZero",
                  }}
                  suffix=" PnL"
                  flashOnChange={false}
                />
              </p>
            )}
          </motion.div>

          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-[#27272A] bg-[#18181B] p-3"
          >
            <p className="font-sans text-[11px] text-[#71717A]">Drawdown %</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                metrics &&
                riskState &&
                metrics.drawdown_pct >= riskState.max_drawdown_pct
                  ? "text-[#F43F5E]"
                  : "text-[#FAFAFA]"
              }`}
            >
              <AnimatedNumber
                value={metrics ? metrics.drawdown_pct * 100 : null}
                format={{
                  minimumFractionDigits: 2,
                  maximumFractionDigits: 2,
                }}
                suffix="%"
                flashOnChange
              />
            </p>
            <p className="mt-0.5 text-[11px] text-[#71717A]">
              Limit{" "}
              {riskState
                ? `${(riskState.max_drawdown_pct * 100).toFixed(1)}%`
                : "5.0%"}
            </p>
          </motion.div>

          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-[#27272A] bg-[#18181B] p-3"
          >
            <p className="font-sans text-[11px] text-[#71717A]">Loss Streak</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                metrics &&
                riskState &&
                metrics.consecutive_losses >= riskState.max_consecutive_losses
                  ? "text-[#F43F5E]"
                  : "text-[#FAFAFA]"
              }`}
            >
              <AnimatedNumber
                value={metrics?.consecutive_losses ?? null}
                format={{ maximumFractionDigits: 0 }}
                flashOnChange={false}
              />
            </p>
            <p className="mt-0.5 text-[11px] text-[#71717A]">
              Limit {riskState ? riskState.max_consecutive_losses : 3} losses
            </p>
          </motion.div>

          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-[#27272A] bg-[#18181B] p-3"
          >
            <p className="font-sans text-[11px] text-[#71717A]">
              Open / Closed
            </p>
            <p className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              {metrics ? (
                <>
                  <AnimatedNumber
                    value={metrics.open_positions_count}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                  {" / "}
                  <AnimatedNumber
                    value={metrics.total_closed_trades}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </>
              ) : (
                "--"
              )}
            </p>
            <p className="mt-0.5 text-[11px] text-[#71717A]">
              Win rate{" "}
              <AnimatedNumber
                value={metrics ? metrics.win_rate * 100 : null}
                format={{ maximumFractionDigits: 0 }}
                suffix="%"
                flashOnChange={false}
              />
            </p>
          </motion.div>
        </motion.div>

        {/* Append-Only Paper Ledger Events */}
        <div className="py-4">
          <div className="mb-2 flex items-center justify-between">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#A1A1AA]">
              Recent Paper Ledger Events
            </p>
            <span className="font-mono text-[10px] tabular-nums text-[#71717A]">
              {recentEvents.length} shown
            </span>
          </div>

          {recentEvents.length === 0 ? (
            <p className="rounded-lg border border-[#27272A] bg-[#18181B]/50 px-3 py-4 text-center text-xs text-[#71717A]">
              No paper trade events recorded yet.
            </p>
          ) : (
            <div className="max-h-60 overflow-y-auto rounded-lg border border-[#27272A] bg-[#09090B]">
              <ul className="divide-y divide-[#27272A]/70">
                {recentEvents.map((ev) => (
                  <li
                    key={ev.id}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <span
                        className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold ${eventBadgeStyle(
                          ev.event_type
                        )}`}
                      >
                        {ev.event_type}
                      </span>
                      <span className="truncate font-mono font-semibold text-[#FAFAFA]">
                        {ev.symbol}
                      </span>
                      <span className="hidden font-mono text-[11px] tabular-nums text-[#71717A] sm:inline">
                        {ev.quantity} @ {formatPrice(ev.price)}
                      </span>
                    </div>

                    <div className="shrink-0 text-right font-mono tabular-nums">
                      {ev.realized_pnl !== null ? (
                        <span
                          className={`text-xs font-semibold ${
                            ev.realized_pnl >= 0
                              ? "text-[#10B981]"
                              : "text-[#F43F5E]"
                          }`}
                        >
                          {ev.realized_pnl >= 0 ? "+" : ""}
                          {formatUsd(ev.realized_pnl)}
                        </span>
                      ) : (
                        <span className="text-[11px] text-[#A1A1AA]">
                          {formatPrice(ev.price)}
                        </span>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </section>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111114] px-4 sm:px-5">
        <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-[#FAFAFA]">
              Backend Health Check
            </h2>
            <p className="mt-0.5 break-words [overflow-wrap:anywhere] font-mono text-[11px] text-[#71717A]">
              GET {apiUrl}/health
            </p>
          </div>
          <motion.button
            type="button"
            disabled={checking}
            onClick={() => void checkHealth()}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            className="inline-flex min-h-[40px] w-full shrink-0 items-center justify-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-[#FAFAFA] transition-colors hover:border-zinc-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] disabled:opacity-50 sm:min-h-[34px] sm:w-fit sm:py-1.5"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${checking ? "animate-spin" : ""}`}
            />
            {checking ? "Checking…" : "Ping Backend"}
          </motion.button>
        </div>

        <div className="grid grid-cols-2 gap-4 py-4 font-mono tabular-nums sm:grid-cols-3">
          <div>
            <p className="font-sans text-[11px] text-[#71717A]">Status</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                health?.status === "ok"
                  ? "text-[#10B981]"
                  : healthError
                    ? "text-[#F43F5E]"
                    : "text-[#A1A1AA]"
              }`}
            >
              {health?.status === "ok"
                ? `ONLINE (${health.version ?? APP_VERSION})`
                : healthError
                  ? "OFFLINE"
                  : checking
                    ? "Checking…"
                    : "STANDBY (ZERO-WAKEUP)"}
            </p>
          </div>
          <div className="min-w-0">
            <p className="font-sans text-[11px] text-[#71717A]">Service</p>
            <p className="mt-1 truncate text-sm font-semibold text-[#FAFAFA]">
              {health?.service ?? "--"}
            </p>
          </div>
          <div>
            <p className="font-sans text-[11px] text-[#71717A]">Latency</p>
            <p className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              <AnimatedNumber
                value={latencyMs}
                format={{ maximumFractionDigits: 0 }}
                suffix=" ms"
                flashOnChange={false}
              />
            </p>
          </div>
        </div>
        {healthError && (
          <div className="py-3 text-xs text-[#F43F5E]">{healthError}</div>
        )}
      </section>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111114] px-4 sm:px-5">
        <div className="flex items-center gap-2 py-4">
          <ShieldCheck className="h-4 w-4 text-[#10B981]" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-[#FAFAFA]">
            Active Quant Engine &amp; Safety Gates
          </h2>
        </div>

        <div className="grid grid-cols-1 gap-3 py-4 text-xs sm:grid-cols-3">
          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">
              US Spot LONG Conviction Desk ({APP_VERSION})
            </p>
            <p className="mt-1 font-mono font-semibold text-[#FAFAFA]">
              1-Slot · 2.5R Target · 25-Day Time-Stop · 6% Risk Cap
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Deterministic SPY trend-gated Spot LONG engine paired with EMA Pullback &amp; Squeeze rule strategies.
            </p>
          </div>

          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">Risk Gatekeeper</p>
            <p className="mt-1 font-mono font-semibold tabular-nums text-[#F59E0B]">
              min R:R &gt;= 1:2.0
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Enforces symmetric LONG (Stop &lt; Entry &lt;= Target) and SHORT (Target &lt; Entry &lt;= Stop) geometry before persistence.
            </p>
          </div>

          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">R&amp;D Isolation</p>
            <p className="mt-1 font-mono font-semibold text-[#10B981]">
              STRICTLY ISOLATED
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Production <code className="text-[#FAFAFA]">app/engine/</code>{" "}
              never imports from offline{" "}
              <code className="text-[#FAFAFA]">skills_rd/</code>.
            </p>
          </div>
        </div>
      </section>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111114] px-4 sm:px-5">
        <div className="py-4">
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-[#FAFAFA]">
            Environment Readiness Checklist
          </h2>
        </div>

        <ul className="divide-y divide-[#27272A]/70">
          {checklist.map((item) => (
            <li
              key={item.label}
              className="flex flex-col gap-1 py-3 text-xs sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex items-center gap-2">
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    item.ready ? "bg-[#10B981]" : "bg-[#F59E0B]"
                  }`}
                />
                <span className="font-medium text-[#FAFAFA]">{item.label}</span>
              </div>
              <span className="min-w-0 break-words [overflow-wrap:anywhere] font-mono text-[11px] text-[#A1A1AA] sm:text-right">
                {item.detail}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
