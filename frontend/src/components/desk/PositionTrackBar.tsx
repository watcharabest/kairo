"use client";

interface PositionTrackBarProps {
  stopLoss: number;
  entryPrice: number;
  targetPrice: number;
  livePrice: number | null;
}

function clampPct(val: number): number {
  return Math.max(0, Math.min(100, val));
}

function formatUsd(val: number): string {
  return `$${val.toFixed(2)}`;
}

export function PositionTrackBar({
  stopLoss,
  entryPrice,
  targetPrice,
  livePrice,
}: PositionTrackBarProps) {
  const span = targetPrice - stopLoss;
  const safeSpan = span > 0 ? span : 1;
  const current = livePrice !== null && Number.isFinite(livePrice) ? livePrice : entryPrice;

  const entryPct = clampPct(((entryPrice - stopLoss) / safeSpan) * 100);
  const livePct = clampPct(((current - stopLoss) / safeSpan) * 100);

  const distToTpPct = current > 0 ? ((targetPrice - current) / current) * 100 : 0;
  const cushionAboveSlPct = current > 0 ? ((current - stopLoss) / current) * 100 : 0;
  const isProfitable = current >= entryPrice;

  return (
    <div
      data-testid="position-track-bar"
      className="space-y-2 rounded-md border border-kairo-border bg-kairo-elevated/55 p-3 font-mono tabular-nums"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] uppercase tracking-wider text-kairo-ink-secondary">
        <span>Live SL-to-TP Track</span>
        <span>
          <span className="text-kairo-negative">
            SL Cushion {cushionAboveSlPct >= 0 ? "+" : ""}
            {cushionAboveSlPct.toFixed(2)}%
          </span>
          <span className="mx-1.5 text-kairo-ink-muted">/</span>
          <span className="text-kairo-positive">
            To TP {distToTpPct >= 0 ? "+" : ""}
            {distToTpPct.toFixed(2)}%
          </span>
        </span>
      </div>

      <div className="relative h-5 pt-2">
        {/* Track rail */}
        <div className="relative h-2 w-full overflow-hidden rounded-full bg-kairo-canvas">
          {/* Risk segment (SL -> Entry) */}
          <div
            className="absolute inset-y-0 left-0 opacity-30"
            style={{
              width: `${entryPct}%`,
              backgroundColor: "var(--kairo-negative)",
            }}
          />
          {/* Reward segment (Entry -> TP) */}
          <div
            className="absolute inset-y-0 right-0 opacity-25"
            style={{
              left: `${entryPct}%`,
              backgroundColor: "var(--kairo-positive)",
            }}
          />
          {/* Active fill from Entry toward Live Price (transform-only GPU width) */}
          <div
            className="h-full w-full origin-left rounded-full transition-transform duration-300"
            style={{
              backgroundColor: isProfitable ? "var(--kairo-positive)" : "var(--kairo-negative)",
              transform: `scaleX(${livePct / 100})`,
              opacity: 0.65,
            }}
          />
        </div>

        {/* Entry anchor notch */}
        <span
          aria-hidden="true"
          title={`Entry ${formatUsd(entryPrice)}`}
          className="absolute top-1.5 h-3 w-0.5 -translate-x-1/2 rounded-full bg-kairo-ink-secondary"
          style={{ left: `${entryPct}%` }}
        />

        {/* Live price diamond/marker */}
        <span
          aria-hidden="true"
          title={`Live ${formatUsd(current)}`}
          className="absolute top-0.5 h-4 w-4 -translate-x-1/2 rounded-full border-2 shadow-sm transition-transform duration-300"
          style={{
            left: `${livePct}%`,
            backgroundColor: isProfitable ? "var(--kairo-positive)" : "var(--kairo-negative)",
            borderColor: "var(--kairo-card)",
          }}
        />
      </div>

      <div className="grid grid-cols-3 gap-2 text-[11px]">
        <div className="min-w-0">
          <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
            Stop (-2 ATR)
          </span>
          <span className="font-semibold text-kairo-negative">{formatUsd(stopLoss)}</span>
        </div>
        <div className="min-w-0 text-center">
          <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
            Entry Fill
          </span>
          <span className="font-semibold text-kairo-ink">{formatUsd(entryPrice)}</span>
        </div>
        <div className="min-w-0 text-right">
          <span className="block text-[9px] uppercase tracking-wider text-kairo-ink-muted">
            Target (+5 ATR)
          </span>
          <span className="font-semibold text-kairo-positive">{formatUsd(targetPrice)}</span>
        </div>
      </div>
    </div>
  );
}
