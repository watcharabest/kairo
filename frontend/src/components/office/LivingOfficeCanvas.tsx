"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTheme } from "@/components/theme";
import { OfficeEngine, deriveOfficeContext } from "@/components/office/officeEngine";
import { createSpriteSheetCache, type SpriteSheetCache } from "@/components/office/sprites";
import {
  LOGICAL_H,
  LOGICAL_W,
  type OfficeAgentHudSummary,
  type OfficeTelemetrySnapshot,
} from "@/components/office/types";
import type { AgentId } from "@/lib/types";

interface LivingOfficeCanvasProps {
  snapshot: OfficeTelemetrySnapshot;
  selectedAgentId: AgentId | null;
  handoffSignal?: number;
  onSelectAgent: (agentId: AgentId) => void;
  onHudUpdate?: (summaries: OfficeAgentHudSummary[]) => void;
}

export function LivingOfficeCanvas({
  snapshot,
  selectedAgentId,
  handoffSignal = 0,
  onSelectAgent,
  onHudUpdate,
}: LivingOfficeCanvasProps) {
  const { theme } = useTheme();
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<OfficeEngine | null>(null);
  const spritesRef = useRef<SpriteSheetCache | null>(null);
  const snapshotRef = useRef<OfficeTelemetrySnapshot>(snapshot);
  const themeRef = useRef(theme);
  const onHudUpdateRef = useRef(onHudUpdate);
  const handoffIdxRef = useRef(0);
  const lastHudPushRef = useRef(0);
  const [cursorPointer, setCursorPointer] = useState(false);

  snapshotRef.current = snapshot;
  themeRef.current = theme;
  onHudUpdateRef.current = onHudUpdate;

  // Trigger manual walk-over handoff when parent increments handoffSignal
  useEffect(() => {
    if (handoffSignal <= 0 || !engineRef.current) return;
    const ctx = deriveOfficeContext(snapshotRef.current);
    engineRef.current.triggerHandoff(handoffIdxRef.current, ctx, snapshotRef.current);
    handoffIdxRef.current = (handoffIdxRef.current + 1) % 8;
  }, [handoffSignal]);

  // Keep selected agent synced with engine
  useEffect(() => {
    engineRef.current?.setSelected(selectedAgentId);
  }, [selectedAgentId]);

  const toLogicalCoords = useCallback((clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: ((clientX - rect.left) / rect.width) * LOGICAL_W,
      y: ((clientY - rect.top) / rect.height) * LOGICAL_H,
    };
  }, []);

  const handlePointerMove = useCallback(
    (e: React.PointerEvent<HTMLCanvasElement>) => {
      const pt = toLogicalCoords(e.clientX, e.clientY);
      if (!pt || !engineRef.current) return;
      const hit = engineRef.current.hitTestAgent(pt.x, pt.y);
      engineRef.current.setHovered(hit);
      setCursorPointer(hit !== null);
    },
    [toLogicalCoords]
  );

  const handlePointerLeave = useCallback(() => {
    engineRef.current?.setHovered(null);
    setCursorPointer(false);
  }, []);

  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      const pt = toLogicalCoords(e.clientX, e.clientY);
      if (!pt || !engineRef.current) return;
      const hit = engineRef.current.hitTestAgent(pt.x, pt.y);
      if (hit) {
        onSelectAgent(hit);
      }
    },
    [toLogicalCoords, onSelectAgent]
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    if (!engineRef.current) {
      const initialCtx = deriveOfficeContext(snapshotRef.current);
      engineRef.current = new OfficeEngine(initialCtx.mode);
      engineRef.current.setSelected(selectedAgentId);
    }

    const resizeCanvas = () => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(LOGICAL_W * dpr);
      canvas.height = Math.round(LOGICAL_H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.imageSmoothingEnabled = false;
    };
    resizeCanvas();

    const drawSingleFrame = (dtSec: number) => {
      if (!engineRef.current || !spritesRef.current) return;
      const derived = engineRef.current.step(dtSec, snapshotRef.current);
      engineRef.current.render(ctx, themeRef.current, derived, spritesRef.current);
      const now = performance.now();
      if (onHudUpdateRef.current && now - lastHudPushRef.current > 450) {
        lastHudPushRef.current = now;
        onHudUpdateRef.current(engineRef.current.getHudSummaries());
      }
    };

    spritesRef.current = createSpriteSheetCache(() => {
      drawSingleFrame(0.016);
    });

    const motionMq = window.matchMedia("(prefers-reduced-motion: reduce)");
    let isVisible = document.visibilityState === "visible";
    let isInViewport = true;
    let rafId = 0;
    let lastMs = 0;

    const tick = (nowMs: number) => {
      if (!isVisible || !isInViewport || motionMq.matches) {
        rafId = 0;
        return;
      }
      const dtSec = lastMs > 0 ? Math.min(0.05, Math.max(0.001, (nowMs - lastMs) / 1000)) : 1 / 60;
      lastMs = nowMs;
      drawSingleFrame(dtSec);
      rafId = window.requestAnimationFrame(tick);
    };

    const syncLoop = () => {
      if (isVisible && isInViewport && !motionMq.matches) {
        if (!rafId) {
          lastMs = 0;
          rafId = window.requestAnimationFrame(tick);
        }
      } else if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
    };

    const onVisibility = () => {
      isVisible = document.visibilityState === "visible";
      syncLoop();
    };
    const onMotion = () => {
      syncLoop();
      drawSingleFrame(0.016);
    };

    let io: IntersectionObserver | null = null;
    if (containerRef.current && "IntersectionObserver" in window) {
      io = new IntersectionObserver(
        (entries) => {
          isInViewport = entries.some((entry) => entry.isIntersecting);
          syncLoop();
        },
        { threshold: 0.05 }
      );
      io.observe(containerRef.current);
    }

    document.addEventListener("visibilitychange", onVisibility);
    motionMq.addEventListener("change", onMotion);

    drawSingleFrame(0.016);
    syncLoop();

    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      motionMq.removeEventListener("change", onMotion);
      io?.disconnect();
      if (rafId) window.cancelAnimationFrame(rafId);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div
      ref={containerRef}
      className="relative w-full overflow-hidden rounded-xl border border-kairo-border bg-kairo-card"
    >
      <canvas
        ref={canvasRef}
        aria-label="Kairo Living 2D Pixel Office with Studio and Lounge zones"
        onPointerMove={handlePointerMove}
        onPointerLeave={handlePointerLeave}
        onClick={handleClick}
        className={`block aspect-[38/20] w-full select-none [image-rendering:pixelated] ${
          cursorPointer ? "cursor-pointer" : "cursor-default"
        }`}
      />
    </div>
  );
}
