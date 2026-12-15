"use client";

import { useEffect, useRef } from "react";
import { motion } from "motion/react";
import { useTerminalAudio } from "@/components/audio";
import {
  AnimatedNumber,
  SNAPPY_SPRING,
  TERMINAL_SPRING,
} from "@/components/motion";
import type { ReplaySpeedMs } from "@/hooks/usePatrolReplay";
import type {
  AgentId,
  AgentState,
  AgentTelemetryEvent,
  Market,
  ReplaySource,
} from "@/lib/types";

interface ReplayControlStripProps {
  selectedMarket: Market;
  source: ReplaySource | null;
  isLoading: boolean;
  isPlaying: boolean;
  currentStepIndex: number;
  totalSteps: number;
  speedMs: ReplaySpeedMs;
  activeEvent: AgentTelemetryEvent | null;
  onSwitchMarket: (market: Market) => void;
  onTogglePlay: () => void;
  onStepPrev: () => void;
  onStepNext: () => void;
  onReset: () => void;
  onSetSpeed: (ms: ReplaySpeedMs) => void;
  onExit: () => void;
}

const AGENT_LABELS: Record<AgentId, string> = {
  scout: "Scout",
  gatekeeper: "Gatekeeper",
  strategist: "Strategist",
  gap_sentinel: "Gap Sentinel",
  ml_oracle: "ML Oracle",
  catalyst: "Catalyst",
  investment_committee: "Committee",
  risk_coach: "Risk & Coach",
};

function eventStateTone(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "border-cyan-500/35 bg-cyan-500/10 text-[#06B6D4]";
    case "PASS":
      return "border-emerald-500/35 bg-emerald-500/10 text-[#10B981]";
    case "ALERT":
      return "border-amber-500/35 bg-amber-500/10 text-[#F59E0B]";
    case "REJECT":
    case "ERROR":
      return "border-rose-500/35 bg-rose-500/10 text-[#F43F5E]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#A1A1AA]";
  }
}

function sourceLabel(source: ReplaySource | null): string {
  if (source === "database") return "DB TRACE";
  if (source === "deterministic_replay") return "SIMULATED PATROL";
  if (source === "local_fallback") return "OFFLINE SIM";
  return "LOADING";
}

