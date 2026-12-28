import {
  DOORWAY_ROWS,
  GRID_COLS,
  GRID_ROWS,
  STUDIO_SPLIT_COL,
  type DeskStation,
  type LoungeSpot,
  type OfficeZone,
} from "@/components/office/types";
import type { AgentId } from "@/lib/types";

export const DESK_STATIONS: readonly DeskStation[] = [
  // Row 1 (cols 3..20, desks rows 5..6, seat row 7, handoff row 8)
  {
    id: "scout",
    stage: 1,
    shortLabel: "01 SCOUT",
    deskColStart: 3,
    deskColEnd: 5,
    deskRowStart: 5,
    deskRowEnd: 6,
    seat: { col: 4, row: 7 },
    handoffSpot: { col: 4, row: 8 },
  },
  {
    id: "gatekeeper",
    stage: 2,
    shortLabel: "02 GATEKEEPER",
    deskColStart: 8,
    deskColEnd: 10,
    deskRowStart: 5,
    deskRowEnd: 6,
    seat: { col: 9, row: 7 },
    handoffSpot: { col: 9, row: 8 },
  },
  {
    id: "strategist",
    stage: 3,
    shortLabel: "03 STRATEGIST",
    deskColStart: 13,
    deskColEnd: 15,
    deskRowStart: 5,
    deskRowEnd: 6,
    seat: { col: 14, row: 7 },
    handoffSpot: { col: 14, row: 8 },
  },
  {
    id: "gap_sentinel",
    stage: 4,
    shortLabel: "04 GAP SENTINEL",
    deskColStart: 18,
    deskColEnd: 20,
    deskRowStart: 5,
    deskRowEnd: 6,
    seat: { col: 19, row: 7 },
    handoffSpot: { col: 19, row: 8 },
  },
  // Row 2 (cols 3..20, desks rows 13..14, seat row 15, handoff row 16)
  {
    id: "ml_oracle",
    stage: 5,
    shortLabel: "05 ML ORACLE",
    deskColStart: 3,
    deskColEnd: 5,
    deskRowStart: 13,
    deskRowEnd: 14,
    seat: { col: 4, row: 15 },
    handoffSpot: { col: 4, row: 16 },
  },
  {
    id: "catalyst",
    stage: 6,
    shortLabel: "06 CATALYST",
    deskColStart: 8,
    deskColEnd: 10,
    deskRowStart: 13,
    deskRowEnd: 14,
    seat: { col: 9, row: 15 },
    handoffSpot: { col: 9, row: 16 },
  },
  {
    id: "investment_committee",
    stage: 7,
    shortLabel: "07 COMMITTEE",
    deskColStart: 13,
    deskColEnd: 15,
    deskRowStart: 13,
    deskRowEnd: 14,
    seat: { col: 14, row: 15 },
    handoffSpot: { col: 14, row: 16 },
  },
  {
    id: "risk_coach",
    stage: 8,
    shortLabel: "08 RISK & COACH",
    deskColStart: 18,
    deskColEnd: 20,
    deskRowStart: 13,
    deskRowEnd: 14,
    seat: { col: 19, row: 15 },
    handoffSpot: { col: 19, row: 16 },
  },
] as const;

export const DESK_BY_ID: Readonly<Record<AgentId, DeskStation>> = DESK_STATIONS.reduce(
  (acc, desk) => {
    acc[desk.id] = desk;
    return acc;
  },
  {} as Record<AgentId, DeskStation>
);

export const STATUS_BOARD_RECT = {
  colStart: 4,
  colEnd: 15,
  rowStart: 1,
  rowEnd: 2,
} as const;

export const SERVER_RACK_RECT = {
  colStart: 17,
  colEnd: 21,
  rowStart: 1,
  rowEnd: 2,
} as const;

export const COFFEE_BAR_RECT = {
  colStart: 26,
  colEnd: 34,
  rowStart: 2,
  rowEnd: 3,
} as const;

export const LOUNGE_RUG_RECT = {
  colStart: 26,
  colEnd: 35,
  rowStart: 7,
  rowEnd: 14,
} as const;

export const SOFA_TOP_RECT = {
  colStart: 27,
  colEnd: 33,
  rowStart: 8,
  rowEnd: 9,
} as const;

export const COFFEE_TABLE_RECT = {
  colStart: 28,
  colEnd: 32,
  rowStart: 11,
  rowEnd: 11,
} as const;

export const SOFA_BOTTOM_RECT = {
  colStart: 27,
  colEnd: 33,
  rowStart: 13,
  rowEnd: 13,
} as const;

export const PLANT_TILES: readonly { col: number; row: number }[] = [
  { col: 1, row: 1 },
  { col: 1, row: 18 },
  { col: 22, row: 18 },
  { col: 25, row: 2 },
  { col: 35, row: 2 },
  { col: 25, row: 17 },
  { col: 35, row: 17 },
];

export const LOUNGE_SPOTS: readonly LoungeSpot[] = [
  { id: "coffee-1", col: 27, row: 4, facing: "up", kind: "coffee" },
  { id: "coffee-2", col: 30, row: 4, facing: "up", kind: "coffee" },
  { id: "coffee-3", col: 33, row: 4, facing: "up", kind: "coffee" },
  { id: "sofa-n1", col: 27, row: 10, facing: "down", kind: "sofa" },
  { id: "sofa-n2", col: 30, row: 10, facing: "down", kind: "sofa" },
  { id: "sofa-n3", col: 33, row: 10, facing: "down", kind: "sofa" },
  { id: "sofa-s1", col: 28, row: 12, facing: "up", kind: "sofa" },
  { id: "sofa-s2", col: 32, row: 12, facing: "up", kind: "sofa" },
  { id: "rug-w", col: 26, row: 11, facing: "right", kind: "rug" },
  { id: "rug-e", col: 34, row: 11, facing: "left", kind: "rug" },
  { id: "lounge-c", col: 29, row: 6, facing: "down", kind: "rug" },
  { id: "lounge-e2", col: 33, row: 6, facing: "left", kind: "rug" },
] as const;

export const MARKET_BOARD_SPOTS: readonly LoungeSpot[] = [
  { id: "board-1", col: 6, row: 3, facing: "up", kind: "rug" },
  { id: "board-2", col: 10, row: 3, facing: "up", kind: "rug" },
  { id: "board-3", col: 14, row: 3, facing: "up", kind: "rug" },
] as const;

export const STUDIO_WANDER_SPOTS: readonly LoungeSpot[] = [
  { id: "studio-w1", col: 6, row: 10, facing: "right", kind: "rug" },
  { id: "studio-w2", col: 11, row: 10, facing: "down", kind: "rug" },
  { id: "studio-w3", col: 16, row: 10, facing: "left", kind: "rug" },
  { id: "studio-w4", col: 21, row: 10, facing: "left", kind: "rug" },
] as const;

export function getZoneForCol(col: number): OfficeZone {
  return col >= STUDIO_SPLIT_COL ? "LOUNGE" : "STUDIO";
}

function fillRect(
  grid: boolean[][],
  colStart: number,
  colEnd: number,
  rowStart: number,
  rowEnd: number,
  value: boolean
) {
  for (let r = rowStart; r <= rowEnd; r += 1) {
    if (r < 0 || r >= GRID_ROWS) continue;
    for (let c = colStart; c <= colEnd; c += 1) {
      if (c < 0 || c >= GRID_COLS) continue;
      grid[r][c] = value;
    }
  }
}

export function buildWalkableGrid(): boolean[][] {
  const grid: boolean[][] = Array.from({ length: GRID_ROWS }, () =>
    Array.from({ length: GRID_COLS }, () => true)
  );

  // Outer perimeter walls
  fillRect(grid, 0, GRID_COLS - 1, 0, 0, false);
  fillRect(grid, 0, GRID_COLS - 1, GRID_ROWS - 1, GRID_ROWS - 1, false);
  fillRect(grid, 0, 0, 0, GRID_ROWS - 1, false);
  fillRect(grid, GRID_COLS - 1, GRID_COLS - 1, 0, GRID_ROWS - 1, false);

  // North decorative wall row (row 1) stays blocked except walking space
  fillRect(grid, 1, GRID_COLS - 2, 1, 1, false);

  // Glass partition separating Studio and Lounge with doorway at rows 8..11
  for (let r = 1; r < GRID_ROWS - 1; r += 1) {
    if (r < DOORWAY_ROWS.min || r > DOORWAY_ROWS.max) {
      grid[r][STUDIO_SPLIT_COL] = false;
    }
  }

  // Server rack bank
  fillRect(
    grid,
    SERVER_RACK_RECT.colStart,
    SERVER_RACK_RECT.colEnd,
    SERVER_RACK_RECT.rowStart,
    SERVER_RACK_RECT.rowEnd,
    false
  );

  // 8 assigned desks
  for (const desk of DESK_STATIONS) {
    fillRect(
      grid,
      desk.deskColStart,
      desk.deskColEnd,
      desk.deskRowStart,
      desk.deskRowEnd,
      false
    );
  }

  // Lounge coffee bar, twin sofas, coffee table
  fillRect(
    grid,
    COFFEE_BAR_RECT.colStart,
    COFFEE_BAR_RECT.colEnd,
    COFFEE_BAR_RECT.rowStart,
    COFFEE_BAR_RECT.rowEnd,
    false
  );
  fillRect(
    grid,
    SOFA_TOP_RECT.colStart,
    SOFA_TOP_RECT.colEnd,
    SOFA_TOP_RECT.rowStart,
    SOFA_TOP_RECT.rowEnd,
    false
  );
  fillRect(
    grid,
    COFFEE_TABLE_RECT.colStart,
    COFFEE_TABLE_RECT.colEnd,
    COFFEE_TABLE_RECT.rowStart,
    COFFEE_TABLE_RECT.rowEnd,
    false
  );
  fillRect(
    grid,
    SOFA_BOTTOM_RECT.colStart,
    SOFA_BOTTOM_RECT.colEnd,
    SOFA_BOTTOM_RECT.rowStart,
    SOFA_BOTTOM_RECT.rowEnd,
    false
  );

  // Potted plants
  for (const plant of PLANT_TILES) {
    if (plant.row >= 0 && plant.row < GRID_ROWS && plant.col >= 0 && plant.col < GRID_COLS) {
      grid[plant.row][plant.col] = false;
    }
  }

  return grid;
}

export const OFFICE_WALKABLE_GRID: boolean[][] = buildWalkableGrid();
