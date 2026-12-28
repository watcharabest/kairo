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
      return "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";
    case "CLOSE_SL":
      return "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative";
    case "CLOSE_MANUAL":
    case "CLOSE_TIME_STOP":
      return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
    default:
      return "border-kairo-border bg-kairo-elevated text-kairo-ink";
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
      label: "Finnhub Server Proxy (/api/market/live-quotes)",
      ready: true,
      detail: "Server-only FINNHUB_API_KEY + 60D SPY sparkline (zero Railway wakeups)",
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
        <h1 className="text-lg font-semibold tracking-tight text-kairo-ink">
          System &amp; Risk Controls
        </h1>
        <p className="mt-0.5 text-xs text-kairo-ink-secondary">
          Hard portfolio kill switch, append-only paper trade ledger, and
          runtime readiness.
        </p>
      </div>

      {/* Phase 4: Risk Guard & Kill Switch Panel */}
      <section className="divide-y divide-kairo-border rounded-xl border border-kairo-border bg-kairo-card px-4 sm:px-5">
        <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            {killSwitchActive ? (
              <AlertOctagon className="h-4 w-4 shrink-0 text-kairo-negative" />
            ) : (
              <ShieldAlert className="h-4 w-4 shrink-0 text-kairo-positive" />
            )}
            <div>
              <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-kairo-ink">
                Risk Guard &amp; Kill Switch
              </h2>
              <p className="mt-0.5 text-[11px] text-kairo-ink-muted">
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
            className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-kairo-ink-secondary transition-colors hover:border-kairo-border-strong hover:text-kairo-ink disabled:opacity-50 sm:min-h-[34px] sm:w-fit sm:py-1.5"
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
                ? "border-kairo-negative/35 bg-kairo-negative/10"
                : "border-kairo-positive/35 bg-kairo-positive/10"
            }`}
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span
                  className={`h-2 w-2 shrink-0 rounded-full ${
                    killSwitchActive ? "bg-kairo-negative" : "bg-kairo-positive"
                  }`}
                />
                <span
                  className={`font-mono text-xs font-semibold tracking-wider ${
                    killSwitchActive ? "text-kairo-negative" : "text-kairo-positive"
                  }`}
                >
                  {killSwitchActive ? "KILL SWITCH ENGAGED" : "SYSTEM ARMED"}
                </span>
              </div>
              {killSwitchActive && riskState?.kill_switch_reason && (
                <p className="mt-1 break-words text-xs text-kairo-ink">
                  {riskState.kill_switch_reason}
                </p>
              )}
              {!killSwitchActive && (
                <p className="mt-1 text-xs text-kairo-ink-secondary">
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
                    ? "bg-kairo-btn-primary text-kairo-btn-primary-ink hover:opacity-90"
                    : "border border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative hover:bg-kairo-negative/10"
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
                      ? "bg-kairo-positive text-kairo-btn-primary-ink hover:opacity-90"
                      : "bg-kairo-negative text-white hover:opacity-90"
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
                  className="min-h-[40px] rounded-lg border border-kairo-border bg-kairo-elevated px-3.5 py-2 text-xs text-kairo-ink-secondary hover:text-kairo-ink"
                >
                  Cancel
                </motion.button>
              </div>
            )}
          </div>

          {ledgerError && (
            <p className="text-xs text-kairo-negative">{ledgerError}</p>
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
            className="rounded-lg border border-kairo-border bg-kairo-elevated p-3"
          >
            <p className="font-sans text-[11px] text-kairo-ink-muted">Paper Equity</p>
            <p className="mt-1 text-sm font-semibold text-kairo-ink">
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
                    ? "text-kairo-positive"
                    : "text-kairo-negative"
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
            className="rounded-lg border border-kairo-border bg-kairo-elevated p-3"
          >
            <p className="font-sans text-[11px] text-kairo-ink-muted">Drawdown %</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                metrics &&
                riskState &&
                metrics.drawdown_pct >= riskState.max_drawdown_pct
                  ? "text-kairo-negative"
                  : "text-kairo-ink"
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
            <p className="mt-0.5 text-[11px] text-kairo-ink-muted">
              Limit{" "}
              {riskState
                ? `${(riskState.max_drawdown_pct * 100).toFixed(1)}%`
                : "5.0%"}
            </p>
          </motion.div>

          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-kairo-border bg-kairo-elevated p-3"
          >
            <p className="font-sans text-[11px] text-kairo-ink-muted">Loss Streak</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                metrics &&
                riskState &&
                metrics.consecutive_losses >= riskState.max_consecutive_losses
                  ? "text-kairo-negative"
                  : "text-kairo-ink"
              }`}
            >
              <AnimatedNumber
                value={metrics?.consecutive_losses ?? null}
                format={{ maximumFractionDigits: 0 }}
                flashOnChange={false}
              />
            </p>
            <p className="mt-0.5 text-[11px] text-kairo-ink-muted">
              Limit {riskState ? riskState.max_consecutive_losses : 3} losses
            </p>
          </motion.div>

          <motion.div
            variants={STAGGER_ITEM}
            className="rounded-lg border border-kairo-border bg-kairo-elevated p-3"
          >
            <p className="font-sans text-[11px] text-kairo-ink-muted">
              Open / Closed
            </p>
            <p className="mt-1 text-sm font-semibold text-kairo-ink">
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
            <p className="mt-0.5 text-[11px] text-kairo-ink-muted">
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
            <p className="text-[11px] font-semibold uppercase tracking-wider text-kairo-ink-secondary">
              Recent Paper Ledger Events
            </p>
            <span className="font-mono text-[10px] tabular-nums text-kairo-ink-muted">
              {recentEvents.length} shown
            </span>
          </div>

          {recentEvents.length === 0 ? (
            <p className="rounded-lg border border-kairo-border bg-kairo-elevated/50 px-3 py-4 text-center text-xs text-kairo-ink-muted">
              No paper trade events recorded yet.
            </p>
          ) : (
            <div className="max-h-60 overflow-y-auto rounded-lg border border-kairo-border bg-kairo-canvas">
              <ul className="divide-y divide-kairo-border/70">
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
                      <span className="truncate font-mono font-semibold text-kairo-ink">
                        {ev.symbol}
                      </span>
                      <span className="hidden font-mono text-[11px] tabular-nums text-kairo-ink-muted sm:inline">
                        {ev.quantity} @ {formatPrice(ev.price)}
                      </span>
                    </div>

                    <div className="shrink-0 text-right font-mono tabular-nums">
                      {ev.realized_pnl !== null ? (
                        <span
                          className={`text-xs font-semibold ${
                            ev.realized_pnl >= 0
                              ? "text-kairo-positive"
                              : "text-kairo-negative"
                          }`}
                        >
                          {ev.realized_pnl >= 0 ? "+" : ""}
                          {formatUsd(ev.realized_pnl)}
                        </span>
                      ) : (
                        <span className="text-[11px] text-kairo-ink-secondary">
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

      <section className="divide-y divide-kairo-border rounded-xl border border-kairo-border bg-kairo-card px-4 sm:px-5">
        <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0">
            <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-kairo-ink">
              Backend Health Check
            </h2>
            <p className="mt-0.5 break-words [overflow-wrap:anywhere] font-mono text-[11px] text-kairo-ink-muted">
              GET {apiUrl}/health
            </p>
          </div>
          <motion.button
            type="button"
            disabled={checking}
            onClick={() => void checkHealth()}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            className="inline-flex min-h-[40px] w-full shrink-0 items-center justify-center gap-1.5 rounded-lg border border-kairo-border bg-kairo-elevated px-3 py-2 font-mono text-[11px] font-medium uppercase tracking-wider text-kairo-ink transition-colors hover:border-kairo-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:opacity-50 sm:min-h-[34px] sm:w-fit sm:py-1.5"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${checking ? "animate-spin" : ""}`}
            />
            {checking ? "Checking…" : "Ping Backend"}
          </motion.button>
        </div>

        <div className="grid grid-cols-2 gap-4 py-4 font-mono tabular-nums sm:grid-cols-3">
          <div>
            <p className="font-sans text-[11px] text-kairo-ink-muted">Status</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                health?.status === "ok"
                  ? "text-kairo-positive"
                  : healthError
                    ? "text-kairo-negative"
                    : "text-kairo-ink-secondary"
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
            <p className="font-sans text-[11px] text-kairo-ink-muted">Service</p>
            <p className="mt-1 truncate text-sm font-semibold text-kairo-ink">
              {health?.service ?? "--"}
            </p>
          </div>
          <div>
            <p className="font-sans text-[11px] text-kairo-ink-muted">Latency</p>
            <p className="mt-1 text-sm font-semibold text-kairo-ink">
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
          <div className="py-3 text-xs text-kairo-negative">{healthError}</div>
        )}
      </section>

      <section className="divide-y divide-kairo-border rounded-xl border border-kairo-border bg-kairo-card px-4 sm:px-5">
        <div className="flex items-center gap-2 py-4">
          <ShieldCheck className="h-4 w-4 text-kairo-positive" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-kairo-ink">
            Active Quant Engine &amp; Safety Gates
          </h2>
        </div>

        <div className="grid grid-cols-1 gap-3 py-4 text-xs sm:grid-cols-3">
          <div className="rounded-lg border border-kairo-border bg-kairo-elevated p-3.5">
            <p className="text-[11px] text-kairo-ink-muted">
              US Spot LONG Conviction Desk ({APP_VERSION})
            </p>
            <p className="mt-1 font-mono font-semibold text-kairo-ink">
              1-Slot · 2.5R Target · 25-Day Time-Stop · 6% Risk Cap
            </p>
            <p className="mt-1 text-kairo-ink-secondary">
              Deterministic SPY trend-gated Spot LONG engine paired with EMA Pullback &amp; Squeeze rule strategies.
            </p>
          </div>

          <div className="rounded-lg border border-kairo-border bg-kairo-elevated p-3.5">
            <p className="text-[11px] text-kairo-ink-muted">Risk Gatekeeper</p>
            <p className="mt-1 font-mono font-semibold tabular-nums text-kairo-caution">
              Spot LONG · 2.5R (-2/+5 ATR) · 6% Risk Cap
            </p>
            <p className="mt-1 text-kairo-ink-secondary">
              Enforces US Spot LONG geometry (Stop &lt; Entry &lt; Target), 1-slot clamp-to-cash sizing, and 25-day time-stop rules before persistence.
            </p>
          </div>

          <div className="rounded-lg border border-kairo-border bg-kairo-elevated p-3.5">
            <p className="text-[11px] text-kairo-ink-muted">R&amp;D Isolation</p>
            <p className="mt-1 font-mono font-semibold text-kairo-positive">
              STRICTLY ISOLATED
            </p>
            <p className="mt-1 text-kairo-ink-secondary">
              Production <code className="text-kairo-ink">app/engine/</code>{" "}
              never imports from offline{" "}
              <code className="text-kairo-ink">skills_rd/</code>.
            </p>
          </div>
        </div>
      </section>

      <section className="divide-y divide-kairo-border rounded-xl border border-kairo-border bg-kairo-card px-4 sm:px-5">
        <div className="py-4">
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.12em] text-kairo-ink">
            Environment Readiness Checklist
          </h2>
        </div>

        <ul className="divide-y divide-kairo-border/70">
          {checklist.map((item) => (
            <li
              key={item.label}
              className="flex flex-col gap-1 py-3 text-xs sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex items-center gap-2">
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    item.ready ? "bg-kairo-positive" : "bg-kairo-caution"
                  }`}
                />
                <span className="font-medium text-kairo-ink">{item.label}</span>
              </div>
              <span className="min-w-0 break-words [overflow-wrap:anywhere] font-mono text-[11px] text-kairo-ink-secondary sm:text-right">
                {item.detail}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
