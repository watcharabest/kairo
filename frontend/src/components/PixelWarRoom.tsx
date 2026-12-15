"use client";

import { useEffect, useRef, useState } from "react";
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
import type { BinanceTickerItem } from "@/hooks/useBinanceTicker";
import type {
  AgentId,
  AgentLiveStatus,
  AgentState,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  Market,
} from "@/lib/types";

interface PixelWarRoomProps {
  agents: AgentLiveStatus[];
  latestRun?: LatestRunTelemetry | null;
  macroRegime?: MacroRegimeTelemetry | null;
  cryptoTickers: BinanceTickerItem[];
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

const LOGICAL_W = 480;
const LOGICAL_H = 224;

interface StationDef {
  id: AgentId;
  stage: string;
  label: string;
  x: number;
  y: number;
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
    x: 64,
    y: 58,
    accent: "#06B6D4",
    visor: "#22D3EE",
    body: "#1E293B",
    trim: "#0891B2",
  },
  {
    id: "gatekeeper",
    stage: "02",
    label: "GATEKEEPER",
    x: 180,
    y: 58,
    accent: "#10B981",
    visor: "#34D399",
    body: "#1C2420",
    trim: "#059669",
  },
  {
    id: "strategist",
    stage: "03",
    label: "STRATEGIST",
    x: 300,
    y: 58,
    accent: "#38BDF8",
    visor: "#7DD3FC",
    body: "#1E2430",
    trim: "#0284C7",
  },
  {
    id: "gap_sentinel",
    stage: "04",
    label: "GAP SENTINEL",
    x: 416,
    y: 58,
    accent: "#F59E0B",
    visor: "#FBBF24",
    body: "#272017",
    trim: "#D97706",
  },
  {
    id: "ml_oracle",
    stage: "05",
    label: "ML ORACLE",
    x: 64,
    y: 164,
    accent: "#06B6D4",
    visor: "#67E8F9",
    body: "#17252A",
    trim: "#0E7490",
  },
  {
    id: "catalyst",
    stage: "06",
    label: "CATALYST",
    x: 180,
    y: 164,
    accent: "#10B981",
    visor: "#6EE7B7",
    body: "#182421",
    trim: "#047857",
  },
  {
    id: "investment_committee",
    stage: "07",
    label: "COMMITTEE",
    x: 300,
    y: 164,
    accent: "#A855F7",
    visor: "#C084FC",
    body: "#221A2E",
    trim: "#7E22CE",
  },
  {
    id: "risk_coach",
    stage: "08",
    label: "RISK COACH",
    x: 416,
    y: 164,
    accent: "#64748B",
    visor: "#94A3B8",
    body: "#181C24",
    trim: "#475569",
  },
];

const STATION_IDLE_PHASES = [0, 11, 23, 37, 49, 61, 73, 85] as const;

const BUBBLE_TONE_CLASSES: Record<BubbleTone, string> = {
  positive: "border-emerald-500/60 text-[#10B981]",
  negative: "border-rose-500/60 text-[#F43F5E]",
  info: "border-sky-500/60 text-[#38BDF8]",
  caution: "border-amber-500/60 text-[#F59E0B]",
  neutral: "border-zinc-700 text-[#FAFAFA]",
};

function getBubbleAnchorClass(agentId: AgentId): string {
  switch (agentId) {
    case "scout":
      return "top-[3%] left-[4%]";
    case "gatekeeper":
      return "top-[3%] left-1/2 -translate-x-1/2";
    case "strategist":
      return "top-[3%] right-[4%]";
    case "gap_sentinel":
      return "top-[52%] left-[4%]";
    case "ml_oracle":
      return "top-[52%] left-1/2 -translate-x-1/2";
    case "catalyst":
      return "top-[52%] right-[4%]";
    case "investment_committee":
      return "top-[52%] right-[22%]";
    case "risk_coach":
      return "top-[52%] right-[4%]";
  }
}

// 10x12 pixel character matrices (2 animation frames)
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

