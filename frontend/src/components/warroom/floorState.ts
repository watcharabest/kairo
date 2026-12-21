import type { KairoTheme } from "@/components/theme";
import type {
  AgentId,
  AgentLiveStatus,
  MacroRegimeTelemetry,
  ScanFunnelTelemetry,
} from "@/lib/types";
import {
  countUsTradingDaysHeld,
  DEFAULT_TIME_STOP_TRADING_DAYS,
  getUsMarketSession,
  type USDeskPositionRow,
  type USDeskScanRow,
  type UsMarketSessionInfo,
} from "@/lib/usDeskMath";

export type FloorMode =
  | "NIGHT_WATCH"
  | "CASH_DEFENSE"
  | "LIVE_PATROL"
  | "SCAN_BURST"
  | "LIVE_POSITION_GUARD";

export interface PositionGuardMetrics {
  symbol: string;
  entryPrice: number;
  livePrice: number;
  stopLoss: number;
  targetPrice: number;
  progress01: number;
  pnlPct: number;
  pnlUsd: number | null;
  unrealizedR: number | null;
  daysHeld: number;
  maxDays: number;
  healthTone: "positive" | "caution" | "negative";
  source: "us_desk" | "paper_ledger";
}

export interface FunnelStageCounts {
  screened: number;
  loaded: number;
  strategist: number;
  qualified: number;
  mlPassed: number;
  catalystPassed: number;
  committeePassed: number;
  riskApproved: number;
}

export interface FloorDerivedState {
  mode: FloorMode;
  label: string;
  shortDescription: string;
  isMacroCashLocked: boolean;
  spyGate1Pass: boolean | null;
  spyGate2Pass: boolean | null;
  spyGate2DeltaPct: number | null;
  funnelCounts: FunnelStageCounts;
  /** Length 8: INTAKE_SEGMENT + 7 CONDUIT_SEGMENTS, integer 1..5 */
  segmentDensities: number[];
  positionGuard: PositionGuardMetrics | null;
}

export interface DeriveFloorStateParams {
  marketSession?: UsMarketSessionInfo | null;
  isReplayMode: boolean;
  scanningKey: string | null;
  scanBurstActive?: boolean;
  usDeskScan?: USDeskScanRow | null;
  openDeskPosition?: USDeskPositionRow | null;
  openPositionsCount?: number;
  livePricesBySymbol?: Record<string, number>;
  macroRegime?: MacroRegimeTelemetry | null;
  funnel?: ScanFunnelTelemetry | null;
  agents?: AgentLiveStatus[];
}

export function computePositionGuardMetrics(
  openDeskPosition?: USDeskPositionRow | null,
  livePricesBySymbol: Record<string, number> = {}
): PositionGuardMetrics | null {
  if (!openDeskPosition) return null;
  const entryPrice = Number(openDeskPosition.actual_entry_price);
  const stopLoss = Number(openDeskPosition.stop_loss);
  const targetPrice = Number(openDeskPosition.target_price);
  if (
    !Number.isFinite(entryPrice) ||
    entryPrice <= 0 ||
    !Number.isFinite(stopLoss) ||
    !Number.isFinite(targetPrice)
  ) {
    return null;
  }

  const sym = String(openDeskPosition.symbol || "").toUpperCase();
  const liveRaw = livePricesBySymbol[sym];
  const livePrice =
    typeof liveRaw === "number" && Number.isFinite(liveRaw) && liveRaw > 0
      ? liveRaw
      : Number(openDeskPosition.signal_close_price) > 0
        ? Number(openDeskPosition.signal_close_price)
        : entryPrice;

  const span = targetPrice - stopLoss;
  const rawProgress = span > 0 ? (livePrice - stopLoss) / span : 0.5;
  const progress01 = Math.max(0, Math.min(1, rawProgress));
  const pnlPct = ((livePrice - entryPrice) / entryPrice) * 100;
  const shares = Number(openDeskPosition.shares);
  const pnlUsd =
    Number.isFinite(shares) && shares > 0
      ? Number(((livePrice - entryPrice) * shares).toFixed(2))
      : null;
  const riskPerShare = entryPrice - stopLoss;
  const unrealizedR =
    riskPerShare > 0 ? Number(((livePrice - entryPrice) / riskPerShare).toFixed(2)) : null;

  const maxDays =
    typeof openDeskPosition.time_stop_trading_days === "number" &&
    openDeskPosition.time_stop_trading_days > 0
      ? openDeskPosition.time_stop_trading_days
      : DEFAULT_TIME_STOP_TRADING_DAYS;
  const daysHeld = openDeskPosition.entry_date
    ? countUsTradingDaysHeld(openDeskPosition.entry_date)
    : 0;

  let healthTone: PositionGuardMetrics["healthTone"] = "caution";
  if (progress01 < 0.28 || pnlPct <= -2.5) {
    healthTone = "negative";
  } else if (progress01 >= 0.55 || (unrealizedR ?? 0) >= 0.5) {
    healthTone = "positive";
  }

  return {
    symbol: sym,
    entryPrice,
    livePrice,
    stopLoss,
    targetPrice,
    progress01,
    pnlPct: Number(pnlPct.toFixed(2)),
    pnlUsd,
    unrealizedR,
    daysHeld,
    maxDays,
    healthTone,
    source: "us_desk",
  };
}

