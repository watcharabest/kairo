"use client";

export function AmbientBackground() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 select-none overflow-hidden"
    >
      {/* Orb 1: Top-left Teal/Cyan aurora */}
      <div
        className="kairo-orb-1 absolute -top-[18%] -left-[12%] h-[58vh] w-[58vw] max-h-[680px] max-w-[680px] rounded-full blur-[120px]"
        style={{
          background:
            "radial-gradient(circle at center, rgba(20, 184, 166, 0.24) 0%, rgba(20, 184, 166, 0.08) 45%, transparent 72%)",
        }}
      />

      {/* Orb 2: Top-right / Mid-right Cobalt/Blue aurora */}
      <div
        className="kairo-orb-2 absolute top-[8%] -right-[14%] h-[62vh] w-[62vw] max-h-[720px] max-w-[720px] rounded-full blur-[130px]"
        style={{
          background:
            "radial-gradient(circle at center, rgba(59, 130, 246, 0.22) 0%, rgba(37, 99, 235, 0.08) 46%, transparent 72%)",
        }}
      />

      {/* Orb 3: Bottom-center Emerald/Indigo accent */}
      <div
        className="kairo-orb-3 absolute -bottom-[20%] left-1/2 h-[54vh] w-[68vw] max-h-[620px] max-w-[820px] -translate-x-1/2 rounded-full blur-[120px]"
        style={{
          background:
            "radial-gradient(circle at center, rgba(16, 185, 129, 0.16) 0%, rgba(79, 70, 229, 0.08) 48%, transparent 74%)",
        }}
      />

      {/* Center Command Deck Spotlight */}
      <div
        className="absolute inset-0"
        style={{
          background:
            "radial-gradient(ellipse 65% 45% at 50% 34%, rgba(56, 189, 248, 0.06) 0%, transparent 70%)",
        }}
      />

      {/* Subtle Horizon Scan Sheen */}
      <div
        className="kairo-horizon-scan absolute inset-x-0 h-[28vh] opacity-70"
        style={{
          background:
            "linear-gradient(180deg, transparent 0%, rgba(56, 189, 248, 0.04) 50%, transparent 100%)",
        }}
      />

      {/* Refined Radial-Masked Precision Grid */}
      <div
        className="absolute inset-0"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgba(148, 163, 184, 0.07) 1px, transparent 1px), linear-gradient(to bottom, rgba(148, 163, 184, 0.07) 1px, transparent 1px)",
          backgroundSize: "32px 32px",
          maskImage:
            "radial-gradient(ellipse 80% 70% at 50% 35%, black 30%, transparent 100%)",
          WebkitMaskImage:
            "radial-gradient(ellipse 80% 70% at 50% 35%, black 30%, transparent 100%)",
        }}
      />
    </div>
  );
}