function drawWorkstationProp(
  ctx: CanvasRenderingContext2D,
  station: StationDef,
  tick: number,
  state: AgentState
) {
  const { x, y } = station;
  const deskX = x - 34;
  const deskY = y - 16;

  // Base obsidian desk console
  ctx.fillStyle = "#14151A";
  ctx.fillRect(deskX, deskY, 68, 30);
  ctx.strokeStyle = "#27272A";
  ctx.lineWidth = 1;
  ctx.strokeRect(deskX + 0.5, deskY + 0.5, 67, 29);

  // Inner desk bezel
  ctx.fillStyle = "#0B0C10";
  ctx.fillRect(deskX + 3, deskY + 3, 62, 16);

  const ledOn = Math.floor(tick / 18) % 2 === 0;
  const statusColor = stateHex(state);

  switch (station.id) {
    case "scout": {
      // Radar circular scope + sweeping pixel beam
      const cx = deskX + 15;
      const cy = deskY + 11;
      ctx.strokeStyle = "#0891B2";
      ctx.beginPath();
      ctx.arc(cx, cy, 6, 0, Math.PI * 2);
      ctx.stroke();
      const angle = (tick * 0.07) % (Math.PI * 2);
      ctx.strokeStyle = "#22D3EE";
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(
        Math.round(cx + Math.cos(angle) * 5.5),
        Math.round(cy + Math.sin(angle) * 5.5)
      );
      ctx.stroke();
      // Watchlist ticker bars
      ctx.fillStyle = "#10B981";
      ctx.fillRect(deskX + 27, deskY + 6, 12, 2);
      ctx.fillStyle = "#06B6D4";
      ctx.fillRect(deskX + 27, deskY + 10, 18, 2);
      ctx.fillStyle = ledOn ? "#F59E0B" : "#3F3F46";
      ctx.fillRect(deskX + 27, deskY + 14, 9, 2);
      break;
    }
    case "gatekeeper": {
      // Macro Regime Wall Board (US SPY + CRYPTO BTC bars)
      ctx.fillStyle = "#10B981";
      ctx.fillRect(deskX + 6, deskY + 6, 16, 4);
      ctx.fillStyle = "#06B6D4";
      ctx.fillRect(deskX + 6, deskY + 12, 16, 4);
      // Gate pillars
      ctx.fillStyle = "#27272A";
      ctx.fillRect(deskX + 30, deskY + 5, 4, 12);
      ctx.fillRect(deskX + 54, deskY + 5, 4, 12);
      ctx.fillStyle = state === "REJECT" ? "#F43F5E" : "#10B981";
      ctx.fillRect(deskX + 34, deskY + 10, 20, 2);
      break;
    }
    case "strategist": {
      // Dual-Chart Quant Desk (mini EMA curves)
      ctx.fillStyle = "#18181B";
      ctx.fillRect(deskX + 6, deskY + 5, 24, 12);
      ctx.fillRect(deskX + 34, deskY + 5, 26, 12);
      // Pixel candlesticks / EMA curve
      const pts = [14, 12, 13, 10, 9, 11, 7];
      for (let i = 0; i < pts.length; i += 1) {
        ctx.fillStyle = i % 3 === 0 ? "#F43F5E" : "#10B981";
        ctx.fillRect(deskX + 8 + i * 3, deskY + pts[i] - 1, 2, 3);
      }
      ctx.fillStyle = "#38BDF8";
      ctx.fillRect(deskX + 37, deskY + 11, 6, 1);
      ctx.fillRect(deskX + 43, deskY + 9, 7, 1);
      ctx.fillRect(deskX + 50, deskY + 7, 7, 1);
      break;
    }
    case "gap_sentinel": {
      // Laser Security Checkpoint Gate
      ctx.fillStyle = "#3F3F46";
      ctx.fillRect(deskX + 8, deskY + 5, 5, 12);
      ctx.fillRect(deskX + 55, deskY + 5, 5, 12);
      // Shimmering laser beam
      const beamColor =
        state === "REJECT"
          ? "#F43F5E"
          : ledOn
            ? "#F59E0B"
            : "#B45309";
      ctx.fillStyle = beamColor;
      ctx.fillRect(deskX + 13, deskY + 8, 42, 1);
      ctx.fillRect(deskX + 13, deskY + 13, 42, 1);
      // ATR scanner dot moving along beam
      const scanX = deskX + 14 + Math.floor(((tick * 1.4) % 38));
      ctx.fillStyle = "#FAFAFA";
      ctx.fillRect(scanX, deskY + 7, 2, 3);
      break;
    }
    case "ml_oracle": {
      // 3-Bay Blinking LightGBM Server Rack
      for (let bay = 0; bay < 3; bay += 1) {
        const bx = deskX + 7 + bay * 19;
        ctx.fillStyle = "#18181B";
        ctx.fillRect(bx, deskY + 5, 15, 12);
        for (let row = 0; row < 3; row += 1) {
          const activeLed = ((Math.floor(tick / 10) + bay + row) % 3) === 0;
          ctx.fillStyle = activeLed
            ? row === 1
              ? "#06B6D4"
              : "#10B981"
            : "#27272A";
          ctx.fillRect(bx + 2, deskY + 7 + row * 3, 3, 2);
          ctx.fillStyle = "#27272A";
          ctx.fillRect(bx + 7, deskY + 7 + row * 3, 6, 1);
        }
      }
      break;
    }
    case "catalyst": {
      // Broadcast Uplink Antenna + expanding signal arcs
      const ax = deskX + 18;
      ctx.fillStyle = "#52525B";
      ctx.fillRect(ax - 1, deskY + 8, 2, 9);
      ctx.fillStyle = "#10B981";
      ctx.fillRect(ax - 3, deskY + 6, 6, 2);
      const pulsePhase = Math.floor(tick / 14) % 3;
      ctx.strokeStyle =
        pulsePhase === 0 ? "#10B981" : pulsePhase === 1 ? "#06B6D4" : "#27272A";
      ctx.beginPath();
      ctx.arc(ax, deskY + 6, 4 + pulsePhase * 2, Math.PI * 1.15, Math.PI * 1.85);
      ctx.stroke();
      // Uplink log LEDs
      ctx.fillStyle = statusColor;
      ctx.fillRect(deskX + 32, deskY + 7, 24, 2);
      ctx.fillStyle = "#27272A";
      ctx.fillRect(deskX + 32, deskY + 11, 18, 2);
      ctx.fillRect(deskX + 32, deskY + 14, 14, 2);
      break;
    }
  }

  // Station status LED strip on bottom front of desk
  ctx.fillStyle = statusColor;
  ctx.fillRect(deskX + 4, deskY + 23, 6, 3);
  ctx.fillStyle = "#27272A";
  ctx.fillRect(deskX + 12, deskY + 23, 52, 3);
}

