"use client";

import { useEffect, useState } from "react";
import {
  AnimatePresence,
  motion,
  useDragControls,
  type PanInfo,
} from "motion/react";
import { AgentEmblem } from "@/components/AgentIcons";
import {
  SNAPPY_SPRING,
} from "@/components/motion";
import { ShapDriversChart } from "@/components/ShapDriversChart";
import { InvestmentCommitteePanel } from "@/components/InvestmentCommitteePanel";
import { ChiefRiskCoachPanel } from "@/components/ChiefRiskCoachPanel";
import { computePositionGuardMetrics } from "@/components/warroom/floorState";
import {
  DEFAULT_AGENT_PERSONAS,
  moodToneClass,
  scoreReflection,
  type AgentPersonaRow,
  type AgentReflectionRow,
  type HaaSleeveSnapshotRow,
  type OfficeChatMessage,
  type OfficeChatResponse,
  type OfficeRoundtableRow,
} from "@/lib/livingMinds";
import type { ProximityRadarItem } from "@/lib/proximityRadar";
import type {
  AgentLiveStatus,
  AgentMemoryRow,
  AgentState,
  FeatureContribution,
  InvestmentCommitteeResult,
  MacroRegimeTelemetry,
  ScanFunnelTelemetry,
} from "@/lib/types";
import type { USDeskPositionRow, USDeskScanRow } from "@/lib/usDeskMath";

interface AgentInspectorDrawerProps {
  agent: AgentLiveStatus | null;
  stageNumber: number | null;
  macroRegime?: MacroRegimeTelemetry | null;
  usDeskScan?: USDeskScanRow | null;
  openDeskPosition?: USDeskPositionRow | null;
  livePricesBySymbol?: Record<string, number>;
  memoryRows?: AgentMemoryRow[];
  funnel?: ScanFunnelTelemetry | null;
  radarItems?: ProximityRadarItem[];
  persona?: AgentPersonaRow | null;
  reflections?: AgentReflectionRow[];
  latestThought?: OfficeRoundtableRow | null;
  haaSnapshot?: HaaSleeveSnapshotRow | null;
  cashRadarSymbols?: string[];
  onClose: () => void;
}

function stateBadgeTone(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "border-kairo-info/35 bg-cyan-500/10 text-kairo-info";
    case "PASS":
      return "border-kairo-positive/35 bg-emerald-500/10 text-kairo-positive";
    case "ALERT":
      return "border-kairo-caution/35 bg-amber-500/10 text-kairo-caution";
    case "REJECT":
    case "ERROR":
      return "border-kairo-negative/35 bg-rose-500/10 text-kairo-negative";
    default:
      return "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary";
  }
}

function formatTimestamp(iso: string | null): string {
  if (!iso) return "No activity recorded yet";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const utc = new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(d);
  return `${utc} UTC`;
}

function formatMetricKey(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function parseFeatureContributions(raw: unknown): FeatureContribution[] {
  if (!Array.isArray(raw)) return [];
  const out: FeatureContribution[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const feature = typeof rec.feature === "string" ? rec.feature : "";
    const value = Number(rec.value);
    const contribution = Number(rec.contribution);
    if (feature && Number.isFinite(value) && Number.isFinite(contribution)) {
      out.push({ feature, value, contribution });
    }
  }
  return out;
}

function formatMetricValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return "N/A";
  if (typeof value === "boolean") return value ? "TRUE" : "FALSE";
  if (typeof value === "string") return value;
  if (typeof value === "object") {
    const rec = value as Record<string, unknown>;
    if (
      typeof rec.feature === "string" &&
      typeof rec.contribution === "number" &&
      Number.isFinite(rec.contribution)
    ) {
      const sign = rec.contribution > 0 ? "+" : "";
      return `${sign}${rec.contribution.toFixed(3)} ${rec.feature}`;
    }
    return "N/A";
  }
  if (typeof value !== "number" || !Number.isFinite(value)) return "N/A";

  const lower = key.toLowerCase();
  if (lower.includes("pct") || lower.includes("rate") || lower.includes("prob")) {
    if (Math.abs(value) <= 1.0 && !lower.includes("pct")) {
      return `${(value * 100).toFixed(2)}%`;
    }
    return `${value.toFixed(2)}%`;
  }
  if (Number.isInteger(value)) {
    return value.toLocaleString("en-US");
  }
  if (Math.abs(value) >= 1000) {
    return value.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }
  return value.toFixed(4).replace(/\.?0+$/, "");
}

function formatShiftCount(value: unknown): number {
  const n = Number(value);
  return Number.isFinite(n) ? Math.max(0, Math.trunc(n)) : 0;
}

