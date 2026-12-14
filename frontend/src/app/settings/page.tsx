"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldCheck } from "lucide-react";
import {
  getApiBaseUrl,
  getCronSecret,
  isSupabaseConfigured,
} from "@/lib/supabase";
import type { HealthResponse } from "@/lib/types";

export default function SettingsPage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [checking, setChecking] = useState<boolean>(false);
  const [healthError, setHealthError] = useState<string | null>(null);

  const checkHealth = useCallback(async () => {
    setChecking(true);
    setHealthError(null);
    const start = performance.now();
    try {
      const res = await fetch(`${getApiBaseUrl()}/health`, {
        cache: "no-store",
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = (await res.json()) as HealthResponse;
      setHealth(data);
      setLatencyMs(Math.round(performance.now() - start));
    } catch (err) {
      setHealth(null);
      setLatencyMs(null);
      setHealthError(
        err instanceof Error ? err.message : "Backend unreachable"
      );
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
  }, [checkHealth]);

  const supabaseReady = isSupabaseConfigured();
  const apiUrl = getApiBaseUrl();
  const cronConfigured = Boolean(getCronSecret());

  const checklist = [
    {
      label: "Supabase Browser URL & Anon Key",
      ready: supabaseReady,
      detail: supabaseReady ? "Configured" : "Set NEXT_PUBLIC_SUPABASE_* in .env.local",
    },
    {
      label: "Backend API Base URL",
      ready: Boolean(apiUrl),
      detail: apiUrl,
    },
    {
      label: "Cron Scan Header Secret",
      ready: cronConfigured,
      detail: cronConfigured ? "Configured" : "Optional locally (set NEXT_PUBLIC_CRON_SECRET)",
    },
    {
      label: "Backend Supabase Admin Client",
      ready: Boolean(health?.supabase_configured),
      detail: health
        ? health.supabase_configured
          ? "Connected"
          : "Unset (demo scan runs without DB persistence)"
        : "Pending health check",
    },
    {
      label: "LINE Flex Alert Delivery",
      ready: Boolean(health),
      detail: "Graceful dry-run when LINE_CHANNEL_ACCESS_TOKEN is unset",
    },
  ];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-[#FAFAFA]">
          System &amp; Strategy Status
        </h1>
        <p className="mt-0.5 text-xs text-[#A1A1AA]">
          Phase 1 architecture boundaries, risk gatekeeper, and runtime
          readiness.
        </p>
      </div>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111113] px-5">
        <div className="flex items-center justify-between py-4">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#FAFAFA]">
              Backend Health Check
            </h2>
            <p className="mt-0.5 font-mono text-[11px] text-[#71717A]">
              GET {apiUrl}/health
            </p>
          </div>
          <button
            type="button"
            disabled={checking}
            onClick={() => void checkHealth()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#27272A] bg-[#18181B] px-3 py-1.5 text-xs text-[#FAFAFA] transition-colors hover:border-zinc-600 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${checking ? "animate-spin" : ""}`} />
            Re-check
          </button>
        </div>

        <div className="grid grid-cols-2 gap-4 py-4 font-mono tabular-nums sm:grid-cols-3">
          <div>
            <p className="font-sans text-[11px] text-[#71717A]">Status</p>
            <p
              className={`mt-1 text-sm font-semibold ${
                health?.status === "ok" ? "text-[#10B981]" : "text-[#F43F5E]"
              }`}
            >
              {health?.status === "ok"
                ? "ONLINE"
                : healthError
                  ? "OFFLINE"
                  : "CHECKING"}
            </p>
          </div>
          <div>
            <p className="font-sans text-[11px] text-[#71717A]">Service</p>
            <p className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              {health?.service ?? "—"}
            </p>
          </div>
          <div>
            <p className="font-sans text-[11px] text-[#71717A]">Latency</p>
            <p className="mt-1 text-sm font-semibold text-[#FAFAFA]">
              {latencyMs !== null ? `${latencyMs} ms` : "—"}
            </p>
          </div>
        </div>
        {healthError && (
          <div className="py-3 text-xs text-[#F43F5E]">{healthError}</div>
        )}
      </section>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111113] px-5">
        <div className="flex items-center gap-2 py-4">
          <ShieldCheck className="h-4 w-4 text-[#10B981]" />
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#FAFAFA]">
            Active Phase 1 Engine
          </h2>
        </div>

        <div className="grid grid-cols-1 gap-4 py-4 text-xs sm:grid-cols-3">
          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">Rule Strategy</p>
            <p className="mt-1 font-mono font-semibold text-[#FAFAFA]">
              ema_pullback
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Close &gt; EMA20 &gt; EMA50 · RSI(14) 42–65 · Deterministic Pure
              Python (no ML/LLM).
            </p>
          </div>

          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">Risk Gatekeeper</p>
            <p className="mt-1 font-mono font-semibold tabular-nums text-[#F59E0B]">
              min R:R ≥ 1:2.0
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Enforces strict Stop &lt; Entry Low ≤ Entry High &lt; Target
              geometry before persistence.
            </p>
          </div>

          <div className="rounded-lg border border-[#27272A] bg-[#18181B] p-3.5">
            <p className="text-[11px] text-[#71717A]">R&amp;D Isolation</p>
            <p className="mt-1 font-mono font-semibold text-[#10B981]">
              STRICTLY ISOLATED
            </p>
            <p className="mt-1 text-[#A1A1AA]">
              Production <code className="text-[#FAFAFA]">app/engine/</code>{" "}
              never imports from offline{" "}
              <code className="text-[#FAFAFA]">skills_rd/</code>.
            </p>
          </div>
        </div>
      </section>

      <section className="divide-y divide-[#27272A] rounded-xl border border-[#27272A] bg-[#111113] px-5">
        <div className="py-4">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#FAFAFA]">
            Environment Readiness Checklist
          </h2>
        </div>

        <ul className="divide-y divide-[#27272A]/70">
          {checklist.map((item) => (
            <li
              key={item.label}
              className="flex flex-col gap-1 py-3 text-xs sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="flex items-center gap-2">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    item.ready ? "bg-[#10B981]" : "bg-[#F59E0B]"
                  }`}
                />
                <span className="font-medium text-[#FAFAFA]">{item.label}</span>
              </div>
              <span className="font-mono text-[11px] text-[#A1A1AA]">
                {item.detail}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
