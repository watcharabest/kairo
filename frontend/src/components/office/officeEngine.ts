import type { KairoTheme } from "@/components/theme";
import { findGridPath } from "@/components/office/astar";
import {
  COFFEE_BAR_RECT,
  COFFEE_TABLE_RECT,
  DESK_BY_ID,
  DESK_STATIONS,
  LOUNGE_RUG_RECT,
  LOUNGE_SPOTS,
  MARKET_BOARD_SPOTS,
  OFFICE_WALKABLE_GRID,
  PLANT_TILES,
  SERVER_RACK_RECT,
  SOFA_BOTTOM_RECT,
  SOFA_TOP_RECT,
  STATUS_BOARD_RECT,
  STUDIO_WANDER_SPOTS,
  getZoneForCol,
} from "@/components/office/officeMap";
import {
  AGENT_SPRITE_META,
  SPRITE_FRAME_SIZE,
  drawFallbackAgentSprite,
  selectSpriteFrame,
  type SpriteSheetCache,
} from "@/components/office/sprites";
import {
  DOORWAY_ROWS,
  GRID_COLS,
  GRID_ROWS,
  LOGICAL_H,
  LOGICAL_W,
  PIPELINE_ORDER,
  STUDIO_SPLIT_COL,
  TILE_SIZE,
  type BubbleTone,
  type Facing,
  type GridPoint,
  type OfficeAgentHudSummary,
  type OfficeAgentRuntime,
  type OfficeDerivedContext,
  type OfficeMode,
  type OfficeTelemetrySnapshot,
} from "@/components/office/types";
import type { AgentId } from "@/lib/types";

export interface OfficePalette {
  studioFloorA: string;
  studioFloorB: string;
  loungeFloorA: string;
  loungeFloorB: string;
  gridLine: string;
  wallTop: string;
  wallFace: string;
  wallTrim: string;
  glassFill: string;
  glassStroke: string;
  gold: string;
  deskWood: string;
  deskEdge: string;
  deskShade: string;
  chairFill: string;
  chairTrim: string;
  screenBg: string;
  screenBorder: string;
  rackBody: string;
  rackTrim: string;
  boardBg: string;
  boardBorder: string;
  coffeeBar: string;
  coffeeBarTop: string;
  rugBase: string;
  rugBorder: string;
  rugPattern: string;
  sofaMain: string;
  sofaShade: string;
  tableTop: string;
  tableEdge: string;
  plantPot: string;
  plantLeafA: string;
  plantLeafB: string;
  conduitIdle: string;
  conduitActive: string;
  textPrimary: string;
  textSecondary: string;
  zoneLabel: string;
  bubbleBg: string;
  positive: string;
  caution: string;
  negative: string;
  info: string;
  shadow: string;
}

export function getOfficePalette(theme: KairoTheme): OfficePalette {
  if (theme === "light") {
    return {
      studioFloorA: "#F7F3EA",
      studioFloorB: "#F1ECE1",
      loungeFloorA: "#F3EADF",
      loungeFloorB: "#EDE2D5",
      gridLine: "rgba(111, 106, 97, 0.10)",
      wallTop: "#E3DBCC",
      wallFace: "#D1C7B5",
      wallTrim: "#B5A88F",
      glassFill: "rgba(158, 118, 42, 0.14)",
      glassStroke: "rgba(158, 118, 42, 0.58)",
      gold: "#9E762A",
      deskWood: "#E8DFCF",
      deskEdge: "#BFA97E",
      deskShade: "#C9BCA5",
      chairFill: "#6F6A61",
      chairTrim: "#4E4942",
      screenBg: "#151B26",
      screenBorder: "#7A705E",
      rackBody: "#2E3440",
      rackTrim: "#4C566A",
      boardBg: "#171C24",
      boardBorder: "#9E762A",
      coffeeBar: "#6D4C35",
      coffeeBarTop: "#A47B5B",
      rugBase: "#E3D6C3",
      rugBorder: "#B79B6E",
      rugPattern: "#D6C5AD",
      sofaMain: "#4E6B63",
      sofaShade: "#3B524C",
      tableTop: "#D8C6AB",
      tableEdge: "#9E7B52",
      plantPot: "#9C6140",
      plantLeafA: "#2F7A5D",
      plantLeafB: "#439977",
      conduitIdle: "rgba(111, 106, 97, 0.25)",
      conduitActive: "#0E7490",
      textPrimary: "#141311",
      textSecondary: "#57534E",
      zoneLabel: "rgba(87, 83, 78, 0.65)",
      bubbleBg: "rgba(255, 255, 255, 0.96)",
      positive: "#0F766E",
      caution: "#B45309",
      negative: "#B91C1C",
      info: "#0E7490",
      shadow: "rgba(20, 19, 17, 0.20)",
    };
  }

  return {
    studioFloorA: "#0E131E",
    studioFloorB: "#111827",
    loungeFloorA: "#16131D",
    loungeFloorB: "#1B1724",
    gridLine: "rgba(148, 163, 184, 0.08)",
    wallTop: "#1F2633",
    wallFace: "#141923",
    wallTrim: "#334155",
    glassFill: "rgba(200, 164, 93, 0.10)",
    glassStroke: "rgba(200, 164, 93, 0.48)",
    gold: "#C8A45D",
    deskWood: "#242B3A",
    deskEdge: "#475569",
    deskShade: "#161B26",
    chairFill: "#334155",
    chairTrim: "#1E293B",
    screenBg: "#070B12",
    screenBorder: "#3F4B5F",
    rackBody: "#161D29",
    rackTrim: "#334155",
    boardBg: "#090D14",
    boardBorder: "#C8A45D",
    coffeeBar: "#4B3224",
    coffeeBarTop: "#7B5339",
    rugBase: "#241E2E",
    rugBorder: "#C8A45D",
    rugPattern: "#2E263B",
    sofaMain: "#2B4C4A",
    sofaShade: "#1F3735",
    tableTop: "#5E432C",
    tableEdge: "#3C291B",
    plantPot: "#8D4D2E",
    plantLeafA: "#15803D",
    plantLeafB: "#22C55E",
    conduitIdle: "rgba(148, 163, 184, 0.22)",
    conduitActive: "#22D3EE",
    textPrimary: "#FAFAFA",
    textSecondary: "#A1A1AA",
    zoneLabel: "rgba(161, 161, 170, 0.55)",
    bubbleBg: "rgba(17, 17, 20, 0.94)",
    positive: "#10B981",
    caution: "#F59E0B",
    negative: "#F43F5E",
    info: "#22D3EE",
    shadow: "rgba(0, 0, 0, 0.40)",
  };
}

function clampBubble(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim().toUpperCase();
  return clean.length > 34 ? `${clean.slice(0, 31)}...` : clean;
}

