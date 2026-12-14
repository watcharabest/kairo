from __future__ import annotations

from typing import Any
from urllib.parse import quote


def _fmt_price(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "—"
    decimals = 4 if num < 10.0 else 2
    return f"{num:,.{decimals}f}"


def _fmt_num(val: Any, digits: int = 2) -> str:
    try:
        return f"{float(val):.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _truncate(text: Any, limit: int) -> str:
    raw = " ".join(str(text or "").split()).strip()
    if len(raw) <= limit:
        return raw
    return raw[: max(1, limit - 1)].rstrip() + "…"


def _gap_pill_meta(gap_status: str | None) -> tuple[str, str]:
    """Return (accent_hex, compact_label) for LINE Flex status pill."""
    norm = str(gap_status or "").upper().strip()
    if norm == "ACTIONABLE":
        return "#10B981", "ACTIONABLE"
    if norm == "WAIT_PULLBACK":
        return "#F59E0B", "WAIT PULLBACK"
    return "#64748B", "CHECK LIVE"


def _metric_row(label: str, value: str, value_color: str = "#FAFAFA") -> dict[str, Any]:
    return {
        "type": "box",
        "layout": "baseline",
        "spacing": "sm",
        "contents": [
            {
                "type": "text",
                "text": label,
                "color": "#A1A1AA",
                "size": "xs",
                "flex": 3,
            },
            {
                "type": "text",
                "text": value,
                "color": value_color,
                "size": "sm",
                "weight": "bold",
                "align": "end",
                "flex": 7,
            },
        ],
    }


def _sl_tp_row(stop_loss: str, target_price: str) -> dict[str, Any]:
    return {
        "type": "box",
        "layout": "baseline",
        "spacing": "sm",
        "contents": [
            {
                "type": "text",
                "text": "SL → TP",
                "color": "#A1A1AA",
                "size": "xs",
                "flex": 3,
            },
            {
                "type": "text",
                "size": "sm",
                "weight": "bold",
                "align": "end",
                "flex": 7,
                "contents": [
                    {"type": "span", "text": stop_loss, "color": "#F43F5E"},
                    {"type": "span", "text": " → ", "color": "#71717A"},
                    {"type": "span", "text": target_price, "color": "#10B981"},
                ],
            },
        ],
    }


def _build_score_strip(pick: dict[str, Any]) -> str:
    """Build 1-line score strip: Strategy · AI X/5 · ML XX%."""
    parts: list[str] = [str(pick.get("strategy_name") or "Rule Setup").strip()]

    report = pick.get("catalyst_report")
    if isinstance(report, dict) and report.get("status") == "ok":
        conviction = report.get("conviction_score")
        if conviction is not None:
            parts.append(f"AI {conviction}/5")

    meta_prob = pick.get("meta_prob")
    if meta_prob is not None:
        try:
            pct = round(float(meta_prob) * 100)
            parts.append(f"ML {pct}%")
        except (TypeError, ValueError):
            pass

    return _truncate(" · ".join(parts), 90)


def _build_ai_takeaway(pick: dict[str, Any]) -> str:
    """Return 1-2 short lines (<=110 chars) of high-level AI takeaway."""
    report = pick.get("catalyst_report")
    if isinstance(report, dict) and report.get("status") == "ok":
        summary = _truncate(report.get("catalyst_summary"), 110)
        if summary:
            return summary
    return "Technical setup only (Catalyst unavailable)"


def build_trade_plan_flex(
    pick: dict[str, Any],
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build a compact, executive high-level LINE Flex card (3-second mobile scan)."""
    symbol = str(pick.get("symbol") or "UNKNOWN").upper().strip()
    market = str(pick.get("market") or "US").upper().strip()
    entry_low = _fmt_price(pick.get("entry_low"))
    entry_high = _fmt_price(pick.get("entry_high"))
    stop_loss = _fmt_price(pick.get("stop_loss"))
    target_price = _fmt_price(pick.get("target_price"))

    # Show ONE final Net R:R (prefer effective_rr after gap check, else planned rr_ratio)
    raw_net_rr = (
        pick.get("effective_rr")
        if pick.get("effective_rr") is not None
        else pick.get("rr_ratio")
    )
    net_rr_str = _fmt_num(raw_net_rr, 2)
    try:
        net_rr_color = "#10B981" if float(raw_net_rr) >= 1.5 else "#F59E0B"
    except (TypeError, ValueError):
        net_rr_color = "#F59E0B"

    gap_accent, gap_label = _gap_pill_meta(pick.get("gap_status"))
    market_badge_text = "#10B981" if market == "CRYPTO" else "#F59E0B"
    score_strip = _build_score_strip(pick)
    ai_takeaway = _build_ai_takeaway(pick)
    picks_uri = f"{frontend_url.rstrip('/')}/picks?symbol={quote(symbol)}"

    bubble: dict[str, Any] = {
        "type": "bubble",
        "size": "kilo",
        "styles": {
            "header": {"backgroundColor": "#09090B"},
            "body": {"backgroundColor": "#111113"},
            "footer": {"backgroundColor": "#09090B"},
        },
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "spacing": "xs",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "alignItems": "center",
                    "spacing": "sm",
                    "contents": [
                        {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": gap_accent,
                            "cornerRadius": "4px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px",
                            "paddingTop": "2px",
                            "paddingBottom": "2px",
                            "flex": 0,
                            "contents": [
                                {
                                    "type": "text",
                                    "text": gap_label,
                                    "color": "#09090B",
                                    "size": "xxs",
                                    "weight": "bold",
                                }
                            ],
                        },
                        {
                            "type": "text",
                            "text": symbol,
                            "color": "#FAFAFA",
                            "size": "lg",
                            "weight": "bold",
                            "flex": 1,
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": "#18181B",
                            "borderColor": "#27272A",
                            "borderWidth": "1px",
                            "cornerRadius": "999px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px",
                            "paddingTop": "2px",
                            "paddingBottom": "2px",
                            "flex": 0,
                            "contents": [
                                {
                                    "type": "text",
                                    "text": market,
                                    "color": market_badge_text,
                                    "size": "xxs",
                                    "weight": "bold",
                                }
                            ],
                        },
                    ],
                },
                {
                    "type": "text",
                    "text": score_strip,
                    "color": "#A1A1AA",
                    "size": "xs",
                    "wrap": False,
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "14px",
            "spacing": "sm",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": [
                        _metric_row("Entry", f"{entry_low} – {entry_high}", "#FAFAFA"),
                        _sl_tp_row(stop_loss, target_price),
                        _metric_row("Net R:R", f"1 : {net_rr_str}", net_rr_color),
                    ],
                },
                {"type": "separator", "color": "#27272A"},
                {
                    "type": "text",
                    "text": ai_takeaway,
                    "color": "#D4D4D8",
                    "size": "xs",
                    "wrap": True,
                    "maxLines": 2,
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "10px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "color": "#27272A",
                    "height": "sm",
                    "action": {
                        "type": "uri",
                        "label": "Inspect Full Math →",
                        "uri": picks_uri,
                    },
                }
            ],
        },
    }

    alt_text = (
        f"[KAIRO] {gap_label} | {symbol} ({market}) "
        f"Entry {entry_low}-{entry_high} | Net R:R 1:{net_rr_str}"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }
