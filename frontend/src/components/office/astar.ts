import { GRID_COLS, GRID_ROWS, type GridPoint } from "@/components/office/types";

function keyOf(col: number, row: number): string {
  return `${col},${row}`;
}

export function isInBounds(col: number, row: number): boolean {
  return col >= 0 && col < GRID_COLS && row >= 0 && row < GRID_ROWS;
}

const CARDINAL_DIRS: readonly GridPoint[] = [
  { col: 0, row: -1 },
  { col: 1, row: 0 },
  { col: 0, row: 1 },
  { col: -1, row: 0 },
];

export function findNearestWalkable(
  walkable: boolean[][],
  target: GridPoint,
  blocked?: Set<string>
): GridPoint {
  const startCol = Math.max(0, Math.min(GRID_COLS - 1, Math.round(target.col)));
  const startRow = Math.max(0, Math.min(GRID_ROWS - 1, Math.round(target.row)));

  if (
    walkable[startRow]?.[startCol] &&
    (!blocked || !blocked.has(keyOf(startCol, startRow)))
  ) {
    return { col: startCol, row: startRow };
  }

  const visited = new Set<string>([keyOf(startCol, startRow)]);
  const queue: GridPoint[] = [{ col: startCol, row: startRow }];

  while (queue.length > 0) {
    const cur = queue.shift()!;
    for (const d of CARDINAL_DIRS) {
      const nc = cur.col + d.col;
      const nr = cur.row + d.row;
      if (!isInBounds(nc, nr)) continue;
      const k = keyOf(nc, nr);
      if (visited.has(k)) continue;
      visited.add(k);
      if (walkable[nr]?.[nc] && (!blocked || !blocked.has(k))) {
        return { col: nc, row: nr };
      }
      queue.push({ col: nc, row: nr });
    }
  }

  return { col: startCol, row: startRow };
}

interface AStarNode {
  col: number;
  row: number;
  g: number;
  f: number;
}

/**
 * Pure 4-directional grid A* pathfinder with Manhattan heuristic and
 * deterministic tie-breaking. Returns an array of tiles excluding `start`
 * and including `goal`.
 */
export function findGridPath(
  walkable: boolean[][],
  startRaw: GridPoint,
  goalRaw: GridPoint,
  blocked?: Set<string>,
  maxIterations = 1200
): GridPoint[] {
  const start = findNearestWalkable(walkable, startRaw);
  const goal = findNearestWalkable(walkable, goalRaw, blocked);

  if (start.col === goal.col && start.row === goal.row) {
    return [];
  }

  const startKey = keyOf(start.col, start.row);
  const goalKey = keyOf(goal.col, goal.row);

  const open: AStarNode[] = [
    {
      col: start.col,
      row: start.row,
      g: 0,
      f: Math.abs(goal.col - start.col) + Math.abs(goal.row - start.row),
    },
  ];
  const openKeys = new Set<string>([startKey]);
  const closed = new Set<string>();
  const cameFrom = new Map<string, GridPoint>();
  const gScore = new Map<string, number>([[startKey, 0]]);

  let iterations = 0;

  while (open.length > 0 && iterations < maxIterations) {
    iterations += 1;

    // Pick lowest f, tie-breaking by lowest h (f - g), then row, then col
    let bestIdx = 0;
    for (let i = 1; i < open.length; i += 1) {
      const a = open[i];
      const b = open[bestIdx];
      const ah = a.f - a.g;
      const bh = b.f - b.g;
      if (
        a.f < b.f ||
        (a.f === b.f &&
          (ah < bh ||
            (ah === bh && (a.row < b.row || (a.row === b.row && a.col < b.col)))))
      ) {
        bestIdx = i;
      }
    }

    const current = open.splice(bestIdx, 1)[0];
    const currentKey = keyOf(current.col, current.row);
    openKeys.delete(currentKey);

    if (currentKey === goalKey) {
      const path: GridPoint[] = [];
      let traceKey = currentKey;
      let tracePoint: GridPoint = { col: current.col, row: current.row };
      while (traceKey !== startKey) {
        path.push(tracePoint);
        const parent = cameFrom.get(traceKey);
        if (!parent) break;
        tracePoint = parent;
        traceKey = keyOf(parent.col, parent.row);
      }
      path.reverse();
      return path;
    }

    closed.add(currentKey);

    for (const d of CARDINAL_DIRS) {
      const nc = current.col + d.col;
      const nr = current.row + d.row;
      if (!isInBounds(nc, nr)) continue;

      const nk = keyOf(nc, nr);
      if (closed.has(nk)) continue;
      if (!walkable[nr]?.[nc]) continue;
      if (blocked && nk !== goalKey && blocked.has(nk)) continue;

      const tentativeG = current.g + 1;
      const prevG = gScore.get(nk);
      if (prevG === undefined || tentativeG < prevG) {
        cameFrom.set(nk, { col: current.col, row: current.row });
        gScore.set(nk, tentativeG);
        const h = Math.abs(goal.col - nc) + Math.abs(goal.row - nr);
        const f = tentativeG + h;
        if (!openKeys.has(nk)) {
          open.push({ col: nc, row: nr, g: tentativeG, f });
          openKeys.add(nk);
        } else {
          const existing = open.find((n) => n.col === nc && n.row === nr);
          if (existing) {
            existing.g = tentativeG;
            existing.f = f;
          }
        }
      }
    }
  }

  // Fallback without dynamic blocked set if blocked cells sealed a corridor
  if (blocked && blocked.size > 0) {
    return findGridPath(walkable, startRaw, goalRaw, undefined, maxIterations);
  }

  return [];
}
