"use client";

import type { ReactNode } from "react";
import { MotionConfig } from "motion/react";
import { TERMINAL_SPRING } from "./presets";

interface MotionProviderProps {
  children: ReactNode;
}

/**
 * Client-side MotionConfig boundary for the root App Router layout.
 * Respects OS prefers-reduced-motion globally while keeping RootLayout a Server Component.
 */
export function MotionProvider({ children }: MotionProviderProps) {
  return (
    <MotionConfig reducedMotion="user" transition={TERMINAL_SPRING}>
      {children}
    </MotionConfig>
  );
}
