"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useTerminalAudio } from "@/components/audio";
import {
  SNAPPY_SPRING,
  STAGGER_CONTAINER,
  STAGGER_ITEM,
} from "@/components/motion";
import { useTheme } from "@/components/theme";
import {
  deriveFloorState,
  getFloorCanvasPalette,
  type FloorCanvasPalette,
  type FloorDerivedState,
  type FloorMode,
} from "@/components/warroom/floorState";
import {
  ALL_WIRE_SEGMENTS,
  CONDUIT_SEGMENTS,
  INTAKE_SEGMENT,
  STANDBY_HEARTBEAT_MS,
  spawnFunnelCascadePulses,
  spawnWirePulse,
  stepAndDrawWirePulses,
  type WirePulseParticle,
} from "@/components/warroom/wirePulses";
import {
  buildRealUnitBubbleText,
  selectVisibleBubbleStations,
  type BubbleTone,
} from "@/components/warroom/speechBubbles";
import { subscribeLiveTick } from "@/lib/liveTickBus";
import type {
  BinanceConnectionState,
  BinanceTickerItem,
} from "@/hooks/useBinanceTicker";
import type { ProximityRadarItem } from "@/lib/proximityRadar";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  AgentState,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  Market,
  MarketScope,
  ScanFunnelTelemetry,
  TradePick,
} from "@/lib/types";
import type {
  USDeskPositionRow,
  USDeskScanRow,
  UsMarketSessionInfo,
} from "@/lib/usDeskMath";

interface PixelWarRoomProps {
  agents: AgentLiveStatus[];
  latestRun?: LatestRunTelemetry | null;
  latestRunsByMarket?: {
    US: LatestRunTelemetry | null;
    CRYPTO: LatestRunTelemetry | null;
  };
  marketScope?: MarketScope;
  onChangeMarketScope?: (scope: MarketScope) => void;
  macroRegime?: MacroRegimeTelemetry | null;
  cryptoTickers: BinanceTickerItem[];
  wsState?: BinanceConnectionState;
  radarItems?: ProximityRadarItem[];
  activePicks?: Partial<TradePick>[];
  livePricesBySymbol?: Record<string, number>;
  killSwitchActive: boolean;
  selectedAgentId: AgentId | null;
  isReplayMode: boolean;
  activeEvent: AgentTelemetryEvent | null;
  scanningKey: string | null;
  openPositionsCount?: number;
  replayStepIndex?: number;
  funnel?: ScanFunnelTelemetry | null;
  usDeskScan?: USDeskScanRow | null;
  openDeskPosition?: USDeskPositionRow | null;
  memoryRows?: AgentMemoryRow[];
  marketSession?: UsMarketSessionInfo | null;
  onSelectAgent: (agent: AgentLiveStatus) => void;
  onDispatchPatrol: (market: Market) => void;
  onEnterReplay: (market: Market) => void;
}

const LOGICAL_W = 960;
const LOGICAL_H = 360;

interface HitBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface StationDef {
  id: AgentId;
  stage: string;
  label: string;
  mobileLabel: string;
  shortName: string;
  zone: "ops" | "governance";
  x: number;
  y: number;
  hitBox: HitBox;
}

const STATIONS: StationDef[] = [
  {
    id: "scout",
    stage: "01",
    label: "SCOUT",
    mobileLabel: "SCT",
    shortName: "Scout",
    zone: "ops",
    x: 122,
    y: 114,
    hitBox: { x: 48, y: 68, w: 148, h: 92 },
  },
  {
    id: "gatekeeper",
    stage: "02",
    label: "GATEKEEPER",
    mobileLabel: "GATE",
    shortName: "Gatekeeper",
    zone: "ops",
    x: 330,
    y: 114,
    hitBox: { x: 256, y: 68, w: 148, h: 92 },
  },
  {
    id: "strategist",
    stage: "03",
    label: "STRATEGIST",
    mobileLabel: "STRAT",
    shortName: "Strategist",
    zone: "ops",
    x: 538,
    y: 114,
    hitBox: { x: 464, y: 68, w: 148, h: 92 },
  },
  {
    id: "gap_sentinel",
    stage: "04",
    label: "GAP SENTINEL",
    mobileLabel: "GAP",
    shortName: "Gap Sentinel",
    zone: "ops",
    x: 122,
    y: 260,
    hitBox: { x: 48, y: 214, w: 148, h: 92 },
  },
  {
    id: "ml_oracle",
    stage: "05",
    label: "ML ORACLE",
    mobileLabel: "ML",
    shortName: "ML Oracle",
    zone: "ops",
    x: 330,
    y: 260,
    hitBox: { x: 256, y: 214, w: 148, h: 92 },
  },
  {
    id: "catalyst",
    stage: "06",
    label: "CATALYST",
    mobileLabel: "CAT",
    shortName: "Catalyst",
    zone: "ops",
    x: 538,
    y: 260,
    hitBox: { x: 464, y: 214, w: 148, h: 92 },
  },
  {
    id: "investment_committee",
    stage: "07",
    label: "COMMITTEE",
    mobileLabel: "COMM",
    shortName: "Committee",
    zone: "governance",
    x: 810,
    y: 108,
    hitBox: { x: 690, y: 44, w: 240, h: 128 },
  },
  {
    id: "risk_coach",
    stage: "08",
    label: "RISK & ORDER",
    mobileLabel: "RISK",
    shortName: "Risk & Order",
    zone: "governance",
    x: 810,
    y: 262,
    hitBox: { x: 690, y: 196, w: 240, h: 132 },
  },
];

const STATION_BY_ID = new Map<AgentId, StationDef>(
  STATIONS.map((s) => [s.id, s])
);

const STATION_IDLE_PHASES = [0, 170, 340, 510, 680, 850, 1020, 1190] as const;

const BUBBLE_TONE_CLASSES: Record<BubbleTone, string> = {
  positive: "border-kairo-positive/45 text-kairo-positive",
  negative: "border-kairo-negative/45 text-kairo-negative",
  info: "border-kairo-info/45 text-kairo-info",
  caution: "border-kairo-caution/45 text-kairo-caution",
  neutral: "border-kairo-border-strong text-kairo-ink",
};

function floorModePillClass(mode: FloorMode): string {
  switch (mode) {
    case "SCAN_BURST":
    case "CASH_DEFENSE":
      return "kairo-tone-caution";
    case "LIVE_POSITION_GUARD":
    case "LIVE_PATROL":
      return "kairo-tone-positive";
    case "NIGHT_WATCH":
    default:
      return "kairo-gold-pill";
  }
}

function floorModeDotClass(mode: FloorMode): string {
  switch (mode) {
    case "SCAN_BURST":
    case "CASH_DEFENSE":
      return "bg-kairo-caution";
    case "LIVE_POSITION_GUARD":
    case "LIVE_PATROL":
      return "bg-kairo-positive";
    case "NIGHT_WATCH":
    default:
      return "bg-kairo-gold";
  }
}

function getBubbleAnchorStyle(agentId: AgentId): {
  left: string;
  top: string;
  transform: string;
} {
  const st = STATION_BY_ID.get(agentId);
  if (!st) {
    return { left: "50%", top: "10%", transform: "translateX(-50%)" };
  }
  const rawLeftPct = (st.x / LOGICAL_W) * 100;
  const clampedLeftPct = Math.max(13, Math.min(87, rawLeftPct));
  const topPct = Math.max(3, ((st.hitBox.y - 6) / LOGICAL_H) * 100);
  return {
    left: `${clampedLeftPct}%`,
    top: `${topPct}%`,
    transform: "translate(-50%, -100%)",
  };
}

// 10x10 pixel character matrices (idle0, idle1, active/work posture)
const SPRITE_FRAME_0 = [
  "...TTTT...",
  "..TTTTTT..",
  "..TVVVVT..",
  "..TTTTTT..",
  "...BBBB...",
  ".TBBBBBBT.",
  ".B.BBBB.B.",
  "...BBBB...",
  "...B..B...",
  "..BB..BB..",
];

const SPRITE_FRAME_1 = [
  "..........",
  "...TTTT...",
  "..TTTTTT..",
  "..TVVVVT..",
  "..TTTTTT..",
  ".TBBBBBBT.",
  "..BBBBBB..",
  "...BBBB...",
  "...B..B...",
  "..BB..BB..",
];

const SPRITE_FRAME_WORK = [
  ".V.TTTT.V.",
  "..TTTTTT..",
  "..TVVVVT..",
  "..TTTTTT..",
  ".T.BBBB.T.",
  "..BBBBBB..",
  "...BBBB...",
  "...BBBB...",
  "...B..B...",
  "..BB..BB..",
];

function stateColor(state: AgentState, palette: FloorCanvasPalette): string {
  switch (state) {
    case "ACTIVE":
      return palette.info;
    case "PASS":
      return palette.positive;
    case "ALERT":
      return palette.caution;
    case "REJECT":
    case "ERROR":
      return palette.negative;
    default:
      return palette.neutral;
  }
}

function stateDotClass(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "bg-kairo-info";
    case "PASS":
      return "bg-kairo-positive";
    case "ALERT":
      return "bg-kairo-caution";
    case "REJECT":
    case "ERROR":
      return "bg-kairo-negative";
    default:
      return "bg-kairo-ink-muted";
  }
}

