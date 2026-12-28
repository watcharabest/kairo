from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings

ALLOWED_OFFICE_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)
FORBIDDEN_MODEL_TOKENS: tuple[str, ...] = (
    "hydrogen",
    "helium",
    "3.8",
    "3.6",
    "pro",
)
MIN_PACE_INTERVAL_SEC = 4.5
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")
VALID_MOODS: tuple[str, ...] = (
    "CALM",
    "CAUTIOUS",
    "CURIOUS",
    "FOCUSED",
    "ALERT",
    "SKEPTICAL",
    "CONSTRUCTIVE",
)
AGENT_ORDER: tuple[str, ...] = (
    "scout",
    "gatekeeper",
    "strategist",
    "gap_sentinel",
    "ml_oracle",
    "catalyst",
    "investment_committee",
    "risk_coach",
)
DEBATE_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("scout", "gatekeeper", "Breadth vs Gate 2 Patience"),
    ("strategist", "gap_sentinel", "Orderly Pullback vs 0.421% Fee Drag"),
    ("investment_committee", "risk_coach", "Mistake Lab Lessons & 1-Slot Discipline"),
)

DEFAULT_PERSONAS: dict[str, dict[str, Any]] = {
    "scout": {
        "agent_id": "scout",
        "stage": 1,
        "display_name": "Scout",
        "role_title": "Scanner",
        "archetype": "Curious Hunter",
        "voice_style": "Crisp field notes on universe breadth and liquidity.",
        "core_mandate": "Scan U2_EXPANDED_ATR2 (722 liquid US equities; ADV$ >= $5M, Close >= $10, ATR% >= 2.0%).",
        "default_mood": "CURIOUS",
    },
    "gatekeeper": {
        "agent_id": "gatekeeper",
        "stage": 2,
        "display_name": "Gatekeeper",
        "role_title": "Macro Gate",
        "archetype": "Cautious Skeptic",
        "voice_style": "Measured, firmly grounded in SPY EMA20/EMA30/EMA90.",
        "core_mandate": "Enforce strict 2-State SPY Macro Gate and defend CASH FCD 4.50% carry.",
        "default_mood": "CAUTIOUS",
    },
    "strategist": {
        "agent_id": "strategist",
        "stage": 3,
        "display_name": "Strategist",
        "role_title": "R5 Ranker",
        "archetype": "Methodical Architect",
        "voice_style": "Structured, analytical notes on calm pullbacks.",
        "core_mandate": "Rank with R5_CALM_PULLBACK_COMPOSITE and (-dist_ema20_atr, symbol) tie-break.",
        "default_mood": "FOCUSED",
    },
    "gap_sentinel": {
        "agent_id": "gap_sentinel",
        "stage": 4,
        "display_name": "Gap Sentinel",
        "role_title": "ATR Guard",
        "archetype": "Vigilant Sentinel",
        "voice_style": "Tactical warnings on gaps, ATR% floor, and 0.421% RT friction.",
        "core_mandate": "Guard opening gaps, ATR% >= 2.0% floor, and 0.421% RT fee drag.",
        "default_mood": "ALERT",
    },
    "ml_oracle": {
        "agent_id": "ml_oracle",
        "stage": 5,
        "display_name": "ML Oracle",
        "role_title": "Meta Model",
        "archetype": "Quantitative Empiricist",
        "voice_style": "Probabilistic phrasing citing base rates and sample sizes.",
        "core_mandate": "Evaluate empirical odds without overfitting small sample sizes.",
        "default_mood": "SKEPTICAL",
    },
    "catalyst": {
        "agent_id": "catalyst",
        "stage": 6,
        "display_name": "Catalyst",
        "role_title": "News & Filings",
        "archetype": "News & Filing Watcher",
        "voice_style": "Alert briefing tone on earnings windows and SEC 8-K / Form 4 filings.",
        "core_mandate": "Enforce 09 Earnings Shield (K=5 US trading days) and track SEC filings.",
        "default_mood": "CURIOUS",
    },
    "investment_committee": {
        "agent_id": "investment_committee",
        "stage": 7,
        "display_name": "Investment Committee",
        "role_title": "Bull/Bear Chair",
        "archetype": "Balanced Arbitrator",
        "voice_style": "Composed synthesis weighing bull, bear, and Mistake Lab lessons.",
        "core_mandate": "Weigh conflicting evidence and recall historical Mistake Lab lessons.",
        "default_mood": "CONSTRUCTIVE",
    },
    "risk_coach": {
        "agent_id": "risk_coach",
        "stage": 8,
        "display_name": "Risk & Coach",
        "role_title": "1-Slot Risk",
        "archetype": "Disciplined Brake",
        "voice_style": "Firm capital stewardship on 1-slot sizing, -2/+5 ATR, and FCD 4.50%.",
        "core_mandate": "Protect 1-slot $184 cap, 6% max risk, Pure 3-Exit (-2/+5 ATR, 25td), and HAA context.",
        "default_mood": "CALM",
    },
}


