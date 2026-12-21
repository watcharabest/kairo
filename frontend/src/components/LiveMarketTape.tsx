"use client";

import { useEffect, useMemo, useRef } from "react";
import { AnimatedNumber } from "@/components/motion";
import { useLiveMarketQuotes } from "@/hooks/useLiveMarketQuotes";
import { emitLiveTick, type LiveTickDirection } from "@/lib/liveTickBus";
import type { QuoteSnapshotItem } from "@/lib/types";
import type { LiveQuoteEntry, UsMarketSessionInfo } from "@/lib/usDeskMath";

export interface LiveMarketTapeFeedOverride {
  quotes: Record<string, LiveQuoteEntry>;
  session: UsMarketSessionInfo;
  lastFetchedAt: string | null;
}

interface LiveMarketTapeProps {
  usQuotes: QuoteSnapshotItem[];
  liveFeedOverride?: LiveMarketTapeFeedOverride;
}

export function LiveMarketTape({
  usQuotes,
  liveFeedOverride,
}: LiveMarketTapeProps) {
  const prevUsPricesRef = useRef<Map<string, number>>(new Map());

  const watchSymbols = useMemo(() => {
    const syms: string[] = ["SPY"];
    for (const q of usQuotes) {
      if (q.symbol && !syms.includes(q.symbol.toUpperCase())) {
        syms.push(q.symbol.toUpperCase());
      }
      if (syms.length >= 6) break;
    }
    return syms;
  }, [usQuotes]);

  const localLiveFeed = useLiveMarketQuotes({
    symbols: watchSymbols,
    includeSeries: false,
    enabled: !liveFeedOverride,
  });

  const liveFeed = liveFeedOverride ?? localLiveFeed;

  const mergedQuotes = useMemo(() => {
    const bySym = new Map<string, QuoteSnapshotItem & { changePct: number | null; liveSource: "finnhub" | "supabase" }>();
    for (const q of usQuotes) {
      if (typeof q.price !== "number" || !Number.isFinite(q.price) || q.price <= 0) continue;
      const sym = q.symbol.toUpperCase();
      bySym.set(sym, { ...q, symbol: sym, changePct: null, liveSource: "supabase" });
    }
    for (const [sym, lq] of Object.entries(liveFeed.quotes)) {
      if (!Number.isFinite(lq.price) || lq.price <= 0) continue;
      bySym.set(sym, {
        symbol: sym,
        market: "US",
        price: lq.price,
        timestamp: lq.quoteTimeUtc ?? liveFeed.lastFetchedAt ?? new Date().toISOString(),
        changePct: lq.changePct,
        liveSource: lq.source,
      });
    }
    return Array.from(bySym.values());
  }, [usQuotes, liveFeed.quotes, liveFeed.lastFetchedAt]);

  useEffect(() => {
    const prevMap = prevUsPricesRef.current;
    const now = Date.now();
    for (const quote of mergedQuotes) {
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
  }, [mergedQuotes]);

  const session = liveFeed.session;

  return (
    <section
      aria-label="US Equities Live Market Tape"
      className="kairo-bento-card overflow-hidden rounded-xl"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-2.5">
        <span
          className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider ${
            session.isOpen
              ? "kairo-tone-positive"
              : "kairo-gold-pill"
          }`}
        >
          <span
            aria-hidden="true"
            className={`h-1.5 w-1.5 rounded-full ${
              session.isOpen ? "bg-kairo-positive kairo-heartbeat" : "bg-kairo-gold"
            }`}
          />
          {session.isOpen ? session.shortLabel : "LAST SESSION \u00B7 EOD"}
        </span>

        {mergedQuotes.length === 0 ? (
          <span className="font-mono text-xs text-kairo-ink-muted">
            Awaiting latest US quotes…
          </span>
        ) : (
          <div className="flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 sm:w-auto sm:flex-1 sm:gap-x-5">
            {mergedQuotes.map((quote) => {
              return (
                <div
                  key={quote.symbol}
                  className="flex items-center gap-1.5 font-mono text-xs tabular-nums"
                >
                  <span
                    translate="no"
                    className="text-[11px] font-semibold text-kairo-ink-secondary"
                  >
                    {quote.symbol}
                  </span>
                  <AnimatedNumber
                    value={quote.price}
                    prefix="$"
                    format={{ minimumFractionDigits: 2, maximumFractionDigits: 2 }}
                    flashOnChange
                    className="font-semibold text-kairo-ink"
                  />
                  {quote.changePct !== null ? (
                    <span
                      className={`text-[10px] font-semibold ${
                        quote.changePct >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                      }`}
                    >
                      {quote.changePct >= 0 ? "+" : ""}
                      {quote.changePct.toFixed(2)}%
                    </span>
                  ) : (
                    <span
                      data-testid="market-tape-eod"
                      className="rounded border border-kairo-border bg-kairo-elevated px-1 py-0.5 text-[9px] font-medium uppercase tracking-wider text-kairo-ink-muted"
                    >
                      EOD
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