export function deriveOfficeContext(snapshot: OfficeTelemetrySnapshot): OfficeDerivedContext {
  const scan = snapshot.usDeskScan;
  const macroUs = snapshot.macroRegime?.us ?? null;
  const spyClose = scan?.spy_close ?? macroUs?.close ?? null;
  const spyEma20 = scan?.spy_ema20 ?? null;
  const spyEma30 = scan?.spy_ema30 ?? macroUs?.ema30 ?? null;
  const spyEma90 = scan?.spy_ema90 ?? macroUs?.ema90 ?? null;
  const gate1Pass = spyClose !== null && spyEma20 !== null ? spyClose > spyEma20 : null;
  const gate2Pass = spyEma30 !== null && spyEma90 !== null ? spyEma30 > spyEma90 : null;

  const isCashLocked =
    snapshot.modeOverride === "cash"
      ? true
      : snapshot.modeOverride === "active"
        ? false
        : scan?.desk_status === "CASH" ||
          String(macroUs?.regime ?? "").toUpperCase() === "BEAR" ||
          (spyEma30 !== null && spyEma90 !== null && spyEma30 <= spyEma90);

  const universeCount =
    (scan?.universe_count && scan.universe_count > 0 ? scan.universe_count : null) ??
    (snapshot.funnel?.universe_screened && snapshot.funnel.universe_screened > 0
      ? snapshot.funnel.universe_screened
      : null) ??
    722;
  const eligibleCount =
    snapshot.funnel?.candles_loaded ?? scan?.eligible_count ?? 0;
  const candidatesCount = scan?.candidates_count ?? 0;
  const radarPreviewCount = snapshot.cashRadarCandidates.filter(
    (c) => c.radar_only === true || isCashLocked
  ).length;

  let openSymbol: string | null = null;
  let openPnlPct: number | null = null;
  if (snapshot.openDeskPosition) {
    openSymbol = snapshot.openDeskPosition.symbol.toUpperCase();
    const liveP = snapshot.livePricesBySymbol[openSymbol];
    const entryP = Number(snapshot.openDeskPosition.actual_entry_price);
    const refP = Number.isFinite(liveP) && liveP > 0 ? liveP : Number(snapshot.openDeskPosition.signal_close_price);
    if (Number.isFinite(entryP) && entryP > 0 && Number.isFinite(refP) && refP > 0) {
      openPnlPct = Number((((refP - entryP) / entryP) * 100).toFixed(2));
    }
  }

  let mode: OfficeMode = "CASH_STANDBY";
  if (
    snapshot.modeOverride === "active" ||
    snapshot.isReplayMode ||
    snapshot.scanningKey !== null
  ) {
    mode = "ACTIVE_SCAN";
  } else if (snapshot.modeOverride === "cash") {
    mode = "CASH_STANDBY";
  } else if (snapshot.openDeskPosition !== null) {
    mode = "POSITION_GUARD";
  } else if (scan?.desk_status === "ACTIVE" && (snapshot.marketSession?.isOpen ?? true)) {
    mode = "ACTIVE_SCAN";
  } else if (snapshot.marketSession && !snapshot.marketSession.isOpen && !isCashLocked) {
    mode = "MARKET_CLOSED";
  } else if (isCashLocked) {
    mode = "CASH_STANDBY";
  } else {
    mode = "MARKET_CLOSED";
  }

  let modeLabel = "CASH STANDBY";
  let modeBadge = "STANDBY | FCD 4.50%";
  let statusBoardLine1 = "CASH STANDBY | FCD 4.50%";
  let statusBoardLine2 =
    radarPreviewCount > 0
      ? `U2 ${universeCount} | TOP ${radarPreviewCount} RADAR`
      : "SPY EMA30 < EMA90 -> HOLD CASH";

  if (mode === "ACTIVE_SCAN") {
    modeLabel = snapshot.isReplayMode ? "PATROL REPLAY" : "ACTIVE SCAN";
    modeBadge = snapshot.isReplayMode ? "REPLAY | 8-STAGE PIPELINE" : `ACTIVE | U2 ${universeCount}`;
    statusBoardLine1 = snapshot.isReplayMode ? "REPLAY CASCADE | 01->08" : `ACTIVE SCAN | U2 ${universeCount}`;
    statusBoardLine2 =
      candidatesCount > 0
        ? `R5 READY: ${candidatesCount} CANDIDATE${candidatesCount === 1 ? "" : "S"}`
        : `SCANNING ${universeCount} US EQUITIES`;
  } else if (mode === "POSITION_GUARD") {
    modeLabel = "POSITION GUARD";
    const pctTxt =
      openPnlPct !== null ? ` ${openPnlPct >= 0 ? "+" : ""}${openPnlPct.toFixed(2)}%` : "";
    modeBadge = openSymbol ? `GUARD | ${openSymbol}${pctTxt}` : "GUARD | 1-SLOT OPEN";
    statusBoardLine1 = openSymbol ? `GUARD ${openSymbol}${pctTxt}` : "1-SLOT POSITION GUARD";
    statusBoardLine2 = "SL -2.0 ATR | TP +5.0 ATR";
  } else if (mode === "MARKET_CLOSED") {
    modeLabel = "MARKET CLOSED";
    modeBadge = "CLOSED | FCD 4.50%";
    statusBoardLine1 = "US CLOSED | LOUNGE STANDBY";
    statusBoardLine2 = isCashLocked ? "SPY EMA30 < EMA90 -> HOLD CASH" : `NEXT SCAN 21:47 ICT`;
  }

  return {
    mode,
    modeLabel,
    modeBadge,
    isCashLocked,
    spyClose,
    spyEma20,
    spyEma30,
    spyEma90,
    gate1Pass,
    gate2Pass,
    universeCount,
    eligibleCount,
    candidatesCount,
    radarPreviewCount,
    openSymbol,
    openPnlPct,
    statusBoardLine1,
    statusBoardLine2,
  };
}

function buildHandoffBubble(
  agentId: AgentId,
  ctx: OfficeDerivedContext,
  snapshot: OfficeTelemetrySnapshot
): { text: string; tone: BubbleTone } {
  const topRadar = snapshot.cashRadarCandidates[0];
  switch (agentId) {
    case "scout":
      return {
        text: clampBubble(`${ctx.universeCount} STOCKS OK`),
        tone: "info",
      };
    case "gatekeeper":
      if (ctx.isCashLocked && ctx.mode !== "ACTIVE_SCAN") {
        return { text: "SPY EMA30 < EMA90 -> HOLD CASH", tone: "caution" };
      }
      return {
        text: ctx.gate2Pass === false ? "SPY GATE 2 LOCK" : "SPY G1+G2 PASS",
        tone: ctx.gate2Pass === false ? "caution" : "positive",
      };
    case "strategist":
      if (ctx.candidatesCount > 0) {
        return { text: clampBubble(`R5 QUALIFIED: ${ctx.candidatesCount}`), tone: "positive" };
      }
      if (topRadar) {
        return { text: clampBubble(`LEAD ${topRadar.symbol}`), tone: "info" };
      }
      return { text: "R5 PULLBACK SCAN", tone: "info" };
    case "gap_sentinel":
      return { text: "GAP <= 0.75 ATR OK", tone: "positive" };
    case "ml_oracle":
      return { text: "LGBM FILTER READY", tone: "info" };
    case "catalyst":
      if (ctx.radarPreviewCount > 0) {
        return { text: clampBubble(`TOP ${ctx.radarPreviewCount} RADAR READY`), tone: "gold" };
      }
      return { text: "EARNINGS K=5 CLEAR", tone: "positive" };
    case "investment_committee":
      return {
        text: ctx.mode === "ACTIVE_SCAN" ? "BULL/BEAR VERDICT OK" : "MEM LESSONS LOADED",
        tone: "gold",
      };
    case "risk_coach":
      if (ctx.openSymbol) {
        const pct = ctx.openPnlPct !== null ? `${ctx.openPnlPct >= 0 ? "+" : ""}${ctx.openPnlPct.toFixed(1)}%` : "";
        return { text: clampBubble(`GUARD ${ctx.openSymbol} ${pct}`), tone: "positive" };
      }
      return { text: "1-SLOT 6% CAP OK", tone: "positive" };
  }
}

function buildLoungeBubble(
  agentId: AgentId,
  ctx: OfficeDerivedContext,
  snapshot: OfficeTelemetrySnapshot
): { text: string; tone: BubbleTone } {
  const persistedThought = (snapshot.roundtableRows ?? []).find(
    (row) => row.entry_type === "THOUGHT" && row.agent_id === agentId && row.short_bubble.trim().length > 0
  );
  if (persistedThought) {
    const moodTone: BubbleTone =
      persistedThought.mood === "CAUTIOUS" || persistedThought.mood === "ALERT"
        ? "caution"
        : persistedThought.mood === "CONSTRUCTIVE"
          ? "positive"
          : persistedThought.mood === "CURIOUS" || persistedThought.mood === "FOCUSED"
            ? "info"
            : "gold";
    return { text: clampBubble(persistedThought.short_bubble), tone: moodTone };
  }
  switch (agentId) {
    case "scout":
      return { text: clampBubble(`U2 ${ctx.universeCount} READY`), tone: "info" };
    case "gatekeeper":
      return { text: "SPY EMA30 < EMA90 -> HOLD CASH", tone: "caution" };
    case "strategist":
      return { text: "R5 PULLBACK CHECK", tone: "info" };
    case "gap_sentinel":
      return { text: "0.421% RT FEE CHECK", tone: "caution" };
    case "ml_oracle":
      return { text: "CHECK BASE RATES", tone: "neutral" };
    case "catalyst":
      return ctx.radarPreviewCount > 0
        ? { text: clampBubble(`TOP ${ctx.radarPreviewCount} RADAR READY`), tone: "gold" }
        : { text: "EARNINGS K=5 GUARD", tone: "info" };
    case "investment_committee": {
      const count = snapshot.memoryRows.length;
      return {
        text: count > 0 ? clampBubble(`${count} LESSONS READY`) : "LESSONS ON RECORD",
        tone: "positive",
      };
    }
    case "risk_coach":
      return { text: "FCD 4.50% CARRY", tone: "gold" };
  }
}

