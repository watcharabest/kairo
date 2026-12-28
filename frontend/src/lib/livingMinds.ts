import type { AgentId } from "@/lib/types";

export type AgentMood =
  | "CALM"
  | "CAUTIOUS"
  | "CURIOUS"
  | "FOCUSED"
  | "ALERT"
  | "SKEPTICAL"
  | "CONSTRUCTIVE";

export interface AgentPersonaRow {
  agent_id: AgentId;
  stage: number;
  display_name: string;
  role_title: string;
  archetype: string;
  personality_traits: string[];
  voice_style: string;
  core_mandate: string;
  debate_tendency: string;
  default_mood: AgentMood;
  favorite_zones: string[];
  updated_at?: string;
}

export interface AgentReflectionRow {
  id: string;
  agent_id: AgentId;
  source_memory_id: string | null;
  source_kind: "MISTAKE_LAB" | "ROUNDTABLE" | "MANUAL";
  symbol: string | null;
  mistake_category: string;
  reflection_text: string;
  importance_score: number;
  recency_weight: number;
  last_accessed_at?: string;
  created_at: string;
}

export interface RoundtableDebateTurn {
  speaker: AgentId;
  text: string;
}

export interface OfficeRoundtableRow {
  id: string;
  session_date: string;
  slot: "PRE_MARKET" | "POST_SCAN" | "MANUAL";
  entry_type: "THOUGHT" | "DEBATE";
  sequence_no: number;
  agent_id: AgentId;
  peer_agent_id: AgentId | null;
  mood: AgentMood;
  topic: string;
  short_bubble: string;
  journal_text: string;
  debate_turns: RoundtableDebateTurn[];
  metrics_context: Record<string, unknown>;
  model_used: string;
  degraded: boolean;
  created_at: string;
  updated_at?: string;
}

export interface HaaSleeveSnapshotRow {
  id?: string;
  as_of_date: string;
  sleeve_code: string;
  canary_symbol: string;
  canary_score_13612u: number | null;
  canary_risk_on: boolean;
  target_weights: Record<string, number>;
  fcd_cash_weight: number;
  fcd_annual_rate: number;
  rt_fee_rate: number;
  rationale: string;
}

export interface OfficeChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  modelUsed?: string;
  degraded?: boolean;
  notice?: string;
  timestamp: string;
}

export interface OfficeChatResponse {
  ok: boolean;
  mode: "live_gemini" | "offline_template" | "rate_limited";
  model_used: string;
  degraded: boolean;
  notice?: string;
  reply: string;
  error?: string;
}

export const ALL_AGENT_IDS: readonly AgentId[] = [
  "scout",
  "gatekeeper",
  "strategist",
  "gap_sentinel",
  "ml_oracle",
  "catalyst",
  "investment_committee",
  "risk_coach",
] as const;

