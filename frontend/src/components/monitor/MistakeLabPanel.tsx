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
      return "border-[#10B981]/35 bg-[#10B981]/10 text-[#10B981]";
    case "WATCH":
      return "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F59E0B]";
    case "DEGRADED":
      return "border-[#F43F5E]/35 bg-[#F43F5E]/10 text-[#F43F5E]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#A1A1AA]";
  }
}

function tierBadgeClass(tier: string | null | undefined): string {
  const up = String(tier ?? "OPERATOR").toUpperCase();
  if (up === "SHADOW_LAB") {
    return "border-[#22D3EE]/35 bg-[#22D3EE]/10 text-[#22D3EE]";
  }
  if (up === "SHADOW_CORE") {
    return "border-[#10B981]/35 bg-[#10B981]/10 text-[#10B981]";
  }
  return "border-[#27272A] bg-[#18181B] text-[#FAFAFA]";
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
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-3.5 py-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-[#F59E0B]" aria-hidden="true" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
            MISTAKE LAB &amp; AGENT MEMORY
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums">
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#FAFAFA]">
            {summary.totalLessons} LESSONS
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#A1A1AA]">
            DET: {summary.deterministicCount}
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#22D3EE]">
            TIER1: {summary.llmTier1Count}
          </span>
        </div>
      </div>

      {/* Section 1: Failure Taxonomy Breakdown (9 Categories) */}
      <div className="border-b border-[#27272A] px-3.5 py-3 sm:px-4">
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
          FAILURE TAXONOMY (9 CATEGORIES)
        </p>
        <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {summary.taxonomyBuckets.map((bucket) => {
            const ratio = bucket.count > 0 ? Math.max(0.06, bucket.count / maxCatCount) : 0;
            const barColor = bucket.isPositive
              ? "bg-[#10B981]"
              : bucket.isNeutral
                ? "bg-[#22D3EE]"
                : bucket.totalR < 0
                  ? "bg-[#F43F5E]"
                  : "bg-[#F59E0B]";
            return (
              <div
                key={bucket.category}
                className="min-w-0 rounded border border-[#27272A] bg-[#09090B] px-2.5 py-2 font-mono text-[11px] tabular-nums"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-[#D4D4D8]">{bucket.label}</span>
                  <span className="shrink-0 text-[10px] text-[#A1A1AA]">
                    {bucket.count} ({bucket.totalR >= 0 ? "+" : ""}
                    {bucket.totalR.toFixed(2)}R)
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-[#18181B]">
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
      <div className="border-b border-[#27272A] px-3.5 py-3 sm:px-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
            SLEEVE HEALTH MATRIX (N &gt;= 10 GATE)
          </p>
          <span className="font-mono text-[10px] text-[#71717A]">
            CALIBRATING WHEN N &lt; 10
          </span>
        </div>

        {summary.sleeveHealth.length === 0 ? (
          <p className="mt-2 font-mono text-[11px] text-[#71717A]">
            No closed shadow or operator trades recorded yet. First closed trade activates forensic telemetry.
          </p>
        ) : (
          <div className="mt-2 divide-y divide-[#27272A]/80 rounded border border-[#27272A] bg-[#09090B]">
            {summary.sleeveHealth.map((row) => (
              <div
                key={`${row.tier}-${row.sleeveCode}`}
                className="grid grid-cols-2 items-center gap-2 px-3 py-2 font-mono text-[11px] tabular-nums sm:grid-cols-6"
              >
                <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-1.5">
                  <span className="truncate font-semibold text-[#FAFAFA]">
                    {row.sleeveCode}
                  </span>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${tierBadgeClass(row.tier)}`}
                  >
                    {row.tier.replace("_", " ")}
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-[#71717A]">N / WIN%</span>
                  <span className="text-[#D4D4D8]">
                    {row.totalTrades} / {(row.winRate * 100).toFixed(0)}%
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-[#71717A]">AVG R</span>
                  <span
                    className={
                      row.avgR > 0
                        ? "text-[#10B981]"
                        : row.avgR < 0
                          ? "text-[#F43F5E]"
                          : "text-[#FAFAFA]"
                    }
                  >
                    {row.avgR >= 0 ? "+" : ""}
                    {row.avgR.toFixed(2)}R
                  </span>
                </div>
                <div>
                  <span className="block text-[9px] text-[#71717A]">MFE / MAE</span>
                  <span className="text-[#A1A1AA]">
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
        <p className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-[#71717A]">
          RECENT STRUCTURED LESSONS (LATEST 10)
        </p>

        {summary.recentLessons.length === 0 ? (
          <p className="mt-2 font-mono text-[11px] text-[#71717A]">
            Standing by for first closed trade post-mortem.
          </p>
        ) : (
          <div className="mt-2 divide-y divide-[#27272A]/80 rounded border border-[#27272A] bg-[#09090B]">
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
                      <span className="font-semibold text-[#FAFAFA]">
                        {lesson.symbol}
                      </span>
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${tierBadgeClass(lesson.ledger_tier)}`}
                      >
                        {String(lesson.ledger_tier ?? "OPERATOR").replace("_", " ")}
                      </span>
                      <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 text-[9px] uppercase text-[#A1A1AA]">
                        {lesson.sleeve_code || lesson.strategy}
                      </span>
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${
                          lesson.mistake_category === "GOOD_EXECUTION"
                            ? "border-[#10B981]/35 bg-[#10B981]/10 text-[#10B981]"
                            : lesson.mistake_category === "BREAKEVEN_PROTECTED"
                              ? "border-[#22D3EE]/35 bg-[#22D3EE]/10 text-[#22D3EE]"
                              : "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F59E0B]"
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
                              ? "text-[#10B981]"
                              : pnlR < 0
                                ? "text-[#F43F5E]"
                                : "text-[#A1A1AA]"
                          }`}
                        >
                          {pnlR >= 0 ? "+" : ""}
                          {pnlR.toFixed(2)}R
                        </span>
                      )}
                      {mfeR !== null && maeR !== null && (
                        <span className="text-[#71717A]">
                          MFE +{mfeR.toFixed(2)}R / MAE {maeR.toFixed(2)}R
                        </span>
                      )}
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[9px] uppercase ${
                          isLlm
                            ? "border-[#22D3EE]/35 bg-[#22D3EE]/10 text-[#22D3EE]"
                            : "border-[#27272A] bg-[#18181B] text-[#71717A]"
                        }`}
                      >
                        {isLlm ? "LLM TIER1" : "DETERMINISTIC"}
                      </span>
                    </div>
                  </div>
                  <p className="font-mono text-[11px] leading-relaxed text-[#D4D4D8]">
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