function getFacingFromDelta(dc: number, dr: number, fallback: Facing): Facing {
  if (Math.abs(dc) >= Math.abs(dr)) {
    if (dc > 0.02) return "right";
    if (dc < -0.02) return "left";
  } else {
    if (dr > 0.02) return "down";
    if (dr < -0.02) return "up";
  }
  return fallback;
}

export class OfficeEngine {
  private agents: OfficeAgentRuntime[] = [];
  private staticCache: HTMLCanvasElement | null = null;
  private cachedTheme: KairoTheme | null = null;
  private elapsed = 0;
  private autoCascadeTimer = 2.0;
  private autoCascadeStage = 0;
  private debateTimer = 6.5;
  private debateIndex = 0;
  private activeDebate: {
    initiatorId: AgentId;
    peerId: AgentId;
    turns: Array<{ speaker: AgentId; text: string }>;
    turnIdx: number;
    turnTimer: number;
  } | null = null;
  private lastMode: OfficeMode | null = null;
  private hoveredId: AgentId | null = null;
  private selectedId: AgentId | null = null;
  private lastReplayAgent: AgentId | null = null;

  constructor(initialMode: OfficeMode = "CASH_STANDBY") {
    this.lastMode = initialMode;
    const initialBubbles: Partial<Record<AgentId, { text: string; tone: BubbleTone }>> = {
      gatekeeper: { text: "SPY GATE 2 WATCH", tone: "caution" },
      scout: { text: "U2 722 SCREEN READY", tone: "info" },
    };
    this.agents = PIPELINE_ORDER.map((id, idx) => {
      const startInLounge = initialMode === "CASH_STANDBY" || initialMode === "MARKET_CLOSED";
      const desk = DESK_BY_ID[id];
      const spot = LOUNGE_SPOTS[idx % LOUNGE_SPOTS.length];
      const initBubble = startInLounge ? initialBubbles[id] : undefined;
      return {
        id,
        stage: idx + 1,
        x: startInLounge ? spot.col + 0.5 : desk.seat.col + 0.5,
        y: startInLounge ? spot.row + 0.5 : desk.seat.row + 0.5,
        facing: startInLounge ? spot.facing : "up",
        activity: startInLounge ? (spot.kind === "coffee" ? "COFFEE_SIP" : "IDLE_LOUNGE") : "TYPING_AT_DESK",
        zone: startInLounge ? "LOUNGE" : "STUDIO",
        path: [],
        animTime: idx * 0.45,
        stateTimer: 2.5 + idx * 1.1,
        loungeSpotIndex: idx % LOUNGE_SPOTS.length,
        handoffTargetId: null,
        handoffReturnPending: false,
        bubbleText: initBubble ? initBubble.text : null,
        bubbleTone: initBubble ? initBubble.tone : "info",
        bubbleTimer: initBubble ? 4.8 : 0,
        carryingPacket: false,
        monitorFlash: 0,
        hoverPulse: 0,
      };
    });
  }

  public setHovered(id: AgentId | null) {
    this.hoveredId = id;
  }

  public setSelected(id: AgentId | null) {
    this.selectedId = id;
  }

  private isBubbleTextActive(text: string, excludeId?: AgentId): boolean {
    const normalized = text.trim().toUpperCase();
    return this.agents.some(
      (a) => a.id !== excludeId && a.bubbleText !== null && a.bubbleText.trim().toUpperCase() === normalized
    );
  }

  private setUniqueBubble(agent: OfficeAgentRuntime, text: string, tone: BubbleTone, durationSec: number) {
    const clean = clampBubble(text);
    if (!clean || this.isBubbleTextActive(clean, agent.id)) return;
    agent.bubbleText = clean;
    agent.bubbleTone = tone;
    agent.bubbleTimer = durationSec;
  }

  private sendAgentToBoard(agent: OfficeAgentRuntime) {
    const spot = MARKET_BOARD_SPOTS[Math.floor(Math.random() * MARKET_BOARD_SPOTS.length)];
    const cur = { col: Math.floor(agent.x), row: Math.floor(agent.y) };
    agent.handoffTargetId = null;
    agent.handoffReturnPending = false;
    agent.carryingPacket = false;
    agent.activity = "WALKING_TO_BOARD";
    agent.path = findGridPath(OFFICE_WALKABLE_GRID, cur, { col: spot.col, row: spot.row });
  }

  private sendAgentToWander(agent: OfficeAgentRuntime) {
    const spot = STUDIO_WANDER_SPOTS[Math.floor(Math.random() * STUDIO_WANDER_SPOTS.length)];
    const cur = { col: Math.floor(agent.x), row: Math.floor(agent.y) };
    agent.handoffTargetId = null;
    agent.handoffReturnPending = false;
    agent.carryingPacket = false;
    agent.activity = "WANDERING";
    agent.path = findGridPath(OFFICE_WALKABLE_GRID, cur, { col: spot.col, row: spot.row });
  }

  private startNextPersistedDebate(snapshot: OfficeTelemetrySnapshot) {
    const debates = (snapshot.roundtableRows ?? []).filter(
      (r) => r.entry_type === "DEBATE" && r.peer_agent_id && Array.isArray(r.debate_turns) && r.debate_turns.length > 0
    );
    if (debates.length === 0) return;
    const picked = debates[this.debateIndex % debates.length];
    this.debateIndex = (this.debateIndex + 1) % debates.length;
    const initiator = this.agents.find((a) => a.id === picked.agent_id);
    const peer = this.agents.find((a) => a.id === picked.peer_agent_id);
    if (!initiator || !peer) return;

    const targetCol = Math.max(2, Math.min(GRID_COLS - 3, Math.floor(peer.x) + (peer.x > STUDIO_SPLIT_COL ? -1 : 1)));
    const targetRow = Math.max(3, Math.min(GRID_ROWS - 3, Math.floor(peer.y)));
    const cur = { col: Math.floor(initiator.x), row: Math.floor(initiator.y) };
    let path = findGridPath(OFFICE_WALKABLE_GRID, cur, { col: targetCol, row: targetRow });
    if (path.length === 0) {
      const peerDesk = DESK_BY_ID[peer.id];
      path = findGridPath(OFFICE_WALKABLE_GRID, cur, peerDesk.handoffSpot);
    }
    initiator.handoffTargetId = peer.id;
    initiator.activity = "WALKING_PEER_VISIT";
    initiator.path = path;
    this.setUniqueBubble(initiator, picked.short_bubble || "QUICK CHECK", "gold", 3.6);
    this.activeDebate = {
      initiatorId: initiator.id,
      peerId: peer.id,
      turns: picked.debate_turns,
      turnIdx: 0,
      turnTimer: 3.4,
    };
  }

  public getHudSummaries(): OfficeAgentHudSummary[] {
    return this.agents.map((a) => ({
      id: a.id,
      zone: a.zone,
      activity: a.activity,
      bubbleText: a.bubbleText,
    }));
  }

  public triggerHandoff(fromIndex: number, ctx: OfficeDerivedContext, snapshot: OfficeTelemetrySnapshot) {
    const idx = Math.max(0, Math.min(PIPELINE_ORDER.length - 1, fromIndex));
    const fromId = PIPELINE_ORDER[idx];
    const toId = PIPELINE_ORDER[(idx + 1) % PIPELINE_ORDER.length];
    const agent = this.agents.find((a) => a.id === fromId);
    const targetDesk = DESK_BY_ID[toId];
    if (!agent || !targetDesk) return;

    const bubble = buildHandoffBubble(fromId, ctx, snapshot);
    this.setUniqueBubble(agent, bubble.text, bubble.tone, 4.0);
    agent.handoffTargetId = toId;
    agent.handoffReturnPending = true;
    agent.carryingPacket = true;
    agent.activity = "WALKING_HANDOFF";
    agent.path = findGridPath(
      OFFICE_WALKABLE_GRID,
      { col: Math.floor(agent.x), row: Math.floor(agent.y) },
      targetDesk.handoffSpot
    );
  }

  private pickFreeLoungeSpot(agent: OfficeAgentRuntime): number {
    const occupied = new Set<number>(
      this.agents.filter((a) => a.id !== agent.id).map((a) => a.loungeSpotIndex)
    );
    const candidates: number[] = [];
    for (let i = 0; i < LOUNGE_SPOTS.length; i += 1) {
      if (!occupied.has(i) && i !== agent.loungeSpotIndex) {
        candidates.push(i);
      }
    }
    if (candidates.length === 0) return agent.loungeSpotIndex;
    return candidates[Math.floor(Math.random() * candidates.length)];
  }

