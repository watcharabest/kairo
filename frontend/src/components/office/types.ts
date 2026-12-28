import type {
  AgentMood,
  AgentPersonaRow,
  AgentReflectionRow,
  HaaSleeveSnapshotRow,
  OfficeRoundtableRow,
} from "@/lib/livingMinds";
import type {
  AgentId,
  AgentLiveStatus,
  AgentMemoryRow,
  AgentTelemetryEvent,
  LatestRunTelemetry,
  MacroRegimeTelemetry,
  ScanFunnelTelemetry,
} from "@/lib/types";
import type {
  USDeskCandidateRow,
  USDeskPositionRow,
  USDeskScanRow,
  UsMarketSessionInfo,
} from "@/lib/usDeskMath";

export const GRID_COLS = 38;
export const GRID_ROWS = 20;
export const TILE_SIZE = 24;
export const LOGICAL_W = GRID_COLS * TILE_SIZE; // 912
export const LOGICAL_H = GRID_ROWS * TILE_SIZE; // 480

export const STUDIO_SPLIT_COL = 23;
export const DOORWAY_ROWS = { min: 8, max: 11 } as const;

export const PIPELINE_ORDER: readonly AgentId[] = [
  "scout",
  "gatekeeper",
  "strategist",
  "gap_sentinel",
  "ml_oracle",
  "catalyst",
  "investment_committee",
  "risk_coach",
] as const;

export interface GridPoint {
  col: number;
  row: number;
}

export type Facing = "down" | "up" | "left" | "right";

export type OfficeZone = "STUDIO" | "LOUNGE";

export type AgentActivity =
  | "IDLE_LOUNGE"
  | "COFFEE_SIP"
  | "WALKING_TO_DESK"
  | "TYPING_AT_DESK"
  | "WALKING_HANDOFF"
  | "DELIVERING_HANDOFF"
  | "WALKING_TO_LOUNGE"
  | "WALKING_TO_BOARD"
  | "CHECKING_BOARD"
  | "WALKING_PEER_VISIT"
  | "DEBATING_PEER"
  | "WANDERING";

export type OfficeMode =
  | "CASH_STANDBY"
  | "MARKET_CLOSED"
  | "ACTIVE_SCAN"
  | "POSITION_GUARD";

export type OfficeModeOverride = "live" | "active" | "cash";

export type BubbleTone = "info" | "positive" | "caution" | "negative" | "gold" | "neutral";

export interface OfficeAgentRuntime {
  id: AgentId;
  stage: number;
  x: number; // in grid tile units (center of tile = col + 0.5)
  y: number;
  facing: Facing;
  activity: AgentActivity;
  zone: OfficeZone;
  path: GridPoint[];
  animTime: number;
  stateTimer: number;
  loungeSpotIndex: number;
  handoffTargetId: AgentId | null;
  handoffReturnPending: boolean;
  bubbleText: string | null;
  bubbleTone: BubbleTone;
  bubbleTimer: number;
  carryingPacket: boolean;
  monitorFlash: number;
  hoverPulse: number;
}

export interface DeskStation {
  id: AgentId;
  stage: number;
  shortLabel: string;
  deskColStart: number;
  deskColEnd: number;
  deskRowStart: number;
  deskRowEnd: number;
  seat: GridPoint;
  handoffSpot: GridPoint;
}

export interface LoungeSpot {
  id: string;
  col: number;
  row: number;
  facing: Facing;
  kind: "coffee" | "sofa" | "rug";
}

export interface OfficeTelemetrySnapshot {
  agents: AgentLiveStatus[];
  usDeskScan: USDeskScanRow | null;
  cashRadarCandidates: USDeskCandidateRow[];
  openDeskPosition: USDeskPositionRow | null;
  macroRegime: MacroRegimeTelemetry | null;
  funnel: ScanFunnelTelemetry | null;
  latestRun: LatestRunTelemetry | null;
  memoryRows: AgentMemoryRow[];
  marketSession: UsMarketSessionInfo | null;
  livePricesBySymbol: Record<string, number>;
  modeOverride: OfficeModeOverride;
  isReplayMode: boolean;
  activeEvent: AgentTelemetryEvent | null;
  scanningKey: string | null;
  personas?: Partial<Record<AgentId, AgentPersonaRow>>;
  reflections?: AgentReflectionRow[];
  roundtableRows?: OfficeRoundtableRow[];
  haaSnapshot?: HaaSleeveSnapshotRow | null;
}

export interface OfficeDerivedContext {
  mode: OfficeMode;
  modeLabel: string;
  modeBadge: string;
  isCashLocked: boolean;
  spyClose: number | null;
  spyEma20: number | null;
  spyEma30: number | null;
  spyEma90: number | null;
  gate1Pass: boolean | null;
  gate2Pass: boolean | null;
  universeCount: number;
  eligibleCount: number;
  candidatesCount: number;
  radarPreviewCount: number;
  openSymbol: string | null;
  openPnlPct: number | null;
  statusBoardLine1: string;
  statusBoardLine2: string;
}

export interface OfficeAgentHudSummary {
  id: AgentId;
  zone: OfficeZone;
  activity: AgentActivity;
  bubbleText: string | null;
  mood?: AgentMood;
  goalLabel?: string;
}
