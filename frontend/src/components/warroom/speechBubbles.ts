import type { BinanceTickerItem } from "@/hooks/useBinanceTicker";
import type {
  AgentId,
  AgentLiveStatus,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
} from "@/lib/types";

export type BubbleTone =
  | "positive"
  | "negative"
  | "info"
  | "caution"
  | "neutral";

export interface SpeechBubbleContext {
  agents: AgentLiveStatus[];
  macroRegime?: MacroRegimeTelemetry | null;
  latestRun?: LatestRunTelemetry | null;
  cryptoTickers: BinanceTickerItem[];
  killSwitchActive: boolean;
  openPositionsCount?: number;
  isReplayMode: boolean;
  activeEvent: AgentTelemetryEvent | null;
  replayStepIndex?: number;
  closestWatch?: { symbol: string; distancePct: number; side?: string } | null;
  topRadar?: { symbol: string; distancePct: number; strategy: string } | null;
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
  return upper.length > 22 ? upper.slice(0, 22).trimEnd() : upper;
}

export function buildRealUnitBubbleText(
  agentId: AgentId,
  ctx: SpeechBubbleContext
): { text: string; tone: BubbleTone } {
  const agent = ctx.agents.find((a) => a.agent_id === agentId);

  switch (agentId) {
    case "scout": {
      const activeTicker =
        ctx.isReplayMode && ctx.activeEvent?.ticker
          ? ctx.activeEvent.ticker
          : agent?.last_ticker;
      if (activeTicker && (ctx.isReplayMode || agent?.state === "ACTIVE")) {
        return {
          text: clampBubbleText(`SCANNING ${activeTicker}`),
          tone: "info",
        };
      }
      const btcTicker = ctx.cryptoTickers.find(
        (t) =>
          t.symbol === "BTC" &&
          typeof t.price === "number" &&
          Number.isFinite(t.price)
      );
      if (btcTicker && btcTicker.price !== null) {
        return {
          text: clampBubbleText(`WS BTC $${Math.round(btcTicker.price)}`),
          tone: "positive",
        };
      }
      const hasLiveCrypto = ctx.cryptoTickers.some(
        (t) => typeof t.price === "number" && Number.isFinite(t.price)
      );
      if (hasLiveCrypto) {
        return { text: "WS FEED LIVE 24/7", tone: "positive" };
      }
      return { text: "WATCHLIST STANDBY", tone: "neutral" };
    }

    case "gatekeeper": {
      const usRegime = ctx.macroRegime?.us?.regime;
      if (usRegime) {
        const isBull = usRegime.toUpperCase() === "BULL";
        return {
          text: clampBubbleText(
            `SPY ${usRegime} - ${isBull ? "RISK ON" : "HOLD"}`
          ),
          tone: isBull ? "positive" : "negative",
        };
      }
      const cryptoRegime = ctx.macroRegime?.crypto?.regime;
      if (cryptoRegime) {
        return {
          text: clampBubbleText(`BTC ${cryptoRegime} - GUARD`),
          tone: "info",
        };
      }
      return { text: "REGIME STANDBY", tone: "neutral" };
    }

    case "strategist": {
      if (
        ctx.isReplayMode &&
        ctx.activeEvent?.agent_id === "strategist" &&
        ctx.activeEvent.ticker
      ) {
        return {
          text: clampBubbleText(
            `${ctx.activeEvent.ticker} ${ctx.activeEvent.state}`
          ),
          tone: "info",
        };
      }
      const picksCreated = ctx.latestRun?.picks_created ?? 0;
      if (picksCreated > 0) {
        return {
          text: clampBubbleText(`${picksCreated} SETUPS FOUND`),
          tone: "positive",
        };
      }
      if (ctx.topRadar && ctx.topRadar.strategy === "EMA_PULLBACK_SHORT") {
        const sign = ctx.topRadar.distancePct > 0 ? "+" : "";
        return {
          text: clampBubbleText(
            `SHORT ${ctx.topRadar.symbol} ${sign}${ctx.topRadar.distancePct.toFixed(1)}%`
          ),
          tone: "caution",
        };
      }
      return { text: "NO SETUP - WAITING", tone: "neutral" };
    }

    case "gap_sentinel": {
      if (ctx.killSwitchActive) {
        return { text: "KILL SWITCH HALT", tone: "negative" };
      }
      const openCount = ctx.openPositionsCount ?? 0;
      if (openCount > 0) {
        return {
          text: clampBubbleText(`${openCount} OPEN TRADES`),
          tone: "info",
        };
      }
      return { text: "0 OPEN - ATR GUARD", tone: "neutral" };
    }

    case "ml_oracle": {
      const metrics = agent?.last_metrics;
      if (metrics && typeof metrics === "object") {
        const rawProb = metrics.meta_prob ?? metrics.win_prob;
        const numProb =
          typeof rawProb === "number"
            ? rawProb
            : typeof rawProb === "string"
              ? Number(rawProb)
              : NaN;
        if (Number.isFinite(numProb)) {
          const pct = Math.round(numProb <= 1 ? numProb * 100 : numProb);
          return {
            text: clampBubbleText(`ML META ${pct}%`),
            tone: "info",
          };
        }
      }
      return { text: "SHAP META READY", tone: "neutral" };
    }

    case "catalyst": {
      if (ctx.isReplayMode && (ctx.replayStepIndex ?? -1) >= 0) {
        return {
          text: clampBubbleText(`REPLAY STEP ${(ctx.replayStepIndex ?? 0) + 1}`),
          tone: "caution",
        };
      }
      if (ctx.closestWatch) {
        const sign = ctx.closestWatch.distancePct > 0 ? "+" : "";
        return {
          text: clampBubbleText(
            `WATCH ${ctx.closestWatch.symbol} ${sign}${ctx.closestWatch.distancePct.toFixed(1)}%`
          ),
          tone: Math.abs(ctx.closestWatch.distancePct) <= 1.0 ? "positive" : "info",
        };
      }
      if (ctx.latestRun?.status === "completed") {
        return { text: "PATROL COMPLETE", tone: "positive" };
      }
      return { text: "SNIPER ARMED", tone: "neutral" };
    }
    case "investment_committee": {
      const m = agent?.last_metrics ?? {};
      const verdict = typeof m.verdict === "string" ? m.verdict : "APPROVE";
      return {
        text: clampBubbleText(`${agent?.last_ticker ? `${agent.last_ticker} ` : ""}${verdict}`),
        tone:
          verdict === "REJECT"
            ? "negative"
            : verdict === "REDUCE_SIZE"
              ? "caution"
              : "positive",
      };
    }
    case "risk_coach": {
      const m = agent?.last_metrics ?? {};
      const action = typeof m.action === "string" ? m.action : "GUARD OK";
      return {
        text: clampBubbleText(`${agent?.last_ticker ? `${agent.last_ticker} ` : ""}${action}`),
        tone:
          action.startsWith("REJECT")
            ? "negative"
            : action === "SCALE_HEAT"
              ? "caution"
              : "positive",
      };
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
