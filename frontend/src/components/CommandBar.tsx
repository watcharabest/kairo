"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { motion } from "motion/react";
import { AnimatedNumber, SNAPPY_SPRING } from "@/components/motion";
import type {
  MacroRegimeTelemetry,
  NextPatrolMetadata,
  PaperLedgerTelemetry,
} from "@/lib/types";

interface CommandBarProps {
  macroRegime?: MacroRegimeTelemetry | null;
  paperLedger?: PaperLedgerTelemetry | null;
  nextPatrol?: NextPatrolMetadata | null;
  isSyncingEngine: boolean;
  isRefreshing: boolean;
  onRefresh: () => void;
  onCopyBrief?: () => void;
  briefCopied?: boolean;
}

function formatClock(date: Date, timeZone: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone,
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

function computeFallbackNextPatrolUtc(now: Date): number {
  // Next Mon-Fri 14:47 UTC US Daily Scan
  const target = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), 14, 47, 0, 0)
  );
  if (target.getTime() <= now.getTime()) {
    target.setUTCDate(target.getUTCDate() + 1);
  }
  while (target.getUTCDay() === 0 || target.getUTCDay() === 6) {
    target.setUTCDate(target.getUTCDate() + 1);
  }
  return target.getTime();
}

function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(clamped / 3600);
  const m = Math.floor((clamped % 3600) / 60);
  const s = clamped % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function CommandBar({
  macroRegime,
  paperLedger,
  nextPatrol,
  isSyncingEngine,
  isRefreshing,
  onRefresh,
  onCopyBrief,
  briefCopied = false,
}: CommandBarProps) {
  const [now, setNow] = useState<Date | null>(null);

  useEffect(() => {
    setNow(new Date());
    const timer = setInterval(() => {
      setNow(new Date());
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const utcClock = now ? formatClock(now, "UTC") : "--:--:--";
  const bkkClock = now ? formatClock(now, "Asia/Bangkok") : "--:--:--";

  let countdownText = "--:--:--";
  if (now) {
    const parsedTarget = nextPatrol?.next_run_utc
      ? Date.parse(nextPatrol.next_run_utc)
      : Number.NaN;
    const targetMs =
      Number.isFinite(parsedTarget) && parsedTarget > now.getTime()
        ? parsedTarget
        : computeFallbackNextPatrolUtc(now);
    countdownText = formatCountdown((targetMs - now.getTime()) / 1000);
  }

  const usRegime = macroRegime?.us ?? null;

  const equity = paperLedger?.current_equity ?? 10000;
  const realizedPnl = paperLedger?.realized_pnl ?? 0;
  const openCount = paperLedger?.open_positions_count ?? 0;
  const killSwitchActive = paperLedger?.kill_switch_active ?? false;
  const autoSettlement = paperLedger?.auto_settlement ?? null;

  return (
    <section
      aria-label="Operations Command Bar"
      className="overflow-hidden rounded-lg border border-kairo-border bg-kairo-card"
    >
      <div className="grid grid-cols-1 divide-y divide-kairo-border lg:grid-cols-12 lg:divide-x lg:divide-y-0">
        {/* Shift Clock & Next Patrol Countdown */}
        <div className="flex items-center justify-between gap-3 px-3.5 py-3 sm:px-4 lg:col-span-3">
          <div className="flex min-w-0 items-center gap-3 sm:gap-4">
            <div className="min-w-0">
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
                UTC Shift
              </span>
              <span className="font-mono text-xs font-semibold tabular-nums text-kairo-ink sm:text-sm">
                {utcClock}
              </span>
            </div>
            <div className="h-6 w-px shrink-0 bg-kairo-border" aria-hidden="true" />
            <div className="min-w-0">
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
                BKK +07
              </span>
              <span className="font-mono text-xs font-semibold tabular-nums text-kairo-ink-secondary sm:text-sm">
                {bkkClock}
              </span>
            </div>
          </div>

          <div className="shrink-0 text-right">
            <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
              Next US Daily
            </span>
            <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold tabular-nums text-kairo-info sm:text-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-kairo-info" />
              T-{countdownText}
            </span>
          </div>
        </div>

        {/* Macro Regime Status Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-3.5 py-3 sm:px-4 lg:col-span-5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
              Regime
            </span>

            <RegimePill
              label="US SPY"
              regime={usRegime?.regime ?? null}
              detail={
                usRegime?.ema30 != null && usRegime?.ema90 != null
                  ? `EMA30 ${usRegime.ema30.toFixed(1)} / EMA90 ${usRegime.ema90.toFixed(1)}`
                  : undefined
              }
            />
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {onCopyBrief && (
              <motion.button
                type="button"
                onClick={onCopyBrief}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className={`inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded border px-2.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-wider transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:min-h-[28px] sm:px-2 sm:py-1 ${
                  briefCopied
                    ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                    : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary hover:border-kairo-border-strong hover:text-kairo-ink"
                }`}
                title="Copy War Room snapshot brief for Ken"
              >
                {briefCopied ? (
                  <svg
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.75"
                    className="h-3 w-3"
                    aria-hidden="true"
                  >
                    <path
                      d="M3.5 8.5 6.5 11.5 12.5 4.5"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                ) : (
                  <svg
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    className="h-3 w-3"
                    aria-hidden="true"
                  >
                    <rect x="5" y="2.5" width="6" height="2.5" rx="0.75" />
                    <path
                      d="M5 3.75H3.75A1.25 1.25 0 0 0 2.5 5v8.25A1.25 1.25 0 0 0 3.75 14.5h8.5a1.25 1.25 0 0 0 1.25-1.25V5a1.25 1.25 0 0 0-1.25-1.25H11"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                )}
                {briefCopied ? "COPIED" : "COPY BRIEF"}
              </motion.button>
            )}

            {isSyncingEngine ? (
              <span
                role="status"
                className="inline-flex items-center gap-1.5 rounded border border-kairo-caution/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-kairo-caution"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-kairo-caution kairo-heartbeat" />
                SYNCING ENGINE
              </span>
            ) : (
              <motion.button
                type="button"
                onClick={onRefresh}
                disabled={isRefreshing}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className="inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded border border-kairo-border bg-kairo-elevated px-2.5 py-1.5 font-mono text-[10px] font-medium text-kairo-ink-secondary transition-colors hover:border-kairo-border-strong hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:opacity-50 sm:min-h-[28px] sm:px-2 sm:py-1"
                title="Sync live telemetry from Supabase"
              >
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  className={`h-3 w-3 ${isRefreshing ? "animate-spin" : ""}`}
                  aria-hidden="true"
                >
                  <path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.65" strokeLinecap="round" />
                  <path d="M13.5 3.5v2.75H10.75" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
                {isRefreshing ? "SYNCING…" : "SYNC"}
              </motion.button>
            )}
          </div>
        </div>

        {/* Paper Ledger Mini-Readout */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-3.5 py-3 sm:px-4 lg:col-span-4">
          <div className="flex min-w-0 flex-wrap items-center gap-3 sm:gap-4">
            <div>
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
                Paper Equity
              </span>
              <div className="flex items-baseline gap-1.5 font-mono text-sm font-semibold tabular-nums text-kairo-ink">
                <AnimatedNumber
                  value={equity}
                  prefix="$"
                  format={{
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  }}
                  flashOnChange
                />
                <span
                  className={`text-[11px] font-medium ${
                    realizedPnl > 0
                      ? "text-kairo-positive"
                      : realizedPnl < 0
                        ? "text-kairo-negative"
                        : "text-kairo-ink-muted"
                  }`}
                >
                  <AnimatedNumber
                    value={realizedPnl}
                    format={{
                      style: "currency",
                      currency: "USD",
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                      signDisplay: "exceptZero",
                    }}
                    flashOnChange={false}
                  />
                </span>
              </div>
            </div>

            <div className="h-6 w-px bg-kairo-border" aria-hidden="true" />

            <div>
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
                Open / Settle
              </span>
              <span className="font-mono text-xs font-medium tabular-nums text-kairo-ink-secondary">
                <strong className="text-kairo-ink">
                  <AnimatedNumber
                    value={openCount}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </strong>{" "}
                open
                {" / "}
                <span className="text-kairo-positive">
                  <AnimatedNumber
                    value={autoSettlement?.tp_hits ?? 0}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />{" "}
                  TP
                </span>
                {" · "}
                <span className="text-kairo-negative">
                  <AnimatedNumber
                    value={autoSettlement?.sl_hits ?? 0}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />{" "}
                  SL
                </span>
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
                killSwitchActive
                  ? "border-kairo-negative/35 bg-rose-500/10 text-kairo-negative"
                  : "border-kairo-positive/35 bg-emerald-500/5 text-kairo-positive"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  killSwitchActive ? "bg-kairo-negative" : "bg-kairo-positive"
                }`}
              />
              {killSwitchActive ? "KILL HALT" : "RISK OK"}
            </span>
            <Link
              href="/desk"
              className="inline-flex min-h-[36px] items-center px-1.5 font-mono text-[10px] font-medium uppercase tracking-wider text-kairo-info underline-offset-4 transition-colors hover:text-kairo-ink hover:underline sm:min-h-0 sm:px-0"
            >
              Desk
            </Link>
          </div>
        </div>
      </div>
    </section>
  );
}

function RegimePill({
  label,
  regime,
  detail,
}: {
  label: string;
  regime: "BULL" | "BEAR" | null;
  detail?: string;
}) {
  const tone =
    regime === "BULL"
      ? "border-kairo-positive/35 bg-emerald-500/10 text-kairo-positive"
      : regime === "BEAR"
        ? "border-kairo-negative/35 bg-rose-500/10 text-kairo-negative"
        : "border-kairo-border bg-kairo-elevated text-kairo-ink-muted";

  const dotTone =
    regime === "BULL"
      ? "bg-kairo-positive"
      : regime === "BEAR"
        ? "bg-kairo-negative"
        : "bg-kairo-ink-muted";

  return (
    <span
      title={detail ?? `${label}: ${regime ?? "STANDBY"}`}
      className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums ${tone}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dotTone}`} />
      <span>{label}:</span>
      <span>{regime ?? "---"}</span>
    </span>
  );
}
