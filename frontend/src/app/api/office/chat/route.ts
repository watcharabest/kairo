import { NextRequest, NextResponse } from "next/server";
import {
  ALL_AGENT_IDS,
  DEFAULT_AGENT_PERSONAS,
  buildDeterministicChatReply,
  type OfficeChatResponse,
} from "@/lib/livingMinds";
import type { AgentId } from "@/lib/types";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Strictly Flash Lite ONLY (never 20-RPD models: hydrogen, helium, 3.8, 3.6, pro)
const ALLOWED_OFFICE_MODELS: readonly string[] = [
  "gemini-3.5-flash-lite",
  "gemini-3.1-flash-lite",
];
const MIN_INTERVAL_MS = 4_500;
const RPM_LIMIT = 12;
const DAILY_LIMIT = 400;
const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}\u{200D}]/gu;

let lastCallMs = 0;
let callTimestamps: number[] = [];
let dailyCount = 0;
let dailyBucket = "";

function stripEmojis(text: string): string {
  return text.replace(EMOJI_RE, "").replace(/\s+/g, " ").trim();
}

function isValidAgentId(value: string): value is AgentId {
  return (ALL_AGENT_IDS as readonly string[]).includes(value);
}

interface ChatRequestBody {
  agentId?: string;
  message?: string;
  context?: {
    deskStatus?: string;
    spyClose?: number | null;
    spyEma20?: number | null;
    spyEma30?: number | null;
    spyEma90?: number | null;
    universeCount?: number;
    radarSymbols?: string[];
    topReflection?: string | null;
    latestThought?: string | null;
  };
}

