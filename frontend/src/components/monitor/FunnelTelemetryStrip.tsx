"use client";

import { useState } from "react";
import type { MarketScope, ScanFunnelTelemetry } from "@/lib/types";

interface FunnelTelemetryStripProps {
  funnel: ScanFunnelTelemetry | null;
  marketScope: MarketScope;
}

function formatDropOffLabel(key: string): string {
  return key.replace(/_/g, " ").toUpperCase();
}

export function FunnelTelemetryStrip({
  funnel,
  marketScope,
}: FunnelTelemetryStripProps) {
  const [missesExpanded, setMissesExpanded] = useState(false);

  if (!funnel) {
    return (
      <section
        aria-label="Scan Funnel Telemetry"
        data-testid="funnel-telemetry-strip"
        className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 sm:px-4">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-[#52525B]" aria-hidden="true" />
            <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
              SCAN FUNNEL
            </h2>
            <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#A1A1AA]">
              SCOPE: {marketScope}
            </span>
          </div>
          <span className="font-mono text-[11px] text-[#71717A]">
            Funnel standby — awaiting latest US scan telemetry
          </span>
        </div>
      </section>
    );
  }

  const sc = funnel.stage_counts ?? {};
  const stages = [
    { label: "SCREENED", value: funnel.universe_screened, tone: "text-[#FAFAFA]" },
    { label: "LOADED", value: funnel.candles_loaded, tone: "text-[#22D3EE]" },
    { label: "STRATEGIST", value: sc.strategist_evaluated ?? funnel.candles_loaded, tone: "text-[#FAFAFA]" },
    { label: "QUALIFIED", value: sc.strategist_qualified ?? 0, tone: (sc.strategist_qualified ?? 0) > 0 ? "text-[#10B981]" : "text-[#A1A1AA]" },
    { label: "SHADOW CORE", value: sc.shadow_core_opened ?? 0, tone: (sc.shadow_core_opened ?? 0) > 0 ? "text-[#10B981]" : "text-[#A1A1AA]" },
    { label: "SHADOW LAB", value: sc.shadow_lab_opened ?? 0, tone: (sc.shadow_lab_opened ?? 0) > 0 ? "text-[#22D3EE]" : "text-[#A1A1AA]" },
  ];

  const dropEntries = Object.entries(funnel.drop_off_reasons ?? {})
    .filter(([, count]) => count > 0)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 4);

  const nearMisses = (funnel.top_near_misses ?? []).slice(0, 5);
  const isBear = String(funnel.regime).toUpperCase() === "BEAR";

  return (
    <section
      aria-label="Scan Funnel Telemetry"
      data-testid="funnel-telemetry-strip"
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-3.5 py-2.5 sm:px-4">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`h-2 w-2 rounded-full ${isBear ? "bg-[#F43F5E]" : "bg-[#10B981]"}`}
            aria-hidden="true"
          />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
            SCAN FUNNEL
          </h2>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#A1A1AA]">
            {funnel.benchmark}
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
              isBear
                ? "border-[#F43F5E]/35 bg-[#F43F5E]/10 text-[#F43F5E]"
                : "border-[#10B981]/35 bg-[#10B981]/10 text-[#10B981]"
            }`}
          >
            {funnel.regime}
          </span>
        </div>

        <button
          type="button"
          data-testid="funnel-near-miss-toggle"
          aria-expanded={missesExpanded}
          aria-controls="funnel-near-misses-panel"
          onClick={() => setMissesExpanded((prev) => !prev)}
          className="inline-flex min-h-[36px] items-center gap-1.5 rounded border border-[#27272A] bg-[#18181B] px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-[#FAFAFA] transition-colors duration-150 hover:border-[#3F3F46] hover:bg-[#27272A]/60 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[28px]"
        >
          <span>TOP NEAR-MISSES ({nearMisses.length})</span>
          <span className="text-[#A1A1AA]">{missesExpanded ? "HIDE" : "SHOW"}</span>
        </button>
      </div>

      {/* Stage Pipeline Counts */}
      <div className="grid grid-cols-3 gap-px border-b border-[#27272A] bg-[#27272A] font-mono tabular-nums sm:grid-cols-6">
        {stages.map((st) => (
          <div key={st.label} className="min-w-0 bg-[#111114] px-3 py-2">
            <span className="block truncate text-[9px] uppercase tracking-wider text-[#71717A]">
              {st.label}
            </span>
            <span className={`mt-0.5 block text-sm font-bold ${st.tone}`}>
              {st.value}
            </span>
          </div>
        ))}
      </div>

      {/* Regime Distribution & Drop-Off Reasons */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-[#09090B]/60 px-3.5 py-2 font-mono text-[10px] tabular-nums sm:px-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#10B981]">
            ABOVE EMA50: {funnel.regime_distribution.above_ema50}
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#F43F5E]">
            BELOW EMA50: {funnel.regime_distribution.below_ema50}
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#F59E0B]">
            IN SQUEEZE: {funnel.regime_distribution.in_squeeze}
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 text-[#22D3EE]">
            MEDIAN RSI14:{" "}
            {funnel.regime_distribution.median_rsi14 != null
              ? funnel.regime_distribution.median_rsi14.toFixed(1)
              : "--"}
          </span>
        </div>

        {dropEntries.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[#71717A]">
            <span className="uppercase">DROP-OFF:</span>
            {dropEntries.map(([key, count]) => (
              <span
                key={key}
                className="rounded border border-[#27272A] bg-[#111114] px-1.5 py-0.5 text-[#A1A1AA]"
              >
                {formatDropOffLabel(key)}: {count}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Expandable Near-Miss Diagnostics Table */}
      {missesExpanded && (
        <div
          id="funnel-near-misses-panel"
          data-testid="funnel-near-misses-table"
          className="border-t border-[#27272A] bg-[#09090B]"
        >
          {nearMisses.length === 0 ? (
            <p className="px-4 py-3 font-mono text-[11px] text-[#71717A]">
              No near-miss diagnostics recorded in this scan.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left font-mono text-[11px] tabular-nums">
                <thead className="border-b border-[#27272A] bg-[#111114] text-[10px] uppercase tracking-wider text-[#71717A]">
                  <tr>
                    <th className="px-3.5 py-2">Symbol</th>
                    <th className="px-3 py-2">Strategy</th>
                    <th className="px-3 py-2">Failed Gate</th>
                    <th className="px-3 py-2">Actual vs Threshold</th>
                    <th className="px-3.5 py-2 text-right">Delta</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#27272A]/80">
                  {nearMisses.map((miss, idx) => (
                    <tr
                      key={`${miss.symbol}-${miss.failed_gate}-${idx}`}
                      className="hover:bg-[#18181B]/60"
                    >
                      <td className="px-3.5 py-2 font-semibold text-[#FAFAFA]">
                        {miss.symbol}
                      </td>
                      <td className="px-3 py-2 text-[#A1A1AA]">
                        {miss.strategy}
                      </td>
                      <td className="px-3 py-2">
                        <span className="rounded border border-[#F59E0B]/35 bg-[#F59E0B]/10 px-1.5 py-0.5 text-[10px] uppercase text-[#F59E0B]">
                          {miss.failed_gate}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-[#D4D4D8]">
                        {miss.actual ?? "--"} / {miss.threshold}
                      </td>
                      <td
                        className={`px-3.5 py-2 text-right font-semibold ${
                          Math.abs(miss.delta_pct) <= 2.0
                            ? "text-[#22D3EE]"
                            : "text-[#A1A1AA]"
                        }`}
                      >
                        {miss.delta_pct > 0 ? "+" : ""}
                        {miss.delta_pct.toFixed(2)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
