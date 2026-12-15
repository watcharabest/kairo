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
  const utcHours = now.getUTCHours();
  const nextSlot = (Math.floor(utcHours / 4) + 1) * 4;
  const target = new Date(
    Date.UTC(
      now.getUTCFullYear(),
      now.getUTCMonth(),
      now.getUTCDate(),
      nextSlot >= 24 ? 0 : nextSlot,
      0,
      0,
      0
    )
  );
  if (nextSlot >= 24) {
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
  const cryptoRegime = macroRegime?.crypto ?? null;

  const equity = paperLedger?.current_equity ?? 10000;
  const realizedPnl = paperLedger?.realized_pnl ?? 0;
  const openCount = paperLedger?.open_positions_count ?? 0;
  const killSwitchActive = paperLedger?.kill_switch_active ?? false;
  const autoSettlement = paperLedger?.auto_settlement ?? null;

  return (
    <section
      aria-label="Operations Command Bar"
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]/85 backdrop-blur-md"
    >
      <div className="grid grid-cols-1 divide-y divide-[#27272A] lg:grid-cols-12 lg:divide-x lg:divide-y-0">
        {/* Shift Clock & Next Patrol Countdown */}
        <div className="flex items-center justify-between gap-3 px-3.5 py-3 sm:px-4 lg:col-span-3">
          <div className="flex min-w-0 items-center gap-3 sm:gap-4">
            <div className="min-w-0">
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
                UTC Shift
              </span>
              <span className="font-mono text-xs font-semibold tabular-nums text-[#FAFAFA] sm:text-sm">
                {utcClock}
              </span>
            </div>
            <div className="h-6 w-px shrink-0 bg-[#27272A]" aria-hidden="true" />
            <div className="min-w-0">
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
                BKK +07
              </span>
              <span className="font-mono text-xs font-semibold tabular-nums text-[#A1A1AA] sm:text-sm">
                {bkkClock}
              </span>
            </div>
          </div>

          <div className="shrink-0 text-right">
            <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
              Next 4H Patrol
            </span>
            <span className="inline-flex items-center gap-1.5 font-mono text-xs font-semibold tabular-nums text-[#22D3EE] sm:text-sm">
              <span className="h-1.5 w-1.5 rounded-full bg-[#22D3EE]" />
              T-{countdownText}
            </span>
          </div>
        </div>

        {/* Macro Regime Status Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-3.5 py-3 sm:px-4 lg:col-span-5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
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

            <RegimePill
              label="CRYPTO BTC"
              regime={cryptoRegime?.regime ?? null}
              detail={
                cryptoRegime?.ema30 != null && cryptoRegime?.ema90 != null
                  ? `EMA30 ${cryptoRegime.ema30.toFixed(0)} / EMA90 ${cryptoRegime.ema90.toFixed(0)}`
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
                className={`inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded border px-2.5 py-1.5 font-mono text-[10px] font-medium uppercase tracking-wider transition-colors sm:min-h-[28px] sm:px-2 sm:py-1 ${
                  briefCopied
                    ? "border-emerald-500/40 bg-emerald-950/35 text-[#10B981]"
                    : "border-[#27272A] bg-[#18181B] text-[#A1A1AA] hover:border-zinc-600 hover:text-[#FAFAFA]"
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
                className="inline-flex items-center gap-1.5 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-[#F59E0B]"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-[#F59E0B] kairo-heartbeat" />
                SYNCING ENGINE
              </span>
            ) : (
              <motion.button
                type="button"
                onClick={onRefresh}
                disabled={isRefreshing}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className="inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 whitespace-nowrap rounded border border-[#27272A] bg-[#18181B] px-2.5 py-1.5 font-mono text-[10px] font-medium text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:opacity-50 sm:min-h-[28px] sm:px-2 sm:py-1"
                title="Sync live telemetry from backend"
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
                {isRefreshing ? "SYNCING" : "SYNC"}
              </motion.button>
            )}
          </div>
        </div>

        {/* Paper Ledger Mini-Readout */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-3.5 py-3 sm:px-4 lg:col-span-4">
          <div className="flex min-w-0 flex-wrap items-center gap-3 sm:gap-4">
            <div>
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
                Paper Equity
              </span>
              <div className="flex items-baseline gap-1.5 font-mono text-sm font-semibold tabular-nums text-[#FAFAFA]">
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
                      ? "text-[#10B981]"
                      : realizedPnl < 0
                        ? "text-[#F43F5E]"
                        : "text-[#71717A]"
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

            <div className="h-6 w-px bg-[#27272A]" aria-hidden="true" />

            <div>
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
                Open / Settle
              </span>
              <span className="font-mono text-xs font-medium tabular-nums text-[#A1A1AA]">
                <strong className="text-[#FAFAFA]">
                  <AnimatedNumber
                    value={openCount}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </strong>{" "}
                open
                {" / "}
                <span className="text-[#10B981]">
                  <AnimatedNumber
                    value={autoSettlement?.tp_hits ?? 0}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />{" "}
                  TP
                </span>
                {" · "}
                <span className="text-[#F43F5E]">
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
                  ? "border-rose-500/40 bg-rose-500/10 text-[#F43F5E]"
                  : "border-emerald-500/25 bg-emerald-500/5 text-[#10B981]"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  killSwitchActive ? "bg-[#F43F5E]" : "bg-[#10B981]"
                }`}
              />
              {killSwitchActive ? "KILL HALT" : "RISK OK"}
            </span>
            <Link
              href="/picks"
              className="inline-flex min-h-[36px] items-center px-1.5 font-mono text-[10px] font-medium uppercase tracking-wider text-[#A1A1AA] underline-offset-4 transition-colors hover:text-[#FAFAFA] hover:underline sm:min-h-0 sm:px-0"
            >
              Picks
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
      ? "border-emerald-500/30 bg-emerald-500/10 text-[#10B981]"
      : regime === "BEAR"
        ? "border-rose-500/30 bg-rose-500/10 text-[#F43F5E]"
        : "border-[#27272A] bg-[#18181B] text-[#71717A]";

  const dotTone =
    regime === "BULL"
      ? "bg-[#10B981]"
      : regime === "BEAR"
        ? "bg-[#F43F5E]"
        : "bg-zinc-600";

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
