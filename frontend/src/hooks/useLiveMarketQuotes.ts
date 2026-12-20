"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getUsMarketSession,
  type LiveQuoteEntry,
  type LiveQuotesResponse,
  type SpySeriesPoint,
  type UsMarketSessionInfo,
} from "@/lib/usDeskMath";

interface UseLiveMarketQuotesOptions {
  symbols: string[];
  includeSeries?: boolean;
  enabled?: boolean;
}

const DEFAULT_POLL_MS = 10_000;
const SESSION_CHECK_MS = 60_000;

function normalizeSymbolsKey(symbols: string[]): string {
  const cleaned = new Set<string>(["SPY"]);
  for (const raw of symbols) {
    const sym = String(raw || "").trim().toUpperCase();
    if (/^[A-Z][A-Z0-9.-]{0,9}$/.test(sym)) {
      cleaned.add(sym);
      if (cleaned.size >= 8) break;
    }
  }
  return Array.from(cleaned).sort().join(",");
}

export function useLiveMarketQuotes({
  symbols,
  includeSeries = true,
  enabled = true,
}: UseLiveMarketQuotesOptions) {
  const symbolsKey = useMemo(() => normalizeSymbolsKey(symbols), [symbols]);
  const [quotes, setQuotes] = useState<Record<string, LiveQuoteEntry>>({});
  const [spySeries, setSpySeries] = useState<SpySeriesPoint[]>([]);
  const [session, setSession] = useState<UsMarketSessionInfo>(() => getUsMarketSession());
  const [source, setSource] = useState<"finnhub" | "mixed" | "supabase">("supabase");
  const [finnhubConfigured, setFinnhubConfigured] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(enabled);
  const [lastFetchedAt, setLastFetchedAt] = useState<string | null>(null);
  const [isVisible, setIsVisible] = useState<boolean>(true);

  const mountedRef = useRef(true);
  const hasLoadedSeriesRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    const syncVisibility = () => {
      if (typeof document !== "undefined") {
        setIsVisible(document.visibilityState === "visible");
      }
    };
    syncVisibility();
    document.addEventListener("visibilitychange", syncVisibility);

    const sessionTimer = setInterval(() => {
      if (mountedRef.current) {
        setSession(getUsMarketSession());
      }
    }, SESSION_CHECK_MS);

    return () => {
      mountedRef.current = false;
      document.removeEventListener("visibilitychange", syncVisibility);
      clearInterval(sessionTimer);
    };
  }, []);

  const fetchQuotes = useCallback(
    async (opts?: { forceSeries?: boolean }) => {
      if (!enabled) return;
      const wantSeries = includeSeries && (Boolean(opts?.forceSeries) || !hasLoadedSeriesRef.current);
      const url = `/api/market/live-quotes?symbols=${encodeURIComponent(symbolsKey)}&includeSeries=${wantSeries ? "1" : "0"}`;
      try {
        const res = await fetch(url, {
          method: "GET",
          headers: { Accept: "application/json" },
          cache: "no-store",
        });
        if (!res.ok) return;
        const data = (await res.json()) as LiveQuotesResponse;
        if (!mountedRef.current || data.status !== "ok") return;
        setQuotes((prev) => ({ ...prev, ...data.quotes }));
        if (wantSeries && Array.isArray(data.spySeries) && data.spySeries.length > 0) {
          setSpySeries(data.spySeries);
          hasLoadedSeriesRef.current = true;
        }
        setSession(data.session);
        setSource(data.source);
        setFinnhubConfigured(Boolean(data.finnhubConfigured));
        setLastFetchedAt(data.generatedAt);
      } catch {
        // Keep previous truthful snapshot cleanly on transient errors
      } finally {
        if (mountedRef.current) {
          setLoading(false);
        }
      }
    },
    [enabled, includeSeries, symbolsKey]
  );

  // Initial fetch once per symbol-set change
  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    void fetchQuotes({ forceSeries: includeSeries && !hasLoadedSeriesRef.current });
  }, [enabled, includeSeries, fetchQuotes]);

  // Honest market-hours + visibility-aware polling (strictly paused when CLOSED or hidden)
  useEffect(() => {
    if (!enabled || !session.isOpen || !isVisible) {
      return;
    }
    const intervalMs = session.pollIntervalMs ?? DEFAULT_POLL_MS;
    const timer = setInterval(() => {
      void fetchQuotes({ forceSeries: false });
    }, intervalMs);
    return () => clearInterval(timer);
  }, [enabled, session.isOpen, session.pollIntervalMs, isVisible, fetchQuotes]);

  const refresh = useCallback(async () => {
    await fetchQuotes({ forceSeries: includeSeries });
  }, [fetchQuotes, includeSeries]);

  return {
    quotes,
    spySeries,
    session,
    source,
    finnhubConfigured,
    loading,
    lastFetchedAt,
    refresh,
  };
}
