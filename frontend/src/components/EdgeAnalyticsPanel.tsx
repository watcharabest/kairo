"use client";

import { AnimatedNumber } from "@/components/motion";
import type { EdgeMetricsResponse } from "@/lib/types";

interface EdgeAnalyticsPanelProps {
  metrics: EdgeMetricsResponse;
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

export function EdgeAnalyticsPanel({ metrics }: EdgeAnalyticsPanelProps) {
  const strategies = metrics.strategies ?? [];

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

        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-[#A1A1AA]">
            EXEC: {metrics.execution_mode} (COST-ADJUSTED)
          </span>
          <span className="rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] font-medium tabular-nums text-[#FAFAFA]">
            {metrics.total_closed_trades} CLOSED
          </span>
        </div>
      </div>

      {/* Top KPI Strip */}
      <div className="grid grid-cols-2 gap-px border-b border-[#27272A] bg-[#27272A] font-mono tabular-nums sm:grid-cols-4">
        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Profit Factor
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              metrics.profit_factor >= 1.5
                ? "text-[#10B981]"
                : metrics.profit_factor >= 1.0
                  ? "text-[#F59E0B]"
                  : "text-[#A1A1AA]"
            }`}
          >
            <AnimatedNumber
              value={metrics.profit_factor}
              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              flashOnChange={false}
            />
          </span>
        </div>

        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Expectancy
          </span>
          <span
            className={`mt-0.5 block text-sm font-semibold ${
              metrics.expectancy_usd > 0
                ? "text-[#10B981]"
                : metrics.expectancy_usd < 0
                  ? "text-[#F43F5E]"
                  : "text-[#FAFAFA]"
            }`}
          >
            <AnimatedNumber
              value={metrics.expectancy_usd}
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
            Total Fees Paid
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-[#F59E0B]">
            <AnimatedNumber
              value={metrics.total_fees_usd}
              prefix="$"
              format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
              flashOnChange={false}
            />
          </span>
        </div>

        <div className="min-w-0 bg-[#111114] px-3.5 py-2.5 sm:px-4">
          <span className="block text-[10px] uppercase tracking-wider text-[#71717A]">
            Max Drawdown
          </span>
          <span className="mt-0.5 block text-sm font-semibold text-[#F43F5E]">
            <AnimatedNumber
              value={metrics.max_drawdown_pct * 100}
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
          const isSqueeze = strat.strategy_name === "VOLATILITY_SQUEEZE";
          const label = isSqueeze ? "VOLATILITY_SQUEEZE" : "EMA_PULLBACK";
          return (
            <div
              key={strat.strategy_name}
              className="grid grid-cols-2 items-center gap-2 px-3.5 py-2.5 font-mono text-xs tabular-nums sm:grid-cols-6 sm:px-4"
            >
              <div className="col-span-2 flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <span
                  className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase ${
                    isSqueeze
                      ? "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#F59E0B]"
                      : "border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]"
                  }`}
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