export function ReplayControlStrip({
  selectedMarket,
  source,
  isLoading,
  isPlaying,
  currentStepIndex,
  totalSteps,
  speedMs,
  activeEvent,
  onSwitchMarket,
  onTogglePlay,
  onStepPrev,
  onStepNext,
  onReset,
  onSetSpeed,
  onExit,
}: ReplayControlStripProps) {
  const { playClick, playStep } = useTerminalAudio();
  const prevStepRef = useRef<number>(currentStepIndex);

  useEffect(() => {
    if (prevStepRef.current !== currentStepIndex && currentStepIndex >= 0) {
      playStep();
    }
    prevStepRef.current = currentStepIndex;
  }, [currentStepIndex, playStep]);

  const displayStep = totalSteps > 0 && currentStepIndex >= 0 ? currentStepIndex + 1 : 0;
  const progressPct =
    totalSteps > 0 && currentStepIndex >= 0
      ? Math.min(100, ((currentStepIndex + 1) / totalSteps) * 100)
      : 0;

  return (
    <section
      aria-label="Patrol Replay Controls"
      className="overflow-hidden rounded-lg border border-amber-500/35 bg-[#0B1221]/78 backdrop-blur-md"
    >
      {/* Top Transport Row */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        {/* Left: Mode Badge + Market Switch */}
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-[#F59E0B]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#F59E0B] kairo-heartbeat" />
            REPLAY MODE
          </span>

          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider text-[#A1A1AA]">
            {sourceLabel(source)}
          </span>

          <div
            role="group"
            aria-label="Replay market selection"
            className="inline-flex overflow-hidden rounded border border-[#27272A] bg-[#09090B] font-mono text-[11px]"
          >
            {(["US", "CRYPTO"] as const).map((mkt) => {
              const active = selectedMarket === mkt;
              return (
                <button
                  key={mkt}
                  type="button"
                  onClick={() => {
                    playClick();
                    onSwitchMarket(mkt);
                  }}
                  className={`relative px-2.5 py-1 font-semibold transition-colors ${
                    active
                      ? "text-[#06B6D4]"
                      : "text-[#71717A] hover:text-[#FAFAFA]"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="replay-market-pill"
                      transition={SNAPPY_SPRING}
                      className="absolute inset-0 bg-[#18181B]"
                      aria-hidden="true"
                    />
                  )}
                  <span className="relative z-10">{mkt}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Center: Playback Transport Controls */}
        <div className="flex flex-wrap items-center gap-1.5">
          <motion.button
            type="button"
            onClick={() => {
              playClick();
              onReset();
            }}
            disabled={isLoading || totalSteps === 0}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            aria-label="Reset replay to step 1"
            title="Reset"
            className="inline-flex h-8 w-8 items-center justify-center rounded border border-[#27272A] bg-[#18181B] text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:opacity-40"
          >
            <svg
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <path d="M3.5 8a4.5 4.5 0 1 0 1.25-3.12" strokeLinecap="round" />
              <path d="M3.5 3.25V6h2.75" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </motion.button>

          <motion.button
            type="button"
            onClick={() => {
              playClick();
              onStepPrev();
            }}
            disabled={isLoading || currentStepIndex <= 0}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            aria-label="Previous replay step"
            title="Previous Step"
            className="inline-flex h-8 w-8 items-center justify-center rounded border border-[#27272A] bg-[#18181B] text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:opacity-40"
          >
            <svg
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <path d="M4 3.5v9" strokeLinecap="round" />
              <path d="M12 4L6.5 8L12 12V4Z" strokeLinejoin="round" />
            </svg>
          </motion.button>

          <motion.button
            type="button"
            onClick={() => {
              playClick();
              onTogglePlay();
            }}
            disabled={isLoading || totalSteps === 0}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            aria-label={isPlaying ? "Pause replay" : "Play replay"}
            className="inline-flex h-8 items-center gap-1.5 rounded border border-cyan-500/40 bg-cyan-500/15 px-3 font-mono text-[11px] font-semibold text-[#06B6D4] transition-colors hover:bg-cyan-500/25 disabled:opacity-40"
          >
            {isPlaying ? (
              <>
                <svg
                  viewBox="0 0 16 16"
                  fill="currentColor"
                  className="h-3 w-3"
                  aria-hidden="true"
                >
                  <rect x="3.5" y="3" width="3" height="10" rx="0.5" />
                  <rect x="9.5" y="3" width="3" height="10" rx="0.5" />
                </svg>
                PAUSE
              </>
            ) : (
              <>
                <svg
                  viewBox="0 0 16 16"
                  fill="currentColor"
                  className="h-3 w-3"
                  aria-hidden="true"
                >
                  <polygon points="4,3 13,8 4,13" />
                </svg>
                {currentStepIndex >= totalSteps - 1 && totalSteps > 0
                  ? "REPLAY"
                  : "PLAY"}
              </>
            )}
          </motion.button>

          <motion.button
            type="button"
            onClick={() => {
              playClick();
              onStepNext();
            }}
            disabled={isLoading || currentStepIndex >= totalSteps - 1}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            aria-label="Next replay step"
            title="Next Step"
            className="inline-flex h-8 w-8 items-center justify-center rounded border border-[#27272A] bg-[#18181B] text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA] disabled:opacity-40"
          >
            <svg
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              className="h-3.5 w-3.5"
              aria-hidden="true"
            >
              <path d="M12 3.5v9" strokeLinecap="round" />
              <path d="M4 4L9.5 8L4 12V4Z" strokeLinejoin="round" />
            </svg>
          </motion.button>

          <div
            role="group"
            aria-label="Playback speed"
            className="ml-1 inline-flex overflow-hidden rounded border border-[#27272A] bg-[#09090B] font-mono text-[10px]"
          >
            {([1200, 600] as const).map((ms) => {
              const label = ms === 1200 ? "1x" : "2x";
              const active = speedMs === ms;
              return (
                <button
                  key={ms}
                  type="button"
                  onClick={() => {
                    playClick();
                    onSetSpeed(ms);
                  }}
                  className={`relative px-2 py-1.5 font-semibold transition-colors ${
                    active
                      ? "text-[#F59E0B]"
                      : "text-[#71717A] hover:text-[#FAFAFA]"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="replay-speed-pill"
                      transition={SNAPPY_SPRING}
                      className="absolute inset-0 bg-[#18181B]"
                      aria-hidden="true"
                    />
                  )}
                  <span className="relative z-10">{label}</span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Right: Step Counter + Exit */}
        <div className="flex items-center gap-3">
          <span className="font-mono text-xs font-semibold tabular-nums text-[#FAFAFA]">
            Step{" "}
            <AnimatedNumber
              value={displayStep}
              format={{ maximumFractionDigits: 0 }}
              flashOnChange={false}
            />{" "}
            /{" "}
            <AnimatedNumber
              value={totalSteps}
              format={{ maximumFractionDigits: 0 }}
              flashOnChange={false}
            />
          </span>

          <motion.button
            type="button"
            onClick={() => {
              playClick();
              onExit();
            }}
            whileTap={{ scale: 0.97 }}
            transition={SNAPPY_SPRING}
            className="inline-flex items-center gap-1.5 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-1.5 font-mono text-[11px] font-semibold text-[#FAFAFA] transition-colors hover:border-zinc-500 hover:bg-zinc-800"
          >
            <svg
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              className="h-3 w-3"
              aria-hidden="true"
            >
              <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
            </svg>
            Exit to Live
          </motion.button>
        </div>
      </div>

      {/* Progress Bar */}
      <div className="h-1 w-full overflow-hidden bg-[#18181B]" aria-hidden="true">
        <motion.div
          className="h-full w-full origin-left bg-[#06B6D4]"
          initial={false}
          animate={{ scaleX: progressPct / 100 }}
          transition={TERMINAL_SPRING}
        />
      </div>

      {/* Active Event Readout */}
      <div className="flex flex-wrap items-center gap-2.5 border-t border-[#27272A] bg-[#09090B]/70 px-4 py-2 font-mono text-xs">
        {isLoading ? (
          <span className="text-[#A1A1AA]">
            Loading {selectedMarket} patrol telemetry sequence...
          </span>
        ) : activeEvent ? (
          <>
            <span className="font-semibold text-[#06B6D4]">
              {AGENT_LABELS[activeEvent.agent_id]}
            </span>
            <span
              className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${eventStateTone(activeEvent.state)}`}
            >
              {activeEvent.state}
            </span>
            {activeEvent.ticker && (
              <span className="rounded bg-[#18181B] px-1.5 py-0.5 text-[11px] font-semibold text-[#FAFAFA]">
                {activeEvent.ticker}
              </span>
            )}
            <span className="min-w-0 flex-1 truncate text-[#A1A1AA]">
              {activeEvent.summary}
            </span>
          </>
        ) : (
          <span className="text-[#71717A]">
            Press Play or Next to step through the 6-unit funnel.
          </span>
        )}
      </div>
    </section>
  );
}