function drawSpeechBubble(
  ctx: CanvasRenderingContext2D,
  cx: number,
  topY: number,
  text: string,
  borderColor: string
) {
  ctx.font = "bold 7px monospace";
  const clipped = text.length > 24 ? `${text.slice(0, 23)}..` : text;
  const textW = Math.ceil(ctx.measureText(clipped).width);
  const boxW = Math.max(46, textW + 10);
  const boxH = 14;

  let bx = Math.round(cx - boxW / 2);
  bx = Math.max(6, Math.min(LOGICAL_W - boxW - 6, bx));
  const by = Math.max(4, Math.round(topY - boxH));

  ctx.fillStyle = "#09090B";
  ctx.fillRect(bx, by, boxW, boxH);
  ctx.strokeStyle = borderColor;
  ctx.lineWidth = 1;
  ctx.strokeRect(bx + 0.5, by + 0.5, boxW - 1, boxH - 1);

  // Small tail pointer
  const tailX = Math.max(bx + 6, Math.min(bx + boxW - 8, Math.round(cx)));
  ctx.fillStyle = borderColor;
  ctx.fillRect(tailX - 1, by + boxH, 3, 2);

  ctx.fillStyle = "#FAFAFA";
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  ctx.fillText(clipped, bx + 5, by + boxH / 2 + 0.5);
}

function buildIdleBubbleText(
  agentId: AgentId,
  cryptoTickers: BinanceTickerItem[],
  macroRegime?: MacroRegimeTelemetry | null
): string {
  const btc = cryptoTickers.find((t) => t.symbol === "BTC");
  const eth = cryptoTickers.find((t) => t.symbol === "ETH");
  const sol = cryptoTickers.find((t) => t.symbol === "SOL");

  switch (agentId) {
    case "scout":
      if (btc?.price) {
        return `BTC $${Math.round(btc.price).toLocaleString("en-US")} | 4H WATCH`;
      }
      return "WATCHLIST FEED LIVE";
    case "gatekeeper":
      if (macroRegime?.us?.regime) {
        return `SPY ${macroRegime.us.regime} | GATE READY`;
      }
      return "SPY REGIME CHECK";
    case "strategist":
      if (eth?.price && eth.changePct !== null) {
        const sign = eth.changePct >= 0 ? "+" : "";
        return `ETH ${sign}${eth.changePct.toFixed(1)}% | EMA SCAN`;
      }
      return "EMA20/50 SCAN READY";
    case "gap_sentinel":
      if (sol?.price) {
        return `SOL $${sol.price.toFixed(1)} | ATR GUARD`;
      }
      return "ATR GAP GUARD ARMED";
    case "ml_oracle":
      return "LGBM POOL READY";
    case "catalyst":
      return "LINE UPLINK STANDBY";
    case "investment_committee":
      return "COMMITTEE STANDBY";
    case "risk_coach":
      return "HEAT GUARD OK";
  }
}

function buildEventBubbleText(ev: AgentTelemetryEvent): string {
  const ticker = ev.ticker ? `${ev.ticker} ` : "";
  return `${ticker}${ev.state}`;
}

