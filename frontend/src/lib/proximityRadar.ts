import type {
  MacroRegimeTelemetry,
  Market,
  ProximityRadarRow,
  TradePick,
} from "@/lib/types";

export type ProximityStrategy =
  | "EMA_PULLBACK"
  | "EMA_PULLBACK_SHORT"
  | "VOLATILITY_SQUEEZE"
  | "UNKNOWN";

export type ProximityStatus = "AT_ZONE" | "APPROACHING" | "WATCHING";

export interface ProximityRadarItem {
  symbol: string;
  market: Market;
  strategy: ProximityStrategy;
  side: "LONG" | "SHORT";
  currentPrice: number;
  entryZoneLow: number;
  entryZoneHigh: number;
  triggerPrice: number;
  distancePct: number;
  distanceAtr?: number | null;
  proximityScore: number;
  regimeAligned: boolean;
  status: ProximityStatus;
  missReason?: string | null;
  updatedAt: string | null;
}

export function rankProximityRadarItems(
  items: ProximityRadarItem[],
  limit = 5
): ProximityRadarItem[] {
  const valid = items
    .filter(
      (item) =>
        Number.isFinite(item.currentPrice) &&
        Number.isFinite(item.entryZoneLow) &&
        Number.isFinite(item.entryZoneHigh) &&
        Number.isFinite(item.triggerPrice) &&
        Number.isFinite(item.distancePct)
    )
    .map((item) => ({
      ...item,
      proximityScore: Math.max(
        0,
        Math.min(100, Math.round(item.proximityScore))
      ),
    }));

  valid.sort((a, b) => {
    if (a.regimeAligned !== b.regimeAligned) {
      return a.regimeAligned ? -1 : 1;
    }
    const diff = Math.abs(a.distancePct) - Math.abs(b.distancePct);
    if (diff !== 0) return diff;
    return b.proximityScore - a.proximityScore;
  });

  return valid.slice(0, Math.max(0, limit));
}

export function mapRadarRowToItem(
  row: ProximityRadarRow,
  _macroRegime?: MacroRegimeTelemetry | null
): ProximityRadarItem {
  const market: Market = row.market === "CRYPTO" ? "CRYPTO" : "US";
  const regimeAligned = Boolean(row.regime_aligned);
  let strategy: ProximityStrategy =
    row.strategy === "VOLATILITY_SQUEEZE"
      ? "VOLATILITY_SQUEEZE"
      : row.strategy === "EMA_PULLBACK_SHORT"
        ? "EMA_PULLBACK_SHORT"
        : "EMA_PULLBACK";
  const side: "LONG" | "SHORT" =
    row.side === "SHORT" || strategy === "EMA_PULLBACK_SHORT" ? "SHORT" : "LONG";
  if (strategy === "EMA_PULLBACK" && side === "SHORT") {
    strategy = "EMA_PULLBACK_SHORT";
  }

  return {
    symbol: row.symbol.toUpperCase(),
    market,
    strategy,
    side,
    currentPrice: Number(row.current_price),
    entryZoneLow: Number(row.entry_zone_low),
    entryZoneHigh: Number(row.entry_zone_high),
    triggerPrice: Number(row.trigger_price),
    distancePct: Number(row.distance_pct),
    distanceAtr:
      row.distance_atr != null && Number.isFinite(Number(row.distance_atr))
        ? Number(row.distance_atr)
        : null,
    proximityScore: Number(row.proximity_score),
    regimeAligned,
    status: row.status,
    missReason: row.miss_reason ?? null,
    updatedAt: row.updated_at ?? row.created_at ?? null,
  };
}

export function applyLivePricesToRadarItems(
  items: ProximityRadarItem[],
  livePricesBySymbol: Record<string, number | null | undefined>,
  limit = 5,
  _macroRegime?: MacroRegimeTelemetry | null
): ProximityRadarItem[] {
  const updated = items.map((item) => {
    const strategy: ProximityStrategy =
      item.strategy === "EMA_PULLBACK" && item.side === "SHORT"
        ? "EMA_PULLBACK_SHORT"
        : item.strategy;

    const sym = item.symbol.toUpperCase();
    const live = livePricesBySymbol[sym];
    if (typeof live !== "number" || !Number.isFinite(live) || live <= 0) {
      return strategy === item.strategy ? item : { ...item, strategy };
    }

    let distancePct = 0;
    if (live > item.entryZoneHigh && item.entryZoneHigh > 0) {
      distancePct = ((live - item.entryZoneHigh) / item.entryZoneHigh) * 100;
    } else if (live < item.entryZoneLow && item.entryZoneLow > 0) {
      distancePct = ((live - item.entryZoneLow) / item.entryZoneLow) * 100;
    }

    const absDist = Math.abs(distancePct);
    const proximityScore = Math.max(
      5,
      Math.min(100, Math.round(100 - absDist * 12))
    );
    const status: ProximityStatus =
      absDist <= 1.0
        ? "AT_ZONE"
        : absDist <= 3.5
          ? "APPROACHING"
          : "WATCHING";

    return {
      ...item,
      strategy,
      currentPrice: live,
      distancePct,
      proximityScore,
      status,
    };
  });

  return rankProximityRadarItems(updated, limit);
}

