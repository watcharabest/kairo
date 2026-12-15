"use client";

import { useState } from "react";
import type { BotLog, Market } from "@/lib/types";

export type RealtimeStatus = "connected" | "connecting" | "standby";

interface RawTerminalAccordionProps {
  logs: BotLog[];
  rtStatus: RealtimeStatus;
  engineStatusLabel: string;
  engineStatusColor: string;
  activePicksCount: number;
  scanningKey: string | null;
  onTriggerScan: (market: Market, demoMode: boolean) => void;
  onEnterReplay: (market: Market) => void;
  onRefresh: () => void;
}

function formatTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--:--";
  return date.toLocaleTimeString("en-GB", {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function levelBadgeStyle(level: BotLog["level"]): string {
  if (level === "ERROR") return "text-[#F43F5E]";
  if (level === "WARN") return "text-[#F59E0B]";
  return "text-[#10B981]";
}

export function RawTerminalAccordion({
  logs,
  rtStatus,
  engineStatusLabel,
  engineStatusColor,
  activePicksCount,
  scanningKey,
  onTriggerScan,
  onEnterReplay,
  onRefresh,
}: RawTerminalAccordionProps) {
  const [isExpanded, setIsExpanded] = useState(false);

  const latestLog = logs.length > 0 ? logs[logs.length - 1] : null;

  return (
    <section
      aria-label="Raw System Stream"
      className="overflow-hidden rounded-lg border border-slate-400/15 bg-[#0B1221]/72 backdrop-blur-md"
    >
      {/* Sleek Collapsed/Expandable Header Bar */}
      <button
        type="button"
        onClick={() => setIsExpanded((prev) => !prev)}
        aria-expanded={isExpanded}
        aria-controls="kairo-raw-terminal-body"
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-[#18181B]/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#06B6D4]"
      >
        <div className="flex min-w-0 flex-1 items-center gap-2.5">
          <svg
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="h-3.5 w-3.5 shrink-0 text-[#A1A1AA]"
            aria-hidden="true"
          >
            <polyline points="3,4.5 6.5,8 3,11.5" />
            <line x1="8" y1="11.5" x2="13" y2="11.5" />
          </svg>

          <span className="shrink-0 font-mono text-[11px] font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
            RAW SYSTEM STREAM
          </span>

          <span className="shrink-0 rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-[#A1A1AA]">
            {logs.length}
          </span>

          <span
            className="hidden shrink-0 items-center gap-1.5 font-mono text-[10px] text-[#71717A] sm:inline-flex"
            title={`Supabase Realtime: ${rtStatus}`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                rtStatus === "connected"
                  ? "bg-[#10B981]"
                  : rtStatus === "connecting"
                    ? "bg-[#F59E0B]"
                    : "bg-zinc-600"
              }`}
            />
            <span className="uppercase">{rtStatus}</span>
          </span>

          {/* Latest 1-Line Log Preview */}
          {!isExpanded && (
            <div className="hidden min-w-0 flex-1 items-center gap-2 border-l border-[#27272A] pl-3 font-mono text-[11px] md:flex">
              {latestLog ? (
                <>
                  <span className="shrink-0 tabular-nums text-[#71717A]">
                    {formatTime(latestLog.created_at)}
                  </span>
                  <span
                    className={`shrink-0 font-semibold ${levelBadgeStyle(latestLog.level)}`}
                  >
                    {latestLog.level}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-[#A1A1AA]">
                    {latestLog.message}
                  </span>
                </>
              ) : (
                <span className="truncate text-[#71717A]">
                  Standing by for live Supabase log telemetry.
                </span>
              )}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2 font-mono text-[10px] uppercase tracking-wider text-[#71717A]">
          <span className="hidden sm:inline">
            {isExpanded ? "Collapse" : "Expand"}
          </span>
          <svg
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={`h-3.5 w-3.5 transition-transform duration-150 ${
              isExpanded ? "rotate-180 text-[#FAFAFA]" : "text-[#A1A1AA]"
            }`}
            aria-hidden="true"
          >
            <polyline points="4,6 8,10 12,6" />
          </svg>
        </div>
      </button>

      {/* Expandable Drawer Content */}
      {isExpanded && (
        <div
          id="kairo-raw-terminal-body"
          className="border-t border-[#27272A]"
        >
          {/* Manual Patrol & Stream Controls Toolbar */}
          <div className="flex flex-col gap-3 border-b border-[#27272A] bg-[#09090B]/40 px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono text-[11px] tabular-nums">
              <div>
                <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
                  Engine:{" "}
                </span>
                <span className={`font-semibold ${engineStatusColor}`}>
                  {engineStatusLabel}
                </span>
              </div>
              <div>
                <span className="text-[10px] uppercase tracking-wider text-[#71717A]">
                  Active Picks:{" "}
                </span>
                <span className="font-semibold text-[#FAFAFA]">
                  {activePicksCount}
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={scanningKey !== null}
                onClick={() => onTriggerScan("US", false)}
                className="inline-flex items-center gap-1.5 rounded border border-zinc-200 bg-zinc-100 px-2.5 py-1 font-mono text-[11px] font-semibold text-zinc-950 transition-colors hover:bg-white active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
              >
                {scanningKey === "live-US" ? "Scanning US..." : "Scan Live US"}
              </button>

              <button
                type="button"
                disabled={scanningKey !== null}
                onClick={() => onTriggerScan("CRYPTO", false)}
                className="inline-flex items-center gap-1.5 rounded border border-zinc-700 bg-[#18181B] px-2.5 py-1 font-mono text-[11px] font-semibold text-[#FAFAFA] transition-colors hover:border-zinc-500 active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50"
              >
                {scanningKey === "live-CRYPTO"
                  ? "Scanning Crypto..."
                  : "Scan Live Crypto"}
              </button>

              <button
                type="button"
                onClick={() => onEnterReplay("US")}
                className="inline-flex items-center gap-1 rounded border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] font-medium text-[#06B6D4] transition-colors hover:bg-cyan-500/20 active:translate-y-px"
              >
                Replay US
              </button>

              <button
                type="button"
                onClick={() => onEnterReplay("CRYPTO")}
                className="inline-flex items-center gap-1 rounded border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] font-medium text-[#06B6D4] transition-colors hover:bg-cyan-500/20 active:translate-y-px"
              >
                Replay Crypto
              </button>

              <button
                type="button"
                onClick={onRefresh}
                className="inline-flex items-center gap-1 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-1 font-mono text-[11px] text-[#A1A1AA] transition-colors hover:border-zinc-600 hover:text-[#FAFAFA]"
              >
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  className="h-3 w-3"
                  aria-hidden="true"
                >
                  <path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.65" strokeLinecap="round" />
                  <path
                    d="M13.5 3.5v2.75H10.75"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
                Refresh
              </button>
            </div>
          </div>

          {/* Scrollable Log Output */}
          <div className="max-h-[420px] divide-y divide-[#27272A]/70 overflow-y-auto bg-[#09090B]/70 font-mono text-xs">
            {logs.length === 0 ? (
              <div className="px-4 py-10 text-center text-xs text-[#71717A]">
                No log events yet. Run a live patrol scan or launch Patrol Replay
                above.
              </div>
            ) : (
              logs.map((entry) => (
                <div
                  key={`${entry.id}-${entry.created_at}`}
                  className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-baseline sm:gap-3"
                >
                  <div className="flex shrink-0 items-center gap-2 tabular-nums">
                    <span className="text-[#71717A]">
                      {formatTime(entry.created_at)}
                    </span>
                    <span
                      className={`w-11 font-semibold ${levelBadgeStyle(entry.level)}`}
                    >
                      {entry.level}
                    </span>
                    <span className="rounded bg-[#18181B] px-1.5 py-0.5 text-[10px] text-[#A1A1AA]">
                      {entry.stage}
                    </span>
                  </div>
                  <p className="min-w-0 flex-1 break-words text-[#FAFAFA]">
                    {entry.message}
                  </p>
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </section>
  );
}