export function PixelWarRoom({
  agents,
  latestRun,
  macroRegime,
  cryptoTickers,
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
    burstX: 86,
    burstY: 58,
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
      burstY: STATIONS[idx].y - 12,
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

      ctx.imageSmoothingEnabled = false;

      // 1. Dark Obsidian Command Floor
      ctx.fillStyle = "#0B0C10";
      ctx.fillRect(0, 0, LOGICAL_W, LOGICAL_H);

      // Subtle 16px architectural floor tile grid
      ctx.strokeStyle = "#13151C";
      ctx.lineWidth = 1;
      for (let gx = 0; gx <= LOGICAL_W; gx += 16) {
        ctx.beginPath();
        ctx.moveTo(gx + 0.5, 0);
        ctx.lineTo(gx + 0.5, LOGICAL_H);
        ctx.stroke();
      }
      for (let gy = 0; gy <= LOGICAL_H; gy += 16) {
        ctx.beginPath();
        ctx.moveTo(0, gy + 0.5);
        ctx.lineTo(LOGICAL_W, gy + 0.5);
        ctx.stroke();
      }

      // Corner architectural brackets
      ctx.fillStyle = "#27272A";
      ctx.fillRect(6, 6, 10, 1);
      ctx.fillRect(6, 6, 1, 10);
      ctx.fillRect(LOGICAL_W - 16, 6, 10, 1);
      ctx.fillRect(LOGICAL_W - 7, 6, 1, 10);
      ctx.fillRect(6, LOGICAL_H - 7, 10, 1);
      ctx.fillRect(6, LOGICAL_H - 16, 1, 10);
      ctx.fillRect(LOGICAL_W - 16, LOGICAL_H - 7, 10, 1);
      ctx.fillRect(LOGICAL_W - 7, LOGICAL_H - 16, 1, 10);

      // 2. Left Data Intake Node & Floor Conduits
      ctx.fillStyle = "#164E63";
      ctx.fillRect(3, 55, 6, 6);
      ctx.fillStyle = "#38BDF8";
      ctx.fillRect(5, 57, 2, 2);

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

      for (let sIdx = 0; sIdx < CONDUIT_SEGMENTS.length; sIdx += 1) {
        const seg = CONDUIT_SEGMENTS[sIdx];
        const isIncomingActive =
          p.isReplayMode && activeIdx === sIdx + 1;

        ctx.strokeStyle = isIncomingActive ? "#78350F" : "#1F222B";
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(seg[0][0], seg[0][1]);
        for (let i = 1; i < seg.length; i += 1) {
          ctx.lineTo(seg[i][0], seg[i][1]);
        }
        ctx.stroke();

        ctx.strokeStyle = isIncomingActive ? "#F59E0B" : "#164E63";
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
          const [px, py] = interpolatePolyline(seg, anim.packetProgress);
          ctx.fillStyle = "#F59E0B";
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

      // 3. Draw 6 Workstations + Pixel Characters
      for (let i = 0; i < STATIONS.length; i += 1) {
        const st = STATIONS[i];
        const agent = agentById.get(st.id);
        const state: AgentState = agent?.state ?? "IDLE";
        const isSelected = p.selectedAgentId === st.id;
        const isHovered = p.hoveredId === st.id;
        const isFiring = p.isReplayMode && p.activeEvent?.agent_id === st.id;

        // Floor pad under workstation
        const padX = st.x - 42;
        const padY = st.y - 26;
        const padW = 84;
        const padH = 56;

        ctx.fillStyle = isFiring
          ? "rgba(245, 158, 11, 0.12)"
          : isSelected
            ? "rgba(6, 182, 212, 0.10)"
            : isHovered
              ? "rgba(255, 255, 255, 0.04)"
              : "#101116";
        ctx.fillRect(padX, padY, padW, padH);

        // Floor halo / border
        ctx.strokeStyle = isFiring
          ? "#F59E0B"
          : isSelected
            ? "#06B6D4"
            : isHovered
              ? "#52525B"
              : "#1E2028";
        ctx.lineWidth = 1;
        ctx.strokeRect(padX + 0.5, padY + 0.5, padW - 1, padH - 1);

        // Workstation desk & specialized hardware prop
        drawWorkstationProp(ctx, st, tick + i * 7, state);

        // Pixel Agent Character sitting/working in front of console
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
          st.y - 3 + idleBobY,
          { T: st.trim, V: st.visor, B: st.body },
          2
        );

        // Crisp blinking console LED
        if (!reducedMotion && Math.floor((tick + phase) / 24) % 2 === 0) {
          ctx.fillStyle = st.visor;
          ctx.fillRect(padX + padW - 6, padY + 3, 2, 2);
        }

        // Crisp unit plate label below station
        ctx.font = "bold 7px monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "top";
        ctx.fillStyle = isFiring
          ? "#F59E0B"
          : isSelected || isHovered
            ? "#FAFAFA"
            : "#A1A1AA";
        ctx.fillText(`${st.stage} ${st.label}`, st.x, st.y + 21);

        // Hover inspect cue
        if (isHovered && !isFiring) {
          ctx.fillStyle = "#06B6D4";
          ctx.fillRect(padX, padY, 4, 1);
          ctx.fillRect(padX, padY, 1, 4);
          ctx.fillRect(padX + padW - 4, padY, 4, 1);
          ctx.fillRect(padX + padW - 1, padY, 1, 4);
        }
      }

      // 4. Pixel Particle Burst on Active Event Verdict
      if (anim.burstTicks > 0 && !reducedMotion) {
        const spread = (28 - anim.burstTicks) * 0.9;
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
            2,
            2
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
      if (
        lx >= st.x - 46 &&
        lx <= st.x + 46 &&
        ly >= st.y - 30 &&
        ly <= st.y + 34
      ) {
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
                  value={latestRun?.picks_created ?? 0}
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

      {/* Procedural HTML5 Pixel-Art Canvas */}
      <div className="relative overflow-hidden bg-[#0B0C10] p-2 sm:p-3">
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
          style={{ imageRendering: "pixelated" }}
          className={`block aspect-[480/224] w-full rounded border border-[#1E2028] ${
            hoveredId ? "cursor-pointer" : "cursor-default"
          }`}
          aria-label="Interactive 6-unit Pixel-Art War Room. Click any workstation to inspect Glass-Box formula and metrics."
        />

        <AnimatePresence mode="popLayout">
          {visibleBubbleIds.map((agentId) => {
            const bubble = buildRealUnitBubbleText(agentId, bubbleCtx);
            return (
              <motion.div
                key={`${agentId}-${bubble.text}`}
                data-testid="warroom-speech-bubble"
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={SNAPPY_SPRING}
                className={`pointer-events-none absolute z-10 rounded border bg-[#09090B]/90 px-2 py-0.5 font-mono text-[9px] font-semibold uppercase tracking-wider whitespace-nowrap sm:text-[10px] ${getBubbleAnchorClass(agentId)} ${BUBBLE_TONE_CLASSES[bubble.tone]}`}
              >
                {bubble.text}
              </motion.div>
            );
          })}
        </AnimatePresence>

        <div className="pointer-events-none mt-1.5 flex items-center justify-between px-1 font-mono text-[10px] text-[#71717A]">
          <span>
            CLICK ANY WORKSTATION TO OPEN GLASS-BOX FORMULA INSPECTOR
          </span>
          <span className="hidden sm:inline">
            6-STAGE PIPELINE: SCOUT -&gt; GATEKEEPER -&gt; STRATEGIST -&gt; GAP
            -&gt; ML ORACLE -&gt; CATALYST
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
              variants={STAGGER_ITEM}
              whileTap={{ scale: 0.98 }}
              transition={SNAPPY_SPRING}
              onClick={() => {
                playClick();
                onSelectAgent(agent);
              }}
              aria-pressed={isSelected}
              className={`flex min-h-[56px] min-w-0 flex-col justify-between gap-1.5 px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#22D3EE] ${
                isFiring
                  ? "bg-amber-500/10"
                  : isSelected
                    ? "bg-[#18181B]"
                    : "bg-[#0D0E12] hover:bg-[#14161D]"
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span className="flex items-center gap-1.5 font-mono text-[10px] font-semibold text-[#FAFAFA]">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${stateDotClass(agent.state)}`}
                  />
                  <span className="text-[#71717A]">{st.stage}</span>
                  <span className="truncate">{agent.name}</span>
                </span>
                <span className="font-mono text-[9px] uppercase tracking-wider text-[#71717A]">
                  {agent.state}
                </span>
              </div>

              <div className="flex items-center justify-between gap-2 font-mono text-[10px] tabular-nums">
                <span className="truncate font-semibold text-[#A1A1AA]">
                  {agent.last_ticker ?? "WATCH"}
                </span>
                <span className="shrink-0 text-[9px]">
                  <span className="text-[#10B981]">P:{agent.pass_count}</span>
                  {" "}
                  <span className="text-[#F43F5E]">R:{agent.reject_count}</span>
                </span>
              </div>
            </motion.button>
          );
        })}
      </motion.div>
    </section>
  );
}