function stateBadgeClass(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "kairo-tone-info";
    case "PASS":
      return "kairo-tone-positive";
    case "ALERT":
      return "kairo-tone-caution";
    case "REJECT":
    case "ERROR":
      return "kairo-tone-negative";
    default:
      return "border-kairo-border bg-kairo-elevated text-kairo-ink-secondary";
  }
}

function drawSprite(
  ctx: CanvasRenderingContext2D,
  matrix: string[],
  ox: number,
  oy: number,
  colors: { T: string; V: string; B: string },
  roleId?: AgentId,
  scale = 2
) {
  for (let r = 0; r < matrix.length; r += 1) {
    const row = matrix[r];
    for (let c = 0; c < row.length; c += 1) {
      const ch = row[c];
      if (ch === ".") continue;
      ctx.fillStyle = ch === "T" ? colors.T : ch === "V" ? colors.V : colors.B;
      ctx.fillRect(ox + c * scale, oy + r * scale, scale, scale);
    }
  }
  // Subtle role-specific pixel cue so all 8 agents are distinct silhouettes
  if (!roleId) return;
  ctx.fillStyle = colors.V;
  switch (roleId) {
    case "scout":
      ctx.fillRect(ox + 9 * scale, oy - 2, scale, scale);
      ctx.fillRect(ox + 9 * scale, oy - 4, 1, 2);
      break;
    case "gatekeeper":
      ctx.fillRect(ox + 4 * scale, oy - 2, 2 * scale, scale);
      break;
    case "strategist":
      ctx.fillRect(ox + 2 * scale, oy + 2 * scale, 6 * scale, 1);
      break;
    case "gap_sentinel":
      ctx.fillRect(ox + 1 * scale, oy - 2, scale, scale);
      ctx.fillRect(ox + 8 * scale, oy - 2, scale, scale);
      break;
    case "ml_oracle":
      ctx.fillRect(ox + 3 * scale, oy - 2, scale, scale);
      ctx.fillRect(ox + 6 * scale, oy - 2, scale, scale);
      break;
    case "catalyst":
      ctx.fillRect(ox + 4 * scale, oy - 3, 2, 3);
      ctx.fillRect(ox + 3 * scale, oy - 3, 4, 1);
      break;
    case "risk_coach":
      ctx.fillRect(ox + 4 * scale, oy + 5 * scale, 2 * scale, scale);
      break;
    default:
      break;
  }
}

function interpolatePolyline(
  pts: Array<[number, number]>,
  t: number
): [number, number] {
  if (pts.length === 1) return pts[0];
  let total = 0;
  const lengths: number[] = [];
  for (let i = 0; i < pts.length - 1; i += 1) {
    const d = Math.hypot(
      pts[i + 1][0] - pts[i][0],
      pts[i + 1][1] - pts[i][1]
    );
    lengths.push(d);
    total += d;
  }
  if (total === 0) return pts[0];
  let target = Math.max(0, Math.min(1, t)) * total;
  for (let i = 0; i < lengths.length; i += 1) {
    if (target <= lengths[i] || i === lengths.length - 1) {
      const ratio = lengths[i] > 0 ? target / lengths[i] : 0;
      return [
        pts[i][0] + (pts[i + 1][0] - pts[i][0]) * ratio,
        pts[i][1] + (pts[i + 1][1] - pts[i][1]) * ratio,
      ];
    }
    target -= lengths[i];
  }
  return pts[pts.length - 1];
}

function drawOpsWorkstation(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  elapsedSec: number,
  state: AgentState,
  palette: FloorCanvasPalette,
  floorState: FloorDerivedState
) {
  const { x, y } = station;
  const deskX = x - 56;
  const deskY = y - 30;
  const deskW = 112;
  const deskH = 38;

  // Architectural L-desk surface
  ctx.fillStyle = palette.deskFill;
  ctx.fillRect(deskX, deskY, deskW, deskH);
  ctx.fillRect(deskX, deskY + deskH, 16, 12);
  ctx.strokeStyle = palette.deskStroke;
  ctx.lineWidth = 1;
  ctx.strokeRect(deskX + 0.5, deskY + 0.5, deskW - 1, deskH - 1);

  // Desk lamp accent on left wing
  ctx.fillStyle = palette.lampBg;
  ctx.fillRect(deskX + 4, deskY + 4, 8, 4);
  ctx.fillStyle = palette.lampGlow;
  ctx.fillRect(deskX + 3, deskY + 8, 10, 6);

  // High-contrast recessed pixel monitor bay
  const bayX = deskX + 16;
  const bayY = deskY + 4;
  const bayW = 90;
  const bayH = 22;
  ctx.fillStyle = palette.screenBg;
  ctx.fillRect(bayX, bayY, bayW, bayH);
  ctx.strokeStyle = palette.screenBorder;
  ctx.strokeRect(bayX + 0.5, bayY + 0.5, bayW - 1, bayH - 1);

  const ledOn = Math.floor(elapsedSec * 2.1) % 2 === 0;
  const statusColor = stateColor(state, palette);

  switch (station.id) {
    case "scout": {
      // Radar scope + continuous gentle sweep (always alive, including NIGHT_WATCH)
      const cx = bayX + 16;
      const cy = bayY + 11;
      ctx.strokeStyle = "#0E7490";
      ctx.beginPath();
      ctx.arc(cx, cy, 7, 0, Math.PI * 2);
      ctx.stroke();
      const angle = (elapsedSec * 1.45) % (Math.PI * 2);
      ctx.strokeStyle = "#22D3EE";
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(
        Math.round(cx + Math.cos(angle) * 6.5),
        Math.round(cy + Math.sin(angle) * 6.5)
      );
      ctx.stroke();
      // Watchlist ticker bars
      ctx.fillStyle = "#10B981";
      ctx.fillRect(bayX + 32, bayY + 5, 22, 3);
      ctx.fillStyle = "#22D3EE";
      ctx.fillRect(bayX + 32, bayY + 10, 38, 3);
      ctx.fillStyle = ledOn ? "#C8A45D" : palette.screenMutedBar;
      ctx.fillRect(bayX + 32, bayY + 15, 28, 3);
      break;
    }
    case "gatekeeper": {
      // SPY 2-Gate Macro Wall Board
      const g1Color =
        floorState.spyGate1Pass === true
          ? "#10B981"
          : floorState.spyGate1Pass === false
            ? "#F59E0B"
            : "#64748B";
      const g2Color =
        floorState.spyGate2Pass === true
          ? "#10B981"
          : floorState.spyGate2Pass === false
            ? "#F43F5E"
            : "#64748B";
      ctx.fillStyle = g1Color;
      ctx.fillRect(bayX + 6, bayY + 5, 26, 4);
      ctx.fillStyle = g2Color;
      ctx.fillRect(bayX + 6, bayY + 12, 26, 4);
      // Gate pillars + lock bar
      ctx.fillStyle = "#475569";
      ctx.fillRect(bayX + 42, bayY + 4, 5, 14);
      ctx.fillRect(bayX + 76, bayY + 4, 5, 14);
      ctx.fillStyle = floorState.isMacroCashLocked ? "#F43F5E" : "#10B981";
      ctx.fillRect(bayX + 47, bayY + 10, 29, 3);
      break;
    }
    case "strategist": {
      ctx.fillStyle = palette.screenSubPanel;
      ctx.fillRect(bayX + 4, bayY + 3, 38, 16);
      ctx.fillRect(bayX + 46, bayY + 3, 40, 16);
      const pts = [14, 11, 13, 9, 8, 10, 6, 8];
      for (let i = 0; i < pts.length; i += 1) {
        ctx.fillStyle = i % 3 === 0 ? "#F43F5E" : "#10B981";
        ctx.fillRect(bayX + 7 + i * 4, bayY + pts[i], 2, 4);
      }
      ctx.fillStyle = "#38BDF8";
      ctx.fillRect(bayX + 50, bayY + 13, 8, 2);
      ctx.fillRect(bayX + 58, bayY + 10, 10, 2);
      ctx.fillRect(bayX + 68, bayY + 7, 12, 2);
      break;
    }
    case "gap_sentinel": {
      ctx.fillStyle = "#64748B";
      ctx.fillRect(bayX + 8, bayY + 3, 6, 16);
      ctx.fillRect(bayX + 76, bayY + 3, 6, 16);
      ctx.fillStyle =
        state === "REJECT" ? "#F43F5E" : ledOn ? "#F59E0B" : "#B45309";
      ctx.fillRect(bayX + 14, bayY + 7, 62, 2);
      ctx.fillRect(bayX + 14, bayY + 13, 62, 2);
      const scanX = bayX + 16 + Math.floor((elapsedSec * 28) % 56);
      ctx.fillStyle = "#FAFAFA";
      ctx.fillRect(scanX, bayY + 6, 3, 4);
      break;
    }
    case "ml_oracle": {
      for (let bay = 0; bay < 3; bay += 1) {
        const bx = bayX + 6 + bay * 27;
        ctx.fillStyle = palette.screenSubPanel;
        ctx.fillRect(bx, bayY + 3, 22, 16);
        for (let row = 0; row < 3; row += 1) {
          const activeLed = (Math.floor(elapsedSec * 3.5) + bay + row) % 3 === 0;
          ctx.fillStyle = activeLed
            ? row === 1
              ? "#22D3EE"
              : "#10B981"
            : palette.screenMutedBar;
          ctx.fillRect(bx + 3, bayY + 5 + row * 4, 4, 2);
          ctx.fillStyle = "#475569";
          ctx.fillRect(bx + 9, bayY + 5 + row * 4, 10, 2);
        }
      }
      break;
    }
    case "catalyst": {
      const ax = bayX + 20;
      ctx.fillStyle = "#94A3B8";
      ctx.fillRect(ax - 1, bayY + 7, 2, 12);
      ctx.fillStyle = "#C8A45D";
      ctx.fillRect(ax - 4, bayY + 5, 8, 2);
      const pulsePhase = Math.floor(elapsedSec * 2.5) % 3;
      ctx.strokeStyle =
        pulsePhase === 0 ? "#10B981" : pulsePhase === 1 ? "#C8A45D" : "#475569";
      ctx.beginPath();
      ctx.arc(ax, bayY + 5, 5 + pulsePhase * 3, Math.PI * 1.15, Math.PI * 1.85);
      ctx.stroke();
      ctx.fillStyle = statusColor;
      ctx.fillRect(bayX + 40, bayY + 5, 42, 3);
      ctx.fillStyle = "#475569";
      ctx.fillRect(bayX + 40, bayY + 10, 32, 3);
      ctx.fillRect(bayX + 40, bayY + 15, 24, 2);
      break;
    }
  }

  // Front desk status LED bar
  ctx.fillStyle = statusColor;
  ctx.fillRect(deskX + 16, deskY + 30, 12, 3);
  ctx.fillStyle = palette.ledRailBg;
  ctx.fillRect(deskX + 32, deskY + 30, 74, 3);

  // Chair silhouette
  ctx.fillStyle = palette.chairFill;
  ctx.fillRect(x - 12, y + 2, 24, 14);
  ctx.fillStyle = palette.chairInner;
  ctx.fillRect(x - 9, y + 4, 18, 10);
}