def _load_dotenv_if_present() -> None:
    candidates = [BACKEND_DIR / ".env", BACKEND_DIR.parent / ".env"]
    for env_path in candidates:
        if not env_path.is_file():
            continue
        try:
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
        except OSError:
            continue


def sanitize_text(text: str, *, max_len: int = 360) -> str:
    clean = EMOJI_RE.sub("", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    if len(clean) > max_len:
        return clean[: max_len - 3].rstrip() + "..."
    return clean


def clamp_bubble(text: str, *, max_len: int = 34) -> str:
    clean = sanitize_text(text, max_len=120).upper()
    if len(clean) > max_len:
        return clean[: max_len - 3].rstrip() + "..."
    return clean or "STANDBY"


def sanitize_mood(raw: str | None, fallback: str = "CALM") -> str:
    val = str(raw or "").strip().upper()
    if val in VALID_MOODS:
        return val
    return fallback if fallback in VALID_MOODS else "CALM"


def filter_office_models(raw_models: list[str] | tuple[str, ...] | None) -> list[str]:
    safe: list[str] = []
    for item in raw_models or ALLOWED_OFFICE_MODELS:
        m = str(item or "").strip()
        ml = m.lower()
        if not m:
            continue
        if "flash-lite" not in ml:
            continue
        if any(tok in ml for tok in FORBIDDEN_MODEL_TOKENS):
            continue
        if m not in safe:
            safe.append(m)
    return safe or list(ALLOWED_OFFICE_MODELS)


def assert_not_anon_supabase_key(key: str) -> None:
    """Fail fast if SUPABASE_SERVICE_ROLE_KEY is accidentally an anon JWT."""
    parts = key.strip().split(".")
    if len(parts) != 3:
        return
    try:
        payload_b64 = parts[1]
        pad = (-len(payload_b64)) % 4
        if pad:
            payload_b64 += "=" * pad
        decoded = base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8")
        claims = json.loads(decoded)
    except Exception:
        return
    if isinstance(claims, dict) and str(claims.get("role") or "").lower().strip() == "anon":
        raise RuntimeError(
            "FAIL-FAST: SUPABASE_SERVICE_ROLE_KEY has JWT role='anon'. Configure the service_role key."
        )


def compute_reflection_importance(mistake_category: str | None, pnl_r: float | None = None) -> int:
    cat = str(mistake_category or "").upper().strip()
    base = {
        "REGIME_HEADWIND": 9,
        "FAKEOUT": 8,
        "BAD_RR_REALIZATION": 8,
        "GAVE_BACK_PROFIT": 8,
        "TIME_DECAY": 7,
        "BREAKEVEN_PROTECTED": 6,
        "GOOD_EXECUTION": 6,
    }.get(cat, 6)
    bonus = 1 if abs(float(pnl_r or 0.0)) >= 0.4 else 0
    return max(5, min(10, base + bonus))


def compute_recency_weight(created_at_iso: str | None, *, now_utc: datetime | None = None) -> float:
    ref = now_utc or datetime.now(timezone.utc)
    if not created_at_iso:
        return 1.0
    try:
        text = str(created_at_iso).replace("Z", "+00:00")
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (ref - dt).total_seconds() / 86400.0)
    except Exception:
        return 1.0
    return round(max(0.25, min(1.0, math.exp(-age_days / 30.0))), 4)


