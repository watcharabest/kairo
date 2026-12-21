import type { LiveTickDirection } from "@/lib/liveTickBus";

export const INTAKE_SEGMENT: Array<[number, number]> = [
  [16, 114],
  [48, 114],
];

// Conduit segments connecting the 8 (6+2) stations in pipeline order
export const CONDUIT_SEGMENTS: Array<Array<[number, number]>> = [
  [
    [196, 114],
    [256, 114],
  ],
  [
    [404, 114],
    [464, 114],
  ],
  [
    [612, 114],
    [630, 114],
    [630, 187],
    [32, 187],
    [32, 260],
    [48, 260],
  ],
  [
    [196, 260],
    [256, 260],
  ],
  [
    [404, 260],
    [464, 260],
  ],
  [
    [612, 260],
    [644, 260],
    [644, 114],
    [690, 114],
  ],
  [
    [810, 172],
    [810, 196],
  ],
];

export const ALL_WIRE_SEGMENTS: Array<Array<[number, number]>> = [
  INTAKE_SEGMENT,
  ...CONDUIT_SEGMENTS,
];

export const MAX_PULSE_PARTICLES = 28;
export const STANDBY_HEARTBEAT_MS = 3800;

export interface WirePulseParticle {
  segmentIndex: number;
  progress: number;
  speed: number;
  color: string;
  size: number;
  maxSegment: number;
  isShadow?: boolean;
  blockedFlash?: number;
}

export interface StepWirePulsesOptions {
  dtSec: number;
  reducedMotion: boolean;
  packetCoreColor?: string;
  isMacroCashLocked?: boolean;
  blockedColor?: string;
  idleDotColor?: string;
  onStationHit?: (stationIndex: number) => void;
}

export function spawnWirePulse(
  pool: WirePulseParticle[],
  direction: LiveTickDirection,
  isStandby = false,
  opts?: {
    colorOverride?: string;
    segmentIndex?: number;
    maxSegment?: number;
    speedScale?: number;
    isShadow?: boolean;
  }
): void {
  const color =
    opts?.colorOverride ??
    (isStandby
      ? "#38BDF8"
      : direction === "up"
        ? "#10B981"
        : direction === "down"
          ? "#F43F5E"
          : "#38BDF8");

  if (pool.length >= MAX_PULSE_PARTICLES) {
    pool.shift();
  }

  const baseSpeed = isStandby ? 0.85 : 1.35;
  const speed = baseSpeed * (opts?.speedScale ?? 1);

  pool.push({
    segmentIndex: opts?.segmentIndex ?? 0,
    progress: 0,
    speed,
    color,
    size: opts?.isShadow ? 2 : 3,
    maxSegment: opts?.maxSegment ?? ALL_WIRE_SEGMENTS.length - 1,
    isShadow: opts?.isShadow,
  });
}

export function spawnFunnelCascadePulses(
  pool: WirePulseParticle[],
  segmentDensities: readonly number[],
  colors: { primary: string; shadow: string; caution: string },
  isMacroCashLocked: boolean
): void {
  for (let segIdx = 0; segIdx < ALL_WIRE_SEGMENTS.length; segIdx += 1) {
    const density = Math.max(1, Math.min(3, Math.ceil((segmentDensities[segIdx] ?? 1) / 2)));
    for (let k = 0; k < density; k += 1) {
      const blocked = isMacroCashLocked && segIdx === 2 && k === 0;
      const isShadow = isMacroCashLocked && segIdx >= 2 && !blocked;
      spawnWirePulse(pool, "flat", false, {
        segmentIndex: segIdx,
        maxSegment: segIdx,
        colorOverride: blocked ? colors.caution : isShadow ? colors.shadow : colors.primary,
        speedScale: 0.72 + k * 0.18,
        isShadow,
      });
    }
  }
}

export function stepAndDrawWirePulses(
  ctx: CanvasRenderingContext2D,
  pool: WirePulseParticle[],
  segments: Array<Array<[number, number]>>,
  interpolatePolyline: (
    pts: Array<[number, number]>,
    t: number
  ) => [number, number],
  optionsOrReduced: StepWirePulsesOptions | boolean
): void {
  const opts: StepWirePulsesOptions =
    typeof optionsOrReduced === "boolean"
      ? { dtSec: 1 / 60, reducedMotion: optionsOrReduced }
      : optionsOrReduced;

  const {
    dtSec,
    reducedMotion,
    packetCoreColor = "#FAFAFA",
    isMacroCashLocked = false,
    blockedColor = "#F59E0B",
    idleDotColor = "#38BDF8",
    onStationHit,
  } = opts;

  if (reducedMotion) {
    ctx.fillStyle = idleDotColor;
    for (const seg of segments) {
      const [mx, my] = interpolatePolyline(seg, 0.5);
      ctx.fillRect(Math.round(mx) - 1, Math.round(my) - 1, 2, 2);
    }
    return;
  }

  const clampedDt = Math.max(0.001, Math.min(0.05, dtSec));

  for (let i = pool.length - 1; i >= 0; i -= 1) {
    const p = pool[i];
    if (p.blockedFlash !== undefined && p.blockedFlash > 0) {
      p.blockedFlash -= clampedDt;
      const seg = segments[2];
      if (seg && p.blockedFlash > 0) {
        const [bx, by] = interpolatePolyline(seg, 0.45);
        const alpha = Math.max(0, p.blockedFlash / 0.35);
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.fillStyle = blockedColor;
        ctx.fillRect(Math.round(bx) - 4, Math.round(by) - 4, 8, 8);
        ctx.restore();
      } else {
        pool.splice(i, 1);
      }
      continue;
    }

    const seg = segments[p.segmentIndex];
    if (!seg) {
      pool.splice(i, 1);
      continue;
    }

    // Long multi-turn conduits traverse slightly slower for uniform visual speed
    const segFactor =
      p.segmentIndex === 3 || p.segmentIndex === 6 ? 0.52 : 1.0;
    p.progress += p.speed * segFactor * clampedDt;

    // Macro Gate 2 barrier deflection on conduit 02 -> 03 (segmentIndex 2)
    if (
      isMacroCashLocked &&
      !p.isShadow &&
      p.segmentIndex === 2 &&
      p.progress >= 0.45
    ) {
      p.blockedFlash = 0.35;
      continue;
    }

    if (p.progress >= 1) {
      if (onStationHit) {
        // segmentIndex 0 feeds station 0, segmentIndex 1 feeds station 1, etc.
        onStationHit(p.segmentIndex);
      }
      p.segmentIndex += 1;
      p.progress = 0;
      if (p.segmentIndex > p.maxSegment || p.segmentIndex >= segments.length) {
        pool.splice(i, 1);
        continue;
      }
    }

    const activeSeg = segments[p.segmentIndex];
    if (!activeSeg) {
      pool.splice(i, 1);
      continue;
    }

    const [px, py] = interpolatePolyline(activeSeg, p.progress);
    const ix = Math.round(px);
    const iy = Math.round(py);

    ctx.save();
    if (p.isShadow) {
      ctx.globalAlpha = 0.5;
    }
    const r = p.size;
    ctx.fillStyle = p.color;
    ctx.fillRect(ix - r, iy - r, r * 2, r * 2);
    ctx.fillStyle = packetCoreColor;
    ctx.fillRect(ix - 1, iy - 1, 2, 2);
    ctx.restore();
  }
}