function drawMacroBarrierGate(
  ctx: CanvasRenderingContext2D,
  elapsedSec: number,
  palette: FloorCanvasPalette,
  isPrimaryFocus: boolean
) {
  // Positioned directly on conduit 02 -> 03 ([404, 114] -> [464, 114])
  const gx = 434;
  const gyTop = 92;
  const gyBot = 136;

  // Pillars
  ctx.fillStyle = isPrimaryFocus ? palette.caution : palette.negative;
  ctx.fillRect(gx - 5, gyTop, 10, 6);
  ctx.fillRect(gx - 5, gyBot - 6, 10, 6);

  // Vertical lock bars (subtle breathing pulse)
  const pulse = Math.floor(elapsedSec * 2.5) % 2 === 0;
  ctx.fillStyle = pulse ? palette.caution : palette.negative;
  ctx.fillRect(gx - 2, gyTop + 6, 4, 32);

  // Shield diamond centerpiece
  ctx.fillStyle = palette.floorBg;
  ctx.fillRect(gx - 5, 109, 10, 10);
  ctx.strokeStyle = isPrimaryFocus ? palette.caution : palette.negative;
  ctx.lineWidth = 1.5;
  ctx.strokeRect(gx - 5.5, 108.5, 11, 11);
  ctx.fillStyle = pulse ? palette.negative : palette.caution;
  ctx.fillRect(gx - 2, 112, 4, 4);
}

function drawCommitteeSuite(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  elapsedSec: number,
  state: AgentState,
  palette: FloorCanvasPalette,
  floorState: FloorDerivedState,
  reducedMotion: boolean,
  isWorking: boolean
) {
  const { x, y } = station;
  const statusColor = stateColor(state, palette);

  // Conference table
  ctx.fillStyle = palette.tableFill;
  ctx.fillRect(x - 54, y - 10, 108, 28);
  ctx.strokeStyle = palette.tableStroke;
  ctx.lineWidth = 1;
  ctx.strokeRect(x - 53.5, y - 9.5, 107, 27);

  // Centerpiece holo-verdict bar
  ctx.fillStyle = palette.screenBg;
  ctx.fillRect(x - 32, y - 4, 64, 16);
  const verdictBarColor =
    floorState.mode === "NIGHT_WATCH"
      ? palette.neutral
      : isWorking
        ? palette.gold
        : statusColor;
  ctx.fillStyle = verdictBarColor;
  ctx.fillRect(x - 24, y + 2, 48, 3);

  const isDebating =
    !reducedMotion &&
    (floorState.mode === "SCAN_BURST" ||
      (floorState.mode === "LIVE_PATROL" && isWorking));

  // Bull vs Bear alternating debate sparks toward Chair verdict table
  if (isDebating) {
    const phase = (elapsedSec * 2.2) % 1;
    const bullX = Math.round(x - 62 + phase * 30);
    const bearX = Math.round(x + 62 - phase * 30);
    ctx.fillStyle = palette.positive;
    ctx.fillRect(bullX, y + 2, 5, 3);
    ctx.fillStyle = palette.negative;
    ctx.fillRect(bearX, y + 2, 5, 3);
  }

  const stepPeriod = isDebating || isWorking ? 0.22 : floorState.mode === "NIGHT_WATCH" ? 0.85 : 0.52;
  const frameIdx = Math.floor(elapsedSec / stepPeriod) % 2;
  const frameMatrix =
    isDebating && frameIdx === 0
      ? SPRITE_FRAME_WORK
      : frameIdx === 0
        ? SPRITE_FRAME_0
        : SPRITE_FRAME_1;
  const bob = !reducedMotion && floorState.mode !== "NIGHT_WATCH" && frameIdx === 0 ? 0 : 1;

  // Bull advocate (left)
  drawSprite(ctx, frameMatrix, x - 84, y - 4 + bob, palette.bullSprite, undefined, 2);

  // Bear advocate (right)
  drawSprite(
    ctx,
    frameMatrix,
    x + 64,
    y - 4 + (bob === 0 ? 1 : 0),
    palette.bearSprite,
    undefined,
    2
  );

  // Judge podium + Chair sprite (top center)
  ctx.fillStyle = palette.podiumFill;
  ctx.fillRect(x - 18, y - 34, 36, 12);
  ctx.strokeStyle = palette.podiumStroke;
  ctx.strokeRect(x - 17.5, y - 33.5, 35, 11);
  drawSprite(
    ctx,
    isWorking ? SPRITE_FRAME_WORK : frameMatrix,
    x - 10,
    y - 52 + bob,
    palette.sprites.investment_committee,
    "investment_committee",
    2
  );

  // Calm dim ambience over Committee room during NIGHT_WATCH
  if (floorState.mode === "NIGHT_WATCH") {
    ctx.fillStyle = palette.committeeDimWash;
    ctx.fillRect(
      station.hitBox.x + 1,
      station.hitBox.y + 1,
      station.hitBox.w - 2,
      station.hitBox.h - 2
    );
  }
}

function drawRiskCoachSuite(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  elapsedSec: number,
  state: AgentState,
  palette: FloorCanvasPalette,
  floorState: FloorDerivedState,
  reducedMotion: boolean,
  isWorking: boolean
) {
  const { x, y } = station;
  const statusColor = stateColor(state, palette);
  const guard = floorState.positionGuard;

  // Left-center Risk & Order Console
  const conX = x - 96;
  const conY = y - 32;
  ctx.fillStyle = palette.deskFill;
  ctx.fillRect(conX, conY, 124, 36);
  ctx.strokeStyle = guard ? palette.padBorderGuardFocus : palette.deskStroke;
  ctx.lineWidth = 1;
  ctx.strokeRect(conX + 0.5, conY + 0.5, 123, 35);

  // Screen well
  ctx.fillStyle = palette.screenBg;
  ctx.fillRect(conX + 6, conY + 5, 112, 20);

  if (guard) {
    // Live SL -> Entry -> Live -> TP progress track directly on console display
    const trackX = conX + 12;
    const trackY = conY + 13;
    const trackW = 80;
    ctx.fillStyle = "#334155";
    ctx.fillRect(trackX, trackY, trackW, 4);

    const fillColor =
      guard.healthTone === "positive"
        ? "#10B981"
        : guard.healthTone === "negative"
          ? "#F43F5E"
          : "#F59E0B";
    const fillW = Math.max(4, Math.round(trackW * guard.progress01));
    ctx.fillStyle = fillColor;
    ctx.fillRect(trackX, trackY, fillW, 4);

    // SL & TP ticks
    ctx.fillStyle = "#F43F5E";
    ctx.fillRect(trackX - 1, trackY - 3, 2, 10);
    ctx.fillStyle = "#10B981";
    ctx.fillRect(trackX + trackW - 1, trackY - 3, 2, 10);

    // Live cursor marker
    ctx.fillStyle = "#FAFAFA";
    ctx.fillRect(trackX + Math.min(trackW - 2, Math.max(0, fillW - 1)), trackY - 2, 3, 8);

    // Guard beacon
    ctx.fillStyle = fillColor;
    ctx.fillRect(conX + 99, conY + 9, 13, 12);
  } else {
    // Standard flat 1-slot heat & risk cap bars
    ctx.fillStyle = "#10B981";
    ctx.fillRect(conX + 10, conY + 9, 44, 4);
    ctx.fillStyle = "#C8A45D";
    ctx.fillRect(conX + 10, conY + 16, 68, 4);
    ctx.fillStyle = statusColor;
    ctx.fillRect(conX + 94, conY + 9, 18, 11);
  }

  // Right-side Memory Archive Terminal Rack
  const rackX = x + 42;
  const rackY = y - 38;
  ctx.fillStyle = palette.rackFill;
  ctx.fillRect(rackX, rackY, 54, 48);
  ctx.strokeStyle = palette.rackStroke;
  ctx.strokeRect(rackX + 0.5, rackY + 0.5, 53, 47);

  for (let row = 0; row < 4; row += 1) {
    const activeLed = (Math.floor(elapsedSec * 2.5) + row) % 4 === 0;
    ctx.fillStyle = activeLed ? (guard ? "#10B981" : palette.gold) : palette.screenMutedBar;
    ctx.fillRect(rackX + 6, rackY + 7 + row * 10, 6, 4);
    ctx.fillStyle = palette.rackBar;
    ctx.fillRect(rackX + 16, rackY + 8 + row * 10, 32, 2);
  }

  // Chief Risk & Order sprite
  const stepPeriod = guard || isWorking ? 0.24 : floorState.mode === "NIGHT_WATCH" ? 0.85 : 0.55;
  const frameIdx = Math.floor(elapsedSec / stepPeriod) % 2;
  const frameMatrix =
    guard && frameIdx === 0
      ? SPRITE_FRAME_WORK
      : isWorking
        ? SPRITE_FRAME_WORK
        : frameIdx === 0
          ? SPRITE_FRAME_0
          : SPRITE_FRAME_1;
  const bob = !reducedMotion && floorState.mode !== "NIGHT_WATCH" && frameIdx === 0 ? 0 : 1;

  drawSprite(
    ctx,
    frameMatrix,
    x - 44,
    y + 8 + bob,
    palette.sprites.risk_coach,
    "risk_coach",
    2
  );
}

