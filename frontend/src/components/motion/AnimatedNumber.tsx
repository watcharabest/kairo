"use client";

import { type CSSProperties, useEffect, useRef, useState } from "react";
import NumberFlow, { type Format, type NumberFlowProps } from "@number-flow/react";

type FlashDirection = "up" | "down" | null;

export interface AnimatedNumberProps
  extends Omit<NumberFlowProps, "value" | "className" | "format" | "locales" | "prefix" | "suffix"> {
  value: number | null | undefined;
  format?: Format;
  locales?: Intl.LocalesArgument;
  prefix?: string;
  suffix?: string;
  flashOnChange?: boolean;
  fallback?: string;
  className?: string;
}

const FLASH_HOLD_MS = 180;

const FLASH_STYLES: Record<Exclude<FlashDirection, null>, CSSProperties> = {
  up: {
    color: "var(--kairo-positive, #10B981)",
    backgroundColor: "rgba(16, 185, 129, 0.16)",
  },
  down: {
    color: "var(--kairo-negative, #F43F5E)",
    backgroundColor: "rgba(244, 63, 94, 0.16)",
  },
};

function isFiniteNumber(value: number | null | undefined): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/**
 * Tabular-numeral animated readout backed by @number-flow/react.
 * Uses refs + post-hydration effects for optional terminal tick flashes without SSR mismatch.
 */
export function AnimatedNumber({
  value,
  format,
  locales = "en-US",
  prefix,
  suffix,
  flashOnChange = false,
  fallback = "--",
  className = "",
  style,
  ...rest
}: AnimatedNumberProps) {
  const prevValueRef = useRef<number | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [flashDirection, setFlashDirection] = useState<FlashDirection>(null);

  useEffect(() => {
    if (!isFiniteNumber(value)) {
      prevValueRef.current = null;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      setFlashDirection(null);
      return;
    }

    const previous = prevValueRef.current;
    if (flashOnChange && previous !== null && value !== previous) {
      const nextDirection: Exclude<FlashDirection, null> =
        value > previous ? "up" : "down";
      setFlashDirection(nextDirection);

      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
      }
      timerRef.current = setTimeout(() => {
        setFlashDirection(null);
        timerRef.current = null;
      }, FLASH_HOLD_MS);
    }

    prevValueRef.current = value;
  }, [value, flashOnChange]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };
  }, []);

  if (!isFiniteNumber(value)) {
    return (
      <span
        className={`inline-flex items-baseline font-mono tabular-nums ${className}`.trim()}
        style={style}
      >
        {fallback}
      </span>
    );
  }

  const transitionTiming =
    flashDirection !== null ? "duration-75" : "duration-500 ease-out";

  const mergedStyle: CSSProperties | undefined =
    flashDirection !== null
      ? { ...style, ...FLASH_STYLES[flashDirection] }
      : style;

  return (
    <span
      data-flash={flashDirection ?? undefined}
      className={`inline-flex items-baseline rounded-sm font-mono tabular-nums transition-colors motion-reduce:transition-none ${transitionTiming} ${className}`.trim()}
      style={mergedStyle}
    >
      <NumberFlow
        value={value}
        locales={locales}
        format={format}
        prefix={prefix}
        suffix={suffix}
        {...rest}
      />
    </span>
  );
}