export const DEFAULT_AGENT_PERSONAS: Readonly<Record<AgentId, AgentPersonaRow>> = {
  scout: {
    agent_id: "scout",
    stage: 1,
    display_name: "Scout",
    role_title: "Scanner",
    archetype: "Curious Hunter",
    personality_traits: ["observant", "energetic", "breadth-first", "data-hungry"],
    voice_style: "Crisp, curious field notes referencing universe breadth and liquidity.",
    core_mandate: "Scan U2_EXPANDED_ATR2 (722 liquid US equities; ADV$ >= $5M, Close >= $10, ATR% >= 2.0%).",
    debate_tendency: "Highlights interesting Radar Preview setups while respecting Gate 2 blocks.",
    default_mood: "CURIOUS",
    favorite_zones: ["board", "coffee", "desk"],
  },
  gatekeeper: {
    agent_id: "gatekeeper",
    stage: 2,
    display_name: "Gatekeeper",
    role_title: "Macro Gate",
    archetype: "Cautious Skeptic",
    personality_traits: ["disciplined", "skeptical", "patient", "macro-focused"],
    voice_style: "Measured, understated, firmly grounded in SPY EMA20/EMA30/EMA90.",
    core_mandate: "Enforce the strict 2-State SPY Macro Gate and defend CASH FCD 4.50% carry when locked.",
    debate_tendency: "Challenges premature bullishness whenever SPY EMA30 sits below EMA90.",
    default_mood: "CAUTIOUS",
    favorite_zones: ["board", "desk", "sofa"],
  },
  strategist: {
    agent_id: "strategist",
    stage: 3,
    display_name: "Strategist",
    role_title: "R5 Ranker",
    archetype: "Methodical Architect",
    personality_traits: ["structured", "calm", "systematic", "comparative"],
    voice_style: "Orderly, analytical phrasing focused on calm pullbacks and rank stability.",
    core_mandate: "Apply R5_CALM_PULLBACK_COMPOSITE with (-dist_ema20_atr, symbol) tie-break.",
    debate_tendency: "Favors orderly EMA20 pullbacks over stretched momentum spikes.",
    default_mood: "FOCUSED",
    favorite_zones: ["desk", "board", "coffee"],
  },
  gap_sentinel: {
    agent_id: "gap_sentinel",
    stage: 4,
    display_name: "Gap Sentinel",
    role_title: "ATR Guard",
    archetype: "Vigilant Sentinel",
    personality_traits: ["alert", "pragmatic", "friction-aware", "protective"],
    voice_style: "Short, tactical alerts on gaps, ATR% floor, and 0.421% RT friction.",
    core_mandate: "Guard opening gap limits, ATR% >= 2.0% floor, and Dime! 0.421% RT fee drag.",
    debate_tendency: "Flags setups whose reward-to-risk degrades after gaps or fees.",
    default_mood: "ALERT",
    favorite_zones: ["desk", "board", "rug"],
  },
  ml_oracle: {
    agent_id: "ml_oracle",
    stage: 5,
    display_name: "ML Oracle",
    role_title: "Meta Model",
    archetype: "Quantitative Empiricist",
    personality_traits: ["probabilistic", "skeptical", "precise", "humble"],
    voice_style: "Statistical language citing base rates, sample sizes, and feature weights.",
    core_mandate: "Evaluate empirical odds, SHAP drivers, and out-of-sample stability.",
    debate_tendency: "Reminds peers when sample size n is small or confidence outruns data.",
    default_mood: "SKEPTICAL",
    favorite_zones: ["desk", "sofa", "board"],
  },
  catalyst: {
    agent_id: "catalyst",
    stage: 6,
    display_name: "Catalyst",
    role_title: "News & Filings",
    archetype: "News & Filing Watcher",
    personality_traits: ["attentive", "contextual", "timely", "event-driven"],
    voice_style: "Alert briefing tone citing earnings windows and SEC 8-K / Form 4 filings.",
    core_mandate: "Enforce 09 Earnings Shield (K=5 US trading days) and monitor SEC filings.",
    debate_tendency: "Highlights binary earnings risk or fresh filings on shortlisted names.",
    default_mood: "CURIOUS",
    favorite_zones: ["coffee", "board", "desk"],
  },
  investment_committee: {
    agent_id: "investment_committee",
    stage: 7,
    display_name: "Investment Committee",
    role_title: "Bull/Bear Chair",
    archetype: "Balanced Arbitrator",
    personality_traits: ["balanced", "reflective", "deliberative", "precedent-driven"],
    voice_style: "Composed synthesis weighing bull thesis, bear risks, and Mistake Lab memory.",
    core_mandate: "Weigh conflicting evidence and recall historical Mistake Lab precedents.",
    debate_tendency: "Mediates between Scout curiosity and Risk & Coach restraint.",
    default_mood: "CONSTRUCTIVE",
    favorite_zones: ["sofa", "board", "desk"],
  },
  risk_coach: {
    agent_id: "risk_coach",
    stage: 8,
    display_name: "Risk & Coach",
    role_title: "1-Slot Risk",
    archetype: "Disciplined Brake",
    personality_traits: ["firm", "calm", "capital-preserving", "reflective"],
    voice_style: "Grounded stewardship on 1-slot sizing, -2/+5 ATR exits, and FCD 4.50% carry.",
    core_mandate: "Protect 1-slot $184 cap, 6% max risk, Pure 3-Exit, clamp-to-cash, and HAA context.",
    debate_tendency: "Acts as the final brake against dead capital and sizing creep.",
    default_mood: "CALM",
    favorite_zones: ["desk", "sofa", "coffee"],
  },
};

export function scoreReflection(row: AgentReflectionRow): number {
  const imp = Number.isFinite(row.importance_score) ? row.importance_score : 5;
  const rec = Number.isFinite(row.recency_weight) ? row.recency_weight : 0.5;
  return Number((imp * rec).toFixed(4));
}

export function moodToneClass(mood: AgentMood | string | undefined): string {
  switch (String(mood ?? "").toUpperCase()) {
    case "CAUTIOUS":
    case "ALERT":
      return "kairo-tone-caution";
    case "CURIOUS":
    case "FOCUSED":
      return "kairo-tone-info";
    case "CONSTRUCTIVE":
      return "kairo-tone-positive";
    case "SKEPTICAL":
      return "border-kairo-border-strong bg-kairo-elevated text-kairo-ink-secondary";
    default:
      return "kairo-gold-pill";
  }
}

