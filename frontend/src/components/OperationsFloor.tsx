"use client";

import { AgentEmblem } from "@/components/AgentIcons";
import type {
  AgentId,
  AgentLiveStatus,
  AgentState,
  LatestRunTelemetry,
  Market,
} from "@/lib/types";

interface OperationsFloorProps {
  agents: AgentLiveStatus[];
  latestRun?: LatestRunTelemetry | null;
  selectedAgentId: AgentId | null;
  onSelectAgent: (agent: AgentLiveStatus) => void;
  isReplayMode?: boolean;
  activeAgentId?: AgentId | null;
  onEnterReplay?: (market: Market) => void;
}

const PIPELINE_ORDER: AgentId[] = [
  "scout",
  "gatekeeper",
  "strategist",
  "gap_sentinel",
  "ml_oracle",
  "catalyst",
  "investment_committee",
  "risk_coach",
];

function stateVisuals(state: AgentState): {
  badge: string;
  dot: string;
  borderAccent: string;
  emblemTone: string;
  pulse: boolean;
} {
  switch (state) {
    case "ACTIVE":
      return {
        badge: "border-kairo-info/35 bg-cyan-500/10 text-kairo-info",
        dot: "bg-kairo-info",
        borderAccent: "hover:border-kairo-info/35",
        emblemTone: "text-kairo-info",
        pulse: true,
      };
    case "PASS":
      return {
        badge: "border-kairo-positive/35 bg-emerald-500/10 text-kairo-positive",
        dot: "bg-kairo-positive",
        borderAccent: "hover:border-kairo-positive/35",
        emblemTone: "text-kairo-positive",
        pulse: true,
      };
    case "ALERT":
      return {
        badge: "border-kairo-caution/35 bg-amber-500/10 text-kairo-caution",
        dot: "bg-kairo-caution",
        borderAccent: "hover:border-kairo-caution/35",
        emblemTone: "text-kairo-caution",
        pulse: true,
      };
    case "REJECT":
    case "ERROR":
      return {
        badge: "border-kairo-negative/35 bg-rose-500/10 text-kairo-negative",
        dot: "bg-kairo-negative",
        borderAccent: "hover:border-kairo-negative/35",
        emblemTone: "text-kairo-negative",
        pulse: false,
      };
    case "IDLE":
    default:
      return {
        badge: "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary",
        dot: "bg-kairo-ink-muted",
        borderAccent: "hover:border-kairo-border-strong",
        emblemTone: "text-kairo-ink-secondary",
        pulse: false,
      };
  }
}

function isStageLive(state: AgentState): boolean {
  return state === "ACTIVE" || state === "PASS" || state === "ALERT";
}

