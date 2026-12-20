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
    return "border-kairo-caution/35 bg-kairo-caution/10 text-kairo-caution";
  }
  if (
    strategyName === "EMA_PULLBACK_SHORT" ||
    strategyName === "LAB_BEAR_BREAKDOWN"
  ) {
    return "border-kairo-negative/35 bg-kairo-negative/10 text-kairo-negative";
  }
  if (strategyName === "LAB_CRYPTO_MR_4H") {
    return "border-kairo-info/35 bg-kairo-info/10 text-kairo-info";
  }
  return "border-kairo-info/30 bg-kairo-info/10 text-kairo-info";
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
      className="overflow-hidden rounded-lg border border-kairo-border bg-kairo-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-kairo-border px-3.5 py-3 sm:px-4">
        <div className="flex items-center gap-2">
          <span className="h-2 w-2 rounded-full bg-kairo-info" aria-hidden="true" />
          <h2 className="font-mono text-xs font-semibold uppercase tracking-[0.14em] text-kairo-ink">
            EDGE ANALYTICS
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums">
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 font-medium uppercase tracking-wider text-kairo-ink-secondary">
            {activeMetrics.execution_mode}
          </span>
          {typeof activeMetrics.open_positions_count === "number" && (
            <span className="rounded border border-kairo-info/30 bg-kairo-info/10 px-2 py-0.5 font-medium text-kairo-info">
              {activeMetrics.open_positions_count} OPEN
            </span>
          )}
          <span className="rounded border border-kairo-border bg-kairo-elevated px-2 py-0.5 font-medium text-kairo-ink">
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
          className="grid grid-cols-3 gap-1 border-b border-kairo-border bg-kairo-canvas p-1 font-mono text-[10px] tabular-nums"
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
                className={`flex min-h-[36px] items-center justify-center gap-1.5 rounded px-2 py-1 font-semibold uppercase tracking-wider transition-colors duration-150 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:min-h-[28px] ${
                  isSelected
                    ? "border border-kairo-border bg-kairo-elevated text-kairo-ink"
                    : "text-kairo-ink-muted hover:text-[#D4D4D8]"
                }`}
              >
                <span className="truncate">{tab.label}</span>
                <span className="rounded bg-kairo-canvas px-1 py-0.5 text-[9px] text-kairo-ink-secondary">
                  {tierClosed}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Top KPI Strip */}
      <div className="grid grid-cols-2 gap-px border-b border-kairo-border bg-kairo-border font-mono tabular-nums sm:grid-cols-4">
        <div className="min-w-0 bg-kairo-card px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
            Profit Factor
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              activeMetrics.profit_factor >= 1.5
                ? "text-kairo-positive"
                : activeMetrics.profit_factor >= 1.0
                  ? "text-kairo-caution"
                  : "text-kairo-ink-secondary"
            }`}
          >
            <AnimatedNumber
              value={activeMetrics.profit_factor}
              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              flashOnChange={false}
            />
          </span>
        </div>

        <div className="min-w-0 bg-kairo-card px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
            Expectancy ({activeMetrics.avg_r_multiple >= 0 ? "+" : ""}
            {activeMetrics.avg_r_multiple.toFixed(2)}R)
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              activeMetrics.expectancy_usd > 0
                ? "text-kairo-positive"
                : activeMetrics.expectancy_usd < 0
                  ? "text-kairo-negative"
                  : "text-kairo-ink"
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

        <div className="min-w-0 bg-kairo-card px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
            Win Rate / Fees
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-kairo-ink">
            {(activeMetrics.win_rate * 100).toFixed(1)}%
            <span className="ml-1.5 text-[10px] font-normal text-kairo-caution">
              ({fmtUsd(activeMetrics.total_fees_usd)})
            </span>
          </span>
        </div>

        <div className="min-w-0 bg-kairo-card px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-kairo-ink-muted">
            Max Drawdown
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-kairo-negative">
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
      <div className="divide-y divide-kairo-border/80">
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
                <span className="text-[11px] text-kairo-ink-muted">
                  {strat.total_trades} trade{strat.total_trades === 1 ? "" : "s"}
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-kairo-ink-muted">Win Rate</span>
                <span className="text-kairo-ink">
                  {(strat.win_rate * 100).toFixed(1)}%
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-kairo-ink-muted">PF</span>
                <span className="text-kairo-ink">
                  {strat.profit_factor.toFixed(2)}
                </span>
              </div>

              <div>
                <span className="block text-[10px] text-kairo-ink-muted">Expectancy</span>
                <span
                  className={
                    strat.expectancy_usd > 0
                      ? "text-kairo-positive"
                      : strat.expectancy_usd < 0
                        ? "text-kairo-negative"
                        : "text-kairo-ink"
                  }
                >
                  {fmtUsd(strat.expectancy_usd, true)}
                </span>
              </div>

              <div className="text-left sm:text-right">
                <span className="block text-[10px] text-kairo-ink-muted">Fees</span>
                <span className="text-kairo-caution">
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
