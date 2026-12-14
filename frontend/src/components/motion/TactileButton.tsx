"use client";

import { motion, type HTMLMotionProps } from "motion/react";
import { useTerminalAudio } from "@/components/audio";
import { SNAPPY_SPRING } from "./presets";

export type TactileButtonProps = HTMLMotionProps<"button"> & {
  sound?: "click" | "none";
};

/**
 * Tactile GPU-composited button primitive using Kairo's snappy spring physics.
 */
export function TactileButton({
  type = "button",
  disabled,
  className,
  whileTap,
  transition,
  sound = "none",
  onClick,
  children,
  ...rest
}: TactileButtonProps) {
  const { playClick } = useTerminalAudio();

  return (
    <motion.button
      type={type}
      disabled={disabled}
      whileTap={disabled ? undefined : (whileTap ?? { scale: 0.97 })}
      transition={transition ?? SNAPPY_SPRING}
      className={className}
      onClick={(e) => {
        if (!disabled && sound === "click") {
          playClick();
        }
        onClick?.(e);
      }}
      {...rest}
    >
      {children}
    </motion.button>
  );
}
