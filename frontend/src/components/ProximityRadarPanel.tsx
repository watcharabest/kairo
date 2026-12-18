"use client";

import Link from "next/link";
import { motion } from "motion/react";
import {
  AnimatedNumber,
  STAGGER_CONTAINER,
  STAGGER_ITEM,
  TERMINAL_SPRING,
} from "@/components/motion";
import { useTerminalAudio } from "@/components/audio";
import { APP_VERSION } from "@/lib/version";
import type {
  ProximityRadarItem,
  ProximityStrategy,
} from "@/lib/proximityRadar";

interface ProximityRadarPanelProps {
  items: ProximityRadarItem[];
}

function strategyChipClass(strategy: ProximityStrategy): string {
  switch (strategy) {
    case "VOLATILITY_SQUEEZE":
      return "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F59E0B]";
    case "EMA_PULLBACK_SHORT":
      return "border-[#F43F5E]/35 bg-[#F43F5E]/10 text-[#F43F5E]";
    case "EMA_PULLBACK":
      return "border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#A1A1AA]";
  }
}

function formatStrategyChip(strategy: ProximityStrategy): string {
  switch (strategy) {
    case "EMA_PULLBACK":
      return "PULLBACK";
    case "EMA_PULLBACK_SHORT":
      return "BEAR PULLBACK";
    case "VOLATILITY_SQUEEZE":
      return "SQUEEZE";
    default:
      return "RULE";
  }
}

function priceFormat(price: number): {
  minimumFractionDigits: number;
  maximumFractionDigits: number;
} {
  if (price >= 1000) {
    return { minimumFractionDigits: 2, maximumFractionDigits: 2 };
  }
  if (price >= 1) {
    return { minimumFractionDigits: 2, maximumFractionDigits: 2 };
  }
  return { minimumFractionDigits: 4, maximumFractionDigits: 4 };
}

function formatZonePrice(price: number): string {
  if (!Number.isFinite(price)) return "--";
  if (price >= 1) return price.toFixed(2);
  return price.toFixed(4);
}

function statusColorClass(status: ProximityRadarItem["status"]): string {
  if (status === "AT_ZONE") return "text-[#10B981]";
  if (status === "APPROACHING") return "text-[#38BDF8]";
  return "text-[#A1A1AA]";
}

function barColorClass(status: ProximityRadarItem["status"]): string {
  if (status === "AT_ZONE") return "bg-[#10B981]";
  if (status === "APPROACHING") return "bg-[#38BDF8]";
  return "bg-[#52525B]";
}

const STANDBY_SLOTS = [1, 2, 3, 4, 5] as const;