export function PixelWarRoom({
  agents,
  latestRun,
  macroRegime,
  cryptoTickers,
  wsState = "offline",
  radarItems = [],
  activePicks = [],
  livePricesBySymbol = {},
  killSwitchActive,
  selectedAgentId,
  isReplayMode,
  activeEvent,
  scanningKey,
  openPositionsCount = 0,
  replayStepIndex = -1,
  funnel = null,
  usDeskScan = null,
  openDeskPosition = null,
  memoryRows = [],
  marketSession = null,
  onSelectAgent,
  onDispatchPatrol,
  onEnterReplay,
}: PixelWarRoomProps) {
  const { theme } = useTheme();
  const { playClick, playAlert, playPulse } = useTerminalAudio();
  const playPulseRef = useRef(playPulse);
  playPulseRef.current = playPulse;

  const sectionRef = useRef<HTMLElement | null>(null);
  const canvasBoxRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const renderOnceRef = useRef<(() => void) | null>(null);

  const [hoveredId, setHoveredId] = useState<AgentId | null>(null);
  const [bubbleCycleTick, setBubbleCycleTick] = useState(0);
  const [isDesktop, setIsDesktop] = useState(false);
  const [scanBurstActive, setScanBurstActive] = useState(false);
  const [loopRunning, setLoopRunning] = useState(true);

  const isTabVisibleRef = useRef(true);
  const isInViewportRef = useRef(true);
  const reducedMotionRef = useRef(false);
  const prevRunIdRef = useRef<string | null | undefined>(undefined);
  const scanBurstTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const floorState = useMemo(
    () =>
      deriveFloorState({
        marketSession,
        isReplayMode,
        scanningKey,
        scanBurstActive,
        usDeskScan,
        openDeskPosition,
        openPositionsCount,
        livePricesBySymbol,
        macroRegime,
        funnel,
        agents,
      }),
    [
      marketSession,
      isReplayMode,
      scanningKey,
      scanBurstActive,
      usDeskScan,
      openDeskPosition,
      openPositionsCount,
      livePricesBySymbol,
      macroRegime,
      funnel,
      agents,
    ]
  );

  // Trigger SCAN_BURST only when a subsequent non-null run_id replaces a previous non-null run_id
  useEffect(() => {
    const curRunId = latestRun?.run_id ?? null;
    if (!curRunId) return;
    if (!prevRunIdRef.current) {
      prevRunIdRef.current = curRunId;
      return;
    }
    if (curRunId !== prevRunIdRef.current && !isReplayMode) {
      prevRunIdRef.current = curRunId;
      setScanBurstActive(true);
      if (scanBurstTimerRef.current !== null) {
        clearTimeout(scanBurstTimerRef.current);
      }
      scanBurstTimerRef.current = setTimeout(() => {
        setScanBurstActive(false);
      }, 7000);
    }
    return () => {
      if (scanBurstTimerRef.current !== null) {
        clearTimeout(scanBurstTimerRef.current);
      }
    };
  }, [latestRun?.run_id, isReplayMode]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(min-width: 640px)");
    setIsDesktop(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  // Rotate real-data callouts only while visible & in viewport
  useEffect(() => {
    const id = window.setInterval(() => {
      if (!isTabVisibleRef.current || !isInViewportRef.current) return;
      setBubbleCycleTick((t) => t + 1);
    }, 4000);
    return () => window.clearInterval(id);
  }, []);

  // HiDPI backing store synchronization
  useEffect(() => {
    const box = canvasBoxRef.current;
    const canvas = canvasRef.current;
    if (!box || !canvas) return;

    const syncBackingStore = () => {
      const rect = box.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const dpr = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
      const targetW = Math.max(LOGICAL_W, Math.round(rect.width * dpr));
      const targetH = Math.max(LOGICAL_H, Math.round(rect.height * dpr));
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
        renderOnceRef.current?.();
      }
    };

    syncBackingStore();
    const ro = new ResizeObserver(syncBackingStore);
    ro.observe(box);
    window.addEventListener("resize", syncBackingStore);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", syncBackingStore);
    };
  }, []);

  // Refs feeding latest props into RAF loop without tearing down canvas state
  const propsRef = useRef({
    agents,
    floorState,
    theme,
    selectedAgentId,
    hoveredId,
    isReplayMode,
    activeEvent,
    scanningKey,
  });
  propsRef.current = {
    agents,
    floorState,
    theme,
    selectedAgentId,
    hoveredId,
    isReplayMode,
    activeEvent,
    scanningKey,
  };

  // Track replay/live event burst & per-station work timers
  const animStateRef = useRef<{
    lastEventKey: string | null;
    packetProgress: number;
    packetTargetIdx: number;
    burstTime: number;
    burstColor: string;
    burstX: number;
    burstY: number;
    stationWorkUntil: number[];
    elapsedSec: number;
  }>({
    lastEventKey: null,
    packetProgress: 1,
    packetTargetIdx: 0,
    burstTime: 0,
    burstColor: "#10B981",
    burstX: 122,
    burstY: 114,
    stationWorkUntil: new Array(STATIONS.length).fill(0),
    elapsedSec: 0,
  });

  const pulsePoolRef = useRef<WirePulseParticle[]>([]);

  useEffect(() => {
    if (!activeEvent) return;
    const key = `${activeEvent.run_id}-${activeEvent.agent_id}-${activeEvent.timestamp}-${activeEvent.state}`;
    if (animStateRef.current.lastEventKey === key) return;

    const idx = STATIONS.findIndex((s) => s.id === activeEvent.agent_id);
    if (idx < 0) return;

    const palette = getFloorCanvasPalette(theme);
    animStateRef.current.lastEventKey = key;
    animStateRef.current.packetProgress = 0;
    animStateRef.current.packetTargetIdx = idx;
    animStateRef.current.burstTime = 0.45;
    animStateRef.current.burstColor = stateColor(activeEvent.state, palette);
    animStateRef.current.burstX = STATIONS[idx].x;
    animStateRef.current.burstY = STATIONS[idx].y - 16;
    animStateRef.current.stationWorkUntil[idx] = animStateRef.current.elapsedSec + 1.0;
    renderOnceRef.current?.();
  }, [activeEvent, theme]);

  // Burst cascade on SCAN_BURST activation
  useEffect(() => {
    if (floorState.mode === "SCAN_BURST") {
      const palette = getFloorCanvasPalette(theme);
      spawnFunnelCascadePulses(
        pulsePoolRef.current,
        floorState.segmentDensities,
        {
          primary: palette.gold,
          shadow: palette.info,
          caution: palette.caution,
        },
        floorState.isMacroCashLocked
      );
    }
  }, [floorState.mode, floorState.segmentDensities, floorState.isMacroCashLocked, theme]);

  const drawFrame = useCallback((dtSec: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const p = propsRef.current;
    const palette = getFloorCanvasPalette(p.theme);
    const fs = p.floorState;
    const agentById = new Map(p.agents.map((a) => [a.agent_id, a]));
    const anim = animStateRef.current;
    const reducedMotion = reducedMotionRef.current;
    const elapsedSec = anim.elapsedSec;

    ctx.setTransform(
      canvas.width / LOGICAL_W,
      0,
      0,
      canvas.height / LOGICAL_H,
      0,
      0
    );
    ctx.imageSmoothingEnabled = false;

    // 1. Theme-matched Architectural Floor Base
    ctx.fillStyle = palette.floorBg;
    ctx.fillRect(0, 0, LOGICAL_W, LOGICAL_H);

    // Subtle 24px architectural drafting grid
    ctx.strokeStyle = palette.gridLine;
    ctx.lineWidth = 1;
    for (let gx = 0; gx <= LOGICAL_W; gx += 24) {
      ctx.beginPath();
      ctx.moveTo(gx + 0.5, 0);
      ctx.lineTo(gx + 0.5, LOGICAL_H);
      ctx.stroke();
    }
    for (let gy = 0; gy <= LOGICAL_H; gy += 24) {
      ctx.beginPath();
      ctx.moveTo(0, gy + 0.5);
      ctx.lineTo(LOGICAL_W, gy + 0.5);
      ctx.stroke();
    }

    // Left Zone: OPERATIONS TRADING FLOOR
    ctx.fillStyle = palette.opsZoneBg;
    ctx.fillRect(16, 16, 630, 328);
    ctx.strokeStyle = palette.opsZoneBorder;
    ctx.strokeRect(16.5, 16.5, 629, 327);

    // Right Zone: GOVERNANCE SUITE
    ctx.fillStyle = palette.govZoneBg;
    ctx.fillRect(676, 16, 268, 328);
    ctx.strokeStyle = palette.govZoneBorder;
    ctx.strokeRect(676.5, 16.5, 267, 327);

    // Horizontal divider between Room 07 and Room 08
    ctx.strokeStyle = palette.govDivider;
    ctx.beginPath();
    ctx.moveTo(684, 184.5);
    ctx.lineTo(936, 184.5);
    ctx.stroke();

    // Champagne Gold Glass Partition Wall (pass-through at y=104..124)
    ctx.fillStyle = palette.glassFill;
    ctx.fillRect(656, 16, 12, 88);
    ctx.fillRect(656, 124, 12, 220);
    ctx.strokeStyle = palette.glassStroke;
    ctx.strokeRect(656.5, 16.5, 11, 87);
    ctx.strokeRect(656.5, 124.5, 11, 219);
    ctx.fillStyle = palette.glassPost;
    ctx.fillRect(655, 16, 14, 4);
    ctx.fillRect(655, 100, 14, 4);
    ctx.fillRect(655, 124, 14, 4);
    ctx.fillRect(655, 340, 14, 4);

    // 2. Left Data Intake Node & Floor Conduits
    ctx.fillStyle = palette.intakeNodeBg;
    ctx.fillRect(8, 110, 8, 8);
    ctx.fillStyle = palette.intakeNodeDot;
    ctx.fillRect(11, 113, 2, 2);

    ctx.strokeStyle = palette.conduitOuter;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(INTAKE_SEGMENT[0][0], INTAKE_SEGMENT[0][1]);
    ctx.lineTo(INTAKE_SEGMENT[1][0], INTAKE_SEGMENT[1][1]);
    ctx.stroke();
    ctx.strokeStyle = palette.conduitActive;
    ctx.lineWidth = 1;
    ctx.stroke();

    const activeIdx = p.activeEvent
      ? STATIONS.findIndex((s) => s.id === p.activeEvent?.agent_id)
      : -1;

    const liveActiveIdx = (() => {
      if (p.isReplayMode) return activeIdx;
      let highest = -1;
      for (let i = 0; i < STATIONS.length; i += 1) {
        if (agentById.get(STATIONS[i].id)?.state === "ACTIVE") {
          highest = i;
        }
      }
      if (highest >= 0) return highest;
      if (p.scanningKey !== null) {
        return Math.floor(elapsedSec * 1.4) % STATIONS.length;
      }
      return -1;
    })();

    for (let sIdx = 0; sIdx < CONDUIT_SEGMENTS.length; sIdx += 1) {
      const seg = CONDUIT_SEGMENTS[sIdx];
      const isIncomingActive = liveActiveIdx > 0 && liveActiveIdx === sIdx + 1;
      const isTraversed = liveActiveIdx > sIdx + 1;
      const isBarrierSegment = fs.isMacroCashLocked && sIdx === 1;

      ctx.strokeStyle = palette.conduitOuter;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.moveTo(seg[0][0], seg[0][1]);
      for (let i = 1; i < seg.length; i += 1) {
        ctx.lineTo(seg[i][0], seg[i][1]);
      }
      ctx.stroke();

      ctx.strokeStyle = isBarrierSegment
        ? palette.conduitBlocked
        : isIncomingActive
          ? p.isReplayMode
            ? palette.conduitReplay
            : palette.conduitActive
          : isTraversed
            ? palette.conduitTraversed
            : palette.conduitIdle;
      ctx.lineWidth = isBarrierSegment ? 1.5 : 1;
      ctx.stroke();
    }

    // Draw wire pulse packets (time-based 60fps movement)
    stepAndDrawWirePulses(
      ctx,
      pulsePoolRef.current,
      ALL_WIRE_SEGMENTS,
      interpolatePolyline,
      {
        dtSec,
        reducedMotion,
        packetCoreColor: palette.packetCore,
        isMacroCashLocked: fs.isMacroCashLocked && !p.isReplayMode,
        blockedColor: palette.caution,
        idleDotColor: palette.conduitActive,
        onStationHit: (stationIdx) => {
          if (stationIdx >= 0 && stationIdx < STATIONS.length) {
            anim.stationWorkUntil[stationIdx] = elapsedSec + 0.6;
          }
        },
      }
    );

    // Replay / Active Event Data Packet travelling into active station
    if (anim.packetProgress < 1 && anim.packetTargetIdx > 0) {
      const seg = CONDUIT_SEGMENTS[anim.packetTargetIdx - 1];
      if (seg) {
        const eased = 1 - Math.pow(1 - anim.packetProgress, 3);
        const trailT = Math.max(0, eased - 0.09);
        const [tx, ty] = interpolatePolyline(seg, trailT);
        ctx.fillStyle = palette.gold;
        ctx.fillRect(Math.round(tx) - 2, Math.round(ty) - 2, 4, 4);

        const [px, py] = interpolatePolyline(seg, eased);
        ctx.fillStyle = p.isReplayMode ? palette.caution : palette.info;
        ctx.fillRect(Math.round(px) - 3, Math.round(py) - 3, 6, 6);
        ctx.fillStyle = palette.packetCore;
        ctx.fillRect(Math.round(px) - 1, Math.round(py) - 1, 2, 2);
      }
      if (!reducedMotion) {
        anim.packetProgress = Math.min(1, anim.packetProgress + dtSec * 2.4);
      } else {
        anim.packetProgress = 1;
      }
    }

    // 3. Draw 8 Workstations & Governance Rooms
    for (let i = 0; i < STATIONS.length; i += 1) {
      const st = STATIONS[i];
      const agent = agentById.get(st.id);
      const state: AgentState = agent?.state ?? "IDLE";
      const isSelected = p.selectedAgentId === st.id;
      const isHovered = p.hoveredId === st.id;
      const isFiring = p.isReplayMode && p.activeEvent?.agent_id === st.id;
      const isGateFocus = st.id === "gatekeeper" && fs.mode === "CASH_DEFENSE";
      const isGuardFocus = st.id === "risk_coach" && fs.mode === "LIVE_POSITION_GUARD";
      const isWorking = isFiring || Boolean(p.scanningKey) || anim.stationWorkUntil[i] > elapsedSec;

      const { x: padX, y: padY, w: padW, h: padH } = st.hitBox;

      ctx.fillStyle = isFiring
        ? palette.padBgFiring
        : isSelected
          ? palette.padBgSelected
          : isGateFocus
            ? palette.padBgGateFocus
            : isGuardFocus
              ? palette.padBgGuardFocus
              : isHovered
                ? palette.padBgHover
                : st.zone === "governance"
                  ? palette.padBgGov
                  : palette.padBgOps;
      ctx.fillRect(padX, padY, padW, padH);

      ctx.strokeStyle = isFiring
        ? palette.padBorderFiring
        : isSelected
          ? palette.padBorderSelected
          : isGateFocus
            ? palette.padBorderGateFocus
            : isGuardFocus
              ? palette.padBorderGuardFocus
              : isHovered
                ? palette.padBorderHover
                : st.zone === "governance"
                  ? palette.padBorderGov
                  : palette.padBorderOps;
      ctx.lineWidth = isSelected || isFiring || isGateFocus || isGuardFocus ? 1.5 : 1;
      ctx.strokeRect(padX + 0.5, padY + 0.5, padW - 1, padH - 1);

      // Gentle perimeter radar ring on 01 SCOUT during NIGHT_WATCH
      if (st.id === "scout" && fs.mode === "NIGHT_WATCH" && !reducedMotion) {
        const ringT = (elapsedSec * 0.45) % 1;
        const rSize = Math.round(14 + ringT * 28);
        ctx.save();
        ctx.globalAlpha = Math.max(0, (1 - ringT) * 0.5);
        ctx.strokeStyle = palette.info;
        ctx.lineWidth = 1;
        ctx.strokeRect(st.x - rSize, st.y - Math.round(rSize * 0.65), rSize * 2, Math.round(rSize * 1.3));
        ctx.restore();
      }

      if (st.id === "investment_committee") {
        drawCommitteeSuite(ctx, st, elapsedSec, state, palette, fs, reducedMotion, isWorking);
      } else if (st.id === "risk_coach") {
        drawRiskCoachSuite(ctx, st, elapsedSec, state, palette, fs, reducedMotion, isWorking);
      } else {
        drawOpsWorkstation(ctx, st, elapsedSec, state, palette, fs);

        const phaseSec = (STATION_IDLE_PHASES[i] ?? 0) / 1000;
        const stepPeriod = isWorking
          ? 0.2
          : fs.mode === "NIGHT_WATCH" && st.id !== "scout"
            ? 0.85
            : 0.5;
        const frameIdx = Math.floor((elapsedSec + phaseSec) / stepPeriod) % 2;
        const frameMatrix = isWorking && frameIdx === 0
          ? SPRITE_FRAME_WORK
          : frameIdx === 0
            ? SPRITE_FRAME_0
            : SPRITE_FRAME_1;
        const idleBobY =
          !isWorking && !reducedMotion && fs.mode !== "NIGHT_WATCH" && frameIdx === 0
            ? 1
            : 0;

        drawSprite(
          ctx,
          frameMatrix,
          st.x - 10,
          st.y + 8 + idleBobY,
          palette.sprites[st.id],
          st.id,
          2
        );
      }

      // Crisp blinking console LED
      const ledPeriod = fs.mode === "NIGHT_WATCH" ? 1.1 : 0.55;
      if (!reducedMotion && Math.floor((elapsedSec + i * 0.2) / ledPeriod) % 2 === 0) {
        ctx.fillStyle = stateColor(state, palette);
        ctx.fillRect(padX + padW - 8, padY + 5, 3, 3);
      }

      // Hover inspect corner brackets
      if (isHovered && !isFiring) {
        ctx.fillStyle = palette.bracketColor;
        ctx.fillRect(padX, padY, 6, 1);
        ctx.fillRect(padX, padY, 1, 6);
        ctx.fillRect(padX + padW - 6, padY, 6, 1);
        ctx.fillRect(padX + padW - 1, padY, 1, 6);
      }
    }

    // 4. Macro Barrier Gate on conduit 02 -> 03 whenever Gate 2 is locked
    if (fs.isMacroCashLocked) {
      drawMacroBarrierGate(ctx, elapsedSec, palette, fs.mode === "CASH_DEFENSE");
    }

    // 5. Pixel Particle Burst on Active Event Verdict
    if (anim.burstTime > 0 && !reducedMotion) {
      const progress = 1 - anim.burstTime / 0.45;
      const spread = progress * 28;
      ctx.fillStyle = anim.burstColor;
      const dirs = [
        [-1, -1],
        [1, -1],
        [-1, 1],
        [1, 1],
        [0, -1.3],
        [1.3, 0],
        [-1.3, 0],
      ];
      for (const [dx, dy] of dirs) {
        ctx.fillRect(
          Math.round(anim.burstX + dx * spread),
          Math.round(anim.burstY + dy * spread),
          3,
          3
        );
      }
      anim.burstTime = Math.max(0, anim.burstTime - dtSec);
    }
  }, []);

  renderOnceRef.current = () => drawFrame(0.016);

  // Instant static redraw when theme/selection/hover/mode updates while paused or reduced-motion
  useEffect(() => {
    renderOnceRef.current?.();
  }, [theme, selectedAgentId, hoveredId, floorState]);

  // 60fps Battery-Disciplined RAF Loop (visibilityState + IntersectionObserver + prefers-reduced-motion)
  useEffect(() => {
    const section = sectionRef.current;
    if (typeof window === "undefined") return;

    const motionMq = window.matchMedia("(prefers-reduced-motion: reduce)");
    reducedMotionRef.current = motionMq.matches;
    isTabVisibleRef.current = document.visibilityState === "visible";

    let rafId = 0;
    let lastFrameMs = 0;
    let lastHeartbeatMs = Date.now();
    let isRunning = false;

    const unsubscribeTicks = subscribeLiveTick((ev) => {
      lastHeartbeatMs = Date.now();
      const pal = getFloorCanvasPalette(propsRef.current.theme);
      spawnWirePulse(pulsePoolRef.current, ev.direction, false, {
        colorOverride:
          ev.direction === "up"
            ? pal.positive
            : ev.direction === "down"
              ? pal.negative
              : pal.gold,
      });
      playPulseRef.current();
    });

    const stopLoop = () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      if (isRunning) {
        isRunning = false;
        setLoopRunning(false);
      }
    };

    const tick = (nowMs: number) => {
      if (!isTabVisibleRef.current || !isInViewportRef.current || reducedMotionRef.current) {
        stopLoop();
        return;
      }
      const dtSec = lastFrameMs > 0 ? Math.min(0.05, Math.max(0.001, (nowMs - lastFrameMs) / 1000)) : 1 / 60;
      lastFrameMs = nowMs;
      animStateRef.current.elapsedSec += dtSec;

      const fs = propsRef.current.floorState;
      const pal = getFloorCanvasPalette(propsRef.current.theme);
      const heartbeatMs =
        fs.mode === "SCAN_BURST"
          ? 700
          : fs.mode === "LIVE_PATROL" || fs.mode === "LIVE_POSITION_GUARD"
            ? 1500
            : fs.mode === "CASH_DEFENSE"
              ? 2200
              : STANDBY_HEARTBEAT_MS;

      const nowEpoch = Date.now();
      if (nowEpoch - lastHeartbeatMs >= heartbeatMs) {
        lastHeartbeatMs = nowEpoch;
        if (fs.mode === "SCAN_BURST") {
          spawnFunnelCascadePulses(
            pulsePoolRef.current,
            fs.segmentDensities,
            { primary: pal.gold, shadow: pal.info, caution: pal.caution },
            fs.isMacroCashLocked && !propsRef.current.isReplayMode
          );
        } else if (fs.mode === "NIGHT_WATCH") {
          // Calm low-energy Scout pulse only
          spawnWirePulse(pulsePoolRef.current, "flat", true, {
            colorOverride: pal.info,
            segmentIndex: 0,
            maxSegment: 1,
            speedScale: 0.7,
            isShadow: true,
          });
        } else {
          // Standard flow + occasional subtle research/shadow trickle past macro barrier
          const isShadowTrickle = fs.isMacroCashLocked && Math.random() < 0.35;
          spawnWirePulse(pulsePoolRef.current, "flat", true, {
            colorOverride: isShadowTrickle ? pal.info : pal.gold,
            isShadow: isShadowTrickle,
            speedScale: isShadowTrickle ? 0.75 : 1.0,
          });
        }
      }

      drawFrame(dtSec);
      rafId = window.requestAnimationFrame(tick);
    };

    const syncLoop = () => {
      const shouldRun =
        isTabVisibleRef.current &&
        isInViewportRef.current &&
        !reducedMotionRef.current;

      if (shouldRun && !isRunning) {
        isRunning = true;
        lastFrameMs = 0;
        setLoopRunning(true);
        rafId = window.requestAnimationFrame(tick);
      } else if (!shouldRun) {
        stopLoop();
        drawFrame(0.016);
      }
    };

    const onVisibilityChange = () => {
      isTabVisibleRef.current = document.visibilityState === "visible";
      syncLoop();
    };

    const onMotionChange = (e: MediaQueryListEvent) => {
      reducedMotionRef.current = e.matches;
      syncLoop();
    };

    let io: IntersectionObserver | null = null;
    if (section && "IntersectionObserver" in window) {
      io = new IntersectionObserver(
        (entries) => {
          const visible = entries.some((entry) => entry.isIntersecting);
          isInViewportRef.current = visible;
          syncLoop();
        },
        { threshold: 0.05 }
      );
      io.observe(section);
    }

    document.addEventListener("visibilitychange", onVisibilityChange);
    motionMq.addEventListener("change", onMotionChange);

    // Initial paint & loop start
    drawFrame(0.016);
    syncLoop();

    return () => {
      unsubscribeTicks();
      document.removeEventListener("visibilitychange", onVisibilityChange);
      motionMq.removeEventListener("change", onMotionChange);
      io?.disconnect();
      stopLoop();
    };
  }, [drawFrame]);

  function getStationAtPointer(
    clientX: number,
    clientY: number
  ): StationDef | null {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;

    const lx = ((clientX - rect.left) / rect.width) * LOGICAL_W;
    const ly = ((clientY - rect.top) / rect.height) * LOGICAL_H;

    for (const st of STATIONS) {
      const { x, y, w, h } = st.hitBox;
      if (lx >= x && lx <= x + w && ly >= y && ly <= y + h) {
        return st;
      }
    }
    return null;
  }

  const agentMap = new Map(agents.map((a) => [a.agent_id, a]));
  const reportingCount = agents.filter(
    (a) => a.state !== "IDLE" && a.state !== "ERROR"
  ).length;

  const visibleBubbleIds = selectVisibleBubbleStations({
    isDesktop,
    cycleTick: bubbleCycleTick,
    isReplayMode,
    activeEvent,
    hoveredId,
    selectedAgentId,
  });

  const approvedWatches = useMemo(
    () => activePicks.filter((p) => p.status === "approved" && p.symbol),
    [activePicks]
  );

  const closestWatch = useMemo(() => {
    let best: { symbol: string; distancePct: number; side?: string } | null = null;
    for (const pick of approvedWatches) {
      const sym = String(pick.symbol ?? "").toUpperCase();
      const low = Number(pick.entry_low);
      const high = Number(pick.entry_high);
      if (!sym || !Number.isFinite(low) || !Number.isFinite(high) || low <= 0 || high <= 0) {
        continue;
      }
      const live =
        livePricesBySymbol[sym] ??
        (typeof pick.last_watched_price === "number" ? pick.last_watched_price : null);
      if (typeof live !== "number" || !Number.isFinite(live) || live <= 0) continue;
      let dist = 0;
      if (live > high) dist = ((live - high) / high) * 100;
      else if (live < low) dist = ((live - low) / low) * 100;
      if (!best || Math.abs(dist) < Math.abs(best.distancePct)) {
        best = {
          symbol: sym,
          distancePct: Number(dist.toFixed(2)),
          side: typeof pick.side === "string" ? pick.side : undefined,
        };
      }
    }
    return best;
  }, [approvedWatches, livePricesBySymbol]);

  const topRadar = radarItems[0]
    ? {
        symbol: radarItems[0].symbol,
        distancePct: radarItems[0].distancePct,
        strategy: radarItems[0].strategy,
        distanceAtr: radarItems[0].distanceAtr,
      }
    : null;

  const bubbleCtx = {
    agents,
    floorState,
    macroRegime,
    latestRun,
    usDeskScan,
    funnel,
    memoryRows,
    cryptoTickers,
    killSwitchActive,
    openPositionsCount,
    isReplayMode,
    activeEvent,
    replayStepIndex,
    cycleTick: bubbleCycleTick,
    closestWatch,
    topRadar,
  };

  const guard = floorState.positionGuard;

  return (
    <section
      ref={sectionRef}
      aria-label="24/7 Living Pixel-Art Operations Floor"
      data-testid="operations-floor-section"
      data-floor-mode={floorState.mode}
      data-theme-canvas={theme}
      className={`kairo-bento-card overflow-hidden rounded-xl transition-[border-color] duration-200 ${
        isReplayMode
          ? "border-kairo-caution/50"
          : floorState.mode === "LIVE_POSITION_GUARD"
            ? "border-kairo-gold/55"
            : ""
      }`}
    >
      {/* Header Bar + Controls */}
      <div className="flex flex-col gap-3 border-b border-kairo-border bg-kairo-card px-4 py-3.5 sm:px-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              data-testid="warroom-floor-mode"
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] ${floorModePillClass(floorState.mode)}`}
            >
              <span
                aria-hidden="true"
                className={`h-1.5 w-1.5 rounded-full ${floorModeDotClass(floorState.mode)} ${
                  floorState.mode === "NIGHT_WATCH" ? "" : "kairo-heartbeat"
                }`}
              />
              {floorState.label}
            </span>

            {floorState.isMacroCashLocked && floorState.mode !== "CASH_DEFENSE" && (
              <span className="inline-flex items-center rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider kairo-tone-caution">
                SPY G2 LOCKED
              </span>
            )}

            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-kairo-ink-muted">
              You sleep, they never do.
            </span>
          </div>
          <h1 className="mt-1 text-balance text-lg font-semibold tracking-tight text-kairo-ink">
            Autonomous Operations Floor
          </h1>
          <p className="mt-0.5 font-mono text-[11px] text-kairo-ink-secondary">
            {floorState.shortDescription}
          </p>
        </div>

        {/* Status Readout & Action Controls */}
        <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center">
          {!isReplayMode && (
            <div
              data-testid="warroom-market-scope"
              className="inline-flex items-center gap-1.5 rounded-md border border-kairo-border bg-kairo-elevated px-2.5 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-kairo-info"
            >
              <span className="h-1.5 w-1.5 rounded-full bg-kairo-positive" aria-hidden="true" />
              US EQUITIES
            </div>
          )}

          <div className="flex items-center justify-between gap-3 whitespace-nowrap rounded-md border border-kairo-border bg-kairo-elevated px-3 py-1.5 font-mono text-[11px] tabular-nums sm:justify-start">
            <span className="shrink-0 whitespace-nowrap">
              <span className="text-kairo-ink-muted">UNITS </span>
              <strong className="text-kairo-ink">
                <span className="inline-block min-w-[0.75rem] text-center">{reportingCount}</span>
                /8 (6+2)
              </strong>
            </span>
            <span className="h-3 w-px shrink-0 bg-kairo-border" aria-hidden="true" />
            <span className="shrink-0 whitespace-nowrap">
              <span className="text-kairo-ink-muted">SIGNALS </span>
              <strong className="inline-block min-w-[1.25rem] text-kairo-positive">
                {Math.max(
                  latestRun?.active_pending_picks ?? 0,
                  latestRun?.picks_created ?? 0
                )}
              </strong>
            </span>
            <span className="h-3 w-px shrink-0 bg-kairo-border" aria-hidden="true" />
            <span
              className={`shrink-0 whitespace-nowrap ${
                killSwitchActive ? "font-semibold text-kairo-negative" : "text-kairo-positive"
              }`}
            >
              {killSwitchActive ? "KILL HALT" : "GUARD OK"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
            <motion.button
              type="button"
              disabled={scanningKey !== null}
              onClick={() => {
                playAlert();
                onDispatchPatrol("US");
              }}
              whileTap={{ scale: 0.97 }}
              transition={SNAPPY_SPRING}
              className="kairo-btn-primary inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-md px-3 py-2 font-mono text-[11px] font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-[32px] sm:w-auto sm:py-1.5"
            >
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.7"
                className="h-3.5 w-3.5 shrink-0"
                aria-hidden="true"
              >
                <polygon points="4,3 13,8 4,13" fill="currentColor" stroke="none" />
              </svg>
              <span className="truncate">
                {scanningKey ? "PATROL RUNNING…" : "DISPATCH US PATROL"}
              </span>
            </motion.button>

            {!isReplayMode && (
              <motion.button
                type="button"
                data-testid="patrol-replay-btn"
                onClick={() => {
                  playClick();
                  onEnterReplay("US");
                }}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className="kairo-gold-pill inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-md border px-3 py-2 font-mono text-[11px] font-semibold transition-opacity hover:opacity-85 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:min-h-[32px] sm:w-auto sm:py-1.5"
              >
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  className="h-3.5 w-3.5 shrink-0"
                  aria-hidden="true"
                >
                  <path d="M3.5 8a4.5 4.5 0 1 0 1.25-3.12" strokeLinecap="round" />
                  <path
                    d="M3.5 3.25V6h2.75"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
                <span className="truncate">PATROL REPLAY</span>
              </motion.button>
            )}
          </div>
        </div>
      </div>

      {/* HiDPI Dual-Theme Floorplan Canvas + Crisp Semantic HTML Overlays */}
      <div className="bg-kairo-elevated/70 p-2 sm:p-3">
        <div
          ref={canvasBoxRef}
          data-testid="operations-floor-canvas-frame"
          data-loop-running={loopRunning ? "true" : "false"}
          data-floor-mode={floorState.mode}
          data-theme-canvas={theme}
          className="relative aspect-[960/360] w-full overflow-hidden rounded-lg border border-kairo-border"
        >
          <canvas
            ref={canvasRef}
            width={LOGICAL_W}
            height={LOGICAL_H}
            onMouseMove={(e) => {
              const st = getStationAtPointer(e.clientX, e.clientY);
              setHoveredId(st ? st.id : null);
            }}
            onMouseLeave={() => setHoveredId(null)}
            onClick={(e) => {
              const st = getStationAtPointer(e.clientX, e.clientY);
              if (!st) return;
              const agent = agentMap.get(st.id);
              if (agent) {
                playClick();
                onSelectAgent(agent);
              }
            }}
            className={`block h-full w-full ${
              hoveredId ? "cursor-pointer" : "cursor-default"
            }`}
            aria-label="Interactive 6+2 Quant Office Command Floor. Click any workstation or executive room to inspect Glass-Box formula and metrics."
          />

          {/* Crisp Zone Headers */}
          <div className="pointer-events-none absolute left-[2.4%] top-[2.5%] flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-kairo-ink-secondary sm:gap-2 sm:text-[10px] sm:tracking-[0.14em]">
            <span className="sm:hidden">OPS</span>
            <span className="hidden sm:inline">OPERATIONS TRADING FLOOR</span>
            <span className="rounded border border-kairo-border bg-kairo-card/90 px-1 py-0.5 text-[7px] text-kairo-ink-muted sm:px-1.5 sm:text-[8px]">
              01-06
            </span>
          </div>

          <div className="pointer-events-none absolute right-[2.4%] top-[2.5%] flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-kairo-gold sm:right-auto sm:left-[71.5%] sm:gap-2 sm:text-[10px] sm:tracking-[0.14em]">
            <span className="sm:hidden">GOV</span>
            <span className="hidden sm:inline">GOVERNANCE SUITE</span>
            <span className="kairo-gold-pill rounded border px-1 py-0.5 text-[7px] sm:px-1.5 sm:text-[8px]">
              07-08
            </span>
          </div>

          {/* Crisp HTML Station Label Plates */}
          {STATIONS.map((st) => {
            const agent = agentMap.get(st.id);
            const state: AgentState = agent?.state ?? "IDLE";
            const isSelected = selectedAgentId === st.id;
            const isHovered = hoveredId === st.id;
            const isFiring = isReplayMode && activeEvent?.agent_id === st.id;

            return (
              <div
                key={`label-${st.id}`}
                style={{
                  left: `${(st.x / LOGICAL_W) * 100}%`,
                  top: `${((st.hitBox.y + st.hitBox.h - 2) / LOGICAL_H) * 100}%`,
                }}
                className={`pointer-events-none absolute inline-flex -translate-x-1/2 -translate-y-1/2 items-center gap-1 whitespace-nowrap rounded border px-1 py-0.5 font-mono text-[7px] font-semibold uppercase tracking-normal shadow-xs sm:px-1.5 sm:text-[9px] sm:tracking-wider ${
                  isFiring
                    ? "border-kairo-caution bg-kairo-card text-kairo-caution"
                    : isSelected || isHovered
                      ? "border-kairo-gold bg-kairo-card text-kairo-ink"
                      : "border-kairo-border bg-kairo-card/95 text-kairo-ink"
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${stateDotClass(state)}`} />
                <span className="text-kairo-ink-muted">{st.stage}</span>
                <span className="sm:hidden">{st.mobileLabel}</span>
                <span className="hidden sm:inline">{st.label}</span>
              </div>
            );
          })}

          {/* Rotating Real-Data Speech Bubbles (Zero Emojis) */}
          <AnimatePresence mode="popLayout">
            {visibleBubbleIds.map((agentId) => {
              const bubble = buildRealUnitBubbleText(agentId, bubbleCtx);
              return (
                <motion.div
                  key={`${agentId}-${bubble.text}`}
                  data-testid="warroom-speech-bubble"
                  style={getBubbleAnchorStyle(agentId)}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={SNAPPY_SPRING}
                  className={`pointer-events-none absolute z-10 max-w-[46%] truncate whitespace-nowrap rounded border bg-kairo-card/95 px-2 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider shadow-sm sm:max-w-none sm:text-[10px] ${BUBBLE_TONE_CLASSES[bubble.tone]}`}
                >
                  {bubble.text}
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>

        {/* Status Strip */}
        <div
          data-testid="warroom-status-strip"
          className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-md border border-kairo-border bg-kairo-card px-3 py-1.5 font-mono text-[10px] tabular-nums"
        >
          <div data-testid="warroom-ws-pulse" className="flex flex-wrap items-center gap-2">
            {wsState === "offline" && cryptoTickers.length === 0 ? (
              <>
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-kairo-positive" />
                <span className="font-semibold text-kairo-positive">SUPABASE LIVE</span>
                <span className="text-kairo-ink-muted">ZERO-WAKEUP</span>
                {(usDeskScan?.spy_close ?? macroRegime?.us?.close) != null && (
                  <span translate="no" className="text-kairo-ink-secondary">
                    SPY {usDeskScan?.desk_status ?? macroRegime?.us?.regime ?? "SYNC"} $
                    {(usDeskScan?.spy_close ?? macroRegime?.us?.close ?? 0).toFixed(2)}
                  </span>
                )}
              </>
            ) : (
              <>
                <span
                  aria-hidden="true"
                  className="h-1.5 w-1.5 rounded-full bg-kairo-positive"
                />
                <span className="font-semibold text-kairo-ink">SYNCED</span>
              </>
            )}
          </div>
          <div data-testid="warroom-watch-readout" className="flex items-center gap-2 text-kairo-ink-secondary">
            {guard ? (
              <span className="font-semibold text-kairo-ink">
                GUARDING <span translate="no">{guard.symbol}</span>{" "}
                <span
                  className={
                    guard.pnlPct >= 0 ? "text-kairo-positive" : "text-kairo-negative"
                  }
                >
                  {guard.pnlPct >= 0 ? "+" : ""}
                  {guard.pnlPct.toFixed(2)}%
                </span>{" "}
                ({Math.round(guard.progress01 * 100)}% SL-TP)
              </span>
            ) : approvedWatches.length > 0 ? (
              <span>
                WATCHING {approvedWatches.length}
                {closestWatch
                  ? ` | CLOSEST ${closestWatch.symbol} ${closestWatch.distancePct > 0 ? "+" : ""}${closestWatch.distancePct.toFixed(2)}%`
                  : ""}
              </span>
            ) : topRadar ? (
              <span>
                RADAR LEAD <span translate="no">{topRadar.symbol}</span>{" "}
                {typeof topRadar.distanceAtr === "number"
                  ? `${topRadar.distanceAtr.toFixed(2)} ATR`
                  : `${topRadar.distancePct > 0 ? "+" : ""}${topRadar.distancePct.toFixed(2)}%`}
              </span>
            ) : (
              <span>1-SLOT FLAT | $184 FCD</span>
            )}
          </div>
        </div>

        <div className="pointer-events-none mt-1.5 flex items-center justify-between px-1 font-mono text-[10px] text-kairo-ink-muted">
          <span>
            CLICK ANY WORKSTATION TO OPEN GLASS-BOX INSPECTOR
          </span>
          <span className="hidden sm:inline" data-testid="pipeline-footer-legend">
            6+2 AUTONOMOUS PIPELINE: OPS FLOOR (01-06) -&gt; GOVERNANCE SUITE (07-08)
          </span>
        </div>
      </div>

      {/* Compact 8-Unit (4x2) Status Summary Cards */}
      <motion.div
        aria-label="Unit Status Strip"
        data-testid="warroom-agent-strip"
        variants={STAGGER_CONTAINER}
        initial="hidden"
        animate="visible"
        className="grid grid-cols-2 gap-px border-t border-kairo-border bg-kairo-border sm:grid-cols-4"
      >
        {STATIONS.map((st) => {
          const agent = agentMap.get(st.id);
          if (!agent) return null;
          const isSelected = selectedAgentId === st.id;
          const isFiring = isReplayMode && activeEvent?.agent_id === st.id;

          return (
            <motion.button
              key={st.id}
              type="button"
              data-testid={`agent-status-card-${st.id}`}
              title={`${st.stage} ${agent.name} — ${agent.role}`}
              variants={STAGGER_ITEM}
              whileTap={{ scale: 0.98 }}
              transition={SNAPPY_SPRING}
              onClick={() => {
                playClick();
                onSelectAgent(agent);
              }}
              aria-pressed={isSelected}
              className={`relative flex min-h-[56px] min-w-0 flex-col justify-between gap-1.5 px-2.5 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-kairo-gold sm:px-3 ${
                isFiring
                  ? "bg-kairo-elevated"
                  : isSelected
                    ? "bg-kairo-elevated"
                    : "bg-kairo-card hover:bg-kairo-elevated"
              }`}
            >
              {(isSelected || isFiring) && (
                <motion.span
                  layoutId="warroom-active-unit"
                  transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
                  className={`absolute inset-x-0 top-0 h-0.5 ${
                    isFiring ? "bg-kairo-caution" : "bg-kairo-gold"
                  }`}
                  aria-hidden="true"
                />
              )}
              <div className="flex min-w-0 items-center justify-between gap-1 sm:gap-2">
                <span className="flex min-w-0 flex-1 items-center gap-1.5 font-mono text-[10px] font-semibold text-kairo-ink">
                  <span
                    className={`h-1.5 w-1.5 shrink-0 rounded-full ${stateDotClass(agent.state)}`}
                  />
                  <span className="shrink-0 text-kairo-ink-muted">{st.stage}</span>
                  <span data-testid="agent-card-title" className="min-w-0 truncate">
                    {st.shortName}
                  </span>
                </span>
                <span
                  data-testid="agent-card-badge"
                  className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider ${stateBadgeClass(agent.state)}`}
                >
                  {agent.state}
                </span>
              </div>

              <div className="flex items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
                <span translate="no" className="truncate font-semibold text-kairo-ink-secondary">
                  {agent.last_ticker ?? "WATCH"}
                </span>
                {agent.state === "IDLE" &&
                typeof agent.last_metrics?.evaluated === "number" &&
                agent.last_metrics.evaluated === 0 ? (
                  <span className="shrink-0 text-[9px] text-kairo-ink-muted">
                    STANDBY (0 IN)
                  </span>
                ) : (
                  <span className="shrink-0 text-[9px]">
                    {typeof agent.last_metrics?.evaluated === "number" &&
                      agent.last_metrics.evaluated > 0 && (
                        <>
                          <span className="text-kairo-info">
                            E:{agent.last_metrics.evaluated}
                          </span>{" "}
                        </>
                      )}
                    <span className="text-kairo-positive">P:{agent.pass_count}</span>
                    {" "}
                    <span className="text-kairo-negative">R:{agent.reject_count}</span>
                  </span>
                )}
              </div>
            </motion.button>
          );
        })}
      </motion.div>
    </section>
  );
}
