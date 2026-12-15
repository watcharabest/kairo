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

export const MAX_PULSE_PARTICLES = 14;
export const STANDBY_HEARTBEAT_MS = 4500;

export interface WirePulseParticle {
  segmentIndex: number;
  progress: number;
  speed: number;
  color: string;
  size: number;
}

export function spawnWirePulse(
  pool: WirePulseParticle[],
  direction: LiveTickDirection,
  isStandby = false
): void {
  const color = isStandby
    ? "#38BDF8"
    : direction === "up"
      ? "#10B981"
      : direction === "down"
        ? "#F43F5E"
        : "#38BDF8";

  if (pool.length >= MAX_PULSE_PARTICLES) {
    pool.shift();
  }

  pool.push({
    segmentIndex: 0,
    progress: 0,
    speed: isStandby ? 0.018 : 0.028,
    color,
    size: 3,
  });
}

export function stepAndDrawWirePulses(
  ctx: CanvasRenderingContext2D,
  pool: WirePulseParticle[],
  segments: Array<Array<[number, number]>>,
  interpolatePolyline: (
    pts: Array<[number, number]>,
    t: number
  ) => [number, number],
  reducedMotion: boolean
): void {
  if (reducedMotion) {
    ctx.fillStyle = "#38BDF8";
    for (const seg of segments) {
      const [mx, my] = interpolatePolyline(seg, 0.5);
      ctx.fillRect(Math.round(mx) - 1, Math.round(my) - 1, 2, 2);
    }
    return;
  }

  for (let i = pool.length - 1; i >= 0; i -= 1) {
    const p = pool[i];
    const seg = segments[p.segmentIndex];
    if (!seg) {
      pool.splice(i, 1);
      continue;
    }

    // Long multi-turn conduits traverse slightly slower for uniform speed
    const segSpeed =
      p.segmentIndex === 3 || p.segmentIndex === 6 ? p.speed * 0.55 : p.speed;
    p.progress += segSpeed;

    if (p.progress >= 1) {
      p.segmentIndex += 1;
      p.progress = 0;
      if (p.segmentIndex >= segments.length) {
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

    ctx.fillStyle = p.color;
    ctx.fillRect(ix - 2, iy - 2, 4, 4);
    ctx.fillStyle = "#FAFAFA";
    ctx.fillRect(ix - 1, iy - 1, 2, 2);
  }
}