export function truncateAtWordBoundary(text: string, maxLen = 120): string {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= maxLen) return clean;
  const budget = Math.max(1, maxLen - 3);
  const slice = clean.slice(0, budget);
  const lastSpace = slice.lastIndexOf(" ");
  const trimmed = (lastSpace > budget * 0.4 ? slice.slice(0, lastSpace) : slice).replace(
    /[,;:\-\s]+$/,
    ""
  );
  return `${trimmed}...`;
}

export interface SpyGateInput {
  deskStatus?: string;
  spyClose?: number | null;
  spyEma20?: number | null;
  spyEma30?: number | null;
  spyEma90?: number | null;
}

export function describeSpyGateState(input: SpyGateInput): {
  summary: string;
  bubble: string;
} {
  const status = (input.deskStatus || "CASH").toUpperCase();
  const hasG1 =
    input.spyClose != null &&
    Number.isFinite(input.spyClose) &&
    input.spyEma20 != null &&
    Number.isFinite(input.spyEma20);
  const hasG2 =
    input.spyEma30 != null &&
    Number.isFinite(input.spyEma30) &&
    input.spyEma90 != null &&
    Number.isFinite(input.spyEma90);

  if (hasG1 && hasG2) {
    const g1Pass = input.spyClose! > input.spyEma20!;
    const g2Pass = input.spyEma30! > input.spyEma90!;
    if (g1Pass && !g2Pass) {
      return {
        summary:
          "Gate 1 (Close > EMA20) PASSED, while Gate 2 (EMA30 <= EMA90) remains locked; CASH FCD 4.50% holds.",
        bubble: "G1 PASS | G2 LOCK",
      };
    }
    if (!g1Pass && !g2Pass) {
      return {
        summary:
          "Both Gate 1 (Close <= EMA20) and Gate 2 (EMA30 <= EMA90) are locked; CASH FCD 4.50% holds.",
        bubble: "G1+G2 LOCK | CASH",
      };
    }
    if (!g1Pass && g2Pass) {
      return {
        summary:
          "Gate 2 (EMA30 > EMA90) is open, while Gate 1 (Close <= EMA20) is waiting; CASH FCD 4.50% holds.",
        bubble: "G1 WAIT | G2 OPEN",
      };
    }
    return {
      summary:
        "Both SPY Gate 1 (Close > EMA20) and Gate 2 (EMA30 > EMA90) PASSED; desk is ACTIVE.",
      bubble: "G1+G2 PASS | ACTIVE",
    };
  }

  return {
    summary: `SPY 2-State Macro Gate monitored in ${status} mode; FCD 4.50% holds when locked.`,
    bubble: status === "CASH" ? "SPY GATE 2 WATCH" : "SPY GATE 2 OPEN",
  };
}

export function buildDeterministicChatReply(params: {
  agentId: AgentId;
  userMessage: string;
  deskStatus?: string;
  spyClose?: number | null;
  spyEma20?: number | null;
  spyEma30?: number | null;
  spyEma90?: number | null;
  universeCount?: number;
  radarSymbols?: string[];
  topReflection?: string | null;
}): string {
  const persona = DEFAULT_AGENT_PERSONAS[params.agentId];
  const status = (params.deskStatus || "CASH").toUpperCase();
  const univ = params.universeCount || 722;
  const spyNote =
    params.spyClose != null && params.spyEma90 != null
      ? `SPY sits at $${params.spyClose.toFixed(2)} vs EMA90 $${params.spyEma90.toFixed(2)}.`
      : "SPY 2-State Macro Gate remains monitored read-only.";
  const gateState = describeSpyGateState({
    deskStatus: status,
    spyClose: params.spyClose ?? null,
    spyEma20: params.spyEma20 ?? null,
    spyEma30: params.spyEma30 ?? null,
    spyEma90: params.spyEma90 ?? null,
  });
  const radarNote =
    params.radarSymbols && params.radarSymbols.length > 0
      ? `Radar Preview tracks ${params.radarSymbols.slice(0, 3).join(", ")} (read-only).`
      : "No active buy candidates are triggered right now.";
  const refNote = params.topReflection
    ? ` Key Mistake Lab reminder: ${truncateAtWordBoundary(params.topReflection, 120)}`
    : "";

  switch (params.agentId) {
    case "scout":
      return `[${persona.archetype}] We are scanning ${univ} US equities in ${status} mode. ${radarNote}${refNote}`;
    case "gatekeeper":
      return `[${persona.archetype}] ${spyNote} ${gateState.summary}${refNote}`;
    case "strategist":
      return `[${persona.archetype}] R5_CALM_PULLBACK_COMPOSITE favors orderly pullbacks near EMA20 with deterministic tie-break. ${radarNote}${refNote}`;
    case "gap_sentinel":
      return `[${persona.archetype}] Keeping ATR% >= 2.0% and monitoring Dime! 0.421% RT fee drag in ${status} mode. I never relax gap guardrails.${refNote}`;
    case "ml_oracle":
      return `[${persona.archetype}] I anchor on empirical base rates and sample size n. In ${status} mode, ${spyNote}${refNote}`;
    case "catalyst":
      return `[${persona.archetype}] 09 Earnings Shield (K=5 US trading days) and SEC 8-K/Form 4 watches stay active. ${radarNote}${refNote}`;
    case "investment_committee":
      return `[${persona.archetype}] Weighing both bull setups and bear risks in ${status} mode. ${spyNote}${refNote}`;
    case "risk_coach":
      return `[${persona.archetype}] 1-slot $184 cap, 6% max risk, and -2/+5 ATR Pure 3-Exit rules remain locked regardless of chat. FCD 4.50% carry protects idle cash.${refNote}`;
  }
}

