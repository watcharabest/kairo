"use client";

import { useState } from "react";
import { AnimatedNumber } from "@/components/motion";
import type { EdgeAnalyticsTier, EdgeMetricsResponse } from "@/lib/types";

interface EdgeAnalyticsPanelProps {
  metrics: EdgeMetricsResponse;
  metricsByTier?: Record<EdgeAnalyticsTier, EdgeMetricsResponse>;
}

const TIER_TABS: ReadonlyArray<{ id: EdgeAnalyticsTier; label: string }> = [
  { id: "OPERATOR", label: "OPERATOR" },
  { id: "SHADOW_CORE", label: "SHADOW CORE" },
  { id: "SHADOW_LAB", label: "SHADOW LAB" },
];

function strategyBadgeClass(strategyName: string): string {
  if (strategyName === "VOLATILITY_SQUEEZE" || strategyName === "LAB_NEAR_MISS") {
    return "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F59E0B]";
  }
  if (
    strategyName === "EMA_PULLBACK_SHORT" ||
    strategyName === "LAB_BEAR_BREAKDOWN"
  ) {
    return "border-[#F43F5E]/35 bg-[#F43F5E]/10 text-[#F43F5E]";
  }
  if (strategyName === "LAB_CRYPTO_MR_4H") {
    return "border-[#22D3EE]/35 bg-[#22D3EE]/10 text-[#22D3EE]";
  }
  return "border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]";
}

function fmtUsd(val: number, signed = false): string {
  const num = Number.isFinite(val) ? val : 0;
  const absFormatted = Math.abs(num).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (signed) {
    const sign = num > 0 ? "+" : num < 0 ? "-" : "";
    return `${sign}$${absFormatted}`;
  }
  return `$${absFormatted}`;
}

export function EdgeAnalyticsPanel({
  metrics,
  metricsByTier,
}: EdgeAnalyticsPanelProps) {
  const [activeTier, setActiveTier] = useState<EdgeAnalyticsTier>("OPERATOR");
  const activeMetrics = metricsByTier ? metricsByTier[activeTier] : metrics;
  const strategies = activeMetrics.strategies ?? [];

  return (
    <section
      aria-label="Edge Analytics"
      data-testid="edge-analytics-panel"
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] px-3.5 py-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-[#22D3EE]" aria-hidden="true" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-[#FAFAFA]">
            EDGE ANALYTICS
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums">
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-medium uppercase tracking-wider text-[#A1A1AA]">
            {activeMetrics.execution_mode}
          </span>
          {typeof activeMetrics.open_positions_count === "number" && (
            <span className="rounded border border-[#22D3EE]/30 bg-[#22D3EE]/10 px-2 py-0.5 font-medium text-[#22D3EE]">
              {activeMetrics.open_positions_count} OPEN
            </span>
          )}
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-medium text-[#FAFAFA]">
            {activeMetrics.total_closed_trades} CLOSED
          </span>
        </div>
      </div>

      {/* Tier Segmented Tabs */}
      {metricsByTier && (
        <div
          role="tablist"
          aria-label="Edge Analytics Tier"
          data-testid="edge-analytics-tabs"
          className="grid grid-cols-3 gap-1 border-b border-[#27272A] bg-[#09090B] p-1 font-mono text-[10px] tabular-nums"
        >
          {TIER_TABS.map((tab) => {
            const isSelected = activeTier === tab.id;
            const tierClosed = metricsByTier[tab.id]?.total_closed_trades ?? 0;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isSelected}
                data-testid={`edge-tab-${tab.id.toLowerCase()}`}
                onClick={() => setActiveTier(tab.id)}
                className={`flex min-h-[36px] items-center justify-center gap-1.5 rounded px-2 py-1 font-semibold uppercase tracking-wider transition-colors duration-150 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[28px] ${
                  isSelected
                    ? "border border-[#27272A] bg-[#18181B] text-[#FAFAFA]"
                    : "text-[#71717A] hover:text-[#D4D4D8]"
                }`}
              >
                <span className="truncate">{tab.label}</span>
                <span className="rounded bg-[#09090B] px-1 py-0.5 text-[9px] text-[#A1A1AA]">
                  {tierClosed}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Top KPI Strip */}
      <div className="grid grid-cols-2 gap-px border-b border-[#27272A] bg-[#27272A] font-mono tabular-nums sm:grid-cols-4">
        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Profit Factor
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              activeMetrics.profit_factor >= 1.5
                ? "text-[#10B981]"
                : activeMetrics.profit_factor >= 1.0
                  ? "text-[#F59E0B]"
                  : "text-[#A1A1AA]"
            }`}
          >
            <AnimatedNumber
              value={activeMetrics.profit_factor}
              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              flashOnChange={false}
            />
          </span>
        </div>

        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Expectancy ({activeMetrics.avg_r_multiple >= 0 ? "+" : ""}
            {activeMetrics.avg_r_multiple.toFixed(2)}R)
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              activeMetrics.expectancy_usd > 0
                ? "text-[#10B981]"
                : activeMetrics.expectancy_usd < 0
                  ? "text-[#F43F5E]"
                  : "text-[#FAFAFA]"
            }`}
          >
            <AnimatedNumber
              value={activeMetrics.expectancy_usd}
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

        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Win Rate / Fees
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-[#FAFAFA]">
            {(activeMetrics.win_rate * 100).toFixed(1)}%
            <span className="ml-1.5 text-[10px] font-normal text-[#F59E0B]">
              ({fmtUsd(activeMetrics.total_fees_usd)})
            </span>
          </span>
        </div>

        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Max Drawdown
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-[#F43F5E]">
            <AnimatedNumber
              value={activeMetrics.max_drawdown_pct * 100}
              suffix="%"
              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              flashOnChange={false}
            />
          </span>
        </div>
      </div>

      {/* Strategy Breakdown */}
      <div className="divide-y divide-[#27272A]/80">
        {strategies.map((strat) => {
          const label = strat.strategy_name;
          return (
            <div
              key={strat.strategy_name}
              className="grid grid-cols-2 items-center gap-2 px-3.5 py-2.5 font-mono text-xs tabular-nums sm:grid-cols-6 sm:px-4"
            >
              <div className="col-span-2 flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <span
                  className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${strategyBadgeClass(label)}`}
                >
                  {label}
                </span>
                <span className="text-[11px] text-[#71717A]">
                  {strat.total_trades} trade{strat.total_trades === 1 ? "" : "s"}
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-[#71717A]">Win Rate</span>
                <span className="text-[#FAFAFA]">
                  {(strat.win_rate * 100).toFixed(1)}%
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-[#71717A]">PF</span>
                <span className="text-[#FAFAFA]">
                  {strat.profit_factor.toFixed(2)}
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-[#71717A]">Expectancy</span>
                <span
                  className={
                    strat.expectancy_usd > 0
                      ? "text-[#10B981]"
                      : strat.expectancy_usd < 0
                        ? "text-[#F43F5E]"
                        : "text-[#FAFAFA]"
                  }
                >
                  {fmtUsd(strat.expectancy_usd, true)}
                </span>
              </div>

              <div className="text-left sm:text-right">
                <span className="block text-[10px] text-[#71717A]">Fees</span>
                <span className="text-[#F59E0B]">
                  {fmtUsd(strat.total_fees_usd)}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
