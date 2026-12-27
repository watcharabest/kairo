"use client";

import { useId, useMemo, useState } from "react";
import type { SpySeriesPoint } from "@/lib/usDeskMath";

interface SpyTrendSparklineProps {
  series: SpySeriesPoint[];
  liveClose?: number | null;
  authoritativeEma?: {
    ema20?: number | null;
    ema30?: number | null;
    ema90?: number | null;
  } | null;
  className?: string;
}

const WIDTH = 560;
const HEIGHT = 156;
const PAD_LEFT = 8;
const PAD_RIGHT = 52;
const PAD_TOP = 12;
const PAD_BOTTOM = 22;

function formatUsd(val: number | null): string {
  if (val === null || !Number.isFinite(val)) return "--";
  return `$${val.toFixed(2)}`;
}

function buildPolyline(
  points: Array<{ x: number; y: number | null }>
): string {
  let d = "";
  let drawing = false;
  for (const pt of points) {
    if (pt.y === null || !Number.isFinite(pt.y)) {
      drawing = false;
      continue;
    }
    d += `${drawing ? "L" : "M"} ${pt.x.toFixed(1)} ${pt.y.toFixed(1)} `;
    drawing = true;
  }
  return d.trim();
}

export function SpyTrendSparkline({
  series,
  liveClose = null,
  authoritativeEma = null,
  className = "",
}: SpyTrendSparklineProps) {
  const rawId = useId();
  const areaGradId = `spy-spark-grad-${rawId.replace(/:/g, "")}`;
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const chart = useMemo(() => {
    if (series.length < 2) return null;

    const authEma20 =
      authoritativeEma?.ema20 !== null &&
      authoritativeEma?.ema20 !== undefined &&
      Number.isFinite(authoritativeEma.ema20) &&
      authoritativeEma.ema20 > 0
        ? authoritativeEma.ema20
        : null;
    const authEma30 =
      authoritativeEma?.ema30 !== null &&
      authoritativeEma?.ema30 !== undefined &&
      Number.isFinite(authoritativeEma.ema30) &&
      authoritativeEma.ema30 > 0
        ? authoritativeEma.ema30
        : null;
    const authEma90 =
      authoritativeEma?.ema90 !== null &&
      authoritativeEma?.ema90 !== undefined &&
      Number.isFinite(authoritativeEma.ema90) &&
      authoritativeEma.ema90 > 0
        ? authoritativeEma.ema90
        : null;

    const effective = series.map((pt, idx) => {
      if (idx !== series.length - 1) return pt;
      return {
        ...pt,
        close:
          liveClose !== null && Number.isFinite(liveClose) && liveClose > 0
            ? liveClose
            : pt.close,
        ema20: authEma20 ?? pt.ema20,
        ema30: authEma30 ?? pt.ema30,
        ema90: authEma90 ?? pt.ema90,
      };
    });

    const allValues: number[] = [];
    for (const pt of effective) {
      allValues.push(pt.close);
      if (pt.ema20 !== null) allValues.push(pt.ema20);
      if (pt.ema30 !== null) allValues.push(pt.ema30);
      if (pt.ema90 !== null) allValues.push(pt.ema90);
    }

    const rawMin = Math.min(...allValues);
    const rawMax = Math.max(...allValues);
    const padSpan = Math.max((rawMax - rawMin) * 0.12, 1.5);
    const minVal = rawMin - padSpan;
    const maxVal = rawMax + padSpan;
    const span = Math.max(0.01, maxVal - minVal);

    const plotW = WIDTH - PAD_LEFT - PAD_RIGHT;
    const plotH = HEIGHT - PAD_TOP - PAD_BOTTOM;

    const toX = (i: number) =>
      PAD_LEFT + (i / Math.max(1, effective.length - 1)) * plotW;
    const toY = (v: number) =>
      PAD_TOP + (1 - (v - minVal) / span) * plotH;

    const closeCoords = effective.map((pt, i) => ({ x: toX(i), y: toY(pt.close) }));
    const ema20Coords = effective.map((pt, i) => ({
      x: toX(i),
      y: pt.ema20 !== null ? toY(pt.ema20) : null,
    }));
    const ema30Coords = effective.map((pt, i) => ({
      x: toX(i),
      y: pt.ema30 !== null ? toY(pt.ema30) : null,
    }));
    const ema90Coords = effective.map((pt, i) => ({
      x: toX(i),
      y: pt.ema90 !== null ? toY(pt.ema90) : null,
    }));

    const closePath = buildPolyline(closeCoords);
    const first = closeCoords[0];
    const last = closeCoords[closeCoords.length - 1];
    const baseY = PAD_TOP + plotH;
    const areaPath = `${closePath} L ${last.x.toFixed(1)} ${baseY.toFixed(1)} L ${first.x.toFixed(1)} ${baseY.toFixed(1)} Z`;

    const gridTicks = [0, 0.5, 1].map((ratio) => {
      const value = maxVal - ratio * span;
      return { y: PAD_TOP + ratio * plotH, label: `$${value.toFixed(0)}` };
    });

    return {
      effective,
      closeCoords,
      closePath,
      areaPath,
      ema20Path: buildPolyline(ema20Coords),
      ema30Path: buildPolyline(ema30Coords),
      ema90Path: buildPolyline(ema90Coords),
      gridTicks,
      firstDate: effective[0].date,
      midDate: effective[Math.floor(effective.length / 2)].date,
      lastDate: effective[effective.length - 1].date,
      plotW,
      baseY,
    };
  }, [series, liveClose, authoritativeEma]);

  if (!chart) {
    return (
      <div
        className={`flex h-[156px] items-center justify-center rounded-md border border-kairo-border bg-kairo-elevated/50 font-mono text-[11px] text-kairo-ink-muted ${className}`.trim()}
      >
        Awaiting 60D SPY trend series…
      </div>
    );
  }

  const activeIdx =
    hoverIdx !== null && hoverIdx >= 0 && hoverIdx < chart.effective.length
      ? hoverIdx
      : chart.effective.length - 1;
  const activePoint = chart.effective[activeIdx];
  const activeCoord = chart.closeCoords[activeIdx];

  const handlePointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const relX = ((e.clientX - rect.left) / rect.width) * WIDTH;
    const frac = Math.max(0, Math.min(1, (relX - PAD_LEFT) / chart.plotW));
    const idx = Math.round(frac * (chart.effective.length - 1));
    setHoverIdx(idx);
  };

  return (
    <div className={`space-y-2 ${className}`.trim()}>
      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-kairo-ink-secondary">
          <span className="inline-flex items-center gap-1.5 text-kairo-ink">
            <span className="h-0.5 w-3 rounded-full bg-kairo-ink" aria-hidden="true" />
            Close {formatUsd(activePoint.close)}
          </span>
          <span
            data-testid="sparkline-legend-ema20"
            className="inline-flex items-center gap-1.5"
            style={{ color: "var(--kairo-info)" }}
          >
            <span className="h-0.5 w-3 rounded-full" style={{ backgroundColor: "var(--kairo-info)" }} aria-hidden="true" />
            EMA20 {formatUsd(activePoint.ema20)}
          </span>
          <span
            data-testid="sparkline-legend-ema30"
            className="inline-flex items-center gap-1.5"
            style={{ color: "var(--kairo-gold)" }}
          >
            <span className="h-0.5 w-3 rounded-full" style={{ backgroundColor: "var(--kairo-gold)" }} aria-hidden="true" />
            EMA30 {formatUsd(activePoint.ema30)}
          </span>
          <span
            data-testid="sparkline-legend-ema90"
            className="inline-flex items-center gap-1.5"
            style={{ color: "var(--kairo-caution)" }}
          >
            <span
              className="h-0 w-3 border-t border-dashed"
              style={{ borderColor: "var(--kairo-caution)" }}
              aria-hidden="true"
            />
            EMA90 {formatUsd(activePoint.ema90)}
          </span>
        </div>
        <span className="text-kairo-ink-muted">
          {hoverIdx !== null ? activePoint.date : `${chart.effective.length}D Close`}
        </span>
      </div>

      <div className="overflow-hidden rounded-md border border-kairo-border bg-kairo-elevated/40 p-1.5">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label="SPY 60 trading day close versus EMA20, EMA30, and EMA90"
          data-testid="spy-trend-sparkline"
          className="h-[144px] w-full select-none sm:h-[156px]"
          onPointerMove={handlePointerMove}
          onPointerLeave={() => setHoverIdx(null)}
        >
          <defs>
            <linearGradient id={areaGradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--kairo-gold)" stopOpacity="0.22" />
              <stop offset="100%" stopColor="var(--kairo-gold)" stopOpacity="0" />
            </linearGradient>
          </defs>

          {chart.gridTicks.map((tick) => (
            <g key={tick.label}>
              <line
                x1={PAD_LEFT}
                y1={tick.y}
                x2={WIDTH - PAD_RIGHT}
                y2={tick.y}
                stroke="var(--kairo-border)"
                strokeWidth="1"
                strokeDasharray="2 4"
              />
              <text
                x={WIDTH - PAD_RIGHT + 6}
                y={tick.y + 3}
                fill="var(--kairo-text-muted)"
                fontSize="9"
                fontFamily="var(--font-mono), ui-monospace, monospace"
              >
                {tick.label}
              </text>
            </g>
          ))}

          <path d={chart.areaPath} fill={`url(#${areaGradId})`} />

          {chart.ema90Path && (
            <path
              d={chart.ema90Path}
              fill="none"
              stroke="var(--kairo-caution)"
              strokeWidth="1.25"
              strokeDasharray="4 3"
              opacity="0.9"
            />
          )}

          {chart.ema30Path && (
            <path
              d={chart.ema30Path}
              fill="none"
              stroke="var(--kairo-gold)"
              strokeWidth="1.35"
              opacity="0.95"
            />
          )}

          {chart.ema20Path && (
            <path
              d={chart.ema20Path}
              fill="none"
              stroke="var(--kairo-info)"
              strokeWidth="1.3"
              opacity="0.95"
            />
          )}

          <path
            d={chart.closePath}
            fill="none"
            stroke="var(--kairo-text-primary)"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />

          <line
            x1={activeCoord.x}
            y1={PAD_TOP}
            x2={activeCoord.x}
            y2={chart.baseY}
            stroke="var(--kairo-gold)"
            strokeWidth="1"
            strokeDasharray="2 3"
            opacity={hoverIdx !== null ? 0.7 : 0.25}
          />

          <circle
            cx={activeCoord.x}
            cy={activeCoord.y}
            r="3.5"
            fill="var(--kairo-gold)"
            stroke="var(--kairo-card)"
            strokeWidth="1.5"
          />

          <text
            x={PAD_LEFT}
            y={HEIGHT - 5}
            fill="var(--kairo-text-muted)"
            fontSize="9"
            fontFamily="var(--font-mono), ui-monospace, monospace"
          >
            {chart.firstDate.slice(5)}
          </text>
          <text
            x={PAD_LEFT + chart.plotW / 2}
            y={HEIGHT - 5}
            textAnchor="middle"
            fill="var(--kairo-text-muted)"
            fontSize="9"
            fontFamily="var(--font-mono), ui-monospace, monospace"
          >
            {chart.midDate.slice(5)}
          </text>
          <text
            x={WIDTH - PAD_RIGHT}
            y={HEIGHT - 5}
            textAnchor="end"
            fill="var(--kairo-text-muted)"
            fontSize="9"
            fontFamily="var(--font-mono), ui-monospace, monospace"
          >
            {chart.lastDate.slice(5)}
          </text>
        </svg>
      </div>
    </div>
  );
}
