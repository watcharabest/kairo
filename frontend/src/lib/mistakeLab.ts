import type { AgentMemoryRow, EdgeAnalyticsTier } from "@/lib/types";

export const FAILURE_TAXONOMY_CATEGORIES = [
  "GOOD_EXECUTION",
  "BREAKEVEN_PROTECTED",
  "STOP_TOO_TIGHT",
  "GAVE_BACK_PROFIT",
  "FAKEOUT",
  "REGIME_HEADWIND",
  "FUNDING_DRAG",
  "TIME_DECAY",
  "BAD_RR_REALIZATION",
] as const;

export type FailureTaxonomyCategory =
  (typeof FAILURE_TAXONOMY_CATEGORIES)[number];

const CATEGORY_LABELS: Record<FailureTaxonomyCategory, string> = {
  GOOD_EXECUTION: "Good Execution",
  BREAKEVEN_PROTECTED: "Breakeven Protected",
  STOP_TOO_TIGHT: "Stop Too Tight",
  GAVE_BACK_PROFIT: "Gave Back Profit",
  FAKEOUT: "Fakeout",
  REGIME_HEADWIND: "Regime Headwind",
  FUNDING_DRAG: "Funding Drag",
  TIME_DECAY: "Time Decay",
  BAD_RR_REALIZATION: "Bad R:R Realization",
};

export interface TaxonomyBucket {
  category: FailureTaxonomyCategory;
  label: string;
  count: number;
  totalR: number;
  sharePct: number;
  isPositive: boolean;
  isNeutral: boolean;
}

export type SleeveHealthStatus =
  | "CALIBRATING"
  | "HEALTHY"
  | "WATCH"
  | "DEGRADED";

export interface SleeveHealthRow {
  sleeveCode: string;
  tier: EdgeAnalyticsTier;
  totalTrades: number;
  wins: number;
  losses: number;
  winRate: number;
  avgR: number;
  avgMfeR: number;
  avgMaeR: number;
  status: SleeveHealthStatus;
}

export interface MistakeLabSummary {
  totalLessons: number;
  deterministicCount: number;
  llmTier1Count: number;
  taxonomyBuckets: TaxonomyBucket[];
  sleeveHealth: SleeveHealthRow[];
  recentLessons: AgentMemoryRow[];
}

function finiteOrZero(val: unknown): number {
  const num = Number(val);
  return Number.isFinite(num) ? num : 0;
}

function normalizeTier(raw: unknown): EdgeAnalyticsTier {
  const up = String(raw ?? "OPERATOR").toUpperCase().trim();
  if (up === "SHADOW_CORE") return "SHADOW_CORE";
  if (up === "SHADOW_LAB") return "SHADOW_LAB";
  return "OPERATOR";
}

export function classifySleeveHealth(
  totalTrades: number,
  avgR: number
): SleeveHealthStatus {
  if (totalTrades < 10) return "CALIBRATING";
  if (avgR >= 0.15) return "HEALTHY";
  if (avgR >= -0.1) return "WATCH";
  return "DEGRADED";
}

export function aggregateMistakeLab(
  rows: ReadonlyArray<AgentMemoryRow>
): MistakeLabSummary {
  const ordered = [...rows].sort((a, b) =>
    String(b.created_at ?? "").localeCompare(String(a.created_at ?? ""))
  );

  const catCounts = new Map<
    FailureTaxonomyCategory,
    { count: number; totalR: number }
  >(FAILURE_TAXONOMY_CATEGORIES.map((c) => [c, { count: 0, totalR: 0 }]));

  const sleeveMap = new Map<
    string,
    {
      sleeveCode: string;
      tier: EdgeAnalyticsTier;
      totalTrades: number;
      wins: number;
      losses: number;
      sumR: number;
      sumMfe: number;
      sumMae: number;
    }
  >();

  let deterministicCount = 0;
  let llmTier1Count = 0;

  for (const row of ordered) {
    const src = String(row.rule_source ?? "DETERMINISTIC").toUpperCase().trim();
    if (src === "LLM_TIER1") llmTier1Count += 1;
    else deterministicCount += 1;

    const pnlR = finiteOrZero(row.pnl_r);
    const mfeR = finiteOrZero(row.mfe_r);
    const maeR = finiteOrZero(row.mae_r);

    const cat = String(row.mistake_category ?? "")
      .toUpperCase()
      .trim() as FailureTaxonomyCategory;
    const catBucket = catCounts.get(cat);
    if (catBucket) {
      catBucket.count += 1;
      catBucket.totalR += pnlR;
    }

    const tier = normalizeTier(row.ledger_tier);
    const sleeveCode =
      String(row.sleeve_code || row.strategy || "EMA_PULLBACK")
        .toUpperCase()
        .trim() || "EMA_PULLBACK";
    const key = `${tier}::${sleeveCode}`;
    const existing = sleeveMap.get(key) ?? {
      sleeveCode,
      tier,
      totalTrades: 0,
      wins: 0,
      losses: 0,
      sumR: 0,
      sumMfe: 0,
      sumMae: 0,
    };
    existing.totalTrades += 1;
    const isBreakeven =
      cat === "BREAKEVEN_PROTECTED" ||
      (Math.abs(pnlR) <= 0.05 && mfeR >= 1.0);
    if (!isBreakeven) {
      if (pnlR > 0) existing.wins += 1;
      else if (pnlR < 0) existing.losses += 1;
    }
    existing.sumR += pnlR;
    existing.sumMfe += mfeR;
    existing.sumMae += maeR;
    sleeveMap.set(key, existing);
  }

  const totalLessons = ordered.length;
  const taxonomyBuckets: TaxonomyBucket[] = FAILURE_TAXONOMY_CATEGORIES.map(
    (category) => {
      const entry = catCounts.get(category) ?? { count: 0, totalR: 0 };
      return {
        category,
        label: CATEGORY_LABELS[category],
        count: entry.count,
        totalR: Number(entry.totalR.toFixed(2)),
        sharePct:
          totalLessons > 0
            ? Number(((entry.count / totalLessons) * 100).toFixed(1))
            : 0,
        isPositive: category === "GOOD_EXECUTION",
        isNeutral: category === "BREAKEVEN_PROTECTED",
      };
    }
  );

  const sleeveHealth: SleeveHealthRow[] = [...sleeveMap.values()]
    .map((s) => {
      const avgR = s.totalTrades > 0 ? s.sumR / s.totalTrades : 0;
      const avgMfeR = s.totalTrades > 0 ? s.sumMfe / s.totalTrades : 0;
      const avgMaeR = s.totalTrades > 0 ? s.sumMae / s.totalTrades : 0;
      const decisive = s.wins + s.losses;
      return {
        sleeveCode: s.sleeveCode,
        tier: s.tier,
        totalTrades: s.totalTrades,
        wins: s.wins,
        losses: s.losses,
        winRate: decisive > 0 ? s.wins / decisive : 0,
        avgR: Number(avgR.toFixed(2)),
        avgMfeR: Number(avgMfeR.toFixed(2)),
        avgMaeR: Number(avgMaeR.toFixed(2)),
        status: classifySleeveHealth(s.totalTrades, avgR),
      };
    })
    .sort((a, b) => {
      if (b.totalTrades !== a.totalTrades) return b.totalTrades - a.totalTrades;
      return a.sleeveCode.localeCompare(b.sleeveCode);
    });

  return {
    totalLessons,
    deterministicCount,
    llmTier1Count,
    taxonomyBuckets,
    sleeveHealth,
    recentLessons: ordered.slice(0, 10),
  };
}