export function AgentInspectorDrawer({
  agent,
  stageNumber,
  macroRegime = null,
  usDeskScan = null,
  openDeskPosition = null,
  livePricesBySymbol = {},
  memoryRows = [],
  funnel = null,
  radarItems = [],
  persona = null,
  reflections = [],
  latestThought = null,
  haaSnapshot = null,
  cashRadarSymbols = [],
  onClose,
}: AgentInspectorDrawerProps) {
  const [isDesktop, setIsDesktop] = useState(false);
  const [chatInput, setChatInput] = useState("");
  const [chatBusy, setChatBusy] = useState(false);
  const [chatThreads, setChatThreads] = useState<Partial<Record<string, OfficeChatMessage[]>>>({});
  const dragControls = useDragControls();

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 640px)");
    const update = () => setIsDesktop(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!agent) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [agent, onClose]);

  const rawMetrics = agent?.last_metrics ?? {};
  const shapContribs =
    agent?.agent_id === "ml_oracle"
      ? parseFeatureContributions(rawMetrics.feature_contributions)
      : [];
  const rawShapBase = rawMetrics.shap_base_value;
  const shapBaseValue =
    typeof rawShapBase === "number" && Number.isFinite(rawShapBase)
      ? rawShapBase
      : null;
  const metricEntries = Object.entries(rawMetrics).filter(
    ([key]) => key !== "feature_contributions"
  );

  function handleDragEnd(
    _event: MouseEvent | TouchEvent | PointerEvent,
    info: PanInfo
  ) {
    if (isDesktop) {
      if (info.offset.x > 90 || info.velocity.x > 500) {
        onClose();
      }
    } else if (info.offset.y > 90 || info.velocity.y > 500) {
      onClose();
    }
  }

  const displayName =
    agent?.agent_id === "risk_coach" ? "Risk & Coach" : (agent?.name ?? "");

  const resolvedPersona = agent ? (persona ?? DEFAULT_AGENT_PERSONAS[agent.agent_id]) : null;
  const agentReflections = agent
    ? reflections
        .filter((r) => r.agent_id === agent.agent_id)
        .slice()
        .sort((a, b) => scoreReflection(b) - scoreReflection(a))
        .slice(0, 3)
    : [];
  const activeThread = agent ? (chatThreads[agent.agent_id] ?? []) : [];

  async function handleSendChat(e: React.FormEvent) {
    e.preventDefault();
    if (!agent || chatBusy) return;
    const text = chatInput.trim();
    if (!text) return;

    const agentId = agent.agent_id;
    const userMsg: OfficeChatMessage = {
      id: `u-${Date.now()}`,
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    setChatInput("");
    setChatBusy(true);
    setChatThreads((prev) => ({
      ...prev,
      [agentId]: [...(prev[agentId] ?? []), userMsg],
    }));

    try {
      const topRef = agentReflections[0]?.reflection_text ?? null;
      const res = await fetch("/api/office/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          agentId,
          message: text,
          context: {
            deskStatus: usDeskScan?.desk_status ?? "CASH",
            spyClose: usDeskScan?.spy_close ?? macroRegime?.us?.close ?? null,
            spyEma20: usDeskScan?.spy_ema20 ?? null,
            spyEma30: usDeskScan?.spy_ema30 ?? macroRegime?.us?.ema30 ?? null,
            spyEma90: usDeskScan?.spy_ema90 ?? macroRegime?.us?.ema90 ?? null,
            universeCount: usDeskScan?.universe_count ?? funnel?.universe_screened ?? 722,
            radarSymbols: cashRadarSymbols,
            topReflection: topRef,
            latestThought: latestThought?.journal_text ?? null,
          },
        }),
      });
      const data = (await res.json()) as OfficeChatResponse;
      const assistantMsg: OfficeChatMessage = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content: data.reply || "No response received.",
        modelUsed: data.model_used,
        degraded: data.degraded,
        notice: data.notice,
        timestamp: new Date().toISOString(),
      };
      setChatThreads((prev) => ({
        ...prev,
        [agentId]: [...(prev[agentId] ?? []), assistantMsg],
      }));
    } catch {
      const errMsg: OfficeChatMessage = {
        id: `e-${Date.now()}`,
        role: "assistant",
        content: "Offline mode active: unable to reach /api/office/chat right now.",
        modelUsed: "offline_error",
        degraded: true,
        timestamp: new Date().toISOString(),
      };
      setChatThreads((prev) => ({
        ...prev,
        [agentId]: [...(prev[agentId] ?? []), errMsg],
      }));
    } finally {
      setChatBusy(false);
    }
  }

  return (
    <AnimatePresence>
      {agent && (
        <motion.div
          key="agent-inspector-dialog"
          className="fixed inset-0 z-50 flex items-end justify-center sm:items-stretch sm:justify-end"
          role="dialog"
          aria-modal="true"
          aria-label={`${displayName} Glass-Box Inspector`}
        >
          {/* Backdrop */}
          <motion.button
            type="button"
            aria-label="Close inspector"
            onClick={onClose}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
            className="fixed inset-0 backdrop-blur-[2px]"
            style={{ backgroundColor: "var(--kairo-overlay)" }}
          />

          {/* Slide-over / Bottom-sheet Panel */}
          <motion.aside
            drag={isDesktop ? "x" : "y"}
            dragControls={dragControls}
            dragListener={false}
            dragConstraints={isDesktop ? { left: 0 } : { top: 0 }}
            dragElastic={
              isDesktop
                ? { left: 0, right: 0.18 }
                : { top: 0, bottom: 0.18 }
            }
            dragSnapToOrigin
            onDragEnd={handleDragEnd}
            initial={isDesktop ? { x: "100%" } : { y: "100%" }}
            animate={isDesktop ? { x: 0 } : { y: 0 }}
            exit={isDesktop ? { x: "100%" } : { y: "100%" }}
            transition={{ duration: 0.24, ease: [0.32, 0.72, 0, 1] }}
            className="relative z-10 flex max-h-[88dvh] w-full max-w-full flex-col overflow-x-hidden rounded-t-xl border-t border-kairo-border bg-kairo-card/95 backdrop-blur-md sm:h-full sm:max-h-none sm:max-w-lg sm:rounded-none sm:border-t-0 sm:border-l"
          >
            {/* Mobile Drag Handle */}
            <div
              onPointerDown={(e) => dragControls.start(e)}
              className="flex touch-none cursor-grab items-center justify-center pt-2.5 pb-1 active:cursor-grabbing sm:hidden"
              aria-hidden="true"
            >
              <span className="h-1 w-10 rounded-full bg-kairo-border-strong" />
            </div>

            {/* Drawer Header */}
            <div
              onPointerDown={(e) => dragControls.start(e)}
              className="sticky top-0 z-10 flex touch-none cursor-grab items-start justify-between gap-3 border-b border-kairo-border bg-kairo-card px-4 py-4 active:cursor-grabbing sm:px-5"
            >
              <div className="flex min-w-0 flex-1 items-center gap-3">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-kairo-border bg-kairo-canvas text-kairo-info">
                  <AgentEmblem agentId={agent.agent_id} className="h-5 w-5" />
                </span>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {stageNumber !== null && (
                      <span className="font-mono text-[10px] font-semibold text-kairo-ink-muted">
                        STAGE {String(stageNumber).padStart(2, "0")}
                      </span>
                    )}
                    <span
                      className={`inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${stateBadgeTone(agent.state)}`}
                    >
                      {agent.state}
                    </span>
                  </div>
                  <h2 className="mt-0.5 truncate text-base font-semibold text-kairo-ink">
                    {displayName}
                  </h2>
                  <p className="truncate text-xs text-kairo-ink-secondary">{agent.role}</p>
                </div>
              </div>

              <motion.button
                type="button"
                onClick={onClose}
                onPointerDown={(e) => e.stopPropagation()}
                whileTap={{ scale: 0.95 }}
                transition={SNAPPY_SPRING}
                aria-label="Close Glass-Box Inspector"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-kairo-border bg-kairo-elevated text-kairo-ink-secondary transition-colors hover:border-kairo-border-strong hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:h-8 sm:w-8"
              >
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  className="h-3.5 w-3.5"
                  aria-hidden="true"
                >
                  <path d="M4 4l8 8M12 4l-8 8" strokeLinecap="round" />
                </svg>
              </motion.button>
            </div>

        {/* Drawer Body */}
        <div className="flex-1 space-y-5 overflow-y-auto overscroll-contain px-4 pt-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))] sm:px-5">
          {/* Target & Timing Metadata */}
          <div className="grid grid-cols-3 divide-x divide-kairo-border rounded-md border border-kairo-border bg-kairo-canvas">
            <div className="px-3 py-2.5">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-kairo-ink-muted">
                Ticker
              </span>
              <span className="mt-0.5 block font-mono text-xs font-semibold text-kairo-ink">
                {agent.last_ticker ?? "STANDBY"}
              </span>
            </div>
            <div className="px-3 py-2.5">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-kairo-ink-muted">
                Market
              </span>
              <span className="mt-0.5 block font-mono text-xs font-semibold text-kairo-ink">
                {agent.last_market ?? "---"}
              </span>
            </div>
            <div className="px-3 py-2.5">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-kairo-ink-muted">
                Last Active
              </span>
              <span className="mt-0.5 block truncate font-mono text-[11px] tabular-nums text-kairo-ink-secondary">
                {agent.last_active_at
                  ? formatTimestamp(agent.last_active_at).slice(11)
                  : "---"}
              </span>
            </div>
          </div>

          {/* Living Mind Persona, Thought Journal & Mistake Lab Reflections (OB-11) */}
          {resolvedPersona && (
            <div
              data-testid="inspector-living-mind"
              className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border pb-2">
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-gold">
                    Living Mind Profile
                  </p>
                  <p className="mt-0.5 text-xs font-semibold text-kairo-ink">
                    {resolvedPersona.archetype}
                  </p>
                </div>
                <span
                  className={`rounded border px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${moodToneClass(latestThought?.mood ?? resolvedPersona.default_mood)}`}
                >
                  {latestThought?.mood ?? resolvedPersona.default_mood}
                </span>
              </div>
              <p className="mt-2 font-sans text-xs leading-relaxed text-kairo-ink-secondary">
                {resolvedPersona.voice_style}
              </p>
              {haaSnapshot && (
                <p className="mt-1.5 text-[10px] text-kairo-ink-muted tabular-nums">
                  Orthogonal HAA: {haaSnapshot.canary_risk_on ? "RISK-ON" : "FCD 4.50%"} ({haaSnapshot.as_of_date})
                </p>
              )}

              {latestThought && (
                <div className="mt-3 rounded border border-kairo-border bg-kairo-card p-2.5">
                  <div className="flex items-center justify-between gap-2 text-[9px] uppercase tracking-wider text-kairo-ink-muted">
                    <span>Thought Journal · {latestThought.session_date}</span>
                    <span>{latestThought.model_used}</span>
                  </div>
                  <p className="mt-1 font-sans text-xs leading-relaxed text-kairo-ink">
                    {latestThought.journal_text}
                  </p>
                </div>
              )}

              <div className="mt-3">
                <div className="flex items-center justify-between text-[10px] uppercase tracking-wider text-kairo-ink-muted">
                  <span>Reflection Memory (Mistake Lab)</span>
                  <span className="tabular-nums">{agentReflections.length}</span>
                </div>
                {agentReflections.length === 0 ? (
                  <p className="mt-1.5 text-[11px] text-kairo-ink-muted">
                    No reflections synced for this persona yet.
                  </p>
                ) : (
                  <ul className="mt-1.5 space-y-1.5">
                    {agentReflections.map((ref) => (
                      <li
                        key={ref.id}
                        className="rounded border border-kairo-border bg-kairo-card px-2.5 py-2"
                      >
                        <div className="flex items-center justify-between gap-2 text-[9px] tabular-nums">
                          <span className="flex items-center gap-1.5">
                            {ref.symbol && (
                              <span translate="no" className="font-semibold text-kairo-ink">
                                {ref.symbol}
                              </span>
                            )}
                            <span className="rounded border border-kairo-border bg-kairo-elevated px-1 py-0.5 text-kairo-ink-secondary">
                              {ref.mistake_category}
                            </span>
                          </span>
                          <span className="text-kairo-gold">
                            IMP {ref.importance_score}/10
                          </span>
                        </div>
                        <p className="mt-1 font-sans text-[11px] leading-snug text-kairo-ink-secondary">
                          {ref.reflection_text}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}

          {/* Optional On-Demand 1:1 Persona Chat (Flash Lite fallback chain, observer only) */}
          <div
            data-testid="agent-chat-panel"
            className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5"
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-info">
                1:1 Persona Chat
              </h3>
              <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 font-mono text-[9px] text-kairo-ink-muted">
                Flash Lite Only
              </span>
            </div>
            <p className="mt-1 font-mono text-[10px] text-kairo-ink-muted">
              Persona chat only - never alters orders, sizing, stops, or SPY Gate.
            </p>

            <div
              data-testid="agent-chat-messages"
              className="mt-2.5 max-h-48 space-y-2 overflow-y-auto pr-1"
            >
              {activeThread.length === 0 ? (
                <p className="rounded border border-dashed border-kairo-border px-3 py-2 font-mono text-[10px] text-kairo-ink-muted">
                  Ask {displayName} about today&apos;s macro gate, Radar Preview, or Mistake Lab lessons.
                </p>
              ) : (
                activeThread.map((msg) => (
                  <div
                    key={msg.id}
                    className={`rounded-md border px-3 py-2 text-xs leading-relaxed ${
                      msg.role === "user"
                        ? "ml-6 border-kairo-gold/40 bg-kairo-elevated text-kairo-ink"
                        : "mr-4 border-kairo-border bg-kairo-card text-kairo-ink"
                    }`}
                  >
                    <p>{msg.content}</p>
                    {msg.role === "assistant" && (
                      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 font-mono text-[9px] text-kairo-ink-muted">
                        <span>{msg.degraded ? "OFFLINE TEMPLATE" : msg.modelUsed}</span>
                        {msg.notice && <span className="text-kairo-caution">{msg.notice}</span>}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>

            <form onSubmit={handleSendChat} className="mt-2.5 flex items-center gap-2">
              <input
                type="text"
                data-testid="agent-chat-input"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder={`Message ${displayName}...`}
                maxLength={500}
                disabled={chatBusy}
                className="min-h-[36px] flex-1 rounded-md border border-kairo-border bg-kairo-card px-2.5 text-xs text-kairo-ink placeholder:text-kairo-ink-muted focus:border-kairo-gold focus:outline-none focus:ring-1 focus:ring-kairo-gold disabled:opacity-60"
              />
              <button
                type="submit"
                data-testid="agent-chat-send"
                disabled={chatBusy || !chatInput.trim()}
                className="min-h-[36px] shrink-0 rounded-md border border-kairo-gold/60 bg-kairo-elevated px-3 font-mono text-[10px] font-semibold uppercase tracking-wider text-kairo-gold transition-colors hover:bg-kairo-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:opacity-50"
              >
                {chatBusy ? "..." : "Send"}
              </button>
            </form>
          </div>

          {/* Role-Specific Live Domain Panel: 01 Scout */}
          {agent.agent_id === "scout" && (
            <div
              data-testid="inspector-scout-panel"
              className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs"
            >
              <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                01 Scout Funnel &amp; Radar
              </p>
              <div className="mt-2.5 grid grid-cols-4 gap-2 text-center tabular-nums">
                {[
                  { label: "Screened", val: funnel?.universe_screened ?? usDeskScan?.universe_count ?? 0 },
                  { label: "Loaded", val: funnel?.candles_loaded ?? usDeskScan?.eligible_count ?? 0 },
                  { label: "Evaluated", val: funnel?.stage_counts?.strategist_evaluated ?? usDeskScan?.eligible_count ?? 0 },
                  { label: "Qualified", val: funnel?.stage_counts?.strategist_qualified ?? usDeskScan?.candidates_count ?? 0 },
                ].map((item) => (
                  <div key={item.label} className="rounded border border-kairo-border bg-kairo-card px-2 py-2">
                    <span className="block text-[9px] uppercase text-kairo-ink-muted">{item.label}</span>
                    <span className="mt-0.5 block text-sm font-semibold text-kairo-ink">{item.val}</span>
                  </div>
                ))}
              </div>
              {radarItems.length > 0 && (
                <div className="mt-2.5 divide-y divide-kairo-border rounded border border-kairo-border bg-kairo-card">
                  {radarItems.slice(0, 3).map((item) => (
                    <div key={`${item.market}-${item.symbol}`} className="flex items-center justify-between px-2.5 py-1.5 text-[11px] tabular-nums">
                      <span translate="no" className="font-semibold text-kairo-ink">{item.symbol}</span>
                      <span className="text-kairo-ink-secondary">
                        {item.distanceAtr != null
                          ? `${item.distanceAtr.toFixed(2)} ATR`
                          : `${item.distancePct >= 0 ? "+" : ""}${item.distancePct.toFixed(2)}%`}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Role-Specific Live Domain Panel: 02 Gatekeeper SPY 2-Gate */}
          {agent.agent_id === "gatekeeper" && (() => {
            const spyClose = usDeskScan?.spy_close ?? macroRegime?.us?.close ?? null;
            const spyEma20 = usDeskScan?.spy_ema20 ?? null;
            const spyEma30 = usDeskScan?.spy_ema30 ?? macroRegime?.us?.ema30 ?? null;
            const spyEma90 = usDeskScan?.spy_ema90 ?? macroRegime?.us?.ema90 ?? null;
            const g1Pass = spyClose !== null && spyEma20 !== null ? spyClose > spyEma20 : null;
            const g2Pass = spyEma30 !== null && spyEma90 !== null ? spyEma30 > spyEma90 : null;
            const g1DeltaPct = spyClose !== null && spyEma20 !== null && spyEma20 > 0 ? ((spyClose - spyEma20) / spyEma20) * 100 : null;
            const g2DeltaPct = spyEma30 !== null && spyEma90 !== null && spyEma90 > 0 ? ((spyEma30 - spyEma90) / spyEma90) * 100 : null;
            return (
              <div
                data-testid="inspector-gatekeeper-panel"
                className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs"
              >
                <div className="flex items-center justify-between border-b border-kairo-border pb-2">
                  <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                    SPY 2-Gate Macro Breakdown
                  </p>
                  <span
                    className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                      usDeskScan?.desk_status === "ACTIVE" ? "kairo-tone-positive" : "kairo-tone-caution"
                    }`}
                  >
                    {usDeskScan?.desk_status ?? macroRegime?.us?.regime ?? "STANDBY"}
                  </span>
                </div>
                <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2 tabular-nums">
                  <div className="rounded border border-kairo-border bg-kairo-card p-2.5">
                    <div className="flex items-center justify-between text-[10px]">
                      <span className="text-kairo-ink-muted">GATE 1: Close &gt; EMA20</span>
                      <span className={g1Pass ? "font-semibold text-kairo-positive" : "font-semibold text-kairo-caution"}>
                        {g1Pass === null ? "N/A" : g1Pass ? "PASS" : "WAIT"}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-semibold text-kairo-ink">
                      {spyClose !== null ? `$${spyClose.toFixed(2)}` : "--"} vs {spyEma20 !== null ? `$${spyEma20.toFixed(2)}` : "--"}
                    </p>
                    {g1DeltaPct !== null && (
                      <p className="mt-0.5 text-[10px] text-kairo-ink-secondary">
                        Gap: {g1DeltaPct >= 0 ? "+" : ""}{g1DeltaPct.toFixed(2)}%
                      </p>
                    )}
                  </div>
                  <div className="rounded border border-kairo-border bg-kairo-card p-2.5">
                    <div className="flex items-center justify-between text-[10px]">
                      <span className="text-kairo-ink-muted">GATE 2: EMA30 &gt; EMA90</span>
                      <span className={g2Pass ? "font-semibold text-kairo-positive" : "font-semibold text-kairo-negative"}>
                        {g2Pass === null ? "N/A" : g2Pass ? "PASS" : "LOCK"}
                      </span>
                    </div>
                    <p className="mt-1 text-xs font-semibold text-kairo-ink">
                      {spyEma30 !== null ? `$${spyEma30.toFixed(2)}` : "--"} vs {spyEma90 !== null ? `$${spyEma90.toFixed(2)}` : "--"}
                    </p>
                    {g2DeltaPct !== null && (
                      <p className="mt-0.5 text-[10px] text-kairo-ink-secondary">
                        Gap: {g2DeltaPct >= 0 ? "+" : ""}{g2DeltaPct.toFixed(2)}%
                      </p>
                    )}
                  </div>
                </div>
                {usDeskScan && (
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-kairo-ink-secondary tabular-nums">
                    <span>Macro Score: {usDeskScan.macro_regime_score}/18</span>
                    <span>
                      ROC20:{" "}
                      {usDeskScan.spy_roc20 != null ? `${(usDeskScan.spy_roc20 * 100).toFixed(2)}%` : "--"}
                    </span>
                    <span className="text-kairo-ink-muted">{usDeskScan.cash_gate_reason || "—"}</span>
                  </div>
                )}
              </div>
            );
          })()}

          {/* Exact Formula Code Frame */}
          <div>
            <div className="flex items-center justify-between">
              <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                Glass-Box Formula
              </h3>
              <span className="font-mono text-[10px] text-kairo-ink-muted">
                DETERMINISTIC TRACE
              </span>
            </div>
            <pre className="mt-2 overflow-x-auto rounded-md border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs leading-relaxed text-kairo-positive">
              <code>
                {agent.last_formula && agent.last_formula.trim().length > 0
                  ? agent.last_formula
                  : "// Awaiting execution trace from next scheduled patrol."}
              </code>
            </pre>
          </div>

          {/* Key-Value Metrics Grid */}
          <div>
            <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
              Evaluated Metrics
            </h3>
            {metricEntries.length === 0 ? (
              <div className="mt-2 rounded-md border border-kairo-border bg-kairo-canvas px-3.5 py-4 font-mono text-xs text-kairo-ink-muted">
                No numeric metrics emitted in latest cycle.
              </div>
            ) : (
              <dl className="mt-2 grid grid-cols-2 gap-px overflow-hidden rounded-md border border-kairo-border bg-kairo-border">
                {metricEntries.map(([key, val]) => (
                  <div key={key} className="bg-kairo-canvas px-3 py-2.5">
                    <dt className="truncate font-mono text-[10px] uppercase tracking-wider text-kairo-ink-muted">
                      {formatMetricKey(key)}
                    </dt>
                    <dd className="mt-0.5 font-mono text-xs font-semibold tabular-nums text-kairo-ink">
                      {formatMetricValue(key, val)}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </div>

          {/* LightGBM Native SHAP Drivers (ML Oracle) */}
          {agent.agent_id === "ml_oracle" && shapContribs.length > 0 && (
            <div>
              <h3 className="mb-2 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                SHAP Feature Attribution
              </h3>
              <ShapDriversChart
                contributions={shapContribs}
                baseValue={shapBaseValue}
              />
            </div>
          )}

          {/* Agent #07 Investment Committee Glass-Box Panel */}
          {agent.agent_id === "investment_committee" && (() => {
            const verdictRaw = String(rawMetrics.verdict ?? "APPROVE");
            const verdict: InvestmentCommitteeResult["verdict"] =
              verdictRaw === "REJECT" || verdictRaw === "REDUCE_SIZE"
                ? verdictRaw
                : "APPROVE";
            const sizeMult =
              typeof rawMetrics.size_multiplier === "number"
                ? rawMetrics.size_multiplier
                : verdict === "REJECT"
                  ? 0
                  : verdict === "REDUCE_SIZE"
                    ? 0.5
                    : 1.0;
            const committeeData: InvestmentCommitteeResult = {
              symbol: agent.last_ticker ?? "WATCH",
              verdict,
              size_multiplier: sizeMult,
              degraded: Boolean(rawMetrics.degraded),
              degraded_reason:
                typeof rawMetrics.degraded_reason === "string"
                  ? rawMetrics.degraded_reason
                  : null,
              judge_verdict:
                typeof rawMetrics.confidence === "number"
                  ? {
                      verdict,
                      size_multiplier: sizeMult,
                      confidence: rawMetrics.confidence,
                      key_deciding_factor:
                        agent.last_formula || "verdict in (APPROVE, REDUCE_SIZE)",
                      rationale:
                        agent.last_summary ||
                        "Standing by for next Investment Committee evaluation.",
                      dissent_note: "See Conviction Desk for full candidate breakdown.",
                    }
                  : null,
              telemetry: {
                bull_model:
                  typeof rawMetrics.bull_model === "string" ? rawMetrics.bull_model : undefined,
                judge_model:
                  typeof rawMetrics.judge_model === "string" ? rawMetrics.judge_model : undefined,
              },
            };
            return (
              <div className="space-y-3">
                <InvestmentCommitteePanel committee={committeeData} />
                <div
                  data-testid="inspector-committee-memory"
                  className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs"
                >
                  <div className="flex items-center justify-between border-b border-kairo-border pb-2">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                      Recent Agent Memory Lessons
                    </p>
                    <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 text-[9px] tabular-nums text-kairo-ink-secondary">
                      {memoryRows.length} TOTAL
                    </span>
                  </div>
                  {memoryRows.length === 0 ? (
                    <p className="mt-2 text-[11px] text-kairo-ink-muted">
                      No closed-trade lessons recorded in kairo_agent_memory yet.
                    </p>
                  ) : (
                    <ul className="mt-2 divide-y divide-kairo-border">
                      {memoryRows.slice(0, 5).map((row) => (
                        <li key={row.id} className="space-y-1 py-2">
                          <div className="flex items-center justify-between gap-2 text-[10px] tabular-nums">
                            <span className="flex items-center gap-1.5">
                              <span translate="no" className="font-semibold text-kairo-ink">{row.symbol}</span>
                              <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 text-[9px] uppercase text-kairo-ink-secondary">
                                {row.mistake_category}
                              </span>
                            </span>
                            {typeof row.pnl_r === "number" && (
                              <span className={row.pnl_r >= 0 ? "font-semibold text-kairo-positive" : "font-semibold text-kairo-negative"}>
                                {row.pnl_r >= 0 ? "+" : ""}{row.pnl_r.toFixed(2)}R
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] leading-relaxed text-kairo-ink-secondary">
                            {row.lesson_summary}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            );
          })()}

          {/* Agent #08 Chief Risk & Order Glass-Box Panel */}
          {agent.agent_id === "risk_coach" && (() => {
            const guard = computePositionGuardMetrics(openDeskPosition, livePricesBySymbol);
            const mergedMetrics = {
              ...rawMetrics,
              recent_memory_lessons:
                Array.isArray(rawMetrics.recent_memory_lessons) && rawMetrics.recent_memory_lessons.length > 0
                  ? rawMetrics.recent_memory_lessons
                  : memoryRows.slice(0, 4).map((m) => `${m.symbol}: ${m.lesson_summary}`),
            };
            return (
              <div className="space-y-3">
                <div
                  data-testid="inspector-risk-guard"
                  className="rounded-lg border border-kairo-border bg-kairo-canvas p-3.5 font-mono text-xs"
                >
                  <div className="flex items-center justify-between border-b border-kairo-border pb-2">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
                      1-Slot Conviction Desk Guard
                    </p>
                    <span className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${guard ? "kairo-tone-positive" : "kairo-gold-pill"}`}>
                      {guard ? `GUARDING ${guard.symbol}` : "1-SLOT FLAT"}
                    </span>
                  </div>
                  {guard ? (
                    <div className="mt-2.5 space-y-2 tabular-nums">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="text-kairo-ink-secondary">
                          Entry ${guard.entryPrice.toFixed(2)} / Live ${guard.livePrice.toFixed(2)}
                        </span>
                        <span className={guard.pnlPct >= 0 ? "font-semibold text-kairo-positive" : "font-semibold text-kairo-negative"}>
                          {guard.pnlPct >= 0 ? "+" : ""}{guard.pnlPct.toFixed(2)}%
                          {guard.unrealizedR != null ? ` (${guard.unrealizedR >= 0 ? "+" : ""}${guard.unrealizedR.toFixed(2)}R)` : ""}
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-kairo-elevated">
                        <div
                          className={`h-full transition-transform duration-200 origin-left ${
                            guard.healthTone === "positive"
                              ? "bg-kairo-positive"
                              : guard.healthTone === "negative"
                                ? "bg-kairo-negative"
                                : "bg-kairo-caution"
                          }`}
                          style={{ transform: `scaleX(${Math.max(0.04, guard.progress01)})` }}
                        />
                      </div>
                      <div className="flex items-center justify-between text-[10px] text-kairo-ink-muted">
                        <span>SL ${guard.stopLoss.toFixed(2)}</span>
                        <span>Day {guard.daysHeld}/{guard.maxDays} td</span>
                        <span>TP ${guard.targetPrice.toFixed(2)}</span>
                      </div>
                    </div>
                  ) : (
                    <p className="mt-2 text-[11px] text-kairo-ink-secondary">
                      1-Slot Flat · $184 USD FCD Cap · 6% Max Risk · -2.0 ATR SL / +5.0 ATR TP.
                    </p>
                  )}
                </div>
                <ChiefRiskCoachPanel
                  metrics={mergedMetrics}
                  summary={agent.last_summary}
                />
              </div>
            );
          })()}

          {/* Technical Summary */}
          <div>
            <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
              Decision Summary
            </h3>
            <p className="mt-2 rounded-md border border-kairo-border bg-kairo-canvas px-3.5 py-3 font-mono text-xs leading-relaxed text-kairo-ink">
              {agent.last_summary || "Standing by for next scheduled patrol."}
            </p>
            <p className="mt-1.5 font-mono text-[10px] tabular-nums text-kairo-ink-muted">
              Timestamp: {formatTimestamp(agent.last_active_at)}
            </p>
          </div>

          {/* Shift Counters */}
          <div>
            <h3 className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-kairo-ink-muted">
              Shift Counters
            </h3>
            <div className="mt-2 grid grid-cols-4 divide-x divide-kairo-border rounded-md border border-kairo-border bg-kairo-canvas text-center font-mono tabular-nums">
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">PASS</span>
                <span
                  data-testid="shift-counter-pass"
                  className="mt-0.5 block text-sm font-semibold tabular-nums text-kairo-positive"
                >
                  {formatShiftCount(agent.pass_count)}
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">REJECT</span>
                <span
                  data-testid="shift-counter-reject"
                  className="mt-0.5 block text-sm font-semibold tabular-nums text-kairo-negative"
                >
                  {formatShiftCount(agent.reject_count)}
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">ALERT</span>
                <span
                  data-testid="shift-counter-alert"
                  className="mt-0.5 block text-sm font-semibold tabular-nums text-kairo-caution"
                >
                  {formatShiftCount(agent.alert_count)}
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">ERROR</span>
                <span
                  data-testid="shift-counter-error"
                  className="mt-0.5 block text-sm font-semibold tabular-nums text-kairo-ink-secondary"
                >
                  {formatShiftCount(agent.error_count)}
                </span>
              </div>
            </div>
          </div>
        </div>
          </motion.aside>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
