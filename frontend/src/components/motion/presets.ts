import type { Transition, Variants } from "motion/react";

/**
 * Shared GPU-composited motion presets aligned with Kairo DESIGN.md.
 * Restricted strictly to transform and opacity properties for 60-120fps telemetry UI.
 */

export const TERMINAL_SPRING: Transition = {
  type: "spring",
  stiffness: 420,
  damping: 34,
  mass: 0.9,
};

export const SNAPPY_SPRING: Transition = {
  type: "spring",
  stiffness: 540,
  damping: 38,
  mass: 0.7,
};

export const STAGGER_CONTAINER: Variants = {
  hidden: {
    opacity: 0,
  },
  visible: {
    opacity: 1,
    transition: {
      staggerChildren: 0.04,
      delayChildren: 0.02,
    },
  },
};

export const STAGGER_ITEM: Variants = {
  hidden: {
    opacity: 0,
    y: 8,
  },
  visible: {
    opacity: 1,
    y: 0,
    transition: TERMINAL_SPRING,
  },
};
