import type { QuoteSnapshotItem } from "@/lib/types";

export const SPARKLINE_CACHE_TTL_MS = 10 * 60 * 1000;
export const SPARKLINE_STORAGE_KEY = "kairo_crypto_sparklines_v1";

interface CachedSparklineEntry {
  points: number[];
  fetchedAt: number;
}

const memoryCache = new Map<string, CachedSparklineEntry>();

function readStorageCache(): Record<string, CachedSparklineEntry> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.sessionStorage.getItem(SPARKLINE_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    return parsed as Record<string, CachedSparklineEntry>;
  } catch {
    return {};
  }
}

function writeStorageEntry(symbol: string, entry: CachedSparklineEntry): void {
  if (typeof window === "undefined") return;
  try {
    const current = readStorageCache();
    current[symbol] = entry;
    window.sessionStorage.setItem(SPARKLINE_STORAGE_KEY, JSON.stringify(current));
  } catch {
    // Ignore sessionStorage quota/private-mode errors.
  }
}

function isFresh(entry: CachedSparklineEntry | undefined): entry is CachedSparklineEntry {
  if (!entry || !Array.isArray(entry.points) || typeof entry.fetchedAt !== "number") {
    return false;
  }
  return Date.now() - entry.fetchedAt < SPARKLINE_CACHE_TTL_MS;
}

async function fetchKlinesFromEndpoint(
  baseUrl: string,
  streamSymbol: string,
  signal?: AbortSignal,
): Promise<number[] | null> {
  const url = `${baseUrl}?symbol=${encodeURIComponent(streamSymbol)}&interval=1h&limit=24`;
  try {
    const res = await fetch(url, { signal });
    if (!res.ok) return null;
    const rows = (await res.json()) as unknown;
    if (!Array.isArray(rows)) return null;
    const closes: number[] = [];
    for (const row of rows) {
      if (!Array.isArray(row) || row.length < 5) continue;
      const close = Number(row[4]);
      if (Number.isFinite(close)) {
        closes.push(close);
      }
    }
    return closes;
  } catch {
    return null;
  }
}

export async function fetchCryptoSparkline(
  streamSymbol: string,
  signal?: AbortSignal,
): Promise<number[]> {
  const key = streamSymbol.toUpperCase();
  const mem = memoryCache.get(key);
  if (isFresh(mem)) {
    return mem.points;
  }

  const stored = readStorageCache()[key];
  if (isFresh(stored)) {
    memoryCache.set(key, stored);
    return stored.points;
  }

  if (signal?.aborted) {
    return [];
  }

  const primary = await fetchKlinesFromEndpoint(
    "https://data-api.binance.vision/api/v3/klines",
    key,
    signal,
  );

  const points =
    primary && primary.length > 0
      ? primary
      : signal?.aborted
        ? null
        : await fetchKlinesFromEndpoint(
            "https://api.binance.com/api/v3/klines",
            key,
            signal,
          );

  if (!points || points.length === 0) {
    return [];
  }

  const entry: CachedSparklineEntry = {
    points,
    fetchedAt: Date.now(),
  };
  memoryCache.set(key, entry);
  writeStorageEntry(key, entry);
  return points;
}

export async function fetchAllCryptoSparklines(
  streamSymbols: readonly string[],
  signal?: AbortSignal,
): Promise<Record<string, number[]>> {
  const results = await Promise.allSettled(
    streamSymbols.map(async (symbol) => ({
      symbol,
      points: await fetchCryptoSparkline(symbol, signal),
    })),
  );

  const out: Record<string, number[]> = {};
  for (const result of results) {
    if (result.status === "fulfilled") {
      out[result.value.symbol] = result.value.points;
    }
  }
  return out;
}

export function withLiveSparklineTip(
  points: readonly number[],
  livePrice: number | null,
): number[] {
  const copy = points.slice();
  if (copy.length >= 2 && typeof livePrice === "number" && Number.isFinite(livePrice)) {
    copy[copy.length - 1] = livePrice;
  }
  return copy;
}

export function deriveUsSparklinePoints(quote: QuoteSnapshotItem): number[] {
  if (typeof quote.price === "number" && Number.isFinite(quote.price)) {
    return [quote.price];
  }
  return [];
}
