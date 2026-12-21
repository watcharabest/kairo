import { NextRequest, NextResponse } from "next/server";
import { createClient } from "@supabase/supabase-js";
import {
  computeEmaSeries,
  getUsMarketSession,
  type LiveQuoteEntry,
  type LiveQuotesResponse,
  type SpySeriesPoint,
} from "@/lib/usDeskMath";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const FINNHUB_BASE_URL = "https://finnhub.io/api/v1";
const QUOTE_CACHE_TTL_MS = 9_000;
const SERIES_CACHE_TTL_MS = 20 * 60_000;
const SUPABASE_FALLBACK_TTL_MS = 30_000;
const RATE_LIMIT_MAX_CALLS = 45;
const RATE_LIMIT_WINDOW_MS = 60_000;
const MAX_SYMBOLS = 8;
const SYMBOL_RE = /^[A-Z][A-Z0-9.-]{0,9}$/;
const SERIES_POINTS_COUNT = 60;

interface CacheEntry<T> {
  expiresAt: number;
  value: T;
}

const quoteCache = new Map<string, CacheEntry<LiveQuoteEntry>>();
let spySeriesCache: CacheEntry<SpySeriesPoint[]> | null = null;
let supabaseFallbackCache: CacheEntry<Record<string, LiveQuoteEntry>> | null = null;
const finnhubTimestamps: number[] = [];

function canAcquireFinnhubSlot(nowMs: number): boolean {
  const cutoff = nowMs - RATE_LIMIT_WINDOW_MS;
  while (finnhubTimestamps.length > 0 && finnhubTimestamps[0] <= cutoff) {
    finnhubTimestamps.shift();
  }
  if (finnhubTimestamps.length >= RATE_LIMIT_MAX_CALLS) {
    return false;
  }
  finnhubTimestamps.push(nowMs);
  return true;
}

function toFiniteNumber(raw: unknown): number | null {
  if (raw === null || raw === undefined) return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

function toPositiveNumber(raw: unknown): number | null {
  const n = toFiniteNumber(raw);
  return n !== null && n > 0 ? n : null;
}

function parseSymbols(raw: string | null): string[] {
  const result: string[] = ["SPY"];
  const seen = new Set<string>(["SPY"]);
  if (raw) {
    for (const part of raw.split(",")) {
      const sym = part.trim().toUpperCase();
      if (!sym || seen.has(sym) || !SYMBOL_RE.test(sym)) continue;
      seen.add(sym);
      result.push(sym);
      if (result.length >= MAX_SYMBOLS) break;
    }
  }
  return result;
}

function formatNyDateIso(unixSeconds: number): string {
  try {
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date(unixSeconds * 1000));
    const map: Record<string, string> = {};
    for (const p of parts) {
      map[p.type] = p.value;
    }
    if (map.year && map.month && map.day) {
      return `${map.year}-${map.month}-${map.day}`;
    }
  } catch {
    // Fallback to UTC ISO slice
  }
  return new Date(unixSeconds * 1000).toISOString().slice(0, 10);
}

async function fetchFinnhubQuote(symbol: string, apiKey: string): Promise<LiveQuoteEntry | null> {
  const nowMs = Date.now();
  const cached = quoteCache.get(symbol);
  if (cached && cached.expiresAt > nowMs) {
    return cached.value;
  }

  if (!canAcquireFinnhubSlot(nowMs)) {
    return cached?.value ?? null;
  }

  try {
    const url = `${FINNHUB_BASE_URL}/quote?symbol=${encodeURIComponent(symbol)}&token=${encodeURIComponent(apiKey)}`;
    const res = await fetch(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(4500),
    });
    if (!res.ok) {
      return cached?.value ?? null;
    }
    const payload = (await res.json()) as Record<string, unknown>;
    const price = toPositiveNumber(payload.c);
    if (price === null) {
      return cached?.value ?? null;
    }
    const tsSec = toPositiveNumber(payload.t);
    const prevClose = toPositiveNumber(payload.pc);
    const rawChangePct = toFiniteNumber(payload.dp);
    const changePct =
      rawChangePct !== null
        ? rawChangePct
        : prevClose !== null
          ? Number((((price - prevClose) / prevClose) * 100).toFixed(2))
          : null;
    const entry: LiveQuoteEntry = {
      symbol,
      price: Number(price.toFixed(4)),
      change: toFiniteNumber(payload.d),
      changePct,
      open: toPositiveNumber(payload.o),
      high: toPositiveNumber(payload.h),
      low: toPositiveNumber(payload.l),
      prevClose,
      quoteTimeUtc: tsSec ? new Date(tsSec * 1000).toISOString() : null,
      source: "finnhub",
    };
    quoteCache.set(symbol, {
      expiresAt: Date.now() + QUOTE_CACHE_TTL_MS,
      value: entry,
    });
    return entry;
  } catch {
    return cached?.value ?? null;
  }
}