function toDensity(value: number, maxRef: number): number {
  if (value <= 0) return 1;
  if (maxRef <= 0) return 1;
  const ratio = value / maxRef;
  if (ratio >= 0.72) return 5;
  if (ratio >= 0.48) return 4;
  if (ratio >= 0.26) return 3;
  if (ratio >= 0.1) return 2;
  return 1;
}

export function deriveFloorState(params: DeriveFloorStateParams): FloorDerivedState {
  const session = params.marketSession ?? getUsMarketSession();
  const {
    isReplayMode,
    scanningKey,
    scanBurstActive = false,
    usDeskScan,
    openDeskPosition,
    openPositionsCount = 0,
    livePricesBySymbol = {},
    macroRegime,
    funnel,
    agents = [],
  } = params;

  const spyClose = usDeskScan?.spy_close ?? macroRegime?.us?.close ?? null;
  const spyEma20 = usDeskScan?.spy_ema20 ?? null;
  const spyEma30 = usDeskScan?.spy_ema30 ?? macroRegime?.us?.ema30 ?? null;
  const spyEma90 = usDeskScan?.spy_ema90 ?? macroRegime?.us?.ema90 ?? null;

  const spyGate1Pass =
    spyClose !== null && spyEma20 !== null ? spyClose > spyEma20 : null;
  const spyGate2Pass =
    spyEma30 !== null && spyEma90 !== null ? spyEma30 > spyEma90 : null;
  const spyGate2DeltaPct =
    spyEma30 !== null && spyEma90 !== null && spyEma90 > 0
      ? Number((((spyEma30 - spyEma90) / spyEma90) * 100).toFixed(2))
      : null;

  const isMacroCashLocked =
    usDeskScan?.desk_status === "CASH" ||
    String(macroRegime?.us?.regime ?? "").toUpperCase() === "BEAR" ||
    (spyEma30 !== null && spyEma90 !== null && spyEma30 <= spyEma90);

  const byId = new Map<AgentId, AgentLiveStatus>(agents.map((a) => [a.agent_id, a]));
  const sc = funnel?.stage_counts ?? {};

  const screened =
    funnel?.universe_screened ?? usDeskScan?.universe_count ?? 0;
  const loaded =
    funnel?.candles_loaded ?? usDeskScan?.eligible_count ?? Math.max(0, Math.round(screened * 0.6));
  const strategist =
    sc.strategist_evaluated ?? funnel?.candles_loaded ?? usDeskScan?.eligible_count ?? loaded;
  const qualified =
    sc.strategist_qualified ?? usDeskScan?.candidates_count ?? 0;
  const mlPassed =
    sc.ml_passed ?? Math.max(0, byId.get("ml_oracle")?.pass_count ?? qualified);
  const catalystPassed =
    sc.catalyst_passed ?? Math.max(0, byId.get("catalyst")?.pass_count ?? Math.min(qualified, mlPassed));
  const committeePassed =
    sc.committee_approved ??
    sc.shadow_core_opened ??
    Math.max(0, byId.get("investment_committee")?.pass_count ?? 0);
  const riskApproved =
    sc.risk_approved ??
    Math.max(0, byId.get("risk_coach")?.pass_count ?? 0);

  const funnelCounts: FunnelStageCounts = {
    screened,
    loaded,
    strategist,
    qualified,
    mlPassed,
    catalystPassed,
    committeePassed,
    riskApproved,
  };

  const refMax = Math.max(screened, loaded, 1);
  const rawDensities = [
    screened > 0 ? 5 : 2,
    toDensity(loaded, refMax),
    toDensity(strategist, refMax),
    toDensity(qualified, refMax),
    toDensity(mlPassed, refMax),
    toDensity(catalystPassed, refMax),
    toDensity(committeePassed, refMax),
    toDensity(riskApproved, refMax),
  ];

  // When macro Gate 2 is locked, throttle post-Gatekeeper flow to subtle shadow/research trickle.
  const segmentDensities = rawDensities.map((d, idx) => {
    if (isMacroCashLocked && !isReplayMode && idx >= 2) {
      return 1;
    }
    return d;
  });

  const positionGuard = computePositionGuardMetrics(
    openDeskPosition,
    livePricesBySymbol
  );

  let mode: FloorMode = "LIVE_PATROL";
  let label = "LIVE PATROL";
  let shortDescription = "Active US market monitoring across 8 stations.";

  if (isReplayMode || scanningKey !== null || scanBurstActive) {
    mode = "SCAN_BURST";
    label = isReplayMode ? "REPLAY CASCADE" : "SCAN BURST";
    shortDescription = "Sequential funnel packet cascade across stations 01-08.";
  } else if (positionGuard !== null || openPositionsCount > 0) {
    mode = "LIVE_POSITION_GUARD";
    label = "POSITION GUARD";
    shortDescription = positionGuard
      ? `Guarding live ${positionGuard.symbol} slot between SL and TP.`
      : "Guarding active open US position.";
  } else if (!session.isOpen) {
    mode = "NIGHT_WATCH";
    label = "NIGHT WATCH";
    shortDescription = "US market closed. Scout perimeter sweep on standby.";
  } else if (isMacroCashLocked) {
    mode = "CASH_DEFENSE";
    label = "CASH DEFENSE";
    shortDescription = "SPY Gate 2 locked. Gatekeeper holding capital in USD.";
  }

  return {
    mode,
    label,
    shortDescription,
    isMacroCashLocked,
    spyGate1Pass,
    spyGate2Pass,
    spyGate2DeltaPct,
    funnelCounts,
    segmentDensities,
    positionGuard,
  };
}

