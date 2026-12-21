import type { FloorDerivedState } from "@/components/warroom/floorState";
import type { BinanceTickerItem } from "@/hooks/useBinanceTicker";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  ScanFunnelTelemetry,
} from "@/lib/types";
import type { USDeskScanRow } from "@/lib/usDeskMath";

export type BubbleTone =
  | "positive"
  | "negative"
  | "info"
  | "caution"
  | "neutral";

export interface SpeechBubbleContext {
  agents: AgentLiveStatus[];
  floorState?: FloorDerivedState | null;
  macroRegime?: MacroRegimeTelemetry | null;
  latestRun?: LatestRunTelemetry | null;
  usDeskScan?: USDeskScanRow | null;
  funnel?: ScanFunnelTelemetry | null;
  memoryRows?: AgentMemoryRow[];
  cryptoTickers?: BinanceTickerItem[];
  killSwitchActive: boolean;
  openPositionsCount?: number;
  isReplayMode: boolean;
  activeEvent: AgentTelemetryEvent | null;
  replayStepIndex?: number;
  cycleTick?: number;
  closestWatch?: { symbol: string; distancePct: number; side?: string } | null;
  topRadar?: {
    symbol: string;
    distancePct: number;
    strategy: string;
    distanceAtr?: number | null;
  } | null;
}

const ORDER: AgentId[] = [
  "scout",
  "gatekeeper",
  "strategist",
  "gap_sentinel",
  "ml_oracle",
  "catalyst",
  "investment_committee",
  "risk_coach",
];

const TOP_ROW: AgentId[] = ["scout", "gatekeeper", "strategist", "gap_sentinel"];
const BOTTOM_ROW: AgentId[] = ["ml_oracle", "catalyst", "investment_committee", "risk_coach"];

function clampBubbleText(raw: string): string {
  const upper = raw.toUpperCase().trim();
  return upper.length > 28 ? upper.slice(0, 28).trimEnd() : upper;
}

function pickRotating(options: Array<{ text: string; tone: BubbleTone }>, cycleTick: number) {
  if (options.length === 0) return { text: "TELEMETRY SYNC", tone: "neutral" as BubbleTone };
  const idx = Math.floor(Math.max(0, cycleTick) / 2) % options.length;
  const chosen = options[idx];
  return { text: clampBubbleText(chosen.text), tone: chosen.tone };
}