async function fetchSupabaseFallbackQuotes(): Promise<Record<string, LiveQuoteEntry>> {
  const nowMs = Date.now();
  if (supabaseFallbackCache && supabaseFallbackCache.expiresAt > nowMs) {
    return supabaseFallbackCache.value;
  }

  const url = (process.env.NEXT_PUBLIC_SUPABASE_URL ?? "").trim();
  const anonKey = (process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "").trim();
  if (!url || !anonKey || url.includes("your-project") || anonKey.startsWith("your-")) {
    return supabaseFallbackCache?.value ?? {};
  }

  const map: Record<string, LiveQuoteEntry> = {};
  try {
    const supabase = createClient(url, anonKey, { auth: { persistSession: false } });
    const [scanRes, candRes, posRes, radarRes] = await Promise.all([
      supabase
        .from("kairo_us_desk_scans")
        .select("spy_close, created_at")
        .order("created_at", { ascending: false })
        .limit(1),
      supabase
        .from("kairo_us_desk_candidates")
        .select("symbol, close_price, scan_date")
        .order("scan_date", { ascending: false })
        .order("rank", { ascending: true })
        .limit(12),
      supabase
        .from("kairo_us_desk_positions")
        .select("symbol, actual_entry_price, signal_close_price, opened_at")
        .in("status", ["OPEN", "EXIT_SIGNALED"])
        .limit(5),
      supabase
        .from("kairo_proximity_radar")
        .select("symbol, current_price, updated_at")
        .eq("market", "US")
        .order("proximity_score", { ascending: false })
        .limit(12),
    ]);

    const scanRow = scanRes.data?.[0] as { spy_close?: number | null; created_at?: string | null } | undefined;
    const spyPrice = toPositiveNumber(scanRow?.spy_close);
    if (spyPrice !== null) {
      map.SPY = {
        symbol: "SPY",
        price: spyPrice,
        change: null,
        changePct: null,
        open: null,
        high: null,
        low: null,
        prevClose: null,
        quoteTimeUtc: typeof scanRow?.created_at === "string" ? scanRow.created_at : null,
        source: "supabase",
      };
    }

    for (const row of (candRes.data ?? []) as Array<{
      symbol?: string | null;
      close_price?: number | null;
      scan_date?: string | null;
    }>) {
      const sym = String(row.symbol ?? "").trim().toUpperCase();
      const price = toPositiveNumber(row.close_price);
      if (!sym || price === null || map[sym]) continue;
      map[sym] = {
        symbol: sym,
        price,
        change: null,
        changePct: null,
        open: null,
        high: null,
        low: null,
        prevClose: null,
        quoteTimeUtc: typeof row.scan_date === "string" ? `${row.scan_date}T21:00:00Z` : null,
        source: "supabase",
      };
    }

    for (const row of (posRes.data ?? []) as Array<{
      symbol?: string | null;
      actual_entry_price?: number | null;
      signal_close_price?: number | null;
      opened_at?: string | null;
    }>) {
      const sym = String(row.symbol ?? "").trim().toUpperCase();
      const price = toPositiveNumber(row.signal_close_price) ?? toPositiveNumber(row.actual_entry_price);
      if (!sym || price === null || map[sym]) continue;
      map[sym] = {
        symbol: sym,
        price,
        change: null,
        changePct: null,
        open: null,
        high: null,
        low: null,
        prevClose: null,
        quoteTimeUtc: typeof row.opened_at === "string" ? row.opened_at : null,
        source: "supabase",
      };
    }

    for (const row of (radarRes.data ?? []) as Array<{
      symbol?: string | null;
      current_price?: number | null;
      updated_at?: string | null;
    }>) {
      const sym = String(row.symbol ?? "").trim().toUpperCase();
      const price = toPositiveNumber(row.current_price);
      if (!sym || price === null || map[sym]) continue;
      map[sym] = {
        symbol: sym,
        price,
        change: null,
        changePct: null,
        open: null,
        high: null,
        low: null,
        prevClose: null,
        quoteTimeUtc: typeof row.updated_at === "string" ? row.updated_at : null,
        source: "supabase",
      };
    }

    supabaseFallbackCache = {
      expiresAt: Date.now() + SUPABASE_FALLBACK_TTL_MS,
      value: map,
    };
  } catch {
    return supabaseFallbackCache?.value ?? {};
  }

  return map;
}