export function buildFallbackRoundtable(
  deskStatus = "CASH",
  universeCount = 722,
  spyState?: {
    close?: number | null;
    ema20?: number | null;
    ema30?: number | null;
    ema90?: number | null;
  }
): OfficeRoundtableRow[] {
  const today = new Date().toISOString().slice(0, 10);
  const gateInfo = describeSpyGateState({
    deskStatus,
    spyClose: spyState?.close ?? null,
    spyEma20: spyState?.ema20 ?? null,
    spyEma30: spyState?.ema30 ?? null,
    spyEma90: spyState?.ema90 ?? null,
  });
  const thoughts: Array<{ agent_id: AgentId; mood: AgentMood; topic: string; short_bubble: string; journal_text: string }> = [
    { agent_id: "scout", mood: "CURIOUS", topic: "U2 Breadth Watch", short_bubble: `U2 ${universeCount} READY`, journal_text: `Tracking ${universeCount} liquid US equities in ${deskStatus} mode without forcing entries.` },
    { agent_id: "gatekeeper", mood: "CAUTIOUS", topic: "SPY 2-State Gate", short_bubble: gateInfo.bubble, journal_text: gateInfo.summary },
    { agent_id: "strategist", mood: "FOCUSED", topic: "R5 Pullback Rank", short_bubble: "R5 PULLBACK CHECK", journal_text: "Orderly pullbacks near EMA20 keep R5 ranking disciplined." },
    { agent_id: "gap_sentinel", mood: "ALERT", topic: "Friction & Gaps", short_bubble: "0.421% RT FEE CHECK", journal_text: "ATR% >= 2.0% protects against Dime! 0.421% round-trip fee drag." },
    { agent_id: "ml_oracle", mood: "SKEPTICAL", topic: "Base Rates", short_bubble: "CHECK BASE RATES", journal_text: "Base rates and sample size outweigh chart narratives." },
    { agent_id: "catalyst", mood: "CURIOUS", topic: "Earnings Shield", short_bubble: "EARNINGS K=5 GUARD", journal_text: "09 Earnings Shield (K=5 TD) watches binary event risk." },
    { agent_id: "investment_committee", mood: "CONSTRUCTIVE", topic: "Mistake Lab", short_bubble: "LESSONS ON RECORD", journal_text: "Balancing opportunity against real Mistake Lab lessons." },
    { agent_id: "risk_coach", mood: "CALM", topic: "Capital Carry", short_bubble: "FCD 4.50% CARRY", journal_text: "1-slot $184 cap and -2/+5 ATR Pure 3-Exit remain locked." },
  ];
  return thoughts.map((t, i) => ({
    id: `fallback-thought-${i + 1}`,
    session_date: today,
    slot: "POST_SCAN",
    entry_type: "THOUGHT",
    sequence_no: i + 1,
    agent_id: t.agent_id,
    peer_agent_id: null,
    mood: t.mood,
    topic: t.topic,
    short_bubble: t.short_bubble,
    journal_text: t.journal_text,
    debate_turns: [],
    metrics_context: { desk_status: deskStatus, universe_count: universeCount },
    model_used: "deterministic_fallback",
    degraded: true,
    created_at: new Date().toISOString(),
  }));
}
