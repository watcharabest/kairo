"use client";

import { useEffect, useRef } from "react";
import { AnimatedNumber } from "@/components/motion";
import { Sparkline } from "@/components/Sparkline";
import { emitLiveTick, type LiveTickDirection } from "@/lib/liveTickBus";
import { deriveUsSparklinePoints } from "@/lib/sparklineData";
import type { QuoteSnapshotItem } from "@/lib/types";

interface LiveMarketTapeProps {
  usQuotes: QuoteSnapshotItem[];
}

export function LiveMarketTape({ usQuotes }: LiveMarketTapeProps) {
  const prevUsPricesRef = useRef<Map<string, number>>(new Map());

  const pricedQuotes = usQuotes.filter(
    (q) => typeof q.price === "number" && Number.isFinite(q.price) && q.price > 0
  );

  useEffect(() => {
    const prevMap = prevUsPricesRef.current;
    const now = Date.now();
    for (const quote of pricedQuotes) {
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
  }, [pricedQuotes]);

  return (
    <section
      aria-label="US Equities Market Snapshot Tape"
      className="overflow-hidden rounded-lg border border-[#27272A] bg-[#111114]"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-2.5">
        <span className="inline-flex shrink-0 items-center gap-1.5 rounded border border-[#27272A] bg-[#18181B] px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-[#22D3EE]">
          <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#22D3EE]" />
          US Scan Snapshot
        </span>

        {pricedQuotes.length === 0 ? (
          <span className="font-mono text-xs text-[#71717A]">
            Awaiting latest US scan quotes
          </span>
        ) : (
          <div className="flex flex-1 flex-wrap items-center gap-x-5 gap-y-1.5">
            {pricedQuotes.map((quote) => (
              <div
                key={quote.symbol}
                className="flex items-center gap-1.5 font-mono text-xs tabular-nums"
              >
                <span
                  translate="no"
                  className="text-[11px] font-semibold text-[#A1A1AA]"
                >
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
                  width={38}
                  height={16}
                  ariaLabel={`${quote.symbol} snapshot baseline`}
                />
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