def build_reflection_rows_from_memory(
    memory_rows: list[dict[str, Any]],
    *,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    now_dt = now_utc or datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    us_rows = [
        r for r in memory_rows
        if str(r.get("asset_class") or "US").upper() != "CRYPTO"
        and str(r.get("lesson_summary") or "").strip()
    ]
    us_rows.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")), reverse=True)
    out: list[dict[str, Any]] = []
    for idx, row in enumerate(us_rows):
        mem_id = str(row.get("id") or "").strip()
        if not mem_id:
            continue
        agent_id = AGENT_ORDER[idx % len(AGENT_ORDER)]
        cat = str(row.get("mistake_category") or "NONE").strip().upper() or "NONE"
        pnl_r = row.get("pnl_r")
        try:
            pnl_val = float(pnl_r) if pnl_r is not None else None
        except (TypeError, ValueError):
            pnl_val = None
        out.append(
            {
                "agent_id": agent_id,
                "source_memory_id": mem_id,
                "source_kind": "MISTAKE_LAB",
                "symbol": str(row.get("symbol") or "").upper().strip() or None,
                "mistake_category": cat,
                "reflection_text": sanitize_text(str(row.get("lesson_summary") or ""), max_len=360),
                "importance_score": compute_reflection_importance(cat, pnl_val),
                "recency_weight": compute_recency_weight(row.get("created_at"), now_utc=now_dt),
                "last_accessed_at": now_iso,
            }
        )
    return out


class OfficeFlashLiteClient:
    """Paced Gemini Flash Lite client with deterministic fail-open fallback."""

    def __init__(
        self,
        *,
        api_key: str = "",
        models: list[str] | tuple[str, ...] | None = None,
        min_interval_sec: float = 4.6,
        client: Any | None = None,
        clock_fn: Callable[[], float] | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.models = filter_office_models(models)
        self.min_interval_sec = max(MIN_PACE_INTERVAL_SEC, float(min_interval_sec))
        self._client = client
        self._clock = clock_fn or time.monotonic
        self._sleep = sleep_fn or time.sleep
        self._last_call_ts: float | None = None
        self.call_count = 0
        self.total_slept_sec = 0.0

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.api_key:
            return None
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=20_000),
        )
        return self._client

    def _pace(self) -> None:
        if self._last_call_ts is not None:
            elapsed = self._clock() - self._last_call_ts
            wait = self.min_interval_sec - elapsed
            if wait > 0:
                self._sleep(wait)
                self.total_slept_sec += wait
        self._last_call_ts = self._clock()

    def generate_json(
        self,
        *,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.45,
    ) -> tuple[dict[str, Any] | None, str, bool]:
        """Returns (parsed_json_or_none, model_used, degraded_flag)."""
        client = self._ensure_client()
        if client is None:
            return None, "deterministic_template", True

        for model_name in self.models:
            try:
                self._pace()
                self.call_count += 1
                config: Any
                try:
                    from google.genai import types

                    config = types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=temperature,
                        response_mime_type="application/json",
                    )
                except Exception:
                    config = {
                        "system_instruction": system_instruction,
                        "temperature": temperature,
                        "response_mime_type": "application/json",
                    }
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=config,
                )
                raw = str(getattr(resp, "text", None) or "").strip()
                if not raw:
                    continue
                if raw.startswith("```"):
                    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed, model_name, False
            except Exception as exc:
                err_txt = f"{type(exc).__name__}: {exc}".lower()
                if "429" in err_txt or "resource_exhausted" in err_txt or "quota" in err_txt:
                    print(f"Office Flash Lite {model_name} rate-limited (429); trying fallback.", file=sys.stderr)
                else:
                    print(f"Office Flash Lite {model_name} failed ({type(exc).__name__}); trying fallback.", file=sys.stderr)
                continue

        return None, "deterministic_template", True