export interface SpriteColors {
  T: string;
  V: string;
  B: string;
}

export interface FloorCanvasPalette {
  floorBg: string;
  gridLine: string;
  opsZoneBg: string;
  opsZoneBorder: string;
  govZoneBg: string;
  govZoneBorder: string;
  govDivider: string;
  glassFill: string;
  glassStroke: string;
  glassPost: string;
  intakeNodeBg: string;
  intakeNodeDot: string;
  conduitOuter: string;
  conduitIdle: string;
  conduitActive: string;
  conduitTraversed: string;
  conduitReplay: string;
  conduitBlocked: string;
  padBgOps: string;
  padBgGov: string;
  padBgHover: string;
  padBgSelected: string;
  padBgFiring: string;
  padBgGateFocus: string;
  padBgGuardFocus: string;
  padBorderOps: string;
  padBorderGov: string;
  padBorderHover: string;
  padBorderSelected: string;
  padBorderFiring: string;
  padBorderGateFocus: string;
  padBorderGuardFocus: string;
  deskFill: string;
  deskStroke: string;
  lampBg: string;
  lampGlow: string;
  screenBg: string;
  screenBorder: string;
  screenSubPanel: string;
  screenMutedBar: string;
  chairFill: string;
  chairInner: string;
  ledRailBg: string;
  tableFill: string;
  tableStroke: string;
  podiumFill: string;
  podiumStroke: string;
  rackFill: string;
  rackStroke: string;
  rackBar: string;
  committeeDimWash: string;
  positive: string;
  negative: string;
  caution: string;
  info: string;
  gold: string;
  neutral: string;
  packetCore: string;
  bracketColor: string;
  nightSweep: string;
  sprites: Record<AgentId, SpriteColors>;
  bullSprite: SpriteColors;
  bearSprite: SpriteColors;
}

