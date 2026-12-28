"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Building2, Crosshair, Layers, Moon, SlidersHorizontal, Sun } from "lucide-react";
import { motion } from "motion/react";
import { SNAPPY_SPRING, TactileButton } from "@/components/motion";
import { useTerminalAudio } from "@/components/audio";
import { useTheme } from "@/components/theme";
import { getSupabaseClient } from "@/lib/supabase";
import { APP_VERSION } from "@/lib/version";

type RealtimeBadgeState = "connected" | "connecting" | "unconfigured";

const NAV_ITEMS = [
  { href: "/desk", label: "Desk", icon: Crosshair },
  { href: "/monitor", label: "Monitor", icon: Activity },
  { href: "/office", label: "Office", icon: Building2 },
  { href: "/picks", label: "Picks", icon: Layers },
  { href: "/settings", label: "Settings", icon: SlidersHorizontal },
] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [rtState, setRtState] = useState<RealtimeBadgeState>("connecting");
  const { enabled: audioEnabled, toggle: toggleAudio } = useTerminalAudio();
  const { theme, toggleTheme } = useTheme();
  const isLight = theme === "light";

  useEffect(() => {
    const supabase = getSupabaseClient();
    if (!supabase) {
      setRtState("unconfigured");
      return;
    }

    const channel = supabase
      .channel("kairo-shell-heartbeat")
      .subscribe((status) => {
        if (status === "SUBSCRIBED") {
          setRtState("connected");
        } else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") {
          setRtState("unconfigured");
        }
      });

    return () => {
      void supabase.removeChannel(channel);
    };
  }, []);

  const badgeMeta =
    rtState === "connected"
      ? { dot: "bg-kairo-positive", text: "Realtime" }
      : rtState === "connecting"
        ? { dot: "bg-kairo-caution", text: "Syncing" }
        : { dot: "bg-kairo-ink-muted", text: "Standby" };

  return (
    <div className="relative z-10 flex min-h-screen flex-col bg-transparent">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:border focus:border-kairo-gold focus:bg-kairo-card focus:px-3 focus:py-2 focus:font-mono focus:text-xs focus:text-kairo-ink focus:outline-none"
      >
        Skip to main content
      </a>

      <header
        className="sticky top-0 z-30 border-b border-kairo-border backdrop-blur-md"
        style={{ backgroundColor: "var(--kairo-header)" }}
      >
        <div className="mx-auto flex max-w-[1560px] items-center justify-between gap-2 px-4 py-3 sm:gap-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-6 lg:gap-8">
            <Link
              href="/desk"
              className="flex min-w-0 items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold"
            >
              <motion.span
                whileTap={{ scale: 0.96 }}
                transition={SNAPPY_SPRING}
                className="flex h-7 w-7 shrink-0 items-center justify-center overflow-hidden rounded-md border border-kairo-gold-border bg-kairo-card"
                style={{ borderColor: "var(--kairo-gold-border)" }}
              >
                <Image
                  src="/kairo-logo.jpg"
                  alt="Kairo"
                  width={28}
                  height={28}
                  priority
                  className="h-full w-full object-cover"
                />
              </motion.span>
              <div className="min-w-0 leading-tight">
                <div className="flex items-center gap-1.5">
                  <span
                    translate="no"
                    className="font-mono text-sm font-semibold tracking-[0.16em] text-kairo-ink"
                  >
                    KAIRO
                  </span>
                  <span
                    translate="no"
                    className="kairo-gold-pill rounded border px-1.5 py-0.5 font-mono text-[9px] font-semibold"
                  >
                    {APP_VERSION}
                  </span>
                </div>
                <span className="hidden text-[10px] text-kairo-ink-muted sm:block">
                  Private Conviction Desk
                </span>
              </div>
            </Link>

            <nav
              aria-label="Primary navigation"
              className="hidden items-center gap-1 sm:flex"
            >
              {NAV_ITEMS.map((item) => {
                const active = pathname === item.href;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    aria-current={active ? "page" : undefined}
                    className={`relative inline-flex items-center rounded-md px-3 py-1.5 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold ${
                      active
                        ? "text-kairo-ink"
                        : "text-kairo-ink-secondary hover:bg-kairo-elevated/70 hover:text-kairo-ink"
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="nav-active-pill-desktop"
                        transition={SNAPPY_SPRING}
                        className="absolute inset-0 rounded-md border bg-kairo-elevated"
                        style={{ borderColor: "var(--kairo-gold-border)" }}
                        aria-hidden="true"
                      />
                    )}
                    <motion.span
                      whileTap={{ scale: 0.97 }}
                      transition={SNAPPY_SPRING}
                      className="relative z-10 inline-flex items-center gap-1.5"
                    >
                      {active && (
                        <span
                          aria-hidden="true"
                          className="h-1.5 w-1.5 rounded-full bg-kairo-gold"
                        />
                      )}
                      {item.label}
                    </motion.span>
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <TactileButton
              aria-label={isLight ? "Switch to Obsidian dark theme" : "Switch to Ivory Gold light theme"}
              aria-pressed={isLight}
              onClick={toggleTheme}
              title={isLight ? "Obsidian Dark" : "Ivory & Champagne Gold"}
              className="inline-flex min-h-[40px] min-w-[40px] items-center justify-center gap-1.5 rounded-full border border-kairo-border bg-kairo-card px-2.5 font-mono text-[10px] font-medium uppercase tracking-wider text-kairo-ink-secondary transition-[color,border-color,background-color,transform] duration-150 hover:border-kairo-gold hover:text-kairo-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:h-7 sm:min-h-0 sm:min-w-0"
            >
              {isLight ? (
                <Moon className="h-3.5 w-3.5 shrink-0 text-kairo-gold" aria-hidden="true" />
              ) : (
                <Sun className="h-3.5 w-3.5 shrink-0 text-kairo-gold" aria-hidden="true" />
              )}
              <span className="hidden md:inline">{isLight ? "Ivory" : "Obsidian"}</span>
            </TactileButton>

            <TactileButton
              aria-label="Toggle terminal audio"
              aria-pressed={audioEnabled}
              onClick={toggleAudio}
              title={audioEnabled ? "Mute terminal audio" : "Enable terminal audio"}
              className={`inline-flex min-h-[40px] min-w-[40px] items-center justify-center gap-1.5 rounded-full border px-2.5 font-mono text-[10px] font-medium uppercase tracking-wider transition-[color,border-color,background-color,transform] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-kairo-gold sm:h-7 sm:min-h-0 sm:min-w-0 ${
                audioEnabled
                  ? "kairo-tone-positive"
                  : "border-kairo-border bg-kairo-card text-kairo-ink-secondary hover:border-kairo-border-strong hover:text-kairo-ink"
              }`}
            >
              {audioEnabled ? (
                <svg
                  className="h-3.5 w-3.5 shrink-0"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                  <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                </svg>
              ) : (
                <svg
                  className="h-3.5 w-3.5 shrink-0"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <line x1="23" y1="9" x2="17" y2="15" />
                  <line x1="17" y1="9" x2="23" y2="15" />
                </svg>
              )}
              <span className="hidden lg:inline">SFX</span>
            </TactileButton>

            <div className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-kairo-border bg-kairo-card px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-kairo-ink-secondary">
              <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${badgeMeta.dot}`} />
              <span>{badgeMeta.text}</span>
            </div>
          </div>
        </div>
      </header>

      <main
        id="main-content"
        className="mx-auto w-full max-w-[1560px] flex-1 px-4 pt-5 pb-24 sm:px-6 sm:pb-12"
      >
        {children}
      </main>

      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-kairo-border pb-[env(safe-area-inset-bottom)] backdrop-blur-md sm:hidden"
        style={{ backgroundColor: "var(--kairo-header)" }}
      >
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.href;
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={`relative flex min-h-[56px] flex-col items-center justify-center gap-1 py-2 text-[10px] font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-kairo-gold ${
                active
                  ? "text-kairo-ink"
                  : "text-kairo-ink-secondary hover:text-kairo-ink"
              }`}
            >
              {active && (
                <motion.span
                  layoutId="nav-active-indicator-mobile"
                  transition={SNAPPY_SPRING}
                  className="absolute inset-x-3 top-0 h-0.5 rounded-full bg-kairo-gold"
                  aria-hidden="true"
                />
              )}
              <motion.span
                whileTap={{ scale: 0.96 }}
                transition={SNAPPY_SPRING}
                className="relative z-10 flex flex-col items-center justify-center gap-1"
              >
                <Icon
                  className={`h-4 w-4 ${active ? "text-kairo-gold" : ""}`}
                  strokeWidth={1.75}
                  aria-hidden="true"
                />
                <span>{item.label}</span>
              </motion.span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
