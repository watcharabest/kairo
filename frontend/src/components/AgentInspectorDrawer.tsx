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
  AnimatedNumber,
  SNAPPY_SPRING,
  TERMINAL_SPRING,
} from "@/components/motion";
import { ShapDriversChart } from "@/components/ShapDriversChart";
import { InvestmentCommitteePanel } from "@/components/InvestmentCommitteePanel";
import { ChiefRiskCoachPanel } from "@/components/ChiefRiskCoachPanel";
import type {
  AgentLiveStatus,
  AgentState,
  FeatureContribution,
  InvestmentCommitteeResult,
} from "@/lib/types";

interface AgentInspectorDrawerProps {
  agent: AgentLiveStatus | null;
  stageNumber: number | null;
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

export function AgentInspectorDrawer({
  agent,
  stageNumber,
  onClose,
}: AgentInspectorDrawerProps) {
  const [isDesktop, setIsDesktop] = useState(false);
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

  return (
    <AnimatePresence>
      {agent && (
        <motion.div
          key="agent-inspector-dialog"
          className="fixed inset-0 z-50 flex items-end justify-center sm:items-stretch sm:justify-end"
          role="dialog"
          aria-modal="true"
          aria-label={`${agent.name} Glass-Box Inspector`}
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
            className="relative z-10 flex max-h-[88dvh] w-full flex-col rounded-t-xl border-t border-kairo-border bg-kairo-card/95 backdrop-blur-md sm:h-full sm:max-h-none sm:max-w-lg sm:rounded-none sm:border-t-0 sm:border-l"
          >
            {/* Mobile Drag Handle */}
            <div
              onPointerDown={(e) => dragControls.start(e)}
              className="flex touch-none cursor-grab items-center justify-center pt-2.5 pb-1 active:cursor-grabbing sm:hidden"
              aria-hidden="true"
            >
              <span className="h-1 w-10 rounded-full bg-[#3F3F46]" />
            </div>

            {/* Drawer Header */}
            <div
              onPointerDown={(e) => dragControls.start(e)}
              className="sticky top-0 z-10 flex touch-none cursor-grab items-start justify-between gap-4 border-b border-kairo-border bg-kairo-card px-4 py-4 active:cursor-grabbing sm:px-5"
            >
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-md border border-kairo-border bg-kairo-canvas text-kairo-info">
                  <AgentEmblem agentId={agent.agent_id} className="h-5 w-5" />
                </span>
                <div>
                  <div className="flex items-center gap-2">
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
                  <h2 className="mt-0.5 text-base font-semibold text-kairo-ink">
                    {agent.name}
                  </h2>
                  <p className="text-xs text-kairo-ink-secondary">{agent.role}</p>
                </div>
              </div>

              <motion.button
                type="button"
                onClick={onClose}
                onPointerDown={(e) => e.stopPropagation()}
                whileTap={{ scale: 0.95 }}
                transition={SNAPPY_SPRING}
                aria-label="Close Glass-Box Inspector"
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-kairo-border bg-kairo-elevated text-kairo-ink-secondary transition-colors hover:border-kairo-border-strong hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:h-8 sm:w-8"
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
        <div className="flex-1 space-y-5 overflow-y-auto px-4 pt-5 pb-[calc(1.5rem+env(safe-area-inset-bottom))] sm:px-5">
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
                      dissent_note: "See full pick trace on Picks page for Bull/Bear bullets.",
                    }
                  : null,
              telemetry: {
                bull_model:
                  typeof rawMetrics.bull_model === "string" ? rawMetrics.bull_model : undefined,
                judge_model:
                  typeof rawMetrics.judge_model === "string" ? rawMetrics.judge_model : undefined,
              },
            };
            return <InvestmentCommitteePanel committee={committeeData} />;
          })()}

          {/* Agent #08 Chief Risk & Coach Glass-Box Panel */}
          {agent.agent_id === "risk_coach" && (
            <ChiefRiskCoachPanel
              metrics={rawMetrics}
              summary={agent.last_summary}
            />
          )}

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
                <span className="mt-0.5 block text-sm font-semibold text-kairo-positive">
                  <AnimatedNumber
                    value={agent.pass_count}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">REJECT</span>
                <span className="mt-0.5 block text-sm font-semibold text-kairo-negative">
                  <AnimatedNumber
                    value={agent.reject_count}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">ALERT</span>
                <span className="mt-0.5 block text-sm font-semibold text-kairo-caution">
                  <AnimatedNumber
                    value={agent.alert_count}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
                </span>
              </div>
              <div className="py-2.5">
                <span className="block text-[10px] text-kairo-ink-muted">ERROR</span>
                <span className="mt-0.5 block text-sm font-semibold text-kairo-ink-secondary">
                  <AnimatedNumber
                    value={agent.error_count}
                    format={{ maximumFractionDigits: 0 }}
                    flashOnChange={false}
                  />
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
