"use client";

export function AmbientBackground() {
  return (
    <div
      aria-hidden="true"
      className="bg-kairo-canvas pointer-events-none fixed inset-0 z-0 select-none overflow-hidden"
    >
      {/* Subtle top champagne light wash */}
      <div
        className="absolute inset-0"
        style={{
          backgroundImage: "var(--kairo-sheen)",
        }}
      />
      {/* Subtle 32px Precision Hairline Grid (DESIGN.md) */}
      <div
        className="absolute inset-0"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--kairo-grid-line) 1px, transparent 1px), linear-gradient(to bottom, var(--kairo-grid-line) 1px, transparent 1px)",
          backgroundSize: "32px 32px",
          maskImage:
            "radial-gradient(ellipse 85% 75% at 50% 30%, black 35%, transparent 100%)",
          WebkitMaskImage:
            "radial-gradient(ellipse 85% 75% at 50% 30%, black 35%, transparent 100%)",
        }}
      />
    </div>
  );
}