export async function POST(request: NextRequest) {
  let body: ChatRequestBody;
  try {
    body = (await request.json()) as ChatRequestBody;
  } catch {
    return NextResponse.json<OfficeChatResponse>(
      {
        ok: false,
        mode: "offline_template",
        model_used: "none",
        degraded: true,
        reply: "Invalid JSON request body.",
        error: "Invalid JSON",
      },
      { status: 400 }
    );
  }

  const rawAgentId = String(body.agentId ?? "").trim();
  const message = stripEmojis(String(body.message ?? "")).slice(0, 500);
  if (!isValidAgentId(rawAgentId) || !message) {
    return NextResponse.json<OfficeChatResponse>(
      {
        ok: false,
        mode: "offline_template",
        model_used: "none",
        degraded: true,
        reply: "Please select a valid agent and enter a non-empty message.",
        error: "Validation failed",
      },
      { status: 400 }
    );
  }

  const persona = DEFAULT_AGENT_PERSONAS[rawAgentId];
  const ctx = body.context ?? {};
  const fallbackReply = buildDeterministicChatReply({
    agentId: rawAgentId,
    userMessage: message,
    deskStatus: ctx.deskStatus,
    spyClose: ctx.spyClose ?? null,
    spyEma20: ctx.spyEma20 ?? null,
    spyEma30: ctx.spyEma30 ?? null,
    spyEma90: ctx.spyEma90 ?? null,
    universeCount: ctx.universeCount,
    radarSymbols: ctx.radarSymbols,
    topReflection: ctx.topReflection ?? null,
  });

  const apiKey = (
    process.env.GEMINI_API_KEY ||
    process.env.LLM_API_KEY ||
    ""
  ).trim();

  if (!apiKey) {
    return NextResponse.json<OfficeChatResponse>(
      {
        ok: true,
        mode: "offline_template",
        model_used: "deterministic_persona",
        degraded: true,
        notice:
          "Live Gemini key is not configured; replying with deterministic persona template.",
        reply: fallbackReply,
      },
      { status: 200, headers: { "Cache-Control": "no-store" } }
    );
  }

  const now = Date.now();
  const today = new Date(now).toISOString().slice(0, 10);
  if (dailyBucket !== today) {
    dailyBucket = today;
    dailyCount = 0;
  }
  callTimestamps = callTimestamps.filter((ts) => now - ts < 60_000);

  if (
    now - lastCallMs < MIN_INTERVAL_MS ||
    callTimestamps.length >= RPM_LIMIT ||
    dailyCount >= DAILY_LIMIT
  ) {
    return NextResponse.json<OfficeChatResponse>(
      {
        ok: true,
        mode: "rate_limited",
        model_used: "deterministic_persona",
        degraded: true,
        notice:
          "Rate-limit pacing guard active (>= 4.5s gap). Returning deterministic persona template.",
        reply: fallbackReply,
      },
      { status: 200, headers: { "Cache-Control": "no-store" } }
    );
  }

  const systemInstruction = [
    `You are ${persona.display_name} (${persona.archetype}), a persona on the Kairo US-only trading desk.`,
    `Voice style: ${persona.voice_style}`,
    `Mandate: ${persona.core_mandate}`,
    "CRITICAL GUARDRAIL: You are an observer persona ONLY. You NEVER modify orders, sizing, stops, or SPY Gate rules.",
    "Reply in 2-3 concise sentences. ZERO emojis.",
  ].join(" ");

  const prompt = [
    `Desk status: ${String(ctx.deskStatus ?? "CASH").toUpperCase()} | Universe: ${ctx.universeCount ?? 722}`,
    ctx.spyClose != null && ctx.spyEma90 != null
      ? `SPY $${Number(ctx.spyClose).toFixed(2)} vs EMA90 $${Number(ctx.spyEma90).toFixed(2)}${
          ctx.spyEma20 != null ? ` (EMA20 $${Number(ctx.spyEma20).toFixed(2)})` : ""
        }${ctx.spyEma30 != null ? ` (EMA30 $${Number(ctx.spyEma30).toFixed(2)})` : ""}`
      : "SPY Gate monitored read-only",
    ctx.radarSymbols && ctx.radarSymbols.length > 0
      ? `Radar Preview (read-only): ${ctx.radarSymbols.slice(0, 4).join(", ")}`
      : "",
    ctx.latestThought ? `Latest journal thought: ${ctx.latestThought}` : "",
    ctx.topReflection ? `Top Mistake Lab reflection: ${ctx.topReflection}` : "",
    `Operator question: ${message}`,
  ]
    .filter(Boolean)
    .join("\n");

  for (const model of ALLOWED_OFFICE_MODELS) {
    try {
      lastCallMs = Date.now();
      callTimestamps.push(lastCallMs);
      dailyCount += 1;

      const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(apiKey)}`;
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          systemInstruction: { parts: [{ text: systemInstruction }] },
          contents: [{ role: "user", parts: [{ text: prompt }] }],
          generationConfig: {
            temperature: 0.45,
            maxOutputTokens: 220,
          },
        }),
        signal: AbortSignal.timeout(12_000),
      });

      if (!res.ok) {
        continue;
      }

      const data = (await res.json()) as {
        candidates?: Array<{
          content?: { parts?: Array<{ text?: string }> };
        }>;
      };
      const rawText =
        data.candidates?.[0]?.content?.parts
          ?.map((p) => p.text ?? "")
          .join(" ") ?? "";
      const reply = stripEmojis(rawText);
      if (!reply) continue;

      return NextResponse.json<OfficeChatResponse>(
        {
          ok: true,
          mode: "live_gemini",
          model_used: model,
          degraded: false,
          reply,
        },
        { status: 200, headers: { "Cache-Control": "no-store" } }
      );
    } catch {
      continue;
    }
  }

  return NextResponse.json<OfficeChatResponse>(
    {
      ok: true,
      mode: "offline_template",
      model_used: "deterministic_persona",
      degraded: true,
      notice:
        "Flash Lite endpoints unavailable or rate-limited; replying with deterministic persona template.",
      reply: fallbackReply,
    },
    { status: 200, headers: { "Cache-Control": "no-store" } }
  );
}