export function ProximityRadarPanel({ items }: ProximityRadarPanelProps) {
  const { playClick } = useTerminalAudio();
  const hasItems = items.length > 0;

  return (
    <section
      aria-label="Proximity Radar"
      data-testid="proximity-radar-panel"
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
    >
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-3.5 py-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2 w-2 items-center justify-center">
            {hasItems ? (
              <motion.span
                aria-hidden="true"
                className="h-2 w-2 rounded-full bg-[#10B981]"
                animate={{ opacity: [0.5, 1, 0.5], scale: [0.9, 1.15, 0.9] }}
                transition={{
                  duration: 2.2,
                  repeat: Infinity,
                  ease: "easeInOut",
                }}
              />
            ) : (
              <span
                aria-hidden="true"
                className="h-2 w-2 rounded-full bg-[#52525B]"
              />
            )}
          </span>
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
            PROXIMITY RADAR
          </h2>
        </div>

        <span
          className={
            hasItems
              ? "rounded border border-[#10B981]/40 bg-[#10B981]/10 px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-[#10B981]"
              : "rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-[#A1A1AA]"
          }
        >
          {hasItems
            ? `LIVE ENGINE RADAR - TOP ${items.length}/5`
            : "RADAR STANDBY"}
        </span>
      </div>

      {/* Body */}
      {hasItems ? (
        <motion.div
          variants={STAGGER_CONTAINER}
          initial="hidden"
          animate="visible"
          className="divide-y divide-[#27272A]/80"
        >
          {items.map((item, idx) => {
            const rankLabel = `#${String(idx + 1).padStart(2, "0")}`;
            const scaleValue = Math.max(0.04, item.proximityScore / 100);

            return (
              <motion.div
                variants={STAGGER_ITEM}
                key={`${item.market}-${item.symbol}`}
              >
                <Link
                  href={`/picks?symbol=${encodeURIComponent(item.symbol)}`}
                  onClick={() => playClick()}
                  className="group block px-3.5 py-2.5 transition-colors hover:bg-[#18181B]/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#22D3EE] sm:px-4"
                >
                  <div className="flex flex-col gap-2 lg:grid lg:grid-cols-12 lg:items-center lg:gap-3">
                    {/* Col 1: Rank, Symbol, Market, Strategy, Regime */}
                    <div className="flex min-w-0 items-center justify-between gap-2 lg:col-span-6 lg:justify-start">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="shrink-0 whitespace-nowrap font-mono text-[11px] tabular-nums text-[#71717A]">
                          {rankLabel}
                        </span>
                        <span className="shrink-0 whitespace-nowrap font-mono text-xs font-semibold tracking-wide text-[#FAFAFA] group-hover:text-[#38BDF8]">
                          {item.symbol}
                        </span>
                        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                          <span className="shrink-0 rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#A1A1AA]">
                            {item.market}
                          </span>
                          <span
                            className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] uppercase ${strategyChipClass(item.strategy)}`}
                          >
                            {formatStrategyChip(item.strategy)}
                          </span>
                          <span
                            className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[9px] font-medium uppercase tracking-wider ${
                              item.side === "SHORT"
                                ? "border-[#F43F5E]/35 bg-[#F43F5E]/10 text-[#F43F5E]"
                                : "border-[#10B981]/30 bg-[#10B981]/10 text-[#10B981]"
                            }`}
                          >
                            {item.side}
                          </span>
                          {!item.regimeAligned ? (
                            <span className="shrink-0 rounded border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-1.5 py-0.5 font-mono text-[9px] font-medium uppercase tracking-wider text-[#F59E0B]">
                              REGIME HOLD
                            </span>
                          ) : (
                            item.missReason && (
                              <span className="hidden max-w-[140px] truncate rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider text-[#A1A1AA] sm:inline-block">
                                {item.missReason.replace(/_/g, " ")}
                              </span>
                            )
                          )}
                        </div>
                      </div>
                      <span
                        title={
                          item.regimeAligned
                            ? "Macro Regime Aligned"
                            : "Macro Regime Caution"
                        }
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                          item.regimeAligned ? "bg-[#10B981]" : "bg-[#F59E0B]"
                        }`}
                      />
                    </div>

                    {/* Col 2: Live Price & Entry Zone */}
                    <div className="flex items-center justify-between gap-2 font-mono text-xs tabular-nums lg:col-span-3 lg:justify-start lg:gap-3">
                      <span className="text-[#FAFAFA]">
                        <AnimatedNumber
                          value={item.currentPrice}
                          prefix="$"
                          format={priceFormat(item.currentPrice)}
                        />
                      </span>
                      <span className="truncate text-[11px] text-[#71717A]">
                        ZONE {formatZonePrice(item.entryZoneLow)} -{" "}
                        {formatZonePrice(item.entryZoneHigh)}
                      </span>
                    </div>

                    {/* Col 3: Distance % & Proximity Meter */}
                    <div className="flex items-center gap-3 lg:col-span-3">
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#18181B]">
                        <motion.div
                          className={`h-full w-full origin-left rounded-full ${barColorClass(item.status)}`}
                          initial={false}
                          animate={{ scaleX: scaleValue }}
                          transition={TERMINAL_SPRING}
                        />
                      </div>
                      <span
                        className={`w-24 shrink-0 text-right font-mono text-xs font-semibold tabular-nums ${statusColorClass(item.status)}`}
                      >
                        <AnimatedNumber
                          value={item.distancePct}
                          suffix="%"
                          format={{
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                            signDisplay: "exceptZero",
                          }}
                          flashOnChange
                        />
                        {item.distanceAtr != null && (
                          <span className="block text-[9px] font-normal text-[#71717A]">
                            {item.distanceAtr.toFixed(2)} ATR
                          </span>
                        )}
                      </span>
                    </div>
                  </div>
                </Link>
              </motion.div>
            );
          })}
        </motion.div>
      ) : (
        <div className="divide-y divide-[#27272A]/80">
          <div className="px-3.5 py-3 sm:px-4">
            <p className="font-mono text-xs font-medium tracking-wide text-[#A1A1AA]">
              RADAR STANDBY - 0 QUALIFYING SETUPS NEAR ENTRY ZONE
            </p>
            <p className="mt-1 font-mono text-[11px] text-[#71717A]">
              5-slot telemetry feed armed for Kairo {APP_VERSION} Engine (EMA20/50 Pullback
              + Volatility Squeeze).
            </p>
          </div>
          {STANDBY_SLOTS.map((slot) => (
            <div
              key={slot}
              className="flex items-center gap-3 px-3.5 py-2 sm:px-4"
            >
              <span className="w-14 shrink-0 font-mono text-[10px] tabular-nums text-[#52525B]">
                SLOT 0{slot}
              </span>
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#18181B]" />
              <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
                AWAITING FEED
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
