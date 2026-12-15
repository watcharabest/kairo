"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatedNumber } from "@/components/motion";
import { Sparkline } from "@/components/Sparkline";
import { emitLiveTick, type LiveTickDirection } from "@/lib/liveTickBus";
import {
  deriveUsSparklinePoints,
  fetchAllCryptoSparklines,
  withLiveSparklineTip,
} from "@/lib/sparklineData";
import type {
  BinanceConnectionState,
  BinanceTickerItem,
} from "@/hooks/useBinanceTicker";
import type { QuoteSnapshotItem } from "@/lib/types";

interface LiveMarketTapeProps {
  cryptoTickers: BinanceTickerItem[];
  wsState: BinanceConnectionState;
  usQuotes: QuoteSnapshotItem[];
}

const DEFAULT_US_SYMBOLS = ["SPY", "NVDA", "AAPL", "MSFT"] as const;
const SPARKLINE_CRYPTO_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"] as const;

export function LiveMarketTape({
  cryptoTickers,
  wsState,
  usQuotes,
}: LiveMarketTapeProps) {
  const prevCryptoPricesRef = useRef<Map<string, number>>(new Map());
  const prevUsPricesRef = useRef<Map<string, number>>(new Map());
  const [sparklines, setSparklines] = useState<Record<string, number[]>>({});

  useEffect(() => {
    const controller = new AbortController();
    fetchAllCryptoSparklines(SPARKLINE_CRYPTO_SYMBOLS, controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) {
          setSparklines(data);
        }
      },
    );
    return () => {
      controller.abort();
    };
  }, []);

  useEffect(() => {
    const prevMap = prevCryptoPricesRef.current;
    for (const item of cryptoTickers) {
      if (typeof item.price !== "number" || !Number.isFinite(item.price)) continue;
      const prev = prevMap.get(item.symbol);
      if (prev === undefined || prev !== item.price) {
        const direction: LiveTickDirection =
          prev === undefined
            ? item.direction
            : item.price > prev
              ? "up"
              : "down";
        prevMap.set(item.symbol, item.price);
        emitLiveTick({
          symbol: item.symbol,
          market: "CRYPTO",
          direction,
          price: item.price,
          ts: item.updatedAt ?? Date.now(),
        });
      }
    }
  }, [cryptoTickers]);

  useEffect(() => {
    const prevMap = prevUsPricesRef.current;
    const now = Date.now();
    for (const quote of usQuotes) {
      if (typeof quote.price !== "number" || !Number.isFinite(quote.price)) continue;
      const prev = prevMap.get(quote.symbol);
      if (prev === undefined || prev !== quote.price) {
        const direction: LiveTickDirection =
          prev === undefined ? "flat" : quote.price > prev ? "up" : "down";
        prevMap.set(quote.symbol, quote.price);
        emitLiveTick({
          symbol: quote.symbol,
          market: "US",
          direction,
          price: quote.price,
          ts: now,
        });
      }
    }
  }, [usQuotes]);

  const wsBadge =
    wsState === "live"
      ? {
          dot: "bg-[#10B981]",
          text: "WS LIVE",
          tone: "text-[#10B981] border-emerald-500/30 bg-emerald-500/10",
          pulse: true,
        }
      : wsState === "reconnecting" || wsState === "connecting"
        ? {
            dot: "bg-[#F59E0B]",
            text: wsState === "connecting" ? "WS INIT" : "WS RETRY",
            tone: "text-[#F59E0B] border-amber-500/30 bg-amber-500/10",
            pulse: true,
          }
        : {
            dot: "bg-[#F43F5E]",
            text: "WS OFFLINE",
            tone: "text-[#F43F5E] border-rose-500/30 bg-rose-500/10",
            pulse: false,
          };

  const displayUsQuotes: QuoteSnapshotItem[] =
    usQuotes.length > 0
      ? usQuotes
      : DEFAULT_US_SYMBOLS.map((symbol) => ({
          symbol,
          market: "US" as const,
          price: null,
          timestamp: "",
        }));

  return (
    <section
      aria-label="Live Market Data Tape"
      className="overflow-hidden rounded-lg border border-slate-400/15 bg-[#0B1221]/72 backdrop-blur-md"
    >
      <div className="flex flex-col divide-y divide-[#27272A] xl:flex-row xl:items-center xl:divide-x xl:divide-y-0">
        {/* Live Crypto WebSocket Stream */}
        <div className="flex flex-1 flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-2.5">
          <span
            className={`inline-flex shrink-0 items-center gap-1.5 rounded border px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider ${wsBadge.tone}`}
          >
            <span className="relative flex h-1.5 w-1.5">
              {wsBadge.pulse && (
                <span
                  className={`absolute inline-flex h-full w-full rounded-full ${wsBadge.dot} kairo-heartbeat`}
                />
              )}
              <span className={`relative inline-flex h-1.5 w-1.5 rounded-full ${wsBadge.dot}`} />
            </span>
            {wsBadge.text}
          </span>

          <div className="flex flex-1 flex-wrap items-center gap-x-4 gap-y-1.5">
            {cryptoTickers.map((item) => {
              const pctColor =
                item.changePct === null
                  ? "text-[#71717A]"
                  : item.changePct >= 0
                    ? "text-[#10B981]"
                    : "text-[#F43F5E]";

              return (
                <div
                  key={item.streamSymbol}
                  className="flex items-center gap-1.5 font-mono text-xs tabular-nums"
                >
                  <span className="text-[11px] font-semibold text-[#A1A1AA]">
                    {item.symbol}
                  </span>
                  <AnimatedNumber
                    value={item.price}
                    prefix="$"
                    format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                    flashOnChange
                    className="px-1 py-0.5 font-semibold text-[#FAFAFA]"
                  />
                  <AnimatedNumber
                    value={item.changePct}
                    suffix="%"
                    format={{
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                      signDisplay: "exceptZero",
                    }}
                    flashOnChange
                    className={`text-[11px] ${pctColor}`}
                  />
                  <Sparkline
                    points={withLiveSparklineTip(
                      sparklines[item.streamSymbol] ?? [],
                      item.price,
                    )}
                    trend={
                      item.changePct === null
                        ? "flat"
                        : item.changePct > 0
                          ? "up"
                          : item.changePct < 0
                            ? "down"
                            : "flat"
                    }
                    width={48}
                    height={16}
                    ariaLabel={`${item.symbol} 24h sparkline`}
                  />
                </div>
              );
            })}
          </div>
        </div>

        {/* Latest US Equity Snapshot */}
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 bg-[#09090B]/40 px-3.5 py-2.5 xl:shrink-0">
          <span className="inline-flex shrink-0 items-center gap-1.5 rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] font-semibold tracking-wider text-[#A1A1AA]">
            <span className="h-1.5 w-1.5 rounded-full bg-[#06B6D4]" />
            US SNAPSHOT
          </span>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
            {displayUsQuotes.map((quote) => (
              <div
                key={quote.symbol}
                className="flex items-center gap-1.5 font-mono text-xs tabular-nums"
              >
                <span className="text-[11px] font-semibold text-[#A1A1AA]">
                  {quote.symbol}
                </span>
                <AnimatedNumber
                  value={quote.price}
                  prefix="$"
                  format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                  flashOnChange
                  className="font-semibold text-[#FAFAFA]"
                />
                <Sparkline
                  points={deriveUsSparklinePoints(quote)}
                  trend="flat"
                  width={36}
                  height={16}
                  ariaLabel={`${quote.symbol} snapshot baseline`}
                />
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