export function buildRealUnitBubbleText(
  agentId: AgentId,
  ctx: SpeechBubbleContext
): { text: string; tone: BubbleTone } {
  const agent = ctx.agents.find((a) => a.agent_id === agentId);
  const floor = ctx.floorState ?? null;
  const desk = ctx.usDeskScan ?? null;
  const funnel = ctx.funnel ?? null;
  const cycleTick = ctx.cycleTick ?? 0;

  // During active replay step for this station, show its exact replay event.
  if (ctx.isReplayMode && ctx.activeEvent?.agent_id === agentId) {
    const ev = ctx.activeEvent;
    const tone: BubbleTone =
      ev.state === "PASS"
        ? "positive"
        : ev.state === "REJECT" || ev.state === "ERROR"
          ? "negative"
          : ev.state === "ALERT"
            ? "caution"
            : "info";
    const label = ev.ticker ? `${ev.ticker} ${ev.state}` : `${ev.state} STEP ${(ctx.replayStepIndex ?? 0) + 1}`;
    return { text: clampBubbleText(label), tone };
  }

  switch (agentId) {
    case "scout": {
      const screened = floor?.funnelCounts.screened ?? desk?.universe_count ?? 0;
      const loaded = floor?.funnelCounts.loaded ?? desk?.eligible_count ?? 0;
      const isNight = floor?.mode === "NIGHT_WATCH";
      const options: Array<{ text: string; tone: BubbleTone }> = [
        screened > 0
          ? { text: `SCANNED ${screened} -> ${loaded} LIQ`, tone: "info" }
          : { text: "US UNIVERSE ARMED", tone: "neutral" },
        {
          text: isNight ? "PERIMETER SWEEP NIGHT" : "PERIMETER SWEEP LIVE",
          tone: isNight ? "neutral" : "positive",
        },
        desk?.universe_count
          ? { text: `US UNIVERSE ${desk.universe_count} SYM`, tone: "info" }
          : { text: `SCAN RUN ${ctx.latestRun?.scanned ?? 0} SYM`, tone: "neutral" },
      ];
      return pickRotating(options, cycleTick);
    }

    case "gatekeeper": {
      const spyClose = desk?.spy_close ?? ctx.macroRegime?.us?.close ?? null;
      const ema90 = desk?.spy_ema90 ?? ctx.macroRegime?.us?.ema90 ?? null;
      const deltaPct = floor?.spyGate2DeltaPct ?? null;
      const g2Pass = floor?.spyGate2Pass;
      const score = desk?.macro_regime_score ?? null;
      const deskStatus = desk?.desk_status ?? (floor?.isMacroCashLocked ? "CASH" : "ACTIVE");

      const options: Array<{ text: string; tone: BubbleTone }> = [];
      if (deltaPct !== null) {
        const sign = deltaPct > 0 ? "+" : "";
        options.push({
          text: g2Pass ? `SPY G2 PASS ${sign}${deltaPct.toFixed(1)}%` : `SPY G2 LOCK ${deltaPct.toFixed(1)}%`,
          tone: g2Pass ? "positive" : "caution",
        });
      }
      options.push({
        text: score !== null ? `DESK ${deskStatus} ${score}/18` : `DESK ${deskStatus}`,
        tone: deskStatus === "ACTIVE" ? "positive" : "caution",
      });
      if (spyClose !== null && ema90 !== null) {
        options.push({
          text: `SPY $${spyClose.toFixed(0)} VS $${ema90.toFixed(0)}`,
          tone: spyClose >= ema90 ? "positive" : "negative",
        });
      }
      return pickRotating(options, cycleTick);
    }

    case "strategist": {
      const qualified = floor?.funnelCounts.qualified ?? desk?.candidates_count ?? 0;
      const evalCount = floor?.funnelCounts.strategist ?? desk?.eligible_count ?? 0;
      const options: Array<{ text: string; tone: BubbleTone }> = [
        {
          text: evalCount > 0 ? `${qualified} QUALIFIED / ${evalCount}` : `${qualified} QUALIFIED SETUPS`,
          tone: qualified > 0 ? "positive" : "neutral",
        },
      ];
      if (ctx.topRadar) {
        const atrText =
          typeof ctx.topRadar.distanceAtr === "number" && Number.isFinite(ctx.topRadar.distanceAtr)
            ? `${ctx.topRadar.distanceAtr.toFixed(2)} ATR`
            : `${ctx.topRadar.distancePct >= 0 ? "+" : ""}${ctx.topRadar.distancePct.toFixed(1)}%`;
        options.push({
          text: `LEAD ${ctx.topRadar.symbol} ${atrText}`,
          tone: "info",
        });
      }
      options.push({ text: "US TREND CONT SLEEVE", tone: "neutral" });
      return pickRotating(options, cycleTick);
    }

    case "gap_sentinel": {
      if (ctx.killSwitchActive) {
        return { text: "KILL SWITCH HALT", tone: "negative" };
      }
      const openPos = floor?.positionGuard;
      const options: Array<{ text: string; tone: BubbleTone }> = [
        { text: "ATR GUARD <= 0.75 ATR", tone: "info" },
        openPos
          ? { text: `GUARDING ${openPos.symbol} LIVE`, tone: openPos.healthTone }
          : { text: "0 CHASE WARNINGS", tone: "positive" },
        { text: "SL -2.0 / TP +5.0 ATR", tone: "neutral" },
      ];
      return pickRotating(options, cycleTick);
    }

    case "ml_oracle": {
      const metrics = agent?.last_metrics;
      let metaProb: number | null = null;
      if (metrics && typeof metrics === "object") {
        const rawProb = metrics.meta_prob ?? metrics.win_prob;
        const numProb =
          typeof rawProb === "number"
            ? rawProb
            : typeof rawProb === "string"
              ? Number(rawProb)
              : NaN;
        if (Number.isFinite(numProb)) {
          metaProb = Math.round(numProb <= 1 ? numProb * 100 : numProb);
        }
      }
      const dropEntries = Object.entries(funnel?.drop_off_reasons ?? {})
        .filter(([, count]) => count > 0)
        .sort((a, b) => b[1] - a[1]);

      const options: Array<{ text: string; tone: BubbleTone }> = [
        metaProb !== null
          ? { text: `META P_WIN ${metaProb}%`, tone: "info" }
          : { text: "LIGHTGBM FILTER READY", tone: "neutral" },
      ];
      if (dropEntries.length > 0) {
        const [reason, count] = dropEntries[0];
        const shortReason = reason.replace(/_/g, " ").slice(0, 14);
        options.push({ text: `DROP ${shortReason}: ${count}`, tone: "caution" });
      }
      return pickRotating(options, cycleTick);
    }

    case "catalyst": {
      const nearMiss = funnel?.top_near_misses?.[0];
      const options: Array<{ text: string; tone: BubbleTone }> = [];
      if (nearMiss) {
        options.push({
          text: `NEAR MISS ${nearMiss.symbol}`,
          tone: "caution",
        });
      }
      if (ctx.closestWatch) {
        const sign = ctx.closestWatch.distancePct > 0 ? "+" : "";
        options.push({
          text: `WATCH ${ctx.closestWatch.symbol} ${sign}${ctx.closestWatch.distancePct.toFixed(1)}%`,
          tone: Math.abs(ctx.closestWatch.distancePct) <= 1.0 ? "positive" : "info",
        });
      }
      options.push({ text: "EARNINGS GUARD ACTIVE", tone: "info" });
      const picksCount = ctx.latestRun?.picks_created ?? 0;
      options.push({
        text: `LIVE SIGNALS ${picksCount}`,
        tone: picksCount > 0 ? "positive" : "neutral",
      });
      return pickRotating(options, cycleTick);
    }

    case "investment_committee": {
      if (floor?.mode === "NIGHT_WATCH") {
        const memCount = ctx.memoryRows?.length ?? 0;
        return pickRotating(
          [
            { text: "NIGHT STANDBY", tone: "neutral" },
            { text: `${memCount} MEMORY LESSONS`, tone: "info" },
          ],
          cycleTick
        );
      }
      if (floor?.mode === "SCAN_BURST") {
        return { text: "BULL VS BEAR DEBATE", tone: "caution" };
      }
      const m = agent?.last_metrics ?? {};
      const verdict = typeof m.verdict === "string" ? m.verdict : "STAND BY";
      const memCount = ctx.memoryRows?.length ?? 0;
      const options: Array<{ text: string; tone: BubbleTone }> = [
        {
          text: `VERDICT ${verdict}`,
          tone:
            verdict === "REJECT"
              ? "negative"
              : verdict === "REDUCE_SIZE"
                ? "caution"
                : verdict === "APPROVE"
                  ? "positive"
                  : "neutral",
        },
        { text: `${memCount} MEMORY LESSONS`, tone: "info" },
      ];
      return pickRotating(options, cycleTick);
    }

    case "risk_coach": {
      if (ctx.killSwitchActive) {
        return { text: "KILL SWITCH ARMED", tone: "negative" };
      }
      const guard = floor?.positionGuard;
      if (guard) {
        const sign = guard.pnlPct >= 0 ? "+" : "";
        return pickRotating(
          [
            {
              text: `GUARD ${guard.symbol} ${sign}${guard.pnlPct.toFixed(1)}%`,
              tone: guard.healthTone,
            },
            {
              text: `SL $${guard.stopLoss.toFixed(0)} -> TP $${guard.targetPrice.toFixed(0)}`,
              tone: "info",
            },
            {
              text: `DAY ${guard.daysHeld}/${guard.maxDays} TD`,
              tone: guard.daysHeld >= guard.maxDays - 4 ? "caution" : "neutral",
            },
          ],
          cycleTick
        );
      }
      return pickRotating(
        [
          { text: "1-SLOT FLAT | $184 FCD", tone: "neutral" },
          { text: "MAX RISK 6% | GUARD OK", tone: "positive" },
          { text: "KILL SWITCH READY", tone: "info" },
        ],
        cycleTick
      );
    }
  }
}

export function selectVisibleBubbleStations(params: {
  isDesktop: boolean;
  cycleTick: number;
  isReplayMode: boolean;
  activeEvent: AgentTelemetryEvent | null;
  hoveredId: AgentId | null;
  selectedAgentId: AgentId | null;
}): AgentId[] {
  const {
    isDesktop,
    cycleTick,
    isReplayMode,
    activeEvent,
    hoveredId,
    selectedAgentId,
  } = params;

  if (isReplayMode && activeEvent) {
    return [activeEvent.agent_id];
  }

  const focused = hoveredId ?? selectedAgentId;
  if (focused) {
    return [focused];
  }

  if (!isDesktop) {
    return [ORDER[cycleTick % ORDER.length]];
  }

  return [
    TOP_ROW[cycleTick % TOP_ROW.length],
    BOTTOM_ROW[(cycleTick + 1) % BOTTOM_ROW.length],
  ];
}
