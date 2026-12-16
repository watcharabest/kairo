"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useTerminalAudio } from "@/components/audio";
import {
  AnimatedNumber,
  SNAPPY_SPRING,
  STAGGER_CONTAINER,
  STAGGER_ITEM,
} from "@/components/motion";
import {
  ALL_WIRE_SEGMENTS,
  CONDUIT_SEGMENTS,
  INTAKE_SEGMENT,
  STANDBY_HEARTBEAT_MS,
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
  AgentState,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  Market,
  MarketScope,
  TradePick,
} from "@/lib/types";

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
  accent: string;
  visor: string;
  body: string;
  trim: string;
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
    accent: "#06B6D4",
    visor: "#22D3EE",
    body: "#1E293B",
    trim: "#0891B2",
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
    accent: "#10B981",
    visor: "#34D399",
    body: "#1C2420",
    trim: "#059669",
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
    accent: "#38BDF8",
    visor: "#7DD3FC",
    body: "#1E2430",
    trim: "#0284C7",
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
    accent: "#F59E0B",
    visor: "#FBBF24",
    body: "#272017",
    trim: "#D97706",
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
    accent: "#06B6D4",
    visor: "#67E8F9",
    body: "#17252A",
    trim: "#0E7490",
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
    accent: "#10B981",
    visor: "#6EE7B7",
    body: "#182421",
    trim: "#047857",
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
    accent: "#A855F7",
    visor: "#C084FC",
    body: "#221A2E",
    trim: "#7E22CE",
  },
  {
    id: "risk_coach",
    stage: "08",
    label: "RISK & COACH",
    mobileLabel: "RISK",
    shortName: "Risk & Coach",
    zone: "governance",
    x: 810,
    y: 262,
    hitBox: { x: 690, y: 196, w: 240, h: 132 },
    accent: "#22D3EE",
    visor: "#67E8F9",
    body: "#181C24",
    trim: "#0E7490",
  },
];

const STATION_BY_ID = new Map<AgentId, StationDef>(
  STATIONS.map((s) => [s.id, s])
);

const STATION_IDLE_PHASES = [0, 11, 23, 37, 49, 61, 73, 85] as const;

const BUBBLE_TONE_CLASSES: Record<BubbleTone, string> = {
  positive: "border-emerald-500/60 text-[#10B981]",
  negative: "border-rose-500/60 text-[#F43F5E]",
  info: "border-sky-500/60 text-[#38BDF8]",
  caution: "border-amber-500/60 text-[#F59E0B]",
  neutral: "border-zinc-700 text-[#FAFAFA]",
};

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
  const clampedLeftPct = Math.max(11, Math.min(89, rawLeftPct));
  const topPct = Math.max(2, ((st.hitBox.y - 6) / LOGICAL_H) * 100);
  return {
    left: `${clampedLeftPct}%`,
    top: `${topPct}%`,
    transform: "translate(-50%, -100%)",
  };
}

// 10x10 pixel character matrices (2 animation frames)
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

function stateHex(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "#06B6D4";
    case "PASS":
      return "#10B981";
    case "ALERT":
      return "#F59E0B";
    case "REJECT":
    case "ERROR":
      return "#F43F5E";
    default:
      return "#52525B";
  }
}

function stateDotClass(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "bg-[#06B6D4]";
    case "PASS":
      return "bg-[#10B981]";
    case "ALERT":
      return "bg-[#F59E0B]";
    case "REJECT":
    case "ERROR":
      return "bg-[#F43F5E]";
    default:
      return "bg-zinc-600";
  }
}

function stateBadgeClass(state: AgentState): string {
  switch (state) {
    case "ACTIVE":
      return "border-cyan-500/35 bg-cyan-500/10 text-[#22D3EE]";
    case "PASS":
      return "border-emerald-500/35 bg-emerald-500/10 text-[#10B981]";
    case "ALERT":
      return "border-amber-500/35 bg-amber-500/10 text-[#F59E0B]";
    case "REJECT":
    case "ERROR":
      return "border-rose-500/35 bg-rose-500/10 text-[#F43F5E]";
    default:
      return "border-[#27272A] bg-[#18181B] text-[#A1A1AA]";
  }
}