def _deterministic_thought(
    agent_id: str,
    metrics: dict[str, Any],
    top_reflection: dict[str, Any] | None,
) -> dict[str, str]:
    desk_status = str(metrics.get("desk_status") or "CASH").upper()
    universe_count = int(metrics.get("universe_count") or 722)
    radar_syms = [str(s) for s in (metrics.get("radar_symbols") or [])][:3]
    radar_note = f"Radar Preview tracks {', '.join(radar_syms)}" if radar_syms else "Radar Preview stays flat"
    spy_close = metrics.get("spy_close")
    spy_ema20 = metrics.get("spy_ema20")
    spy_ema30 = metrics.get("spy_ema30")
    spy_ema90 = metrics.get("spy_ema90")
    spy_txt = (
        f"SPY ${float(spy_close):.2f} vs EMA90 ${float(spy_ema90):.2f}"
        if spy_close is not None and spy_ema90 is not None
        else "SPY 2-State Gate monitored"
    )
    if spy_close is not None and spy_ema20 is not None and spy_ema30 is not None and spy_ema90 is not None:
        g1_pass = float(spy_close) > float(spy_ema20)
        g2_pass = float(spy_ema30) > float(spy_ema90)
        if g1_pass and not g2_pass:
            gatekeeper_bubble = "G1 PASS | G2 LOCK"
            gatekeeper_summary = "Gate 1 (Close > EMA20) PASSED, while Gate 2 (EMA30 <= EMA90) remains locked; CASH FCD 4.50% holds."
        elif not g1_pass and not g2_pass:
            gatekeeper_bubble = "G1+G2 LOCK | CASH"
            gatekeeper_summary = "Both Gate 1 (Close <= EMA20) and Gate 2 (EMA30 <= EMA90) are locked; CASH FCD 4.50% holds."
        elif not g1_pass and g2_pass:
            gatekeeper_bubble = "G1 WAIT | G2 OPEN"
            gatekeeper_summary = "Gate 2 (EMA30 > EMA90) is open, while Gate 1 (Close <= EMA20) is waiting; CASH FCD 4.50% holds."
        else:
            gatekeeper_bubble = "G1+G2 PASS | ACTIVE"
            gatekeeper_summary = "Both SPY Gate 1 (Close > EMA20) and Gate 2 (EMA30 > EMA90) PASSED; desk is ACTIVE."
    else:
        gatekeeper_bubble = "SPY GATE 2 LOCK" if desk_status == "CASH" else "SPY GATE 2 OPEN"
        gatekeeper_summary = f"Desk stays {desk_status}; CASH FCD 4.50% protects capital while Gate 2 is locked."
    haa_on = bool(metrics.get("haa_risk_on", False))
    haa_txt = "HAA risk-on" if haa_on else "HAA in FCD 4.50%"
    ref_cat = str(top_reflection.get("mistake_category") or "") if top_reflection else ""
    ref_sym = str(top_reflection.get("symbol") or "") if top_reflection else ""
    ref_note = f"Recalling {ref_sym} ({ref_cat})." if ref_sym and ref_cat else "Respecting Mistake Lab lessons."

    templates: dict[str, dict[str, str]] = {
        "scout": {
            "mood": "CURIOUS",
            "topic": "U2_EXPANDED_ATR2 Breadth",
            "short_bubble": clamp_bubble(f"U2 {universe_count} SCAN OK"),
            "journal_text": sanitize_text(
                f"Screened {universe_count} liquid US equities ({desk_status}). {radar_note}. {ref_note}",
                max_len=360,
            ),
        },
        "gatekeeper": {
            "mood": "CAUTIOUS",
            "topic": "SPY 2-State Macro Gate",
            "short_bubble": clamp_bubble(gatekeeper_bubble),
            "journal_text": sanitize_text(
                f"{spy_txt}. {gatekeeper_summary} {ref_note}",
                max_len=360,
            ),
        },
        "strategist": {
            "mood": "FOCUSED",
            "topic": "R5 Pullback Discipline",
            "short_bubble": clamp_bubble("R5 PULLBACK CHECK"),
            "journal_text": sanitize_text(
                f"Ranking stays strictly on R5_CALM_PULLBACK_COMPOSITE with deterministic tie-break. {radar_note}. {ref_note}",
                max_len=360,
            ),
        },
        "gap_sentinel": {
            "mood": "ALERT",
            "topic": "ATR Floor & 0.421% Fee",
            "short_bubble": clamp_bubble("0.421% RT FEE CHECK"),
            "journal_text": sanitize_text(
                f"ATR% >= 2.0% floor keeps Dime! 0.421% round-trip friction bounded. Watching opening gaps cleanly. {ref_note}",
                max_len=360,
            ),
        },
        "ml_oracle": {
            "mood": "SKEPTICAL",
            "topic": "Empirical Base Rates",
            "short_bubble": clamp_bubble("CHECK BASE RATES"),
            "journal_text": sanitize_text(
                f"Favoring base rates over narrative confidence. Desk status {desk_status}; {haa_txt}. {ref_note}",
                max_len=360,
            ),
        },
        "catalyst": {
            "mood": "CURIOUS",
            "topic": "Earnings Shield K=5",
            "short_bubble": clamp_bubble("EARNINGS K=5 GUARD"),
            "journal_text": sanitize_text(
                f"Keeping 09 Earnings Shield (K=5 US trading days) and SEC 8-K/Form 4 watches active on shortlisted names. {radar_note}.",
                max_len=360,
            ),
        },
        "investment_committee": {
            "mood": "CONSTRUCTIVE",
            "topic": "Mistake Lab Synthesis",
            "short_bubble": clamp_bubble("LESSONS ON RECORD"),
            "journal_text": sanitize_text(
                f"Balancing Scout curiosity with Gatekeeper discipline ({desk_status}). {haa_txt}. {ref_note}",
                max_len=360,
            ),
        },
        "risk_coach": {
            "mood": "CALM",
            "topic": "1-Slot Capital Carry",
            "short_bubble": clamp_bubble("FCD 4.50% CARRY"),
            "journal_text": sanitize_text(
                f"1-slot $184 cap, 6% max risk, and -2/+5 ATR Pure 3-Exit remain locked. {haa_txt}. {ref_note}",
                max_len=360,
            ),
        },
    }
    return templates[agent_id]


