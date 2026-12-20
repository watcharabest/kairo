"use client";

import type { LivePickStatus } from "@/lib/types";

interface PickPriceBarProps {
  isShort: boolean;
  stopLoss: number;
  entryLow: number;
  entryHigh: number;
  targetPrice: number;
  livePrice: number | null;
  referencePrice: number | null;
  liveStatus: LivePickStatus;
  distanceToEntryPct?: number | null;
  isSlBroken: boolean;
}

function formatAxisPrice(val: number): string {
  if (!Number.isFinite(val)) return "--";
  const decimals = Math.abs(val) < 10 ? 4 : 2;
  return val.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function clampPct(pct: number): number {
  return Math.max(0, Math.min(100, pct));
}

export function PickPriceBar({
  isShort,
  stopLoss,
  entryLow,
  entryHigh,
  targetPrice,
  livePrice,
  referencePrice,
  liveStatus,
  distanceToEntryPct,
  isSlBroken,
}: PickPriceBarProps) {
  const span = isShort ? stopLoss - targetPrice : targetPrice - stopLoss;
  if (!Number.isFinite(span) || span <= 1e-12) {
    return null;
  }

  const toPct = (price: number): number =>
    isShort
      ? ((stopLoss - price) / span) * 100
      : ((price - stopLoss) / span) * 100;

  const zoneLow = Math.min(entryLow, entryHigh);
  const zoneHigh = Math.max(entryLow, entryHigh);
  const pctA = toPct(zoneLow);
  const pctB = toPct(zoneHigh);
  const zoneStartPct = clampPct(Math.min(pctA, pctB));
  const zoneEndPct = clampPct(Math.max(pctA, pctB));
  const zoneWidthPct = Math.max(4, zoneEndPct - zoneStartPct);

  const hasLive =
    livePrice !== null && Number.isFinite(livePrice) && livePrice > 0;
  const hasRef =
    !hasLive &&
    referencePrice !== null &&
    Number.isFinite(referencePrice) &&
    referencePrice > 0;
  const activePrice = hasLive ? livePrice : hasRef ? referencePrice : null;
  const markerSource: "LIVE" | "REF" | null = hasLive
    ? "LIVE"
    : hasRef
      ? "REF"
      : null;

  const rawMarkerPct = activePrice !== null ? toPct(activePrice) : null;
  const clampedMarkerPct =
    rawMarkerPct !== null ? clampPct(rawMarkerPct) : null;
  const isBelowSl = rawMarkerPct !== null && rawMarkerPct < 0;
  const isAboveTp = rawMarkerPct !== null && rawMarkerPct > 100;
  const inZoneByPrice =
    activePrice !== null && activePrice >= zoneLow && activePrice <= zoneHigh;
  const isInZone =
    !isSlBroken &&
    !isBelowSl &&
    (inZoneByPrice || (hasLive && liveStatus === "IN_ZONE"));

  let statusLabel = "AWAITING PRICE";
  let statusClass = "text-kairo-ink-muted";

  if (isSlBroken || isBelowSl) {
    statusLabel = "SL BREACHED";
    statusClass = "text-kairo-negative";
  } else if (isInZone) {
    statusLabel = "IN ZONE";
    statusClass = "text-kairo-positive";
  } else if (isAboveTp) {
    statusLabel = "TARGET HIT";
    statusClass = "text-kairo-positive";
  } else if (activePrice !== null) {
    if (
      hasLive &&
      distanceToEntryPct !== null &&
      distanceToEntryPct !== undefined &&
      Number.isFinite(distanceToEntryPct)
    ) {
      const sign = distanceToEntryPct > 0 ? "+" : "";
      statusLabel = `${sign}${distanceToEntryPct.toFixed(1)}% TO ZONE`;
      statusClass =
        liveStatus === "BELOW_ZONE" ? "text-kairo-caution" : "text-kairo-info";
    } else {
      const nearestEdge =
        Math.abs(activePrice - zoneLow) <= Math.abs(activePrice - zoneHigh)
          ? zoneLow
          : zoneHigh;
      const distPct = ((activePrice - nearestEdge) / nearestEdge) * 100;
      const sign = distPct > 0 ? "+" : "";
      statusLabel = `${sign}${distPct.toFixed(1)}% TO ZONE`;
      statusClass = "text-kairo-ink-secondary";
    }
  }

  let slBufferText = "SL --";
  if (isSlBroken || isBelowSl) {
    slBufferText = "SL BREACHED";
  } else if (activePrice !== null && stopLoss > 0) {
    const bufferPct = isShort
      ? ((stopLoss - activePrice) / activePrice) * 100
      : ((activePrice - stopLoss) / activePrice) * 100;
    if (Number.isFinite(bufferPct)) {
      slBufferText = `SL BUFFER ${Math.max(0, bufferPct).toFixed(1)}%`;
    }
  }

  const markerPinClass =
    isSlBroken || isBelowSl
      ? "bg-kairo-negative"
      : isInZone || isAboveTp
        ? "bg-kairo-positive"
        : markerSource === "LIVE"
          ? "bg-[#FAFAFA]"
          : "bg-[#A1A1AA]";

  const ariaSummary = `${isShort ? "SHORT" : "LONG"} price ladder: Stop-Loss ${formatAxisPrice(
    stopLoss
  )}, Entry Zone ${formatAxisPrice(zoneLow)} to ${formatAxisPrice(
    zoneHigh
  )}, Target ${formatAxisPrice(targetPrice)}${
    activePrice !== null
      ? `, ${markerSource} price ${formatAxisPrice(activePrice)}`
      : ""
  }.`;

  return (
    <div
      role="img"
      aria-label={ariaSummary}
      className="min-w-0 space-y-1.5 rounded-lg border border-kairo-border/80 bg-kairo-canvas/70 px-3 py-2.5"
    >
      <div className="flex items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
        <div className="flex min-w-0 items-center gap-1.5">
          {markerSource && (
            <span
              className={`inline-flex shrink-0 items-center gap-1 rounded border px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider ${
                markerSource === "LIVE"
                  ? "border-kairo-positive/35 bg-kairo-positive/10 text-kairo-positive"
                  : "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  markerSource === "LIVE" ? "bg-kairo-positive" : "bg-[#71717A]"
                }`}
              />
              {markerSource}
            </span>
          )}
          <span className={`truncate font-semibold tracking-wide ${statusClass}`}>
            {statusLabel}
          </span>
        </div>

        <span
          className={`shrink-0 text-[10px] ${
            isSlBroken || isBelowSl ? "font-semibold text-kairo-negative" : "text-kairo-ink-muted"
          }`}
        >
          {slBufferText}
        </span>
      </div>

      <div className="relative h-2.5 w-full rounded-full border border-kairo-border bg-kairo-canvas">
        {/* Risk zone (SL -> Entry Zone) */}
        <div
          className="absolute inset-y-0 left-0 rounded-l-full bg-rose-500/15"
          style={{ width: `${zoneStartPct}%` }}
        />

        {/* Reward zone (Entry Zone -> Target) */}
        <div
          className="absolute inset-y-0 right-0 rounded-r-full bg-emerald-500/15"
          style={{ width: `${Math.max(0, 100 - (zoneStartPct + zoneWidthPct))}%` }}
        />

        {/* Entry Zone Band */}
        <div
          className={`absolute inset-y-0 border-x ${
            isInZone
              ? "border-kairo-positive/80 bg-kairo-positive/35"
              : "border-kairo-info/70 bg-kairo-info/30"
          }`}
          style={{
            left: `${zoneStartPct}%`,
            width: `${zoneWidthPct}%`,
          }}
        />

        {/* GPU-composited Current / Reference Price Marker */}
        {clampedMarkerPct !== null && (
          <div className="pointer-events-none absolute inset-0 overflow-visible">
            <div
              className="h-full w-full transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none"
              style={{ transform: `translate3d(${clampedMarkerPct}%, 0, 0)` }}
            >
              <span
                className={`absolute left-0 top-1/2 h-4 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full border border-[#09090B] ${markerPinClass}`}
              />
            </div>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
        <span className="shrink-0 font-medium text-kairo-negative">
          SL {formatAxisPrice(stopLoss)}
        </span>
        <span className="min-w-0 truncate text-center text-kairo-ink-secondary">
          ZONE {formatAxisPrice(zoneLow)}-{formatAxisPrice(zoneHigh)}
        </span>
        <span className="shrink-0 font-medium text-kairo-positive">
          TP {formatAxisPrice(targetPrice)}
        </span>
      </div>
    </div>
  );
}