export function getFloorCanvasPalette(theme: KairoTheme): FloorCanvasPalette {
  if (theme === "light") {
    return {
      floorBg: "#FAF7F0",
      gridLine: "#EAE2D3",
      opsZoneBg: "#F5F0E4",
      opsZoneBorder: "#D8CEBC",
      govZoneBg: "#F1E9DA",
      govZoneBorder: "rgba(158, 118, 42, 0.40)",
      govDivider: "rgba(158, 118, 42, 0.25)",
      glassFill: "rgba(158, 118, 42, 0.14)",
      glassStroke: "rgba(158, 118, 42, 0.48)",
      glassPost: "#8C7853",
      intakeNodeBg: "#9E762A",
      intakeNodeDot: "#FAF7F0",
      conduitOuter: "#DCD3C2",
      conduitIdle: "#B5A88F",
      conduitActive: "#9E762A",
      conduitTraversed: "#0E7490",
      conduitReplay: "#B45309",
      conduitBlocked: "#B91C1C",
      padBgOps: "#FFFFFF",
      padBgGov: "#FBF8F1",
      padBgHover: "rgba(158, 118, 42, 0.08)",
      padBgSelected: "rgba(158, 118, 42, 0.14)",
      padBgFiring: "rgba(180, 83, 9, 0.13)",
      padBgGateFocus: "rgba(180, 83, 9, 0.10)",
      padBgGuardFocus: "rgba(15, 118, 110, 0.10)",
      padBorderOps: "#DDD5C5",
      padBorderGov: "rgba(158, 118, 42, 0.34)",
      padBorderHover: "#7D5C1E",
      padBorderSelected: "#9E762A",
      padBorderFiring: "#B45309",
      padBorderGateFocus: "#B45309",
      padBorderGuardFocus: "#0F766E",
      deskFill: "#EFE9DC",
      deskStroke: "#C7BCA6",
      lampBg: "#8C7853",
      lampGlow: "rgba(158, 118, 42, 0.22)",
      screenBg: "#1A2029",
      screenBorder: "#8D826E",
      screenSubPanel: "#222A35",
      screenMutedBar: "#475569",
      chairFill: "#D4CBB8",
      chairInner: "#BEB39D",
      ledRailBg: "#D8CEBC",
      tableFill: "#ECE4D3",
      tableStroke: "#BFA97E",
      podiumFill: "#E6DAC2",
      podiumStroke: "#9E762A",
      rackFill: "#E6DFD1",
      rackStroke: "#B5A88F",
      rackBar: "#9C9280",
      committeeDimWash: "rgba(241, 233, 218, 0.42)",
      positive: "#0F766E",
      negative: "#B91C1C",
      caution: "#B45309",
      info: "#0E7490",
      gold: "#9E762A",
      neutral: "#6F6A61",
      packetCore: "#FFFFFF",
      bracketColor: "#9E762A",
      nightSweep: "rgba(14, 116, 144, 0.22)",
      sprites: {
        scout: { T: "#0E7490", V: "#67E8F9", B: "#292524" },
        gatekeeper: { T: "#0F766E", V: "#5EEAD4", B: "#1C1917" },
        strategist: { T: "#0369A1", V: "#7DD3FC", B: "#292524" },
        gap_sentinel: { T: "#B45309", V: "#FCD34D", B: "#292524" },
        ml_oracle: { T: "#0E7490", V: "#67E8F9", B: "#1F2937" },
        catalyst: { T: "#9E762A", V: "#FDE68A", B: "#292524" },
        investment_committee: { T: "#6D28D9", V: "#DDD6FE", B: "#1F1B24" },
        risk_coach: { T: "#0F766E", V: "#99F6E4", B: "#1C1917" },
      },
      bullSprite: { T: "#0F766E", V: "#5EEAD4", B: "#1F2927" },
      bearSprite: { T: "#B91C1C", V: "#FCA5A5", B: "#2B1C1C" },
    };
  }

  return {
    floorBg: "#070B14",
    gridLine: "#0E1525",
    opsZoneBg: "rgba(15, 23, 42, 0.25)",
    opsZoneBorder: "#1E293B",
    govZoneBg: "#08121E",
    govZoneBorder: "rgba(200, 164, 93, 0.24)",
    govDivider: "rgba(200, 164, 93, 0.16)",
    glassFill: "rgba(200, 164, 93, 0.08)",
    glassStroke: "rgba(200, 164, 93, 0.34)",
    glassPost: "#334155",
    intakeNodeBg: "#164E63",
    intakeNodeDot: "#38BDF8",
    conduitOuter: "#1F222B",
    conduitIdle: "#263244",
    conduitActive: "#C8A45D",
    conduitTraversed: "#0E7490",
    conduitReplay: "#F59E0B",
    conduitBlocked: "#F43F5E",
    padBgOps: "#0D111A",
    padBgGov: "#0A1424",
    padBgHover: "rgba(255, 255, 255, 0.04)",
    padBgSelected: "rgba(200, 164, 93, 0.11)",
    padBgFiring: "rgba(245, 158, 11, 0.12)",
    padBgGateFocus: "rgba(245, 158, 11, 0.11)",
    padBgGuardFocus: "rgba(16, 185, 129, 0.10)",
    padBorderOps: "#1E293B",
    padBorderGov: "rgba(200, 164, 93, 0.24)",
    padBorderHover: "#64748B",
    padBorderSelected: "#C8A45D",
    padBorderFiring: "#F59E0B",
    padBorderGateFocus: "#F59E0B",
    padBorderGuardFocus: "#10B981",
    deskFill: "#131722",
    deskStroke: "#273043",
    lampBg: "#1E293B",
    lampGlow: "rgba(200, 164, 93, 0.18)",
    screenBg: "#080B12",
    screenBorder: "#1E293B",
    screenSubPanel: "#111827",
    screenMutedBar: "#334155",
    chairFill: "#1E293B",
    chairInner: "#0F172A",
    ledRailBg: "#1E293B",
    tableFill: "#141824",
    tableStroke: "#334155",
    podiumFill: "#1E1B2E",
    podiumStroke: "#C8A45D",
    rackFill: "#111827",
    rackStroke: "#1E293B",
    rackBar: "#334155",
    committeeDimWash: "rgba(7, 11, 20, 0.45)",
    positive: "#10B981",
    negative: "#F43F5E",
    caution: "#F59E0B",
    info: "#22D3EE",
    gold: "#C8A45D",
    neutral: "#71717A",
    packetCore: "#FAFAFA",
    bracketColor: "#C8A45D",
    nightSweep: "rgba(34, 211, 238, 0.18)",
    sprites: {
      scout: { T: "#0891B2", V: "#22D3EE", B: "#1E293B" },
      gatekeeper: { T: "#059669", V: "#34D399", B: "#1C2420" },
      strategist: { T: "#0284C7", V: "#7DD3FC", B: "#1E2430" },
      gap_sentinel: { T: "#D97706", V: "#FBBF24", B: "#272017" },
      ml_oracle: { T: "#0E7490", V: "#67E8F9", B: "#17252A" },
      catalyst: { T: "#047857", V: "#6EE7B7", B: "#182421" },
      investment_committee: { T: "#7E22CE", V: "#C084FC", B: "#221A2E" },
      risk_coach: { T: "#0E7490", V: "#67E8F9", B: "#181C24" },
    },
    bullSprite: { T: "#059669", V: "#34D399", B: "#14261E" },
    bearSprite: { T: "#E11D48", V: "#FB7185", B: "#2A151D" },
  };
}