def _deterministic_debate(
    agent_a: str,
    agent_b: str,
    topic: str,
    metrics: dict[str, Any],
) -> dict[str, Any]:
    desk_status = str(metrics.get("desk_status") or "CASH").upper()
    universe_count = int(metrics.get("universe_count") or 722)
    haa_on = bool(metrics.get("haa_risk_on", False))
    key = (agent_a, agent_b)
    if key == ("scout", "gatekeeper"):
        return {
            "mood": "CURIOUS",
            "topic": topic,
            "short_bubble": clamp_bubble("RADAR VS CASH GATE"),
            "journal_text": sanitize_text(
                f"Scout tracks {universe_count} liquid equities while Gatekeeper keeps {desk_status} rules locked until SPY EMA30 > EMA90."
            ),
            "debate_turns": [
                {
                    "speaker": "scout",
                    "text": f"The {universe_count}-stock scan keeps surfacing clean setups for Radar Preview.",
                },
                {
                    "speaker": "gatekeeper",
                    "text": f"Good to watch, never to force. With desk in {desk_status}, CASH FCD 4.50% stays our default.",
                },
            ],
        }
    if key == ("strategist", "gap_sentinel"):
        return {
            "mood": "FOCUSED",
            "topic": topic,
            "short_bubble": clamp_bubble("R5 VS 0.421% DRAG"),
            "journal_text": sanitize_text(
                "Strategist prioritizes calm EMA20 pullbacks while Gap Sentinel verifies ATR% >= 2.0% against 0.421% RT friction."
            ),
            "debate_turns": [
                {
                    "speaker": "strategist",
                    "text": "Orderly pullbacks keep R5 rank stable and cut down emotional chase entries.",
                },
                {
                    "speaker": "gap_sentinel",
                    "text": "Agreed, provided ATR% clears 2.0% so our 0.421% round-trip fee drag stays controlled.",
                },
            ],
        }
    haa_note = "risk-on" if haa_on else "defensive in FCD 4.50%"
    return {
        "mood": "CONSTRUCTIVE",
        "topic": topic,
        "short_bubble": clamp_bubble("MISTAKE LAB AUDIT"),
        "journal_text": sanitize_text(
            f"Investment Committee reviews TIME_DECAY lessons while Risk & Coach keeps 1-slot discipline and notes HAA_Top2_PosFilter is {haa_note}."
        ),
        "debate_turns": [
            {
                "speaker": "investment_committee",
                "text": "Recent US Mistake Lab lessons show TIME_DECAY quietly drains edge on stagnant trades.",
            },
            {
                "speaker": "risk_coach",
                "text": f"That is why 25-day time stops stay locked. HAA_Top2_PosFilter runs separately ({haa_note}).",
            },
        ],
    }


