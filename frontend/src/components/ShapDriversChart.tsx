"use client";

import type { FeatureContribution } from "@/lib/types";

interface ShapDriversChartProps {
  contributions: FeatureContribution[];
  baseValue?: number | null;
  compact?: boolean;
}

const FEATURE_LABELS: Record<string, string> = {
  ema_spread_pct: "EMA20/50 Spread %",
  dist_to_ema20_pct: "Dist to EMA20 %",
  atr_pct: "ATR Volatility %",
  rsi_14: "RSI (14)",
  vol_ratio_20: "Volume Ratio (20)",
  return_5bar: "5-Bar Return %",
  rr_ratio: "Planned R:R",
  dist_to_ema20_atr: "Dist to EMA20 (ATR)",
  ema_spread_atr: "EMA Spread (ATR)",
  close_zscore_20: "Close Z-Score (20)",
  return_5bar_atr: "5-Bar Momentum (ATR)",
  macro_regime_bull: "Macro Regime Bull",
  is_crypto: "Asset Class Crypto",
};

function formatFeatureLabel(name: string): string {
  if (FEATURE_LABELS[name]) return FEATURE_LABELS[name];
  return name
    .replace(/_/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatFeatureValue(val: number): string {
  if (!Number.isFinite(val)) return "N/A";
  if (Math.abs(val) >= 100) return val.toFixed(1);
  if (Math.abs(val) >= 10) return val.toFixed(2);
  return val.toFixed(3).replace(/\.?0+$/, "");
}

function formatSignedContribution(val: number): string {
  if (!Number.isFinite(val)) return "0.000";
  const sign = val > 0 ? "+" : "";
  return `${sign}${val.toFixed(3)}`;
}

export function ShapDriversChart({
  contributions,
  baseValue = null,
  compact = false,
}: ShapDriversChartProps) {
  const topItems = (contributions ?? []).slice(0, 5);

  if (topItems.length === 0) {
    return (
      <div className="rounded-md border border-kairo-border bg-kairo-canvas px-3 py-2.5 font-mono text-[11px] text-kairo-ink-muted">
        ML SHAP drivers in standby (insufficient pooled training samples).
      </div>
    );
  }

  const maxAbs = Math.max(
    0.001,
    ...topItems.map((item) => Math.abs(item.contribution))
  );

  return (
    <div className="rounded-md border border-kairo-border bg-kairo-canvas p-3">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-secondary">
          LightGBM SHAP Drivers (Log-Odds)
        </span>
        {baseValue !== null && Number.isFinite(baseValue) && (
          <span className="font-mono text-[10px] tabular-nums text-kairo-ink-muted">
            BASE {formatSignedContribution(baseValue)}
          </span>
        )}
      </div>

      <div className={compact ? "space-y-2" : "space-y-2.5"}>
        {topItems.map((item) => {
          const isPositive = item.contribution >= 0;
          const widthPct = Math.min(
            100,
            Math.max(4, (Math.abs(item.contribution) / maxAbs) * 100)
          );

          return (
            <div key={item.feature} className="space-y-1">
              <div className="flex items-center justify-between gap-2 font-mono text-[11px] tabular-nums">
                <div className="min-w-0 truncate">
                  <span className="text-kairo-ink">
                    {formatFeatureLabel(item.feature)}
                  </span>
                  <span className="ml-1.5 text-[10px] text-kairo-ink-muted">
                    ({formatFeatureValue(item.value)})
                  </span>
                </div>
                <span
                  className={`shrink-0 font-semibold ${
                    isPositive ? "text-kairo-positive" : "text-kairo-negative"
                  }`}
                >
                  {formatSignedContribution(item.contribution)}
                </span>
              </div>

              {/* Diverging bar from center hairline */}
              <div className="grid grid-cols-2 items-center gap-0">
                {/* Left half (Negative / Crimson) */}
                <div className="flex h-1.5 justify-end border-r border-kairo-border-strong bg-kairo-elevated">
                  {!isPositive && (
                    <div
                      className="h-full rounded-l-sm bg-kairo-negative"
                      style={{ width: `${widthPct}%` }}
                    />
                  )}
                </div>

                {/* Right half (Positive / Emerald) */}
                <div className="flex h-1.5 justify-start bg-kairo-elevated">
                  {isPositive && (
                    <div
                      className="h-full rounded-r-sm bg-kairo-positive"
                      style={{ width: `${widthPct}%` }}
                    />
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
