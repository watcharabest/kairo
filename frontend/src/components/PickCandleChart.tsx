"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  createChart,
  LineSeries,
  LineStyle,
  type UTCTimestamp,
} from "lightweight-charts";
import { getApiBaseUrl } from "@/lib/supabase";
import type { Market, MarketCandle, MarketCandlesResponse } from "@/lib/types";

interface PickCandleChartProps {
  symbol: string;
  market: Market;
  entryLow: number;
  entryHigh: number;
  stopLoss: number;
  targetPrice: number;
  limit?: number;
}

export function PickCandleChart({
  symbol,
  market,
  entryLow,
  entryHigh,
  stopLoss,
  targetPrice,
  limit = 90,
}: PickCandleChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [candles, setCandles] = useState<MarketCandle[]>([]);
  const [timeframe, setTimeframe] = useState<"1d" | "4h">(
    market === "CRYPTO" ? "4h" : "1d"
  );
  const [cached, setCached] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const loadCandles = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const url = `${getApiBaseUrl()}/api/market/candles?symbol=${encodeURIComponent(
        symbol
      )}&market=${encodeURIComponent(market)}&limit=${limit}`;
      const res = await fetch(url, {
        method: "GET",
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (!res.ok) {
        const text = await res.text();
        throw new Error(`HTTP ${res.status}: ${text || res.statusText}`);
      }
      const payload = (await res.json()) as MarketCandlesResponse;
      if (!Array.isArray(payload.candles) || payload.candles.length === 0) {
        throw new Error("No candle data returned for this symbol.");
      }
      setCandles(payload.candles);
      setTimeframe(payload.timeframe);
      setCached(Boolean(payload.cached));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load candles");
    } finally {
      setLoading(false);
    }
  }, [symbol, market, limit]);

  useEffect(() => {
    void loadCandles();
  }, [loadCandles]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || loading || error || candles.length === 0) return;

    const getChartHeight = () =>
      typeof window !== "undefined" && window.innerWidth < 640 ? 220 : 260;

    const chart = createChart(el, {
      width: el.clientWidth || 340,
      height: getChartHeight(),
      layout: {
        background: { type: ColorType.Solid, color: "#09090B" },
        textColor: "#A1A1AA",
        fontFamily:
          "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
        fontSize: 10,
      },
      grid: {
        vertLines: { color: "#18181B" },
        horzLines: { color: "#18181B" },
      },
      crosshair: {
        vertLine: {
          color: "#3F3F46",
          labelBackgroundColor: "#18181B",
        },
        horzLine: {
          color: "#3F3F46",
          labelBackgroundColor: "#18181B",
        },
      },
      rightPriceScale: {
        borderColor: "#27272A",
      },
      timeScale: {
        borderColor: "#27272A",
        timeVisible: timeframe === "4h",
        secondsVisible: false,
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#10B981",
      downColor: "#F43F5E",
      borderVisible: false,
      wickUpColor: "#10B981",
      wickDownColor: "#F43F5E",
    });

    candleSeries.setData(
      candles.map((c) => ({
        time: c.time as UTCTimestamp,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      }))
    );

    const ema20Points = candles
      .filter((c): c is MarketCandle & { ema20: number } => c.ema20 !== null)
      .map((c) => ({ time: c.time as UTCTimestamp, value: c.ema20 }));

    if (ema20Points.length > 0) {
      const ema20Series = chart.addSeries(LineSeries, {
        color: "#22D3EE",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      ema20Series.setData(ema20Points);
    }

    const ema50Points = candles
      .filter((c): c is MarketCandle & { ema50: number } => c.ema50 !== null)
      .map((c) => ({ time: c.time as UTCTimestamp, value: c.ema50 }));

    if (ema50Points.length > 0) {
      const ema50Series = chart.addSeries(LineSeries, {
        color: "#F59E0B",
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      ema50Series.setData(ema50Points);
    }

    if (Number.isFinite(targetPrice) && targetPrice > 0) {
      candleSeries.createPriceLine({
        price: targetPrice,
        color: "#10B981",
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: "TP",
      });
    }

    if (Number.isFinite(entryHigh) && entryHigh > 0) {
      candleSeries.createPriceLine({
        price: entryHigh,
        color: "#22D3EE",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: "ENTRY H",
      });
    }

    if (Number.isFinite(entryLow) && entryLow > 0) {
      candleSeries.createPriceLine({
        price: entryLow,
        color: "#F59E0B",
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: "ENTRY L",
      });
    }

    if (Number.isFinite(stopLoss) && stopLoss > 0) {
      candleSeries.createPriceLine({
        price: stopLoss,
        color: "#F43F5E",
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: "SL",
      });
    }

    chart.timeScale().fitContent();

    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const nextWidth = Math.floor(entry.contentRect.width);
      if (nextWidth > 0) {
        chart.applyOptions({ width: nextWidth, height: getChartHeight() });
      }
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [candles, timeframe, entryLow, entryHigh, stopLoss, targetPrice, loading, error]);

  return (
    <div className="overflow-hidden rounded-lg border border-[#27272A] bg-[#09090B]">
      {/* Compact Header Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#27272A] bg-[#111114] px-3 py-2 font-mono text-[10px]">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-semibold uppercase text-[#FAFAFA]">
            {timeframe.toUpperCase()}
          </span>
          <span className="inline-flex items-center gap-1 text-[#22D3EE]">
            <span className="h-0.5 w-2.5 bg-[#22D3EE]" />
            EMA20
          </span>
          <span className="inline-flex items-center gap-1 text-[#F59E0B]">
            <span className="h-0.5 w-2.5 bg-[#F59E0B]" />
            EMA50
          </span>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[#71717A] tabular-nums">
            {candles.length > 0 ? `${candles.length} BARS` : "---"}
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 font-semibold uppercase tracking-wider ${
              cached
                ? "border-cyan-500/30 bg-cyan-950/30 text-[#22D3EE]"
                : "border-emerald-500/30 bg-emerald-950/30 text-[#10B981]"
            }`}
          >
            {cached ? "CACHED" : "LIVE"}
          </span>
        </div>
      </div>

      {/* Chart Canvas / States */}
      {loading ? (
        <div className="flex h-[220px] flex-col items-center justify-center gap-2 px-4 font-mono text-[11px] text-[#71717A] sm:h-[260px]">
          <div className="h-24 w-full animate-pulse rounded bg-[#18181B]" />
          <span>LOADING {symbol} {timeframe.toUpperCase()} CANDLES...</span>
        </div>
      ) : error ? (
        <div className="flex h-[220px] flex-col items-center justify-center gap-2.5 px-4 text-center font-mono text-xs sm:h-[260px]">
          <p className="text-[#F43F5E]">{error}</p>
          <button
            type="button"
            onClick={() => void loadCandles()}
            className="inline-flex min-h-[40px] items-center justify-center rounded-md border border-[#27272A] bg-[#18181B] px-3.5 py-2 text-[11px] font-medium uppercase tracking-wider text-[#FAFAFA] transition-colors hover:border-zinc-600 hover:bg-[#27272A] active:translate-y-px"
          >
            RETRY CHART
          </button>
        </div>
      ) : (
        <div ref={containerRef} className="h-[220px] w-full sm:h-[260px]" />
      )}
    </div>
  );
}
