"use client";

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

function formatCryptoPrice(symbol: string, price: number | null): string {
  if (price === null) return "--";
  if (symbol === "BTC" || price >= 1000) {
    return price.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }
  return price.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function formatUsPrice(price: number | null): string {
  if (price === null) return "--";
  return price.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

const DEFAULT_US_SYMBOLS = ["SPY", "NVDA", "AAPL", "MSFT"] as const;

export function LiveMarketTape({
  cryptoTickers,
  wsState,
  usQuotes,
}: LiveMarketTapeProps) {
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
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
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
              const flashClass =
                item.direction === "up"
                  ? "kairo-tick-up"
                  : item.direction === "down"
                    ? "kairo-tick-down"
                    : "";
              const pctColor =
                item.changePct === null
                  ? "text-[#71717A]"
                  : item.changePct >= 0
                    ? "text-[#10B981]"
                    : "text-[#F43F5E]";

              return (
                <div
                  key={item.streamSymbol}
                  className="flex items-baseline gap-1.5 font-mono text-xs tabular-nums"
                >
                  <span className="text-[11px] font-semibold text-[#A1A1AA]">
                    {item.symbol}
                  </span>
                  <span
                    key={`${item.streamSymbol}-${item.tickSeq}`}
                    className={`rounded px-1 py-0.5 font-semibold text-[#FAFAFA] ${flashClass}`}
                  >
                    ${formatCryptoPrice(item.symbol, item.price)}
                  </span>
                  <span className={`text-[11px] ${pctColor}`}>
                    {item.changePct === null
                      ? "--"
                      : `${item.changePct >= 0 ? "+" : ""}${item.changePct.toFixed(2)}%`}
                  </span>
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
                className="flex items-baseline gap-1.5 font-mono text-xs tabular-nums"
              >
                <span className="text-[11px] font-semibold text-[#A1A1AA]">
                  {quote.symbol}
                </span>
                <span className="font-semibold text-[#FAFAFA]">
                  {quote.price !== null ? `$${formatUsPrice(quote.price)}` : "--"}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