function HorizontalConduit({
  active,
  highlighted,
}: {
  active: boolean;
  highlighted?: boolean;
}) {
  const strokeColor = highlighted
    ? "#F59E0B"
    : active
      ? "#06B6D4"
      : "#3F3F46";
  const arrowColor = highlighted
    ? "#F59E0B"
    : active
      ? "#06B6D4"
      : "#52525B";

  return (
    <div
      className="hidden items-center justify-center lg:flex"
      aria-hidden="true"
    >
      <svg viewBox="0 0 40 20" className="h-5 w-10 overflow-visible">
        <line
          x1="0"
          y1="10"
          x2="34"
          y2="10"
          stroke={highlighted ? "#78350F" : "#27272A"}
          strokeWidth={highlighted ? "2.5" : "1.5"}
        />
        <line
          x1="0"
          y1="10"
          x2="34"
          y2="10"
          stroke={strokeColor}
          strokeWidth={highlighted ? "2.25" : "1.5"}
          className="kairo-conduit-flow"
        />
        <polyline
          points="30,6 35,10 30,14"
          fill="none"
          stroke={arrowColor}
          strokeWidth={highlighted ? "2" : "1.5"}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
}

function RowBridgeConduit({
  active,
  highlighted,
}: {
  active: boolean;
  highlighted?: boolean;
}) {
  const strokeColor = highlighted
    ? "#F59E0B"
    : active
      ? "#10B981"
      : "#3F3F46";

  return (
    <div className="hidden lg:block" aria-hidden="true">
      <svg
        viewBox="0 0 1200 36"
        preserveAspectRatio="none"
        className="h-9 w-full"
      >
        {/* Base bus track from Row 1 Col 3 (right) to Row 2 Col 1 (left) */}
        <path
          d="M 1015 0 L 1015 18 L 185 18 L 185 36"
          fill="none"
          stroke={highlighted ? "#78350F" : "#27272A"}
          strokeWidth={highlighted ? "2.5" : "1.5"}
        />
        <path
          d="M 1015 0 L 1015 18 L 185 18 L 185 36"
          fill="none"
          stroke={strokeColor}
          strokeWidth={highlighted ? "2.25" : "1.5"}
          className="kairo-conduit-flow"
        />
        <circle
          cx="1015"
          cy="18"
          r={highlighted ? "4" : "3"}
          fill={highlighted ? "#F59E0B" : active ? "#10B981" : "#52525B"}
        />
        <circle
          cx="185"
          cy="18"
          r={highlighted ? "4" : "3"}
          fill={highlighted ? "#F59E0B" : active ? "#10B981" : "#52525B"}
        />
      </svg>
    </div>
  );
}

export function OperationsFloor({
  agents,
  latestRun,
  selectedAgentId,
  onSelectAgent,
  isReplayMode = false,
  activeAgentId = null,
  onEnterReplay,
}: OperationsFloorProps) {
  const byId = new Map(agents.map((a) => [a.agent_id, a]));
  const orderedAgents = PIPELINE_ORDER.map((id) => byId.get(id)).filter(
    (a): a is AgentLiveStatus => Boolean(a)
  );

  const rowOne = orderedAgents.slice(0, 3);
  const rowTwo = orderedAgents.slice(3, 6);

  const activeShiftCount = orderedAgents.filter(
    (a) => a.state !== "IDLE" && a.state !== "ERROR"
  ).length;

  const rowBridgeActive =
    rowOne[2] != null && isStageLive(rowOne[2].state);
  const rowBridgeHighlighted =
    isReplayMode && activeAgentId === "gap_sentinel";

  return (
    <section
      aria-label="24/7 Autonomous Operations Floor"
      className={`rounded-lg border bg-[#0B1221]/72 backdrop-blur-md transition-colors ${
        isReplayMode ? "border-kairo-caution/35" : "border-slate-400/15"
      }`}
    >
      {/* Floor Header */}
      <div className="flex flex-col gap-3 border-b border-kairo-border px-5 py-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            {isReplayMode ? (
              <span className="inline-flex items-center gap-1.5 rounded border border-kairo-caution/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-caution">
                <span className="h-1.5 w-1.5 rounded-full bg-kairo-caution kairo-heartbeat" />
                STEP-BY-STEP REPLAY
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded border border-kairo-positive/35 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-positive">
                <span className="h-1.5 w-1.5 rounded-full bg-kairo-positive kairo-heartbeat" />
                24/7 ON SHIFT
              </span>
            )}
            <span className="font-mono text-[11px] uppercase tracking-[0.12em] text-kairo-ink-muted">
              You sleep, they never do.
            </span>
          </div>
          <h1 className="mt-1.5 text-xl font-semibold tracking-tight text-kairo-ink">
            Autonomous Operations Floor
          </h1>
          <p className="mt-0.5 text-xs text-kairo-ink-secondary">
            6+2 Autonomous Pipeline (7 active units + 1 standby). Select any
            station to open its Glass-Box formula and live metric telemetry.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] tabular-nums">
          <div>
            <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
              Units Reporting
            </span>
            <span className="font-semibold text-kairo-ink">
              {activeShiftCount} / 8
            </span>
          </div>
          <div className="h-6 w-px bg-kairo-border" aria-hidden="true" />
          <div>
            <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
              {isReplayMode ? "Replay Market" : "Last Patrol"}
            </span>
            <span className="font-semibold text-kairo-ink">
              {latestRun?.market
                ? `${latestRun.market} · ${latestRun.scanned ?? 0} scanned`
                : "Awaiting patrol"}
            </span>
          </div>
          <div className="h-6 w-px bg-kairo-border" aria-hidden="true" />
          <div>
            <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
              Signals Emitted
            </span>
            <span className="font-semibold text-kairo-positive">
              {latestRun?.picks_created ?? 0}
            </span>
          </div>

          {!isReplayMode && onEnterReplay && (
            <>
              <div className="hidden h-6 w-px bg-kairo-border sm:block" aria-hidden="true" />
              <button
                type="button"
                onClick={() => onEnterReplay("US")}
                className="inline-flex items-center gap-1.5 rounded-md border border-kairo-info/35 bg-cyan-500/10 px-3 py-1.5 font-mono text-[11px] font-semibold text-kairo-info transition-colors hover:border-cyan-400/60 hover:bg-cyan-500/20 active:translate-y-px"
              >
                <svg
                  viewBox="0 0 16 16"
                  fill="currentColor"
                  className="h-3 w-3"
                  aria-hidden="true"
                >
                  <polygon points="4,3 13,8 4,13" />
                </svg>
                Patrol Replay
              </button>
            </>
          )}
        </div>
      </div>

      {/* Top-Down 6-Unit Connected Floor */}
      <div className="p-4 sm:p-5">
        {/* Row 1: Scout -> Gatekeeper -> Strategist */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-[1fr_auto_1fr_auto_1fr] lg:items-stretch lg:gap-0">
          {rowOne.map((agent, idx) => {
            const nextAgent = rowOne[idx + 1];
            const conduitHighlighted =
              isReplayMode &&
              nextAgent != null &&
              activeAgentId === nextAgent.agent_id;
            return (
              <div key={agent.agent_id} className="contents">
                <AgentStationCard
                  stageNumber={idx + 1}
                  agent={agent}
                  selected={selectedAgentId === agent.agent_id}
                  firing={isReplayMode && activeAgentId === agent.agent_id}
                  onSelect={() => onSelectAgent(agent)}
                />
                {idx < rowOne.length - 1 && (
                  <HorizontalConduit
                    active={isStageLive(agent.state)}
                    highlighted={conduitHighlighted}
                  />
                )}
              </div>
            );
          })}
        </div>

        {/* Inter-row Signal Bus (Desktop) */}
        <RowBridgeConduit
          active={rowBridgeActive}
          highlighted={rowBridgeHighlighted}
        />

        {/* Row 2: Gap Sentinel -> ML Oracle -> Catalyst */}
        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2 lg:mt-0 lg:grid-cols-[1fr_auto_1fr_auto_1fr] lg:items-stretch lg:gap-0">
          {rowTwo.map((agent, idx) => {
            const nextAgent = rowTwo[idx + 1];
            const conduitHighlighted =
              isReplayMode &&
              nextAgent != null &&
              activeAgentId === nextAgent.agent_id;
            return (
              <div key={agent.agent_id} className="contents">
                <AgentStationCard
                  stageNumber={idx + 4}
                  agent={agent}
                  selected={selectedAgentId === agent.agent_id}
                  firing={isReplayMode && activeAgentId === agent.agent_id}
                  onSelect={() => onSelectAgent(agent)}
                />
                {idx < rowTwo.length - 1 && (
                  <HorizontalConduit
                    active={isStageLive(agent.state)}
                    highlighted={conduitHighlighted}
                  />
                )}
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

function AgentStationCard({
  stageNumber,
  agent,
  selected,
  firing,
  onSelect,
}: {
  stageNumber: number;
  agent: AgentLiveStatus;
  selected: boolean;
  firing: boolean;
  onSelect: () => void;
}) {
  const visual = stateVisuals(agent.state);

  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`group flex w-full flex-col justify-between rounded-lg border bg-kairo-canvas/90 p-4 text-left transition-[border-color,background-color,transform] duration-150 hover:-translate-y-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#06B6D4] active:translate-y-0 ${
        firing
          ? "border-kairo-caution bg-kairo-elevated/90 ring-1 ring-amber-500/40"
          : selected
            ? "border-[#06B6D4] bg-kairo-elevated/70"
            : `border-kairo-border ${visual.borderAccent}`
      }`}
    >
      <div>
        {/* Station Top Row */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-kairo-border bg-kairo-card ${visual.emblemTone}`}
            >
              <AgentEmblem agentId={agent.agent_id} className="h-5 w-5" />
            </span>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="font-mono text-[10px] font-semibold text-kairo-ink-muted">
                  {String(stageNumber).padStart(2, "0")}
                </span>
                <h2 className="truncate text-sm font-semibold text-kairo-ink">
                  {agent.name}
                </h2>
              </div>
              <p className="truncate text-[11px] text-kairo-ink-muted">{agent.role}</p>
            </div>
          </div>

          <span
            className={`inline-flex shrink-0 items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${visual.badge}`}
          >
            <span className="relative flex h-1.5 w-1.5">
              {visual.pulse && (
                <span
                  className={`absolute inline-flex h-full w-full rounded-full ${visual.dot} kairo-heartbeat`}
                />
              )}
              <span
                className={`relative inline-flex h-1.5 w-1.5 rounded-full ${visual.dot}`}
              />
            </span>
            {agent.state}
          </span>
        </div>

        {/* Telemetry Strip: Ticker + Counters */}
        <div className="mt-3.5 flex items-center justify-between gap-2 border-y border-kairo-border/80 py-2 font-mono text-[11px] tabular-nums">
          <div className="flex items-center gap-1.5 min-w-0">
            <span className="text-[10px] uppercase tracking-wider text-kairo-ink-muted">
              Target
            </span>
            <span className="truncate font-semibold text-kairo-ink">
              {agent.last_ticker ?? "STANDBY"}
            </span>
            {agent.last_market && (
              <span className="rounded bg-kairo-elevated px-1 py-0.5 text-[9px] text-kairo-ink-secondary">
                {agent.last_market}
              </span>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-2 text-[10px]">
            <span className="text-kairo-positive" title="Pass count">
              P:{agent.pass_count}
            </span>
            <span className="text-kairo-negative" title="Reject count">
              R:{agent.reject_count}
            </span>
            {agent.alert_count > 0 && (
              <span className="text-kairo-caution" title="Alert count">
                A:{agent.alert_count}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* 1-Line Technical Summary + Glass-Box Cue */}
      <div className="mt-3 flex items-center justify-between gap-2">
        <p className="min-w-0 flex-1 truncate font-mono text-[11px] text-kairo-ink-secondary">
          {agent.last_summary || "Standing by for next scheduled patrol."}
        </p>
        <span className="shrink-0 font-mono text-[10px] font-medium uppercase tracking-wider text-kairo-ink-muted transition-colors group-hover:text-kairo-info">
          Inspect
        </span>
      </div>
    </button>
  );
}