async function fetchSpySeriesFromYahoo(): Promise<SpySeriesPoint[]> {
  const nowMs = Date.now();
  if (spySeriesCache && spySeriesCache.expiresAt > nowMs) {
    return spySeriesCache.value;
  }

  const hosts = ["query1.finance.yahoo.com", "query2.finance.yahoo.com"];
  for (const host of hosts) {
    try {
      const url = `https://${host}/v8/finance/chart/SPY?range=2y&interval=1d`;
      const res = await fetch(url, {
        method: "GET",
        headers: {
          Accept: "application/json",
          "User-Agent": "Mozilla/5.0",
        },
        cache: "no-store",
        signal: AbortSignal.timeout(5500),
      });
      if (!res.ok) continue;

      const json = (await res.json()) as {
        chart?: {
          result?: Array<{
            timestamp?: Array<number | null>;
            indicators?: {
              adjclose?: Array<{
                adjclose?: Array<number | null>;
              }>;
              quote?: Array<{
                close?: Array<number | null>;
              }>;
            };
          }>;
        };
      };

      const result = json.chart?.result?.[0];
      const timestamps = result?.timestamp ?? [];
      const adjCloses = result?.indicators?.adjclose?.[0]?.adjclose ?? [];
      const rawCloses = result?.indicators?.quote?.[0]?.close ?? [];
      const closesRaw =
        adjCloses.length === timestamps.length && adjCloses.length > 0
          ? adjCloses
          : rawCloses;
      if (timestamps.length === 0 || closesRaw.length === 0) continue;

      const byDate = new Map<string, number>();
      const len = Math.min(timestamps.length, closesRaw.length);
      for (let i = 0; i < len; i += 1) {
        const ts = timestamps[i];
        const closeVal = closesRaw[i];
        if (typeof ts !== "number" || !Number.isFinite(ts)) continue;
        if (typeof closeVal !== "number" || !Number.isFinite(closeVal) || closeVal <= 0) continue;
        const isoDate = formatNyDateIso(ts);
        byDate.set(isoDate, Number(closeVal.toFixed(2)));
      }

      const sortedDates = Array.from(byDate.keys()).sort();
      if (sortedDates.length < 30) continue;

      const closes = sortedDates.map((d) => byDate.get(d)!);
      const ema20 = computeEmaSeries(closes, 20);
      const ema30 = computeEmaSeries(closes, 30);
      const ema90 = computeEmaSeries(closes, 90);

      const fullPoints: SpySeriesPoint[] = sortedDates.map((date, idx) => ({
        date,
        close: closes[idx],
        ema20: ema20[idx] !== null ? Number(ema20[idx]!.toFixed(2)) : null,
        ema30: ema30[idx] !== null ? Number(ema30[idx]!.toFixed(2)) : null,
        ema90: ema90[idx] !== null ? Number(ema90[idx]!.toFixed(2)) : null,
      }));

      const sliced = fullPoints.slice(-SERIES_POINTS_COUNT);
      spySeriesCache = {
        expiresAt: Date.now() + SERIES_CACHE_TTL_MS,
        value: sliced,
      };
      return sliced;
    } catch {
      continue;
    }
  }

  return spySeriesCache?.value ?? [];
}

export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url);
  const symbols = parseSymbols(searchParams.get("symbols"));
  const includeSeries = searchParams.get("includeSeries") !== "0";
  const finnhubKey = (process.env.FINNHUB_API_KEY ?? "").trim();
  const finnhubConfigured = finnhubKey.length > 0;
  const session = getUsMarketSession();

  const [finnhubResults, spySeries] = await Promise.all([
    finnhubConfigured
      ? Promise.all(symbols.map((sym) => fetchFinnhubQuote(sym, finnhubKey)))
      : Promise.resolve(symbols.map(() => null)),
    includeSeries ? fetchSpySeriesFromYahoo() : Promise.resolve([]),
  ]);

  const quotes: Record<string, LiveQuoteEntry> = {};
  const missingSymbols: string[] = [];
  let finnhubCount = 0;

  for (let i = 0; i < symbols.length; i += 1) {
    const sym = symbols[i];
    const entry = finnhubResults[i];
    if (entry) {
      quotes[sym] = entry;
      finnhubCount += 1;
    } else {
      missingSymbols.push(sym);
    }
  }

  let supabaseCount = 0;
  if (missingSymbols.length > 0) {
    const fallbackMap = await fetchSupabaseFallbackQuotes();
    for (const sym of missingSymbols) {
      const fb = fallbackMap[sym];
      if (fb) {
        quotes[sym] = fb;
        supabaseCount += 1;
      }
    }
  }

  const source: LiveQuotesResponse["source"] =
    finnhubCount > 0 && supabaseCount === 0
      ? "finnhub"
      : finnhubCount > 0 && supabaseCount > 0
        ? "mixed"
        : "supabase";

  const payload: LiveQuotesResponse = {
    status: "ok",
    generatedAt: new Date().toISOString(),
    finnhubConfigured,
    source,
    session,
    quotes,
    spySeries,
  };

  return NextResponse.json(payload, {
    status: 200,
    headers: {
      "Cache-Control": "no-store, max-age=0",
    },
  });
}