  private sendAgentToDesk(agent: OfficeAgentRuntime) {
    const desk = DESK_BY_ID[agent.id];
    const cur = { col: Math.floor(agent.x), row: Math.floor(agent.y) };
    agent.handoffTargetId = null;
    agent.handoffReturnPending = false;
    agent.carryingPacket = false;
    if (cur.col === desk.seat.col && cur.row === desk.seat.row) {
      agent.path = [];
      agent.facing = "up";
      agent.activity = "TYPING_AT_DESK";
      agent.zone = "STUDIO";
      return;
    }
    agent.activity = "WALKING_TO_DESK";
    agent.path = findGridPath(OFFICE_WALKABLE_GRID, cur, desk.seat);
  }

  private sendAgentToLounge(agent: OfficeAgentRuntime, spotIdx?: number) {
    const targetIdx = spotIdx ?? agent.loungeSpotIndex;
    agent.loungeSpotIndex = targetIdx;
    const spot = LOUNGE_SPOTS[targetIdx];
    const cur = { col: Math.floor(agent.x), row: Math.floor(agent.y) };
    agent.handoffTargetId = null;
    agent.handoffReturnPending = false;
    agent.carryingPacket = false;
    if (cur.col === spot.col && cur.row === spot.row) {
      agent.path = [];
      agent.facing = spot.facing;
      agent.activity = spot.kind === "coffee" ? "COFFEE_SIP" : "IDLE_LOUNGE";
      agent.zone = "LOUNGE";
      return;
    }
    agent.activity = "WALKING_TO_LOUNGE";
    agent.path = findGridPath(OFFICE_WALKABLE_GRID, cur, { col: spot.col, row: spot.row });
  }

  private applyModeTransition(nextMode: OfficeMode, ctx: OfficeDerivedContext, snapshot: OfficeTelemetrySnapshot) {
    // Clear stale bubbles and debate state across transitions.
    this.activeDebate = null;
    for (const agent of this.agents) {
      agent.bubbleText = null;
      agent.bubbleTimer = 0;
    }

    if (nextMode === "ACTIVE_SCAN") {
      this.autoCascadeTimer = 1.6;
      this.autoCascadeStage = 0;
      for (const agent of this.agents) {
        this.sendAgentToDesk(agent);
        if (agent.id === "scout" || agent.id === "gatekeeper") {
          const b = buildHandoffBubble(agent.id, ctx, snapshot);
          this.setUniqueBubble(agent, b.text, b.tone, 3.5);
        }
      }
    } else if (nextMode === "POSITION_GUARD") {
      for (const agent of this.agents) {
        if (agent.id === "risk_coach" || agent.id === "gap_sentinel") {
          this.sendAgentToDesk(agent);
          const b = buildHandoffBubble(agent.id, ctx, snapshot);
          this.setUniqueBubble(agent, b.text, b.tone, 4.2);
        } else {
          this.sendAgentToLounge(agent);
        }
      }
    } else {
      // CASH_STANDBY or MARKET_CLOSED: organic goals with distinct role bubbles only.
      this.debateTimer = 5.5;
      this.agents.forEach((agent, idx) => {
        if (idx === 0) {
          this.sendAgentToBoard(agent);
        } else {
          this.sendAgentToLounge(agent, idx % LOUNGE_SPOTS.length);
        }
        agent.stateTimer = 3.0 + idx * 1.4;
        if (idx === 1) {
          const b = buildLoungeBubble(agent.id, ctx, snapshot);
          this.setUniqueBubble(agent, b.text, b.tone, 4.8);
        }
      });
    }
  }

  public step(dtSec: number, snapshot: OfficeTelemetrySnapshot): OfficeDerivedContext {
    const dt = Math.min(0.05, Math.max(0.001, dtSec));
    this.elapsed += dt;

    const ctx = deriveOfficeContext(snapshot);
    if (this.lastMode !== ctx.mode) {
      this.lastMode = ctx.mode;
      this.applyModeTransition(ctx.mode, ctx, snapshot);
    }

    // Trigger walk-over handoff when replay step changes
    if (snapshot.isReplayMode && snapshot.activeEvent) {
      const evAgent = snapshot.activeEvent.agent_id;
      if (evAgent !== this.lastReplayAgent) {
        this.lastReplayAgent = evAgent;
        const idx = PIPELINE_ORDER.indexOf(evAgent);
        if (idx >= 0) {
          this.triggerHandoff(idx, ctx, snapshot);
        }
      }
    } else {
      this.lastReplayAgent = null;
    }

    // Auto-cascade handoffs during live Active Scan
    if (ctx.mode === "ACTIVE_SCAN" && !snapshot.isReplayMode) {
      this.autoCascadeTimer -= dt;
      if (this.autoCascadeTimer <= 0) {
        this.autoCascadeTimer = 4.8;
        this.triggerHandoff(this.autoCascadeStage, ctx, snapshot);
        this.autoCascadeStage = (this.autoCascadeStage + 1) % PIPELINE_ORDER.length;
      }
    } else if (!snapshot.isReplayMode) {
      // Organic persisted peer debates in CASH_STANDBY / MARKET_CLOSED / POSITION_GUARD
      if (this.activeDebate === null) {
        this.debateTimer -= dt;
        if (this.debateTimer <= 0) {
          this.debateTimer = 11.5;
          this.startNextPersistedDebate(snapshot);
        }
      }
    }

    const walkSpeed = ctx.mode === "ACTIVE_SCAN" ? 4.8 : 2.8;

    for (const agent of this.agents) {
      agent.animTime += dt;
      agent.monitorFlash = Math.max(0, agent.monitorFlash - dt * 1.6);
      const isHovered = this.hoveredId === agent.id;
      agent.hoverPulse = isHovered ? Math.min(1, agent.hoverPulse + dt * 5) : Math.max(0, agent.hoverPulse - dt * 5);

      if (agent.bubbleTimer > 0) {
        agent.bubbleTimer -= dt;
        if (agent.bubbleTimer <= 0) {
          agent.bubbleText = null;
        }
      }

      // Move along A* path
      if (agent.path.length > 0) {
        const next = agent.path[0];
        const tx = next.col + 0.5;
        const ty = next.row + 0.5;
        const dx = tx - agent.x;
        const dy = ty - agent.y;
        const dist = Math.hypot(dx, dy);
        const stepDist = walkSpeed * dt;

        agent.facing = getFacingFromDelta(dx, dy, agent.facing);

        if (dist <= stepDist) {
          agent.x = tx;
          agent.y = ty;
          agent.path.shift();
        } else {
          agent.x += (dx / dist) * stepDist;
          agent.y += (dy / dist) * stepDist;
        }
        agent.zone = getZoneForCol(Math.floor(agent.x));
        continue;
      }

      // Arrived at path destination
      agent.zone = getZoneForCol(Math.floor(agent.x));
      if (agent.activity === "WALKING_TO_DESK") {
        agent.activity = "TYPING_AT_DESK";
        agent.facing = "up";
        agent.stateTimer = 4.0 + Math.random() * 4.0;
      } else if (agent.activity === "WALKING_TO_LOUNGE") {
        const spot = LOUNGE_SPOTS[agent.loungeSpotIndex];
        agent.facing = spot.facing;
        agent.activity = spot.kind === "coffee" ? "COFFEE_SIP" : "IDLE_LOUNGE";
        agent.stateTimer = 4.5 + Math.random() * 5.0;
      } else if (agent.activity === "WALKING_HANDOFF") {
        agent.activity = "DELIVERING_HANDOFF";
        agent.facing = "up";
        agent.stateTimer = 0.85;
        if (agent.handoffTargetId) {
          const target = this.agents.find((a) => a.id === agent.handoffTargetId);
          if (target) target.monitorFlash = 1.0;
        }
      } else if (agent.activity === "DELIVERING_HANDOFF") {
        agent.stateTimer -= dt;
        if (agent.stateTimer <= 0) {
          agent.carryingPacket = false;
          agent.handoffTargetId = null;
          if (ctx.mode === "ACTIVE_SCAN") {
            this.sendAgentToDesk(agent);
          } else {
            this.sendAgentToLounge(agent);
          }
        }
      } else if (agent.activity === "WALKING_TO_BOARD") {
        agent.activity = "CHECKING_BOARD";
        agent.facing = "up";
        agent.stateTimer = 4.2;
        const b = buildLoungeBubble(agent.id, ctx, snapshot);
        this.setUniqueBubble(agent, b.text, b.tone, 3.8);
      } else if (agent.activity === "CHECKING_BOARD") {
        agent.stateTimer -= dt;
        if (agent.stateTimer <= 0) {
          this.sendAgentToLounge(agent, this.pickFreeLoungeSpot(agent));
        }
      } else if (agent.activity === "WALKING_PEER_VISIT") {
        agent.activity = "DEBATING_PEER";
        agent.stateTimer = 3.5;
        const peer = agent.handoffTargetId
          ? this.agents.find((a) => a.id === agent.handoffTargetId)
          : undefined;
        if (peer) {
          agent.facing = getFacingFromDelta(peer.x - agent.x, peer.y - agent.y, agent.facing);
          peer.facing = getFacingFromDelta(agent.x - peer.x, agent.y - peer.y, peer.facing);
        }
      } else if (agent.activity === "DEBATING_PEER") {
        if (this.activeDebate && this.activeDebate.initiatorId === agent.id) {
          this.activeDebate.turnTimer -= dt;
          if (this.activeDebate.turnTimer <= 0) {
            const turn = this.activeDebate.turns[this.activeDebate.turnIdx];
            if (turn) {
              const speaker = this.agents.find((a) => a.id === turn.speaker);
              if (speaker) {
                const snippet = turn.text.split(/[.!?]/)[0]?.slice(0, 30) || turn.text.slice(0, 30);
                this.setUniqueBubble(speaker, snippet, speaker.id === agent.id ? "info" : "gold", 3.0);
              }
              this.activeDebate.turnIdx += 1;
              this.activeDebate.turnTimer = 3.2;
            } else {
              this.activeDebate = null;
              agent.handoffTargetId = null;
              this.sendAgentToLounge(agent, this.pickFreeLoungeSpot(agent));
            }
          }
        } else {
          agent.handoffTargetId = null;
          this.sendAgentToLounge(agent, this.pickFreeLoungeSpot(agent));
        }
      } else if (agent.activity === "WANDERING") {
        agent.stateTimer = 2.8 + Math.random() * 2.5;
        agent.activity = "IDLE_LOUNGE";
      } else if (agent.activity === "IDLE_LOUNGE" || agent.activity === "COFFEE_SIP") {
        agent.stateTimer -= dt;
        if (agent.stateTimer <= 0) {
          // Organic weighted goals: coffee/sofa lounge, market board check, or brief studio wander
          const roll = Math.random();
          if (roll < 0.22) {
            this.sendAgentToBoard(agent);
          } else if (roll < 0.34) {
            this.sendAgentToWander(agent);
          } else {
            const nextIdx = this.pickFreeLoungeSpot(agent);
            this.sendAgentToLounge(agent, nextIdx);
            if (Math.random() < 0.4) {
              const b = buildLoungeBubble(agent.id, ctx, snapshot);
              this.setUniqueBubble(agent, b.text, b.tone, 3.8);
            }
          }
        }
      } else if (agent.activity === "TYPING_AT_DESK") {
        agent.stateTimer -= dt;
        if (agent.stateTimer <= 0) {
          agent.stateTimer = 5.5 + Math.random() * 4.0;
          if (Math.random() < 0.35 && !agent.bubbleText) {
            const b = buildHandoffBubble(agent.id, ctx, snapshot);
            this.setUniqueBubble(agent, b.text, b.tone, 3.0);
          }
        }
      }
    }

    return ctx;
  }