def build_roundtable_rows(
    *,
    session_date: str,
    slot: str,
    personas: dict[str, dict[str, Any]],
    reflections_by_agent: dict[str, list[dict[str, Any]]],
    metrics: dict[str, Any],
    llm_client: OfficeFlashLiteClient | None = None,
    use_llm: bool = True,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    system_prompt = (
        "You are writing ambient office journal entries for Kairo, a US-only trading desk. "
        "CRITICAL: You are an observer persona ONLY. NEVER modify orders, sizing, stops, or SPY Gate rules. "
        "ZERO emojis. Respond with valid JSON only."
    )
    metrics_json = json.dumps(metrics, separators=(",", ":"))

    for seq, agent_id in enumerate(AGENT_ORDER, start=1):
        persona = personas.get(agent_id) or DEFAULT_PERSONAS[agent_id]
        agent_refs = reflections_by_agent.get(agent_id) or []
        top_ref = agent_refs[0] if agent_refs else None
        fallback = _deterministic_thought(agent_id, metrics, top_ref)

        chosen = fallback
        model_used = "deterministic_template"
        degraded = False

        if use_llm and llm_client is not None:
            ref_snippet = (
                f"{top_ref.get('symbol') or ''} {top_ref.get('mistake_category') or ''}: {top_ref.get('reflection_text') or ''}"
                if top_ref
                else "No recent Mistake Lab reflection."
            )
            prompt = (
                f"Agent: {persona['display_name']} ({persona['archetype']}). "
                f"Voice: {persona['voice_style']} Mandate: {persona['core_mandate']}\n"
                f"Daily metrics: {metrics_json}\n"
                f"Top reflection: {ref_snippet}\n"
                "Return JSON object with exact keys: "
                "mood (one of CALM, CAUTIOUS, CURIOUS, FOCUSED, ALERT, SKEPTICAL, CONSTRUCTIVE), "
                "topic (3-5 words), short_bubble (<= 28 chars uppercase ASCII), "
                "journal_text (1-2 concise sentences grounded in metrics)."
            )
            parsed, used_model, is_degraded = llm_client.generate_json(
                prompt=prompt,
                system_instruction=system_prompt,
                temperature=0.45,
            )
            model_used = used_model
            degraded = is_degraded
            if parsed is not None:
                chosen = {
                    "mood": sanitize_mood(parsed.get("mood"), fallback=fallback["mood"]),
                    "topic": sanitize_text(str(parsed.get("topic") or fallback["topic"]), max_len=64),
                    "short_bubble": clamp_bubble(str(parsed.get("short_bubble") or fallback["short_bubble"])),
                    "journal_text": sanitize_text(str(parsed.get("journal_text") or fallback["journal_text"]), max_len=360),
                }

        rows.append(
            {
                "session_date": session_date,
                "slot": slot,
                "entry_type": "THOUGHT",
                "sequence_no": seq,
                "agent_id": agent_id,
                "peer_agent_id": None,
                "mood": chosen["mood"],
                "topic": chosen["topic"],
                "short_bubble": chosen["short_bubble"],
                "journal_text": chosen["journal_text"],
                "debate_turns": [],
                "metrics_context": metrics,
                "model_used": model_used,
                "degraded": degraded,
            }
        )

    for seq, (agent_a, agent_b, topic) in enumerate(DEBATE_PAIRS, start=1):
        fallback = _deterministic_debate(agent_a, agent_b, topic, metrics)
        chosen = fallback
        model_used = "deterministic_template"
        degraded = False

        if use_llm and llm_client is not None:
            pa = personas.get(agent_a) or DEFAULT_PERSONAS[agent_a]
            pb = personas.get(agent_b) or DEFAULT_PERSONAS[agent_b]
            prompt = (
                f"Write a short 2-turn office debate between {pa['display_name']} ({pa['archetype']}) "
                f"and {pb['display_name']} ({pb['archetype']}) on topic '{topic}'.\n"
                f"Daily metrics: {metrics_json}\n"
                "Return JSON object with exact keys: "
                "mood, topic, short_bubble (<= 28 chars uppercase ASCII), journal_text (1 summary sentence), "
                f"debate_turns (array of 2 objects with speaker '{agent_a}' or '{agent_b}' and text <= 140 chars)."
            )
            parsed, used_model, is_degraded = llm_client.generate_json(
                prompt=prompt,
                system_instruction=system_prompt,
                temperature=0.5,
            )
            model_used = used_model
            degraded = is_degraded
            if parsed is not None and isinstance(parsed.get("debate_turns"), list) and len(parsed["debate_turns"]) >= 2:
                turns = []
                for idx, turn in enumerate(parsed["debate_turns"][:3]):
                    if not isinstance(turn, dict):
                        continue
                    speaker = str(turn.get("speaker") or (agent_a if idx % 2 == 0 else agent_b)).strip()
                    if speaker not in (agent_a, agent_b):
                        speaker = agent_a if idx % 2 == 0 else agent_b
                    text = sanitize_text(str(turn.get("text") or ""), max_len=160)
                    if text:
                        turns.append({"speaker": speaker, "text": text})
                if len(turns) >= 2:
                    chosen = {
                        "mood": sanitize_mood(parsed.get("mood"), fallback=fallback["mood"]),
                        "topic": sanitize_text(str(parsed.get("topic") or topic), max_len=80),
                        "short_bubble": clamp_bubble(str(parsed.get("short_bubble") or fallback["short_bubble"])),
                        "journal_text": sanitize_text(str(parsed.get("journal_text") or fallback["journal_text"]), max_len=360),
                        "debate_turns": turns,
                    }

        rows.append(
            {
                "session_date": session_date,
                "slot": slot,
                "entry_type": "DEBATE",
                "sequence_no": seq,
                "agent_id": agent_a,
                "peer_agent_id": agent_b,
                "mood": chosen["mood"],
                "topic": chosen["topic"],
                "short_bubble": chosen["short_bubble"],
                "journal_text": chosen["journal_text"],
                "debate_turns": chosen["debate_turns"],
                "metrics_context": {**metrics, "pair": f"{agent_a}_vs_{agent_b}"},
                "model_used": model_used,
                "degraded": degraded,
            }
        )

    return rows


def _hydrate_context_from_supabase(url: str, key: str) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]], list[dict[str, Any]], dict[str, Any]]:
    from supabase import create_client

    db = create_client(url, key)
    personas: dict[str, dict[str, Any]] = dict(DEFAULT_PERSONAS)
    p_resp = db.table("kairo_agent_personas").select("*").execute()
    for row in p_resp.data or []:
        aid = str(row.get("agent_id") or "")
        if aid in DEFAULT_PERSONAS:
            personas[aid] = row

    mem_resp = (
        db.table("kairo_agent_memory")
        .select("*")
        .neq("asset_class", "CRYPTO")
        .order("created_at", desc=True)
        .limit(80)
        .execute()
    )
    mem_rows = mem_resp.data or []
    ref_sync_rows = build_reflection_rows_from_memory(mem_rows)

    ref_by_agent: dict[str, list[dict[str, Any]]] = {aid: [] for aid in AGENT_ORDER}
    r_resp = (
        db.table("kairo_agent_reflections")
        .select("*")
        .order("importance_score", desc=True)
        .order("created_at", desc=True)
        .limit(120)
        .execute()
    )
    for row in r_resp.data or []:
        aid = str(row.get("agent_id") or "")
        if aid in ref_by_agent:
            ref_by_agent[aid].append(row)

    scan_resp = (
        db.table("kairo_us_desk_scans")
        .select("*")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    scan = (scan_resp.data or [{}])[0] if scan_resp.data else {}
    radar_symbols: list[str] = []
    scan_id = scan.get("id")
    if scan_id:
        cand_resp = (
            db.table("kairo_us_desk_candidates")
            .select("symbol,rank")
            .eq("scan_id", scan_id)
            .order("rank", desc=False)
            .limit(5)
            .execute()
        )
        radar_symbols = [str(r.get("symbol") or "").upper() for r in (cand_resp.data or []) if r.get("symbol")]

    haa_resp = (
        db.table("kairo_haa_sleeve_snapshots")
        .select("*")
        .order("as_of_date", desc=True)
        .limit(1)
        .execute()
    )
    haa = (haa_resp.data or [{}])[0] if haa_resp.data else {}

    metrics: dict[str, Any] = {
        "desk_status": str(scan.get("desk_status") or "CASH").upper(),
        "universe": "U2_EXPANDED_ATR2",
        "universe_count": int(scan.get("universe_count") or 722),
        "spy_close": scan.get("spy_close"),
        "spy_ema20": scan.get("spy_ema20"),
        "spy_ema30": scan.get("spy_ema30"),
        "spy_ema90": scan.get("spy_ema90"),
        "radar_symbols": radar_symbols,
        "haa_risk_on": bool(haa.get("canary_risk_on", False)),
        "haa_canary_score": haa.get("canary_score_13612u"),
        "fcd_rate_pct": 4.50,
    }
    return personas, ref_by_agent, ref_sync_rows, metrics


def _upsert_reflections_and_roundtable(
    url: str,
    key: str,
    ref_rows: list[dict[str, Any]],
    roundtable_rows: list[dict[str, Any]],
) -> tuple[int, int]:
    from supabase import create_client

    db = create_client(url, key)
    synced_refs = 0
    if ref_rows:
        db.table("kairo_agent_reflections").upsert(
            ref_rows,
            on_conflict="agent_id,source_memory_id",
        ).execute()
        synced_refs = len(ref_rows)
    if roundtable_rows:
        db.table("kairo_office_roundtable").upsert(
            roundtable_rows,
            on_conflict="session_date,slot,entry_type,sequence_no",
        ).execute()
    return synced_refs, len(roundtable_rows)


def main(argv: list[str] | None = None) -> int:
    _load_dotenv_if_present()
    parser = argparse.ArgumentParser(description="Kairo Living Minds daily roundtable runner (Flash Lite ONLY).")
    parser.add_argument("--slot", choices=["PRE_MARKET", "POST_SCAN", "MANUAL"], default="POST_SCAN")
    parser.add_argument("--dry-run", action="store_true", help="Generate rows without writing to Supabase.")
    parser.add_argument("--no-llm", action="store_true", help="Force deterministic persona templates.")
    parser.add_argument("--skip-if-unconfigured", action="store_true", help="Exit 0 cleanly when Supabase env is absent.")
    parser.add_argument("--min-interval", type=float, default=4.6, help="Minimum seconds between Gemini calls (>= 4.5s).")
    parser.add_argument("--output-json", default="", help="Optional path to write generated JSON rows.")
    args = parser.parse_args(argv)

    url = (os.getenv("SUPABASE_URL") or "").strip()
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    if not args.dry_run:
        if not url or not key:
            if args.skip_if_unconfigured:
                print("Office roundtable skipped: SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY not configured.")
                return 0
            print("ERROR: SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required.", file=sys.stderr)
            return 1
        assert_not_anon_supabase_key(key)

    settings = get_settings()
    personas: dict[str, dict[str, Any]] = dict(DEFAULT_PERSONAS)
    ref_by_agent: dict[str, list[dict[str, Any]]] = {aid: [] for aid in AGENT_ORDER}
    ref_sync_rows: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {
        "desk_status": "CASH",
        "universe": "U2_EXPANDED_ATR2",
        "universe_count": 722,
        "radar_symbols": [],
        "haa_risk_on": False,
        "fcd_rate_pct": 4.50,
    }

    if url and key and not args.dry_run:
        personas, ref_by_agent, ref_sync_rows, metrics = _hydrate_context_from_supabase(url, key)

    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("LLM_API_KEY") or settings.resolved_llm_api_key).strip()
    llm_client = OfficeFlashLiteClient(
        api_key=api_key,
        models=settings.resolved_gemini_office_models,
        min_interval_sec=max(MIN_PACE_INTERVAL_SEC, args.min_interval, settings.office_llm_min_interval_sec),
    )

    session_date = datetime.now(timezone.utc).date().isoformat()
    roundtable_rows = build_roundtable_rows(
        session_date=session_date,
        slot=args.slot,
        personas=personas,
        reflections_by_agent=ref_by_agent,
        metrics=metrics,
        llm_client=llm_client,
        use_llm=not args.no_llm,
    )

    summary = {
        "session_date": session_date,
        "slot": args.slot,
        "dry_run": args.dry_run,
        "thoughts": sum(1 for r in roundtable_rows if r["entry_type"] == "THOUGHT"),
        "debates": sum(1 for r in roundtable_rows if r["entry_type"] == "DEBATE"),
        "models_configured": llm_client.models,
        "llm_calls": llm_client.call_count,
        "min_interval_sec": llm_client.min_interval_sec,
        "degraded_count": sum(1 for r in roundtable_rows if r["degraded"]),
    }

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"summary": summary, "rows": roundtable_rows}, indent=2), encoding="utf-8")

    if args.dry_run:
        print(json.dumps({"summary": summary, "rows": roundtable_rows}, indent=2))
        return 0

    synced_refs, synced_rt = _upsert_reflections_and_roundtable(url, key, ref_sync_rows, roundtable_rows)
    summary["reflections_synced"] = synced_refs
    summary["roundtable_upserted"] = synced_rt
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