function mapStrategyName(strategyName: string | undefined): ProximityStrategy {
  const lower = (strategyName ?? "").toLowerCase();
  if (lower.includes("squeeze")) return "VOLATILITY_SQUEEZE";
  if (lower.includes("short")) return "EMA_PULLBACK_SHORT";
  if (lower.includes("ema") || lower.includes("pullback")) {
    return "EMA_PULLBACK";
  }
  return "UNKNOWN";
}

function resolveCurrentPrice(
  pick: Partial<TradePick>,
  livePricesBySymbol?: Record<string, number | null | undefined>
): number | null {
  const sym = (pick.symbol ?? "").toUpperCase();
  const candidates = [
    sym && livePricesBySymbol ? livePricesBySymbol[sym] : undefined,
    pick.current_price,
    pick.last_watched_price,
    pick.live_price_at_check,
  ];
  for (const val of candidates) {
    const num = typeof val === "number" ? val : Number(val);
    if (Number.isFinite(num) && num > 0) {
      return num;
    }
  }
  return null;
}

export function deriveProximityFromSignals(params: {
  picks: ReadonlyArray<Partial<TradePick>>;
  livePricesBySymbol?: Record<string, number | null | undefined>;
  macroRegime?: MacroRegimeTelemetry | null;
  limit?: number;
}): ProximityRadarItem[] {
  const mapped: ProximityRadarItem[] = [];

  for (const pick of params.picks) {
    if (pick.status !== "pending" && pick.status !== "approved") continue;
    const symbol = (pick.symbol ?? "").trim().toUpperCase();
    if (!symbol) continue;

    const market: Market = pick.market === "CRYPTO" ? "CRYPTO" : "US";
    const entryLow = Number(pick.entry_low);
    const entryHigh = Number(pick.entry_high);
    if (
      !Number.isFinite(entryLow) ||
      !Number.isFinite(entryHigh) ||
      entryLow <= 0 ||
      entryHigh < entryLow
    ) {
      continue;
    }

    const currentPrice = resolveCurrentPrice(pick, params.livePricesBySymbol);
    if (currentPrice === null) continue;

    let distancePct = 0;
    if (currentPrice > entryHigh) {
      distancePct = ((currentPrice - entryHigh) / entryHigh) * 100;
    } else if (currentPrice < entryLow) {
      distancePct = ((currentPrice - entryLow) / entryLow) * 100;
    }

    const triggerPrice = currentPrice < entryLow ? entryLow : entryHigh;
    const absDist = Math.abs(distancePct);
    const proximityScore = Math.max(
      0,
      Math.min(100, Math.round(100 - absDist * 12.5))
    );
    const status: ProximityStatus =
      absDist <= 1.0
        ? "AT_ZONE"
        : absDist <= 3.5
          ? "APPROACHING"
          : "WATCHING";

    const strategy = mapStrategyName(pick.strategy_name);
    const regimeEntry =
      market === "CRYPTO"
        ? params.macroRegime?.crypto
        : params.macroRegime?.us;
    const regimeAligned =
      strategy === "EMA_PULLBACK_SHORT"
        ? regimeEntry != null
          ? !regimeEntry.allow_longs
          : true
        : regimeEntry != null
          ? Boolean(regimeEntry.allow_longs)
          : true;

    mapped.push({
      symbol,
      market,
      strategy,
      side: strategy === "EMA_PULLBACK_SHORT" ? "SHORT" : "LONG",
      currentPrice,
      entryZoneLow: entryLow,
      entryZoneHigh: entryHigh,
      triggerPrice,
      distancePct,
      distanceAtr: null,
      proximityScore,
      regimeAligned,
      status,
      missReason: regimeAligned ? null : "REGIME_HOLD",
      updatedAt: pick.last_watched_at ?? pick.created_at ?? null,
    });
  }

  return rankProximityRadarItems(mapped, params.limit ?? 5);
}