  public hitTestAgent(logicalX: number, logicalY: number): AgentId | null {
    // 1. Check character sprite bounds (reverse Y sort so front-most wins)
    const sorted = [...this.agents].sort((a, b) => b.y - a.y);
    for (const agent of sorted) {
      const cx = agent.x * TILE_SIZE;
      const cy = agent.y * TILE_SIZE - 8;
      if (Math.abs(logicalX - cx) <= 18 && Math.abs(logicalY - cy) <= 22) {
        return agent.id;
      }
    }
    // 2. Check desk hitboxes
    for (const desk of DESK_STATIONS) {
      const x1 = desk.deskColStart * TILE_SIZE;
      const x2 = (desk.deskColEnd + 1) * TILE_SIZE;
      const y1 = desk.deskRowStart * TILE_SIZE;
      const y2 = (desk.deskRowEnd + 2) * TILE_SIZE;
      if (logicalX >= x1 && logicalX <= x2 && logicalY >= y1 && logicalY <= y2) {
        return desk.id;
      }
    }
    return null;
  }

  private ensureStaticFloor(theme: KairoTheme, palette: OfficePalette): HTMLCanvasElement {
    if (this.staticCache && this.cachedTheme === theme) {
      return this.staticCache;
    }

    const off = document.createElement("canvas");
    off.width = LOGICAL_W;
    off.height = LOGICAL_H;
    const ctx = off.getContext("2d");
    if (!ctx) return off;
    ctx.imageSmoothingEnabled = false;

    // Base checkered tiles (Studio left, Lounge right)
    for (let r = 0; r < GRID_ROWS; r += 1) {
      for (let c = 0; c < GRID_COLS; c += 1) {
        const isLounge = c >= STUDIO_SPLIT_COL;
        const alt = (r + c) % 2 === 0;
        ctx.fillStyle = isLounge
          ? alt
            ? palette.loungeFloorA
            : palette.loungeFloorB
          : alt
            ? palette.studioFloorA
            : palette.studioFloorB;
        ctx.fillRect(c * TILE_SIZE, r * TILE_SIZE, TILE_SIZE, TILE_SIZE);
      }
    }

    // Subtle tile grid
    ctx.strokeStyle = palette.gridLine;
    ctx.lineWidth = 1;
    for (let c = 0; c <= GRID_COLS; c += 1) {
      ctx.beginPath();
      ctx.moveTo(c * TILE_SIZE + 0.5, 0);
      ctx.lineTo(c * TILE_SIZE + 0.5, LOGICAL_H);
      ctx.stroke();
    }
    for (let r = 0; r <= GRID_ROWS; r += 1) {
      ctx.beginPath();
      ctx.moveTo(0, r * TILE_SIZE + 0.5);
      ctx.lineTo(LOGICAL_W, r * TILE_SIZE + 0.5);
      ctx.stroke();
    }

    // Perimeter walls
    ctx.fillStyle = palette.wallTop;
    ctx.fillRect(0, 0, LOGICAL_W, TILE_SIZE * 2);
    ctx.fillStyle = palette.wallFace;
    ctx.fillRect(0, TILE_SIZE * 2 - 8, LOGICAL_W, 8);
    ctx.fillStyle = palette.wallTrim;
    ctx.fillRect(0, TILE_SIZE * 2 - 1, LOGICAL_W, 1);

    ctx.fillStyle = palette.wallTop;
    ctx.fillRect(0, (GRID_ROWS - 1) * TILE_SIZE, LOGICAL_W, TILE_SIZE);
    ctx.fillRect(0, 0, TILE_SIZE, LOGICAL_H);
    ctx.fillRect((GRID_COLS - 1) * TILE_SIZE, 0, TILE_SIZE, LOGICAL_H);

    // Glass partition separating Studio and Lounge
    const px = STUDIO_SPLIT_COL * TILE_SIZE;
    for (let r = 2; r < GRID_ROWS - 1; r += 1) {
      if (r >= DOORWAY_ROWS.min && r <= DOORWAY_ROWS.max) {
        // Subtle doorway threshold runner
        ctx.fillStyle = palette.glassFill;
        ctx.fillRect(px + 2, r * TILE_SIZE, TILE_SIZE - 4, TILE_SIZE);
        continue;
      }
      ctx.fillStyle = palette.glassFill;
      ctx.fillRect(px + 6, r * TILE_SIZE, TILE_SIZE - 12, TILE_SIZE);
      ctx.strokeStyle = palette.glassStroke;
      ctx.strokeRect(px + 6.5, r * TILE_SIZE + 0.5, TILE_SIZE - 13, TILE_SIZE - 1);
    }
    // Gold doorway jamb markers
    ctx.fillStyle = palette.gold;
    ctx.fillRect(px + 5, DOORWAY_ROWS.min * TILE_SIZE - 4, TILE_SIZE - 10, 4);
    ctx.fillRect(px + 5, (DOORWAY_ROWS.max + 1) * TILE_SIZE, TILE_SIZE - 10, 4);

    // Rigid conveyor/sequence floor lines removed in v1.1.0 (OB-11) for organic movement.

    // Zone labels on floor
    ctx.font = "600 10px monospace";
    ctx.fillStyle = palette.zoneLabel;
    ctx.fillText("STUDIO FLOOR  |  8 STATIONS", 2.2 * TILE_SIZE, 18.4 * TILE_SIZE);
    ctx.fillText("LOUNGE  |  STANDBY & COFFEE", 24.8 * TILE_SIZE, 18.4 * TILE_SIZE);

    // Server rack shell
    const rx = SERVER_RACK_RECT.colStart * TILE_SIZE;
    const ry = SERVER_RACK_RECT.rowStart * TILE_SIZE + 2;
    const rw = (SERVER_RACK_RECT.colEnd - SERVER_RACK_RECT.colStart + 1) * TILE_SIZE;
    const rh = (SERVER_RACK_RECT.rowEnd - SERVER_RACK_RECT.rowStart + 1) * TILE_SIZE - 4;
    ctx.fillStyle = palette.rackBody;
    ctx.fillRect(rx, ry, rw, rh);
    ctx.strokeStyle = palette.rackTrim;
    ctx.lineWidth = 1;
    ctx.strokeRect(rx + 0.5, ry + 0.5, rw - 1, rh - 1);

    // Status board frame
    const bx = STATUS_BOARD_RECT.colStart * TILE_SIZE;
    const by = STATUS_BOARD_RECT.rowStart * TILE_SIZE + 2;
    const bw = (STATUS_BOARD_RECT.colEnd - STATUS_BOARD_RECT.colStart + 1) * TILE_SIZE;
    const bh = (STATUS_BOARD_RECT.rowEnd - STATUS_BOARD_RECT.rowStart + 1) * TILE_SIZE - 4;
    ctx.fillStyle = palette.boardBg;
    ctx.fillRect(bx, by, bw, bh);
    ctx.strokeStyle = palette.boardBorder;
    ctx.lineWidth = 2;
    ctx.strokeRect(bx + 1, by + 1, bw - 2, bh - 2);

    // 8 Assigned desks (static wood + chairs + monitor frames)
    for (const desk of DESK_STATIONS) {
      const dx = desk.deskColStart * TILE_SIZE + 2;
      const dy = desk.deskRowStart * TILE_SIZE + 4;
      const dw = (desk.deskColEnd - desk.deskColStart + 1) * TILE_SIZE - 4;
      const dh = (desk.deskRowEnd - desk.deskRowStart + 1) * TILE_SIZE - 6;

      // Desk drop shadow
      ctx.fillStyle = palette.shadow;
      ctx.fillRect(dx + 3, dy + 4, dw, dh);

      // Desk body
      ctx.fillStyle = palette.deskWood;
      ctx.fillRect(dx, dy, dw, dh);
      ctx.fillStyle = palette.deskShade;
      ctx.fillRect(dx, dy + dh - 5, dw, 5);
      ctx.strokeStyle = palette.deskEdge;
      ctx.lineWidth = 1;
      ctx.strokeRect(dx + 0.5, dy + 0.5, dw - 1, dh - 1);

      // Chair cushion at seat tile
      const cx = desk.seat.col * TILE_SIZE + 4;
      const cy = desk.seat.row * TILE_SIZE + 5;
      ctx.fillStyle = palette.chairFill;
      ctx.fillRect(cx, cy, 16, 13);
      ctx.fillStyle = palette.chairTrim;
      ctx.fillRect(cx + 2, cy + 9, 12, 4);

      // Stage label strip on floor below handoff spot
      ctx.font = "600 8px monospace";
      ctx.fillStyle = palette.textSecondary;
      ctx.textAlign = "center";
      ctx.fillText(desk.shortLabel, (desk.seat.col + 0.5) * TILE_SIZE, (desk.seat.row + 1.05) * TILE_SIZE);
      ctx.textAlign = "left";
    }

    // Lounge Rug
    const lgx = LOUNGE_RUG_RECT.colStart * TILE_SIZE;
    const lgy = LOUNGE_RUG_RECT.rowStart * TILE_SIZE;
    const lgw = (LOUNGE_RUG_RECT.colEnd - LOUNGE_RUG_RECT.colStart + 1) * TILE_SIZE;
    const lgh = (LOUNGE_RUG_RECT.rowEnd - LOUNGE_RUG_RECT.rowStart + 1) * TILE_SIZE;
    ctx.fillStyle = palette.rugBase;
    ctx.fillRect(lgx, lgy, lgw, lgh);
    ctx.strokeStyle = palette.rugBorder;
    ctx.lineWidth = 2;
    ctx.strokeRect(lgx + 4, lgy + 4, lgw - 8, lgh - 8);
    ctx.fillStyle = palette.rugPattern;
    ctx.fillRect(lgx + 14, lgy + 14, lgw - 28, lgh - 28);

    // Coffee Bar
    const cbx = COFFEE_BAR_RECT.colStart * TILE_SIZE;
    const cby = COFFEE_BAR_RECT.rowStart * TILE_SIZE + 2;
    const cbw = (COFFEE_BAR_RECT.colEnd - COFFEE_BAR_RECT.colStart + 1) * TILE_SIZE;
    const cbh = (COFFEE_BAR_RECT.rowEnd - COFFEE_BAR_RECT.rowStart + 1) * TILE_SIZE - 4;
    ctx.fillStyle = palette.shadow;
    ctx.fillRect(cbx + 3, cby + 4, cbw, cbh);
    ctx.fillStyle = palette.coffeeBar;
    ctx.fillRect(cbx, cby, cbw, cbh);
    ctx.fillStyle = palette.coffeeBarTop;
    ctx.fillRect(cbx, cby, cbw, 12);
    // Espresso machine unit
    ctx.fillStyle = "#334155";
    ctx.fillRect(cbx + 18, cby + 4, 34, 20);
    ctx.fillStyle = "#94A3B8";
    ctx.fillRect(cbx + 22, cby + 8, 26, 6);
    ctx.fillStyle = "#C8A45D";
    ctx.fillRect(cbx + 24, cby + 18, 8, 4);
    ctx.fillRect(cbx + 38, cby + 18, 8, 4);
    // Coffee cups tray
    ctx.fillStyle = "#FAF7F0";
    ctx.fillRect(cbx + 92, cby + 10, 6, 6);
    ctx.fillRect(cbx + 104, cby + 10, 6, 6);
    ctx.fillRect(cbx + 116, cby + 10, 6, 6);
    ctx.font = "600 8px monospace";
    ctx.fillStyle = palette.textPrimary;
    ctx.fillText("ESPRESSO BAR", cbx + 132, cby + 18);

    // Top Sofa
    const stx = SOFA_TOP_RECT.colStart * TILE_SIZE;
    const sty = SOFA_TOP_RECT.rowStart * TILE_SIZE + 4;
    const stw = (SOFA_TOP_RECT.colEnd - SOFA_TOP_RECT.colStart + 1) * TILE_SIZE;
    const sth = (SOFA_TOP_RECT.rowEnd - SOFA_TOP_RECT.rowStart + 1) * TILE_SIZE - 8;
    ctx.fillStyle = palette.shadow;
    ctx.fillRect(stx + 3, sty + 4, stw, sth);
    ctx.fillStyle = palette.sofaShade;
    ctx.fillRect(stx, sty, stw, sth);
    ctx.fillStyle = palette.sofaMain;
    ctx.fillRect(stx + 8, sty + 12, stw - 16, sth - 16);
    ctx.fillStyle = palette.gold;
    ctx.fillRect(stx + 14, sty + 14, 18, 12);
    ctx.fillRect(stx + stw - 32, sty + 14, 18, 12);

    // Coffee Table
    const tbx = COFFEE_TABLE_RECT.colStart * TILE_SIZE;
    const tby = COFFEE_TABLE_RECT.rowStart * TILE_SIZE + 3;
    const tbw = (COFFEE_TABLE_RECT.colEnd - COFFEE_TABLE_RECT.colStart + 1) * TILE_SIZE;
    const tbh = TILE_SIZE - 6;
    ctx.fillStyle = palette.shadow;
    ctx.fillRect(tbx + 2, tby + 3, tbw, tbh);
    ctx.fillStyle = palette.tableTop;
    ctx.fillRect(tbx, tby, tbw, tbh);
    ctx.strokeStyle = palette.tableEdge;
    ctx.strokeRect(tbx + 0.5, tby + 0.5, tbw - 1, tbh - 1);
    ctx.fillStyle = "#FAF7F0";
    ctx.fillRect(tbx + 18, tby + 6, 5, 5);
    ctx.fillRect(tbx + tbw - 26, tby + 7, 5, 5);

    // Bottom Sofa
    const sbx = SOFA_BOTTOM_RECT.colStart * TILE_SIZE;
    const sby = SOFA_BOTTOM_RECT.rowStart * TILE_SIZE + 2;
    const sbw = (SOFA_BOTTOM_RECT.colEnd - SOFA_BOTTOM_RECT.colStart + 1) * TILE_SIZE;
    const sbh = TILE_SIZE - 4;
    ctx.fillStyle = palette.shadow;
    ctx.fillRect(sbx + 2, sby + 3, sbw, sbh);
    ctx.fillStyle = palette.sofaMain;
    ctx.fillRect(sbx, sby, sbw, sbh - 6);
    ctx.fillStyle = palette.sofaShade;
    ctx.fillRect(sbx, sby + sbh - 8, sbw, 8);

    // Corner Potted Plants
    for (const p of PLANT_TILES) {
      const lx = p.col * TILE_SIZE;
      const ly = p.row * TILE_SIZE;
      ctx.fillStyle = palette.shadow;
      ctx.fillRect(lx + 5, ly + 12, 14, 10);
      ctx.fillStyle = palette.plantPot;
      ctx.fillRect(lx + 6, ly + 12, 12, 9);
      ctx.fillStyle = palette.plantLeafA;
      ctx.fillRect(lx + 4, ly + 4, 16, 10);
      ctx.fillStyle = palette.plantLeafB;
      ctx.fillRect(lx + 7, ly + 2, 10, 6);
    }

    this.staticCache = off;
    this.cachedTheme = theme;
    return off;
  }

