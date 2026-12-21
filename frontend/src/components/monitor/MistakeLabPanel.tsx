"use client";

import { useMemo } from "react";
import {
  aggregateMistakeLab,
  type SleeveHealthStatus,
} from "@/lib/mistakeLab";
import type { AgentMemoryRow } from "@/lib/types";

interface MistakeLabPanelProps {
  memoryRows: AgentMemoryRow[];
}

function healthBadgeClass(status: SleeveHealthStatus): string {
  switch (status) {
    case "HEALTHY":
      return "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";
    case "WATCH":
      return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
    case "DEGRADED":
      return "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative";
    default:
      return "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary";
  }
}

function tierBadgeClass(tier: string | null | undefined): string {
  const up = String(tier ?? "OPERATOR").toUpperCase();
  if (up === "SHADOW_LAB") {
    return "border-kairo-info/35 bg-kairo-info/10 text-kairo-info";
  }
  if (up === "SHADOW_CORE") {
    return "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive";
  }
  return "border-kairo-border bg-kairo-elevated text-kairo-ink";
}

export function MistakeLabPanel({ memoryRows }: MistakeLabPanelProps) {
  const summary = useMemo(() => aggregateMistakeLab(memoryRows), [memoryRows]);
  const maxCatCount = Math.max(
    1,
    ...summary.taxonomyBuckets.map((b) => b.count)
  );

  return (
    <section
      aria-label="Mistake Lab and Agent Memory"
      data-testid="mistake-lab-panel"
      className="overflow-hidden rounded-lg border border-kairo-border bg-kairo-card"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border px-3.5 py-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-kairo-caution" aria-hidden="true" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-kairo-ink">
            MISTAKE LAB &amp; AGENT MEMORY
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums">
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 text-kairo-ink">
            {summary.totalLessons} LESSONS
          </span>
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 text-kairo-ink-secondary">
            DET: {summary.deterministicCount}
          </span>
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 text-kairo-info">
            TIER1: {summary.llmTier1Count}
          </span>
        </div>
      </div>

      {/* Section 1: Failure Taxonomy Breakdown (9 Categories) */}
      <div className="border-b border-kairo-border px-3.5 py-3 sm:px-4">
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-muted">
          FAILURE TAXONOMY (9 CATEGORIES)
        </p>
        <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {summary.taxonomyBuckets.map((bucket) => {
            const ratio = bucket.count > 0 ? Math.max(0.06, bucket.count / maxCatCount) : 0;
            const barColor = bucket.isPositive
              ? "bg-kairo-positive"
              : bucket.isNeutral
                ? "bg-kairo-info"
                : bucket.totalR < 0
                  ? "bg-kairo-negative"
                  : "bg-kairo-caution";
            return (
              <div
                key={bucket.category}
                className="min-w-0 rounded border border-kairo-border bg-kairo-canvas px-2.5 py-2 font-mono text-[11px] tabular-nums"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-kairo-ink">{bucket.label}</span>
                  <span className="shrink-0 text-[10px] text-kairo-ink-secondary">
                    {bucket.count} ({bucket.totalR >= 0 ? "+" : ""}
                    {bucket.totalR.toFixed(2)}R)
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-kairo-elevated">
                  <div
                    className={`h-full w-full origin-left rounded-full transition-transform duration-200 ${barColor}`}
                    style={{ transform: `scaleX(${ratio})` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Section 2: Rolling Sleeve Health Matrix (n >= 10 Anti-Overfitting Rule) */}
      <div className="border-b border-kairo-border px-3.5 py-3 sm:px-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-muted">
            SLEEVE HEALTH MATRIX (N &gt;= 10 GATE)
          </p>
          <span className="font-mono text-[10px] text-kairo-ink-muted">
            CALIBRATING WHEN N &lt; 10
          </span>
        </div>

        {summary.sleeveHealth.length === 0 ? (
          <p className="mt-2 font-mono text-[11px] text-kairo-ink-muted">
            No closed shadow or operator trades recorded yet. First closed trade activates forensic telemetry.
          </p>
        ) : (
          <div className="mt-2 divide-y divide-kairo-border/80 rounded border border-kairo-border bg-kairo-canvas">
            {summary.sleeveHealth.map((row) => (
              <div
                key={`${row.tier}-${row.sleeveCode}`}
                className="grid grid-cols-2 items-center gap-2 px-3 py-2 font-mono text-[11px] tabular-nums sm:grid-cols-6"
              >
                <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-1.5">
                  <span className="truncate font-semibold text-kairo-ink">
                    {row.sleeveCode}
                  </span>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${tierBadgeClass(row.tier)}`}
                  >
                    {row.tier.replace("_", " ")}
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-kairo-ink-muted">N / WIN%</span>
                  <span className="text-kairo-ink">
                    {row.totalTrades} / {(row.winRate * 100).toFixed(0)}%
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-kairo-ink-muted">AVG R</span>
                  <span
                    className={
                      row.avgR > 0
                        ? "text-kairo-positive"
                        : row.avgR < 0
                          ? "text-kairo-negative"
                          : "text-kairo-ink"
                    }
                  >
                    {row.avgR >= 0 ? "+" : ""}
                    {row.avgR.toFixed(2)}R
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-kairo-ink-muted">MFE / MAE</span>
                  <span className="text-kairo-ink-secondary">
                    +{row.avgMfeR.toFixed(2)} / {row.avgMaeR.toFixed(2)}R
                  </span>
                </div>
                <div className="text-left sm:text-right">
                  <span
                    className={`inline-block rounded border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${healthBadgeClass(row.status)}`}
                  >
                    {row.status === "CALIBRATING"
                      ? `CALIBRATING (${row.totalTrades}/10)`
                      : row.status}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Section 3: Recent Structured Lessons Feed (Latest 10) */}
      <div className="px-3.5 py-3 sm:px-4">
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-muted">
          RECENT STRUCTURED LESSONS (LATEST 10)
        </p>

        {summary.recentLessons.length === 0 ? (
          <p className="mt-2 font-mono text-[11px] text-kairo-ink-muted">
            Standing by for first closed trade post-mortem.
          </p>
        ) : (
          <div className="mt-2 divide-y divide-kairo-border/80 rounded border border-kairo-border bg-kairo-canvas">
            {summary.recentLessons.map((lesson) => {
              const pnlR =
                typeof lesson.pnl_r === "number" && Number.isFinite(lesson.pnl_r)
                  ? lesson.pnl_r
                  : null;
              const mfeR =
                typeof lesson.mfe_r === "number" && Number.isFinite(lesson.mfe_r)
                  ? lesson.mfe_r
                  : null;
              const maeR =
                typeof lesson.mae_r === "number" && Number.isFinite(lesson.mae_r)
                  ? lesson.mae_r
                  : null;
              const isLlm =
                String(lesson.rule_source ?? "DETERMINISTIC").toUpperCase() ===
                "LLM_TIER1";

              return (
                <div key={lesson.id} className="space-y-1.5 px-3 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-1.5 font-mono text-[10px] tabular-nums">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-semibold text-kairo-ink">
                        {lesson.symbol}
                      </span>
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${tierBadgeClass(lesson.ledger_tier)}`}
                      >
                        {String(lesson.ledger_tier ?? "OPERATOR").replace("_", " ")}
                      </span>
                      <span className="rounded border border-kairo-border bg-kairo-elevated px-1.5 py-0.5 text-[9px] uppercase text-kairo-ink-secondary">
                        {lesson.sleeve_code || lesson.strategy}
                      </span>
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${
                          lesson.mistake_category === "GOOD_EXECUTION"
                            ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                            : lesson.mistake_category === "BREAKEVEN_PROTECTED"
                              ? "border-kairo-info/35 bg-kairo-info/10 text-kairo-info"
                              : "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution"
                        }`}
                      >
                        {lesson.mistake_category}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      {pnlR !== null && (
                        <span
                          className={`font-semibold ${
                            pnlR > 0
                              ? "text-kairo-positive"
                              : pnlR < 0
                                ? "text-kairo-negative"
                                : "text-kairo-ink-secondary"
                          }`}
                        >
                          {pnlR >= 0 ? "+" : ""}
                          {pnlR.toFixed(2)}R
                        </span>
                      )}
                      {mfeR !== null && maeR !== null && (
                        <span className="text-kairo-ink-muted">
                          MFE +{mfeR.toFixed(2)}R / MAE {maeR.toFixed(2)}R
                        </span>
                      )}
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${
                          isLlm
                            ? "border-kairo-info/35 bg-kairo-info/10 text-kairo-info"
                            : "border-kairo-border bg-kairo-elevated text-kairo-ink-muted"
                        }`}
                      >
                        {isLlm ? "LLM TIER1" : "DETERMINISTIC"}
                      </span>
                    </div>
                  </div>
                  <p className="font-mono text-[11px] leading-relaxed text-kairo-ink">
                    {lesson.lesson_summary}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