function drawSprite(
  ctx: CanvasRenderingContext2D,
  matrix: string[],
  ox: number,
  oy: number,
  colors: { T: string; V: string; B: string },
  scale = 2
) {
  for (let r = 0; r < matrix.length; r += 1) {
    const row = matrix[r];
    for (let c = 0; c < row.length; c += 1) {
      const ch = row[c];
      if (ch === ".") continue;
      const fill =
        ch === "T" ? colors.T : ch === "V" ? colors.V : colors.B;
      ctx.fillStyle = fill;
      ctx.fillRect(ox + c * scale, oy + r * scale, scale, scale);
    }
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
  tick: number,
  state: AgentState
) {
  const { x, y } = station;
  const deskX = x - 56;
  const deskY = y - 30;
  const deskW = 112;
  const deskH = 38;

  // Architectural L-desk surface
  ctx.fillStyle = "#131722";
  ctx.fillRect(deskX, deskY, deskW, deskH);
  ctx.fillRect(deskX, deskY + deskH, 16, 12);
  ctx.strokeStyle = "#273043";
  ctx.lineWidth = 1;
  ctx.strokeRect(deskX + 0.5, deskY + 0.5, deskW - 1, deskH - 1);

  // Desk lamp glow on left wing
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(deskX + 4, deskY + 4, 8, 4);
  ctx.fillStyle = "rgba(34, 211, 238, 0.22)";
  ctx.fillRect(deskX + 3, deskY + 8, 10, 6);

  // Dual glowing monitor bay
  const bayX = deskX + 16;
  const bayY = deskY + 4;
  const bayW = 90;
  const bayH = 22;
  ctx.fillStyle = "#080B12";
  ctx.fillRect(bayX, bayY, bayW, bayH);
  ctx.strokeStyle = "#1E293B";
  ctx.strokeRect(bayX + 0.5, bayY + 0.5, bayW - 1, bayH - 1);

  const ledOn = Math.floor(tick / 18) % 2 === 0;
  const statusColor = stateHex(state);

  switch (station.id) {
    case "scout": {
      // Radar scope + sweeping beam
      const cx = bayX + 16;
      const cy = bayY + 11;
      ctx.strokeStyle = "#0891B2";
      ctx.beginPath();
      ctx.arc(cx, cy, 7, 0, Math.PI * 2);
      ctx.stroke();
      const angle = (tick * 0.07) % (Math.PI * 2);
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
      ctx.fillStyle = "#06B6D4";
      ctx.fillRect(bayX + 32, bayY + 10, 38, 3);
      ctx.fillStyle = ledOn ? "#F59E0B" : "#3F3F46";
      ctx.fillRect(bayX + 32, bayY + 15, 28, 3);
      break;
    }
    case "gatekeeper": {
      // Macro Regime Wall Board (US SPY + CRYPTO BTC)
      ctx.fillStyle = "#10B981";
      ctx.fillRect(bayX + 6, bayY + 5, 26, 4);
      ctx.fillStyle = "#06B6D4";
      ctx.fillRect(bayX + 6, bayY + 12, 26, 4);
      // Gate pillars + bar
      ctx.fillStyle = "#334155";
      ctx.fillRect(bayX + 42, bayY + 4, 5, 14);
      ctx.fillRect(bayX + 76, bayY + 4, 5, 14);
      ctx.fillStyle = state === "REJECT" ? "#F43F5E" : "#10B981";
      ctx.fillRect(bayX + 47, bayY + 10, 29, 3);
      break;
    }
    case "strategist": {
      // Dual-Chart Quant Monitors
      ctx.fillStyle = "#111827";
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
      // Laser Security Checkpoint Gate
      ctx.fillStyle = "#475569";
      ctx.fillRect(bayX + 8, bayY + 3, 6, 16);
      ctx.fillRect(bayX + 76, bayY + 3, 6, 16);
      const beamColor =
        state === "REJECT"
          ? "#F43F5E"
          : ledOn
            ? "#F59E0B"
            : "#B45309";
      ctx.fillStyle = beamColor;
      ctx.fillRect(bayX + 14, bayY + 7, 62, 2);
      ctx.fillRect(bayX + 14, bayY + 13, 62, 2);
      const scanX = bayX + 16 + Math.floor((tick * 1.6) % 56);
      ctx.fillStyle = "#FAFAFA";
      ctx.fillRect(scanX, bayY + 6, 3, 4);
      break;
    }
    case "ml_oracle": {
      // 3-Bay Blinking LightGBM Server Rack
      for (let bay = 0; bay < 3; bay += 1) {
        const bx = bayX + 6 + bay * 27;
        ctx.fillStyle = "#111827";
        ctx.fillRect(bx, bayY + 3, 22, 16);
        for (let row = 0; row < 3; row += 1) {
          const activeLed = ((Math.floor(tick / 10) + bay + row) % 3) === 0;
          ctx.fillStyle = activeLed
            ? row === 1
              ? "#06B6D4"
              : "#10B981"
            : "#27272A";
          ctx.fillRect(bx + 3, bayY + 5 + row * 4, 4, 2);
          ctx.fillStyle = "#334155";
          ctx.fillRect(bx + 9, bayY + 5 + row * 4, 10, 2);
        }
      }
      break;
    }
    case "catalyst": {
      // Broadcast Uplink Antenna + expanding signal arcs
      const ax = bayX + 20;
      ctx.fillStyle = "#64748B";
      ctx.fillRect(ax - 1, bayY + 7, 2, 12);
      ctx.fillStyle = "#10B981";
      ctx.fillRect(ax - 4, bayY + 5, 8, 2);
      const pulsePhase = Math.floor(tick / 14) % 3;
      ctx.strokeStyle =
        pulsePhase === 0 ? "#10B981" : pulsePhase === 1 ? "#06B6D4" : "#334155";
      ctx.beginPath();
      ctx.arc(ax, bayY + 5, 5 + pulsePhase * 3, Math.PI * 1.15, Math.PI * 1.85);
      ctx.stroke();
      ctx.fillStyle = statusColor;
      ctx.fillRect(bayX + 40, bayY + 5, 42, 3);
      ctx.fillStyle = "#334155";
      ctx.fillRect(bayX + 40, bayY + 10, 32, 3);
      ctx.fillRect(bayX + 40, bayY + 15, 24, 2);
      break;
    }
  }

  // Front desk status LED bar
  ctx.fillStyle = statusColor;
  ctx.fillRect(deskX + 16, deskY + 30, 12, 3);
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(deskX + 32, deskY + 30, 74, 3);

  // Ergonomic chair silhouette behind seated pixel engineer
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(x - 12, y + 2, 24, 14);
  ctx.fillStyle = "#0F172A";
  ctx.fillRect(x - 9, y + 4, 18, 10);
}

function drawCommitteeSuite(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  tick: number,
  state: AgentState,
  reducedMotion: boolean
) {
  const { x, y } = station;
  const statusColor = stateHex(state);

  // Conference table
  ctx.fillStyle = "#141824";
  ctx.fillRect(x - 54, y - 10, 108, 28);
  ctx.strokeStyle = "#334155";
  ctx.lineWidth = 1;
  ctx.strokeRect(x - 53.5, y - 9.5, 107, 27);

  // Centerpiece holo-verdict bar
  ctx.fillStyle = "#090D16";
  ctx.fillRect(x - 32, y - 4, 64, 16);
  ctx.fillStyle = statusColor;
  ctx.fillRect(x - 24, y + 2, 48, 3);

  const animSpeed = state === "ACTIVE" ? 10 : 28;
  const frameMatrix =
    Math.floor(tick / animSpeed) % 2 === 0 ? SPRITE_FRAME_0 : SPRITE_FRAME_1;
  const bob =
    !reducedMotion && Math.floor(tick / 34) % 2 === 0 ? 0 : 1;

  // Bull advocate (left)
  drawSprite(
    ctx,
    frameMatrix,
    x - 84,
    y - 4 + bob,
    { T: "#059669", V: "#34D399", B: "#14261E" },
    2
  );

  // Bear advocate (right)
  drawSprite(
    ctx,
    frameMatrix,
    x + 64,
    y - 4 + (bob === 0 ? 1 : 0),
    { T: "#E11D48", V: "#FB7185", B: "#2A151D" },
    2
  );

  // Judge podium + Judge sprite (top center)
  ctx.fillStyle = "#1E1B2E";
  ctx.fillRect(x - 18, y - 34, 36, 12);
  ctx.strokeStyle = "#7E22CE";
  ctx.strokeRect(x - 17.5, y - 33.5, 35, 11);
  drawSprite(
    ctx,
    frameMatrix,
    x - 10,
    y - 52 + bob,
    { T: station.trim, V: station.visor, B: station.body },
    2
  );
}

function drawRiskCoachSuite(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  tick: number,
  state: AgentState,
  reducedMotion: boolean
) {
  const { x, y } = station;
  const statusColor = stateHex(state);

  // Left-center Risk Telemetry Console
  const conX = x - 96;
  const conY = y - 32;
  ctx.fillStyle = "#131722";
  ctx.fillRect(conX, conY, 124, 36);
  ctx.strokeStyle = "#273043";
  ctx.lineWidth = 1;
  ctx.strokeRect(conX + 0.5, conY + 0.5, 123, 35);

  // Heat gauge & drawdown bars
  ctx.fillStyle = "#080B12";
  ctx.fillRect(conX + 6, conY + 5, 112, 20);
  ctx.fillStyle = "#10B981";
  ctx.fillRect(conX + 10, conY + 9, 44, 4);
  ctx.fillStyle = "#22D3EE";
  ctx.fillRect(conX + 10, conY + 16, 68, 4);
  ctx.fillStyle = statusColor;
  ctx.fillRect(conX + 94, conY + 9, 18, 11);

  // Right-side Memory Archive Terminal Rack
  const rackX = x + 42;
  const rackY = y - 38;
  ctx.fillStyle = "#111827";
  ctx.fillRect(rackX, rackY, 54, 48);
  ctx.strokeStyle = "#1E293B";
  ctx.strokeRect(rackX + 0.5, rackY + 0.5, 53, 47);

  for (let row = 0; row < 4; row += 1) {
    const activeLed = ((Math.floor(tick / 12) + row) % 4) === 0;
    ctx.fillStyle = activeLed ? "#22D3EE" : "#1E293B";
    ctx.fillRect(rackX + 6, rackY + 7 + row * 10, 6, 4);
    ctx.fillStyle = "#334155";
    ctx.fillRect(rackX + 16, rackY + 8 + row * 10, 32, 2);
  }

  // Chief Risk & Coach sprite seated at console
  const animSpeed = state === "ACTIVE" ? 10 : 28;
  const frameMatrix =
    Math.floor(tick / animSpeed) % 2 === 0 ? SPRITE_FRAME_0 : SPRITE_FRAME_1;
  const bob =
    !reducedMotion && Math.floor(tick / 36) % 2 === 0 ? 0 : 1;

  drawSprite(
    ctx,
    frameMatrix,
    x - 44,
    y + 8 + bob,
    { T: station.trim, V: station.visor, B: station.body },
    2
  );
}

export function PixelWarRoom({
  agents,
  latestRun,
  latestRunsByMarket,
  marketScope = "ALL",
  onChangeMarketScope,
  macroRegime,
  cryptoTickers,
  wsState = "connecting",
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
  onSelectAgent,
  onDispatchPatrol,
  onEnterReplay,
}: PixelWarRoomProps) {
  const { playClick, playAlert, playPulse } = useTerminalAudio();
  const playPulseRef = useRef(playPulse);
  playPulseRef.current = playPulse;
  const canvasBoxRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [hoveredId, setHoveredId] = useState<AgentId | null>(null);
  const [dispatchMenuOpen, setDispatchMenuOpen] = useState(false);
  const [bubbleCycleTick, setBubbleCycleTick] = useState(0);
  const [isDesktop, setIsDesktop] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const mq = window.matchMedia("(min-width: 640px)");
    setIsDesktop(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const id = window.setInterval(() => {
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

  // Refs to feed latest React props into 60fps loop without restarting RAF
  const propsRef = useRef({
    agents,
    macroRegime,
    cryptoTickers,
    selectedAgentId,
    hoveredId,
    isReplayMode,
    activeEvent,
    scanningKey,
  });
  propsRef.current = {
    agents,
    macroRegime,
    cryptoTickers,
    selectedAgentId,
    hoveredId,
    isReplayMode,
    activeEvent,
    scanningKey,
  };

  // Track replay/live event burst & packet animation
  const animStateRef = useRef<{
    lastEventKey: string | null;
    packetProgress: number;
    packetTargetIdx: number;
    burstTicks: number;
    burstColor: string;
    burstX: number;
    burstY: number;
  }>({
    lastEventKey: null,
    packetProgress: 1,
    packetTargetIdx: 0,
    burstTicks: 0,
    burstColor: "#10B981",
    burstX: 122,
    burstY: 114,
  });

  useEffect(() => {
    if (!activeEvent) return;
    const key = `${activeEvent.run_id}-${activeEvent.agent_id}-${activeEvent.timestamp}-${activeEvent.state}`;
    if (animStateRef.current.lastEventKey === key) return;

    const idx = STATIONS.findIndex((s) => s.id === activeEvent.agent_id);
    if (idx < 0) return;

    animStateRef.current = {
      lastEventKey: key,
      packetProgress: 0,
      packetTargetIdx: idx,
      burstTicks: 28,
      burstColor: stateHex(activeEvent.state),
      burstX: STATIONS[idx].x,
      burstY: STATIONS[idx].y - 16,
    };
  }, [activeEvent]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let rafId = 0;
    let tick = 0;
    const pulsePool: WirePulseParticle[] = [];
    let lastPulseAt = Date.now();

    const unsubscribeTicks = subscribeLiveTick((ev) => {
      lastPulseAt = Date.now();
      spawnWirePulse(pulsePool, ev.direction, false);
      playPulseRef.current();
    });

    const render = () => {
      const p = propsRef.current;
      const agentById = new Map(p.agents.map((a) => [a.agent_id, a]));

      ctx.setTransform(
        canvas.width / LOGICAL_W,
        0,
        0,
        canvas.height / LOGICAL_H,
        0,
        0
      );
      ctx.imageSmoothingEnabled = false;

      // 1. Dark Obsidian Command Floor
      ctx.fillStyle = "#070B14";
      ctx.fillRect(0, 0, LOGICAL_W, LOGICAL_H);

      // Subtle 24px architectural floor tile grid
      ctx.strokeStyle = "#0E1525";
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

      // Left Zone: OPERATIONS TRADING FLOOR boundary
      ctx.fillStyle = "rgba(15, 23, 42, 0.25)";
      ctx.fillRect(16, 16, 630, 328);
      ctx.strokeStyle = "#1E293B";
      ctx.strokeRect(16.5, 16.5, 629, 327);

      // Right Zone: GOVERNANCE GLASS SUITE floor
      ctx.fillStyle = "#08121E";
      ctx.fillRect(676, 16, 268, 328);
      ctx.strokeStyle = "rgba(34, 211, 238, 0.22)";
      ctx.strokeRect(676.5, 16.5, 267, 327);

      // Horizontal glass divider between Room 07 and Room 08
      ctx.strokeStyle = "rgba(34, 211, 238, 0.16)";
      ctx.beginPath();
      ctx.moveTo(684, 184.5);
      ctx.lineTo(936, 184.5);
      ctx.stroke();

      // Translucent Teal Glass Partition Wall (with conduit pass-through at y=104..124)
      ctx.fillStyle = "rgba(34, 211, 238, 0.10)";
      ctx.fillRect(656, 16, 12, 88);
      ctx.fillRect(656, 124, 12, 220);
      ctx.strokeStyle = "rgba(34, 211, 238, 0.35)";
      ctx.strokeRect(656.5, 16.5, 11, 87);
      ctx.strokeRect(656.5, 124.5, 11, 219);
      // Aluminum structural posts
      ctx.fillStyle = "#334155";
      ctx.fillRect(655, 16, 14, 4);
      ctx.fillRect(655, 100, 14, 4);
      ctx.fillRect(655, 124, 14, 4);
      ctx.fillRect(655, 340, 14, 4);

      // 2. Left Data Intake Node & Floor Conduits
      ctx.fillStyle = "#164E63";
      ctx.fillRect(8, 110, 8, 8);
      ctx.fillStyle = "#38BDF8";
      ctx.fillRect(11, 113, 2, 2);

      ctx.strokeStyle = "#1F222B";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.moveTo(INTAKE_SEGMENT[0][0], INTAKE_SEGMENT[0][1]);
      ctx.lineTo(INTAKE_SEGMENT[1][0], INTAKE_SEGMENT[1][1]);
      ctx.stroke();
      ctx.strokeStyle = "#164E63";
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
          return Math.floor(tick / 45) % STATIONS.length;
        }
        return -1;
      })();

      for (let sIdx = 0; sIdx < CONDUIT_SEGMENTS.length; sIdx += 1) {
        const seg = CONDUIT_SEGMENTS[sIdx];
        const isIncomingActive =
          liveActiveIdx > 0 && liveActiveIdx === sIdx + 1;
        const isTraversed = liveActiveIdx > sIdx + 1;

        ctx.strokeStyle = isIncomingActive
          ? p.isReplayMode
            ? "#78350F"
            : "#164E63"
          : "#1F222B";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(seg[0][0], seg[0][1]);
        for (let i = 1; i < seg.length; i += 1) {
          ctx.lineTo(seg[i][0], seg[i][1]);
        }
        ctx.stroke();

        ctx.strokeStyle = isIncomingActive
          ? p.isReplayMode
            ? "#F59E0B"
            : "#22D3EE"
          : isTraversed
            ? "#0E7490"
            : "#164E63";
        ctx.lineWidth = 1;
        ctx.stroke();
      }

      if (!reducedMotion && Date.now() - lastPulseAt >= STANDBY_HEARTBEAT_MS) {
        lastPulseAt = Date.now();
        spawnWirePulse(pulsePool, "flat", true);
      }
      stepAndDrawWirePulses(
        ctx,
        pulsePool,
        ALL_WIRE_SEGMENTS,
        interpolatePolyline,
        reducedMotion
      );

      // Replay / Active Event Data Packet travelling into active station
      const anim = animStateRef.current;
      if (anim.packetProgress < 1 && anim.packetTargetIdx > 0) {
        const seg = CONDUIT_SEGMENTS[anim.packetTargetIdx - 1];
        if (seg) {
          const eased = 1 - Math.pow(1 - anim.packetProgress, 3);
          const trailT = Math.max(0, eased - 0.08);
          const [tx, ty] = interpolatePolyline(seg, trailT);
          ctx.fillStyle = "rgba(34, 211, 238, 0.45)";
          ctx.fillRect(Math.round(tx) - 2, Math.round(ty) - 2, 4, 4);

          const [px, py] = interpolatePolyline(seg, eased);
          ctx.fillStyle = p.isReplayMode ? "#F59E0B" : "#22D3EE";
          ctx.fillRect(Math.round(px) - 3, Math.round(py) - 3, 6, 6);
          ctx.fillStyle = "#FAFAFA";
          ctx.fillRect(Math.round(px) - 1, Math.round(py) - 1, 2, 2);
        }
        if (!reducedMotion) {
          anim.packetProgress = Math.min(1, anim.packetProgress + 0.045);
        } else {
          anim.packetProgress = 1;
        }
      }

      // 3. Draw 8 Workstations & Executive Rooms
      for (let i = 0; i < STATIONS.length; i += 1) {
        const st = STATIONS[i];
        const agent = agentById.get(st.id);
        const state: AgentState = agent?.state ?? "IDLE";
        const isSelected = p.selectedAgentId === st.id;
        const isHovered = p.hoveredId === st.id;
        const isFiring = p.isReplayMode && p.activeEvent?.agent_id === st.id;

        const { x: padX, y: padY, w: padW, h: padH } = st.hitBox;

        ctx.fillStyle = isFiring
          ? "rgba(245, 158, 11, 0.12)"
          : isSelected
            ? "rgba(6, 182, 212, 0.10)"
            : isHovered
              ? "rgba(255, 255, 255, 0.04)"
              : st.zone === "governance"
                ? "#0A1424"
                : "#0D111A";
        ctx.fillRect(padX, padY, padW, padH);

        ctx.strokeStyle = isFiring
          ? "#F59E0B"
          : isSelected
            ? "#06B6D4"
            : isHovered
              ? "#64748B"
              : st.zone === "governance"
                ? "rgba(34, 211, 238, 0.25)"
                : "#1E293B";
        ctx.lineWidth = 1;
        ctx.strokeRect(padX + 0.5, padY + 0.5, padW - 1, padH - 1);

        if (st.id === "investment_committee") {
          drawCommitteeSuite(ctx, st, tick + i * 7, state, reducedMotion);
        } else if (st.id === "risk_coach") {
          drawRiskCoachSuite(ctx, st, tick + i * 7, state, reducedMotion);
        } else {
          drawOpsWorkstation(ctx, st, tick + i * 7, state);

          const phase = STATION_IDLE_PHASES[i] ?? 0;
          const animSpeed = isFiring || p.scanningKey ? 10 : 28;
          const frameMatrix =
            Math.floor((tick + phase) / animSpeed) % 2 === 0
              ? SPRITE_FRAME_0
              : SPRITE_FRAME_1;
          const idleBobY =
            !isFiring && !p.scanningKey && !reducedMotion
              ? Math.floor((tick + phase) / 36) % 2 === 0
                ? 0
                : 1
              : 0;

          drawSprite(
            ctx,
            frameMatrix,
            st.x - 10,
            st.y + 8 + idleBobY,
            { T: st.trim, V: st.visor, B: st.body },
            2
          );
        }

        // Crisp blinking console LED
        if (!reducedMotion && Math.floor((tick + (STATION_IDLE_PHASES[i] ?? 0)) / 24) % 2 === 0) {
          ctx.fillStyle = st.visor;
          ctx.fillRect(padX + padW - 8, padY + 5, 3, 3);
        }

        // Hover inspect corner brackets
        if (isHovered && !isFiring) {
          ctx.fillStyle = "#22D3EE";
          ctx.fillRect(padX, padY, 6, 1);
          ctx.fillRect(padX, padY, 1, 6);
          ctx.fillRect(padX + padW - 6, padY, 6, 1);
          ctx.fillRect(padX + padW - 1, padY, 1, 6);
        }
      }

      // 4. Pixel Particle Burst on Active Event Verdict
      if (anim.burstTicks > 0 && !reducedMotion) {
        const spread = (28 - anim.burstTicks) * 1.1;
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
        anim.burstTicks -= 1;
      }

      tick += 1;
      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(render);
      }
    };

    render();

    return () => {
      unsubscribeTicks();
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, []);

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

  const liveTickTotal = useMemo(
    () => cryptoTickers.reduce((sum, t) => sum + (t.tickSeq || 0), 0),
    [cryptoTickers]
  );

  const btcTicker = useMemo(
    () => cryptoTickers.find((t) => t.symbol === "BTC"),
    [cryptoTickers]
  );

  const topRadar = radarItems[0]
    ? {
        symbol: radarItems[0].symbol,
        distancePct: radarItems[0].distancePct,
        strategy: radarItems[0].strategy,
      }
    : null;

  const bubbleCtx = {
    agents,
    macroRegime,
    latestRun,
    cryptoTickers,
    killSwitchActive,
    openPositionsCount,
    isReplayMode,
    activeEvent,
    replayStepIndex,
    closestWatch,
    topRadar,
  };

  return (
    <section
      aria-label="24/7 Living Pixel-Art War Room"
      className={`overflow-hidden rounded-lg border bg-[#070D19]/80 backdrop-blur-md shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] transition-colors ${
        isReplayMode ? "border-amber-500/40" : "border-slate-400/15"
      }`}
    >
      {/* War Room Header Bar + Boss Authority Controls */}
      <div className="flex flex-col gap-3 border-b border-[#27272A] px-4 py-3.5 sm:px-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            {isReplayMode ? (
              <span className="inline-flex items-center gap-1.5 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-[#F59E0B]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#F59E0B] kairo-heartbeat" />
                REPLAY CHOREOGRAPHY
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-[#10B981]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#10B981] kairo-heartbeat" />
                24/7 WAR ROOM LIVE
              </span>
            )}
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-[#71717A]">
              You sleep, they never do.
            </span>
          </div>
          <h1 className="mt-1 text-lg font-semibold tracking-tight text-[#FAFAFA]">
            Autonomous Operations Floor
          </h1>
        </div>

        {/* Boss Controls & Status Readout */}
        <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center">
          {!isReplayMode && onChangeMarketScope && (
            <div
              role="tablist"
              aria-label="War Room Market Scope"
              data-testid="warroom-market-scope"
              className="inline-flex items-center rounded-md border border-[#27272A] bg-[#09090B] p-0.5 font-mono text-[10px]"
            >
              {(["ALL", "US", "CRYPTO"] as const).map((scope) => {
                const active = marketScope === scope;
                const hasRun =
                  scope === "ALL"
                    ? Boolean(latestRun)
                    : scope === "US"
                      ? Boolean(latestRunsByMarket?.US)
                      : Boolean(latestRunsByMarket?.CRYPTO);
                return (
                  <button
                    key={scope}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    data-testid={`warroom-scope-${scope.toLowerCase()}`}
                    onClick={() => {
                      playClick();
                      onChangeMarketScope(scope);
                    }}
                    className={`inline-flex min-h-[36px] items-center gap-1.5 rounded px-2.5 py-1 font-semibold uppercase tracking-wider transition-colors duration-150 active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#22D3EE] sm:min-h-[28px] ${
                      active
                        ? "bg-[#18181B] text-[#FAFAFA]"
                        : "text-[#71717A] hover:text-[#D4D4D8]"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        hasRun
                          ? active
                            ? "bg-[#10B981]"
                            : "bg-[#52525B]"
                          : "bg-[#27272A]"
                      }`}
                      aria-hidden="true"
                    />
                    {scope}
                  </button>
                );
              })}
            </div>
          )}

          <div className="flex items-center justify-between gap-3 rounded border border-[#27272A] bg-[#09090B] px-3 py-1.5 font-mono text-[11px] tabular-nums sm:justify-start">
            <span>
              <span className="text-[#71717A]">UNITS </span>
              <strong className="text-[#FAFAFA]">
                <AnimatedNumber
                  value={reportingCount}
                  format={{ maximumFractionDigits: 0 }}
                  flashOnChange={false}
                />
                /8 (6+2)
              </strong>
            </span>
            <span className="h-3 w-px bg-[#27272A]" aria-hidden="true" />
            <span>
              <span className="text-[#71717A]">SIGNALS </span>
              <strong className="text-[#10B981]">
                <AnimatedNumber
                  value={Math.max(
                    latestRun?.active_pending_picks ?? 0,
                    latestRun?.picks_created ?? 0
                  )}
                  format={{ maximumFractionDigits: 0 }}
                  flashOnChange={false}
                />
              </strong>
            </span>
            <span className="h-3 w-px bg-[#27272A]" aria-hidden="true" />
            <span
              className={
                killSwitchActive ? "font-semibold text-[#F43F5E]" : "text-[#10B981]"
              }
            >
              {killSwitchActive ? "KILL HALT" : "GUARD OK"}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:flex sm:items-center">
            {/* DISPATCH PATROL Split Control */}
            <div className="relative">
              <motion.button
                type="button"
                disabled={scanningKey !== null}
                onClick={() => setDispatchMenuOpen((prev) => !prev)}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-md bg-zinc-100 px-3 py-2 font-mono text-[11px] font-semibold text-zinc-950 transition-colors hover:bg-white disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-[32px] sm:w-auto sm:py-1.5"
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
                  {scanningKey ? "PATROL RUNNING..." : "DISPATCH PATROL"}
                </span>
              </motion.button>

              {dispatchMenuOpen && scanningKey === null && (
                <div className="absolute left-0 z-30 mt-1.5 w-48 overflow-hidden rounded-md border border-[#27272A] bg-[#111114] shadow-xl sm:right-0 sm:left-auto">
                  <button
                    type="button"
                    onClick={() => {
                      setDispatchMenuOpen(false);
                      playAlert();
                      onDispatchPatrol("US");
                    }}
                    className="flex min-h-[40px] w-full items-center justify-between px-3 py-2 text-left font-mono text-[11px] text-[#FAFAFA] transition-colors hover:bg-[#18181B]"
                  >
                    <span>Dispatch US Patrol</span>
                    <span className="text-[10px] text-[#22D3EE]">SPY</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setDispatchMenuOpen(false);
                      playAlert();
                      onDispatchPatrol("CRYPTO");
                    }}
                    className="flex min-h-[40px] w-full items-center justify-between border-t border-[#27272A] px-3 py-2 text-left font-mono text-[11px] text-[#FAFAFA] transition-colors hover:bg-[#18181B]"
                  >
                    <span>Dispatch Crypto Patrol</span>
                    <span className="text-[10px] text-[#10B981]">BTC</span>
                  </button>
                </div>
              )}
            </div>

            {!isReplayMode && (
              <motion.button
                type="button"
                onClick={() => onEnterReplay("US")}
                whileTap={{ scale: 0.97 }}
                transition={SNAPPY_SPRING}
                className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 rounded-md border border-cyan-500/35 bg-cyan-500/10 px-3 py-2 font-mono text-[11px] font-semibold text-[#22D3EE] transition-colors hover:border-cyan-400/60 hover:bg-cyan-500/20 sm:min-h-[32px] sm:w-auto sm:py-1.5"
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

      {/* HiDPI 2-Zone Quant Office Canvas + Crisp HTML Overlay Badges */}
      <div className="bg-[#070B14] p-2 sm:p-3">
        <div
          ref={canvasBoxRef}
          className="relative aspect-[960/360] w-full overflow-hidden rounded border border-[#1E293B]"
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
          <div className="pointer-events-none absolute left-[2.4%] top-[2.5%] flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-[#94A3B8] sm:gap-2 sm:text-[10px] sm:tracking-[0.14em]">
            <span className="sm:hidden">OPS</span>
            <span className="hidden sm:inline">OPERATIONS TRADING FLOOR</span>
            <span className="rounded border border-slate-700/80 bg-[#0B1221]/90 px-1 py-0.5 text-[7px] text-[#64748B] sm:px-1.5 sm:text-[8px]">
              01-06
            </span>
          </div>

          <div className="pointer-events-none absolute right-[2.4%] top-[2.5%] flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-[#22D3EE] sm:right-auto sm:left-[71.5%] sm:gap-2 sm:text-[10px] sm:tracking-[0.14em]">
            <span className="sm:hidden">GOV</span>
            <span className="hidden sm:inline">GOVERNANCE GLASS SUITE</span>
            <span className="rounded border border-cyan-500/30 bg-cyan-950/60 px-1 py-0.5 text-[7px] text-[#22D3EE] sm:px-1.5 sm:text-[8px]">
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
                className={`pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 inline-flex items-center gap-1 rounded border px-1 py-0.5 font-mono text-[7px] font-semibold uppercase tracking-normal whitespace-nowrap sm:px-1.5 sm:text-[9px] sm:tracking-wider ${
                  isFiring
                    ? "border-amber-500/70 bg-[#09090B]/95 text-[#F59E0B]"
                    : isSelected || isHovered
                      ? "border-cyan-500/60 bg-[#09090B]/95 text-[#FAFAFA]"
                      : "border-[#1E293B] bg-[#070B14]/90 text-[#A1A1AA]"
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${stateDotClass(state)}`} />
                <span className="text-[#64748B]">{st.stage}</span>
                <span className="sm:hidden">{st.mobileLabel}</span>
                <span className="hidden sm:inline">{st.label}</span>
              </div>
            );
          })}

          {/* Speech Bubbles */}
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
                  className={`pointer-events-none absolute z-10 max-w-[44%] truncate rounded border bg-[#09090B]/95 px-2 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider whitespace-nowrap sm:max-w-none sm:text-[10px] ${BUBBLE_TONE_CLASSES[bubble.tone]}`}
                >
                  {bubble.text}
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded border border-[#27272A] bg-[#09090B] px-2.5 py-1.5 font-mono text-[10px] tabular-nums">
          <div data-testid="warroom-ws-pulse" className="flex items-center gap-2">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                wsState === "live"
                  ? "bg-[#10B981] kairo-heartbeat"
                  : wsState === "offline"
                    ? "bg-[#F43F5E]"
                    : "bg-[#F59E0B]"
              }`}
            />
            <span className="font-semibold text-[#FAFAFA]">
              {wsState === "live" ? "WS LIVE" : wsState === "offline" ? "WS OFFLINE" : "WS SYNC"}
            </span>
            <span className="text-[#71717A]">TICKS {liveTickTotal}</span>
            {btcTicker?.price != null && (
              <span className="text-[#10B981]">
                BTC ${btcTicker.price.toLocaleString("en-US", { maximumFractionDigits: 0 })}
              </span>
            )}
          </div>
          <div data-testid="warroom-watch-readout" className="flex items-center gap-2 text-[#A1A1AA]">
            {approvedWatches.length > 0 ? (
              <span>
                WATCHING {approvedWatches.length}
                {closestWatch
                  ? ` | CLOSEST ${closestWatch.symbol} ${closestWatch.distancePct > 0 ? "+" : ""}${closestWatch.distancePct.toFixed(2)}%`
                  : ""}
              </span>
            ) : topRadar ? (
              <span>
                RADAR LEAD {topRadar.symbol} (
                {topRadar.strategy === "EMA_PULLBACK_SHORT" ? "SHORT" : "LONG"}){" "}
                {topRadar.distancePct > 0 ? "+" : ""}
                {topRadar.distancePct.toFixed(2)}%
              </span>
            ) : (
              <span>0 ACTIVE WATCHES</span>
            )}
          </div>
        </div>
        <div className="pointer-events-none mt-1.5 flex items-center justify-between px-1 font-mono text-[10px] text-[#71717A]">
          <span>
            CLICK ANY WORKSTATION TO OPEN GLASS-BOX FORMULA INSPECTOR
          </span>
          <span className="hidden sm:inline" data-testid="pipeline-footer-legend">
            6+2 AUTONOMOUS PIPELINE: OPS FLOOR (01-06) -&gt; GOVERNANCE SUITE (07-08)
          </span>
        </div>
      </div>

      {/* Compact 8-Unit (4x2) Status Strip */}
      <motion.div
        aria-label="Unit Status Strip"
        variants={STAGGER_CONTAINER}
        initial="hidden"
        animate="visible"
        className="grid grid-cols-2 gap-px border-t border-[#27272A] bg-[#27272A] sm:grid-cols-4"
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
              className={`relative flex min-h-[56px] min-w-0 flex-col justify-between gap-1.5 px-2.5 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#22D3EE] sm:px-3 ${
                isFiring
                  ? "bg-amber-500/10"
                  : isSelected
                    ? "bg-[#18181B]"
                    : "bg-[#0D0E12] hover:bg-[#14161D]"
              }`}
            >
              {(isSelected || isFiring) && (
                <motion.span
                  layoutId="warroom-active-unit"
                  transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
                  className={`absolute inset-x-0 top-0 h-0.5 ${
                    isFiring ? "bg-[#F59E0B]" : "bg-[#22D3EE]"
                  }`}
                  aria-hidden="true"
                />
              )}
              <div className="flex min-w-0 items-center justify-between gap-1 sm:gap-2">
                <span className="flex min-w-0 flex-1 items-center gap-1.5 font-mono text-[10px] font-semibold text-[#FAFAFA]">
                  <span
                    className={`h-1.5 w-1.5 shrink-0 rounded-full ${stateDotClass(agent.state)}`}
                  />
                  <span className="shrink-0 text-[#71717A]">{st.stage}</span>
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
                <span className="truncate font-semibold text-[#A1A1AA]">
                  {agent.last_ticker ?? "WATCH"}
                </span>
                {agent.state === "IDLE" &&
                typeof agent.last_metrics?.evaluated === "number" &&
                agent.last_metrics.evaluated === 0 ? (
                  <span className="shrink-0 text-[9px] text-[#71717A]">
                    STANDBY (0 IN)
                  </span>
                ) : (
                  <span className="shrink-0 text-[9px]">
                    {typeof agent.last_metrics?.evaluated === "number" &&
                      agent.last_metrics.evaluated > 0 && (
                        <>
                          <span className="text-[#22D3EE]">
                            E:{agent.last_metrics.evaluated}
                          </span>{" "}
                        </>
                      )}
                    <span className="text-[#10B981]">P:{agent.pass_count}</span>
                    {" "}
                    <span className="text-[#F43F5E]">R:{agent.reject_count}</span>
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
