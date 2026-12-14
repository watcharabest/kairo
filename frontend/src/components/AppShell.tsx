"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Layers, SlidersHorizontal } from "lucide-react";
import { getSupabaseClient } from "@/lib/supabase";

type RealtimeBadgeState = "connected" | "connecting" | "unconfigured";

const NAV_ITEMS = [
  { href: "/monitor", label: "Monitor", icon: Activity },
  { href: "/picks", label: "Picks", icon: Layers },
  { href: "/settings", label: "Settings", icon: SlidersHorizontal },
] as const;

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [rtState, setRtState] = useState<RealtimeBadgeState>("connecting");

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
      ? { dot: "bg-[#10B981]", text: "Realtime Live" }
      : rtState === "connecting"
        ? { dot: "bg-[#F59E0B]", text: "Connecting" }
        : { dot: "bg-zinc-600", text: "Standby" };

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 border-b border-[#27272A] bg-[#09090B]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-7">
            <Link href="/monitor" className="flex min-w-0 items-center gap-2.5">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-[#27272A] bg-[#111114] font-mono text-xs font-semibold text-[#FAFAFA]">
                K
              </span>
              <div className="min-w-0 leading-tight">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-sm font-semibold tracking-[0.16em] text-[#FAFAFA]">
                    KAIRO
                  </span>
                  <span className="rounded border border-[#27272A] bg-[#18181B] px-1.5 py-0.5 font-mono text-[9px] font-medium text-[#71717A]">
                    v0.3.0
                  </span>
                </div>
                <span className="hidden text-[10px] text-[#71717A] sm:block">
                  24/7 Autonomous Quantitative Operations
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
                    className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors duration-150 ${
                      active
                        ? "bg-[#18181B] text-[#FAFAFA]"
                        : "text-[#A1A1AA] hover:bg-[#111114] hover:text-[#FAFAFA]"
                    }`}
                  >
                    {item.label}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-[#27272A] bg-[#111114] px-2.5 py-1 font-mono text-[10px] font-medium uppercase tracking-wider text-[#A1A1AA]">
            <span className={`h-1.5 w-1.5 rounded-full ${badgeMeta.dot}`} />
            <span>{badgeMeta.text}</span>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 pt-5 pb-24 sm:px-6 sm:pb-10">
        {children}
      </main>

      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-3 border-t border-[#27272A] bg-[#09090B]/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md sm:hidden"
      >
        {NAV_ITEMS.map((item) => {
          const active = pathname === item.href;
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex min-h-[52px] flex-col items-center justify-center gap-1 border-t-2 py-2 text-[10px] font-medium transition-colors duration-150 ${
                active
                  ? "border-[#22D3EE] text-[#FAFAFA]"
                  : "border-transparent text-[#71717A] hover:text-[#A1A1AA]"
              }`}
            >
              <Icon className="h-4 w-4" strokeWidth={1.75} />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