  public render(
    ctx: CanvasRenderingContext2D,
    theme: KairoTheme,
    derived: OfficeDerivedContext,
    sprites: SpriteSheetCache
  ) {
    const palette = getOfficePalette(theme);
    ctx.imageSmoothingEnabled = false;

    const floorCanvas = this.ensureStaticFloor(theme, palette);
    ctx.drawImage(floorCanvas, 0, 0);

    // Dynamic Wall Status Board
    const bx = STATUS_BOARD_RECT.colStart * TILE_SIZE;
    const by = STATUS_BOARD_RECT.rowStart * TILE_SIZE + 2;
    const bw = (STATUS_BOARD_RECT.colEnd - STATUS_BOARD_RECT.colStart + 1) * TILE_SIZE;
    const statusColor =
      derived.mode === "ACTIVE_SCAN"
        ? palette.info
        : derived.mode === "POSITION_GUARD"
          ? palette.positive
          : palette.caution;

    ctx.fillStyle = statusColor;
    ctx.fillRect(bx + 8, by + 10, 6, 6);
    ctx.font = "600 10px monospace";
    ctx.fillStyle = "#FAFAFA";
    ctx.fillText(derived.statusBoardLine1, bx + 20, by + 17);
    ctx.font = "500 9px monospace";
    ctx.fillStyle = "#CBD5E1";
    ctx.fillText(derived.statusBoardLine2, bx + 20, by + 31);

    // Gate 1 / Gate 2 LEDs on right side of status board
    ctx.fillStyle = derived.gate1Pass === true ? "#10B981" : derived.gate1Pass === false ? "#F59E0B" : "#64748B";
    ctx.fillRect(bx + bw - 54, by + 10, 18, 6);
    ctx.fillStyle = derived.gate2Pass === true ? "#10B981" : derived.gate2Pass === false ? "#F43F5E" : "#64748B";
    ctx.fillRect(bx + bw - 30, by + 10, 18, 6);
    ctx.font = "600 7px monospace";
    ctx.fillStyle = "#94A3B8";
    ctx.fillText("G1   G2", bx + bw - 53, by + 27);

    // Dynamic Server Rack LEDs
    const rx = SERVER_RACK_RECT.colStart * TILE_SIZE;
    const ry = SERVER_RACK_RECT.rowStart * TILE_SIZE + 2;
    for (let bay = 0; bay < 4; bay += 1) {
      const lx = rx + 8 + bay * 28;
      ctx.fillStyle = "#0B0F17";
      ctx.fillRect(lx, ry + 6, 22, 32);
      for (let row = 0; row < 4; row += 1) {
        const blink = Math.floor(this.elapsed * 3.5 + bay * 1.3 + row * 0.7) % 3 === 0;
        const activeColor =
          derived.mode === "ACTIVE_SCAN"
            ? row % 2 === 0
              ? "#22D3EE"
              : "#10B981"
            : "#C8A45D";
        ctx.fillStyle = blink ? activeColor : "#334155";
        ctx.fillRect(lx + 4, ry + 10 + row * 7, 4, 3);
        ctx.fillStyle = "#475569";
        ctx.fillRect(lx + 11, ry + 10 + row * 7, 8, 3);
      }
    }

    // Dynamic Espresso Machine Steam
    const cbx = COFFEE_BAR_RECT.colStart * TILE_SIZE;
    const cby = COFFEE_BAR_RECT.rowStart * TILE_SIZE + 2;
    for (let s = 0; s < 3; s += 1) {
      const drift = (this.elapsed * 14 + s * 7) % 18;
      const alpha = Math.max(0, 1 - drift / 18) * 0.45;
      ctx.fillStyle = `rgba(250, 247, 240, ${alpha.toFixed(2)})`;
      ctx.fillRect(cbx + 28 + s * 8 + Math.sin(this.elapsed * 2 + s) * 2, cby + 2 - drift * 0.6, 3, 3);
    }

    // Dynamic Dual Monitors on the 8 Desks
    for (const desk of DESK_STATIONS) {
      const runtime = this.agents.find((a) => a.id === desk.id);
      const isWorking = runtime?.activity === "TYPING_AT_DESK" || (runtime?.monitorFlash ?? 0) > 0;
      const isSelected = this.selectedId === desk.id;
      const accent = AGENT_SPRITE_META[desk.id].accent;
      const dx = desk.deskColStart * TILE_SIZE + 8;
      const dy = desk.deskRowStart * TILE_SIZE + 9;

      for (let m = 0; m < 2; m += 1) {
        const mx = dx + m * 28;
        ctx.fillStyle = palette.screenBg;
        ctx.fillRect(mx, dy, 24, 16);
        ctx.strokeStyle = isSelected ? palette.gold : isWorking ? accent : palette.screenBorder;
        ctx.lineWidth = isSelected ? 1.5 : 1;
        ctx.strokeRect(mx + 0.5, dy + 0.5, 23, 15);

        if (isWorking) {
          const glow = runtime?.monitorFlash && runtime.monitorFlash > 0.2 ? "#FAFAFA" : accent;
          ctx.fillStyle = glow;
          ctx.fillRect(mx + 3, dy + 4, 14 + Math.floor(Math.sin(this.elapsed * 6 + m) * 2), 2);
          ctx.fillStyle = "#10B981";
          ctx.fillRect(mx + 3, dy + 8, 11, 2);
          ctx.fillStyle = "#94A3B8";
          ctx.fillRect(mx + 3, dy + 12, 16, 1);
        } else {
          ctx.fillStyle = "rgba(148, 163, 184, 0.25)";
          ctx.fillRect(mx + 4, dy + 7, 16, 2);
        }
      }

      if (isSelected) {
        ctx.strokeStyle = palette.gold;
        ctx.lineWidth = 2;
        ctx.strokeRect(
          desk.deskColStart * TILE_SIZE + 1,
          desk.deskRowStart * TILE_SIZE + 2,
          (desk.deskColEnd - desk.deskColStart + 1) * TILE_SIZE - 2,
          (desk.deskRowEnd - desk.deskRowStart + 1) * TILE_SIZE - 2
        );
      }
    }

    // Y-Sorted Characters
    const sortedAgents = [...this.agents].sort((a, b) => a.y - b.y);
    for (const agent of sortedAgents) {
      const meta = AGENT_SPRITE_META[agent.id];
      const cx = agent.x * TILE_SIZE;
      const cy = agent.y * TILE_SIZE;
      const drawSize = 30;
      const dx = Math.round(cx - drawSize / 2);
      const dy = Math.round(cy - drawSize + 8);

      // Ground contact shadow
      ctx.fillStyle = palette.shadow;
      ctx.beginPath();
      ctx.ellipse(cx, cy + 5, 9, 4, 0, 0, Math.PI * 2);
      ctx.fill();

      // Hover or selection highlight ring
      if (this.selectedId === agent.id || agent.hoverPulse > 0.05) {
        ctx.strokeStyle = this.selectedId === agent.id ? palette.gold : meta.accent;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.ellipse(cx, cy + 5, 13, 6, 0, 0, Math.PI * 2);
        ctx.stroke();
      }

      const animMode: "idle" | "walk" | "typing" | "coffee" =
        agent.path.length > 0
          ? "walk"
          : agent.activity === "TYPING_AT_DESK"
            ? "typing"
            : agent.activity === "COFFEE_SIP"
              ? "coffee"
              : "idle";

      const img = sprites.images[agent.id];
      if (sprites.ready[agent.id] && img) {
        const frame = selectSpriteFrame(agent.facing, animMode, agent.animTime);
        ctx.drawImage(
          img,
          frame.col * SPRITE_FRAME_SIZE,
          frame.row * SPRITE_FRAME_SIZE,
          SPRITE_FRAME_SIZE,
          SPRITE_FRAME_SIZE,
          dx,
          dy,
          drawSize,
          drawSize
        );
      } else {
        drawFallbackAgentSprite(ctx, meta, dx, dy, drawSize, agent.facing, animMode, agent.animTime);
      }

      // Glowing pixel packet carried during handoff walk
      if (agent.carryingPacket) {
        const bob = Math.sin(this.elapsed * 10) * 2;
        ctx.fillStyle = palette.gold;
        ctx.fillRect(Math.round(cx + 8), Math.round(dy + 12 + bob), 8, 6);
        ctx.fillStyle = "#FAFAFA";
        ctx.fillRect(Math.round(cx + 10), Math.round(dy + 14 + bob), 4, 2);
      }

      // Compact role badge pill beneath feet when hovered/selected
      if (this.selectedId === agent.id || this.hoveredId === agent.id) {
        const tag = `${meta.code} ${meta.name.toUpperCase()}`;
        ctx.font = "600 8px monospace";
        const tw = ctx.measureText(tag).width + 8;
        ctx.fillStyle = palette.bubbleBg;
        ctx.fillRect(Math.round(cx - tw / 2), Math.round(cy + 10), tw, 12);
        ctx.strokeStyle = this.selectedId === agent.id ? palette.gold : meta.accent;
        ctx.lineWidth = 1;
        ctx.strokeRect(Math.round(cx - tw / 2) + 0.5, Math.round(cy + 10) + 0.5, tw - 1, 11);
        ctx.fillStyle = palette.textPrimary;
        ctx.textAlign = "center";
        ctx.fillText(tag, cx, Math.round(cy + 19));
        ctx.textAlign = "left";
      }
    }

    // Speech Bubbles (deduplicated text, kept clear of ALL character sprites and each other)
    const seenTexts = new Set<string>();
    const activeBubbles = sortedAgents
      .filter((a) => {
        if (!a.bubbleText) return false;
        const key = a.bubbleText.trim().toUpperCase();
        if (seenTexts.has(key)) return false;
        seenTexts.add(key);
        return true;
      })
      .sort((a, b) => {
        const aPrio = a.id === this.selectedId || a.id === this.hoveredId ? 1 : 0;
        const bPrio = b.id === this.selectedId || b.id === this.hoveredId ? 1 : 0;
        if (aPrio !== bPrio) return bPrio - aPrio;
        return b.bubbleTimer - a.bubbleTimer;
      })
      .slice(0, 3);

    const spriteRects = sortedAgents.map((a) => {
      const cx = a.x * TILE_SIZE;
      const cy = a.y * TILE_SIZE;
      return {
        id: a.id,
        x1: cx - 14,
        y1: cy - 24,
        x2: cx + 14,
        y2: cy + 10,
      };
    });

    const protectedRects: Array<{ x1: number; y1: number; x2: number; y2: number }> = [
      // Espresso Bar & counter label
      {
        x1: COFFEE_BAR_RECT.colStart * TILE_SIZE - 2,
        y1: COFFEE_BAR_RECT.rowStart * TILE_SIZE,
        x2: (COFFEE_BAR_RECT.colEnd + 1) * TILE_SIZE + 2,
        y2: (COFFEE_BAR_RECT.rowEnd + 1) * TILE_SIZE + 2,
      },
      // Wall Status Board
      {
        x1: STATUS_BOARD_RECT.colStart * TILE_SIZE - 2,
        y1: STATUS_BOARD_RECT.rowStart * TILE_SIZE,
        x2: (STATUS_BOARD_RECT.colEnd + 1) * TILE_SIZE + 2,
        y2: (STATUS_BOARD_RECT.rowEnd + 1) * TILE_SIZE + 2,
      },
    ];

    const placedRects: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
    const pad = 4;
    const rectsOverlap = (
      r1: { x1: number; y1: number; x2: number; y2: number },
      r2: { x1: number; y1: number; x2: number; y2: number }
    ) =>
      !(
        r1.x2 + pad <= r2.x1 ||
        r1.x1 - pad >= r2.x2 ||
        r1.y2 + pad <= r2.y1 ||
        r1.y1 - pad >= r2.y2
      );
    const hasCollision = (r: { x1: number; y1: number; x2: number; y2: number }, _speakerId: AgentId) => {
      if (protectedRects.some((pr) => rectsOverlap(r, pr))) return true;
      if (placedRects.some((p) => rectsOverlap(r, p))) return true;
      return spriteRects.some((s) => rectsOverlap(r, s));
    };

    for (const agent of activeBubbles) {
      const text = agent.bubbleText!;
      ctx.font = "600 9px monospace";
      const tw = ctx.measureText(text).width + 12;
      const th = 16;
      const ax = agent.x * TILE_SIZE;
      const ay = agent.y * TILE_SIZE;

      const candidateCoords: Array<{ x: number; y: number; tickBelow: boolean }> = [
        { x: ax - tw / 2, y: ay - 38 - th, tickBelow: true },
        { x: ax - tw / 2, y: ay - 56 - th, tickBelow: true },
        { x: ax - tw / 2, y: ay + 16, tickBelow: false },
        { x: ax - tw - 8, y: ay - 18 - th / 2, tickBelow: true },
        { x: ax + 8, y: ay - 18 - th / 2, tickBelow: true },
        { x: ax - tw - 8, y: ay - 32 - th, tickBelow: true },
        { x: ax + 8, y: ay - 32 - th, tickBelow: true },
      ];

      let chosenRect: { x1: number; y1: number; x2: number; y2: number; tickBelow: boolean } | null = null;
      for (const cand of candidateCoords) {
        const bx0 = Math.max(8, Math.min(LOGICAL_W - tw - 8, Math.round(cand.x)));
        const by0 = Math.max(46, Math.min(LOGICAL_H - th - 8, Math.round(cand.y)));
        const rect = { x1: bx0, y1: by0, x2: bx0 + tw, y2: by0 + th };
        if (!hasCollision(rect, agent.id)) {
          chosenRect = { ...rect, tickBelow: cand.tickBelow };
          break;
        }
      }
      if (!chosenRect) continue;
      placedRects.push(chosenRect);

      const border = this.toneColor(agent.bubbleTone, palette);
      ctx.fillStyle = palette.bubbleBg;
      ctx.fillRect(chosenRect.x1, chosenRect.y1, tw, th);
      ctx.strokeStyle = border;
      ctx.lineWidth = 1.5;
      ctx.strokeRect(chosenRect.x1 + 0.5, chosenRect.y1 + 0.5, tw - 1, th - 1);

      // Tiny 3px pointer tick toward speaker
      const tx = Math.max(chosenRect.x1 + 6, Math.min(chosenRect.x2 - 6, Math.round(ax)));
      ctx.fillStyle = border;
      if (chosenRect.tickBelow) {
        ctx.fillRect(tx - 1, chosenRect.y2, 3, 3);
      } else {
        ctx.fillRect(tx - 1, chosenRect.y1 - 3, 3, 3);
      }

      ctx.textAlign = "center";
      ctx.fillText(text, chosenRect.x1 + tw / 2, chosenRect.y1 + 11);
      ctx.textAlign = "left";
    }
  }

  private toneColor(tone: BubbleTone, palette: OfficePalette): string {
    switch (tone) {
      case "positive":
        return palette.positive;
      case "caution":
        return palette.caution;
      case "negative":
        return palette.negative;
      case "gold":
        return palette.gold;
      case "info":
        return palette.info;
      default:
        return palette.textSecondary;
    }
  }
}

export function getDefaultGridForUnitTest(): GridPoint {
  return { col: 1, row: 1 };
}
