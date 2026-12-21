"use client";

import { useId } from "react";

export type SparklineTrend = "up" | "down" | "flat";

export interface SparklineProps {
  points: number[];
  width?: number;
  height?: number;
  trend?: SparklineTrend;
  ariaLabel?: string;
  className?: string;
}

const TREND_COLORS: Record<SparklineTrend, string> = {
  up: "var(--kairo-positive)",
  down: "var(--kairo-negative)",
  flat: "var(--kairo-text-muted)",
};

export function Sparkline({
  points,
  width = 52,
  height = 18,
  trend = "flat",
  ariaLabel,
  className,
}: SparklineProps) {
  const rawId = useId();
  const gradientId = `sparkline-grad-${rawId.replace(/:/g, "")}`;
  const strokeColor = TREND_COLORS[trend];

  const valid = points.filter((p) => typeof p === "number" && Number.isFinite(p));
  const midY = Number((height / 2).toFixed(2));

  if (valid.length < 2) {
    return (
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        data-testid="market-sparkline"
        role="img"
        aria-label={ariaLabel ?? "24 hour price sparkline"}
        className={`shrink-0 overflow-visible ${className ?? ""}`.trim()}
      >
        <path
          d={`M 1 ${midY} L ${Math.max(1, width - 1)} ${midY}`}
          stroke="var(--kairo-border-strong)"
          strokeDasharray="2 2"
          strokeWidth={1.25}
          vectorEffect="non-scaling-stroke"
          fill="none"
        />
      </svg>
    );
  }

  const pad = 2;
  const usableHeight = Math.max(1, height - pad * 2);
  const min = Math.min(...valid);
  const max = Math.max(...valid);
  const span = max - min;

  const coords = valid.map((val, idx) => {
    const x =
      valid.length === 1
        ? width / 2
        : 1 + (idx / (valid.length - 1)) * Math.max(1, width - 2);
    const y =
      span === 0
        ? midY
        : pad + (1 - (val - min) / span) * usableHeight;
    return {
      x: Number(x.toFixed(2)),
      y: Number(y.toFixed(2)),
    };
  });

  const linePath = coords
    .map((pt, idx) => `${idx === 0 ? "M" : "L"} ${pt.x} ${pt.y}`)
    .join(" ");

  const first = coords[0];
  const last = coords[coords.length - 1];
  const areaPath = `${linePath} L ${last.x} ${height} L ${first.x} ${height} Z`;

  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      data-testid="market-sparkline"
      role="img"
      aria-label={ariaLabel ?? "24 hour price sparkline"}
      className={`shrink-0 overflow-visible ${className ?? ""}`.trim()}
    >
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={strokeColor} stopOpacity={0.14} />
          <stop offset="100%" stopColor={strokeColor} stopOpacity={0} />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${gradientId})`} stroke="none" />
      <path
        d={linePath}
        stroke={strokeColor}
        strokeWidth={1.25}
        vectorEffect="non-scaling-stroke"
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
    </svg>
  );
}
