from __future__ import annotations

from typing import Any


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


def _fmt_gap_pct(val: Any) -> str:
    try:
        pct = float(val) * 100.0
    except (TypeError, ValueError):
        return "—"
    return f"{pct:+.2f}%"


def _truncate(text: Any, limit: int) -> str:
    raw = str(text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[: max(1, limit - 1)].rstrip() + "…"


def _gap_badge_meta(gap_status: str | None) -> tuple[str, str]:
    """Return (accent_hex, label) for LINE Flex header driven by gap_status."""
    norm = str(gap_status or "").upper().strip()
    if norm == "ACTIONABLE":
        return "#10B981", "ACTIONABLE SETUP"
    if norm == "WAIT_PULLBACK":
        return "#F59E0B", "WAIT PULLBACK - DO NOT CHASE"
    return "#64748B", "CHECK LIVE PRICE"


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
                "flex": 4,
            },
            {
                "type": "text",
                "text": value,
                "color": value_color,
                "size": "sm",
                "weight": "bold",
                "align": "end",
                "flex": 6,
            },
        ],
    }


def _build_catalyst_section(pick: dict[str, Any]) -> list[dict[str, Any]]:
    """Build concise, safely-truncated Catalyst Thesis blocks for LINE Flex."""
    report = pick.get("catalyst_report")
    if not isinstance(report, dict) or report.get("status") != "ok":
        return [
            {
                "type": "text",
                "text": "Technical setup only (Catalyst unavailable)",
                "color": "#71717A",
                "size": "xs",
                "wrap": True,
            }
        ]

    blocks: list[dict[str, Any]] = []
    conviction = report.get("conviction_score")
    flags = report.get("risk_flags")
    flag_str = ""
    if isinstance(flags, list) and flags:
        clean_flags = [str(f).strip() for f in flags if str(f).strip()][:3]
        if clean_flags:
            flag_str = f" · {', '.join(clean_flags)}"

    header_label = (
        f"AI Catalyst · Conviction: {conviction}/5{flag_str}"
        if conviction is not None
        else f"AI Catalyst{flag_str}"
    )
    blocks.append(
        {
            "type": "text",
            "text": _truncate(header_label, 100),
            "color": "#FAFAFA",
            "size": "xs",
            "weight": "bold",
            "wrap": True,
        }
    )

    summary = _truncate(report.get("catalyst_summary"), 220)
    if summary:
        blocks.append(
            {
                "type": "text",
                "text": summary,
                "color": "#D4D4D8",
                "size": "xs",
                "wrap": True,
            }
        )

    bull_case = report.get("bull_case")
    if isinstance(bull_case, list):
        for item in [str(b).strip() for b in bull_case if str(b).strip()][:2]:
            blocks.append(
                {
                    "type": "text",
                    "text": f"+ {_truncate(item, 140)}",
                    "color": "#10B981",
                    "size": "xxs",
                    "wrap": True,
                }
            )

    bear_case = report.get("bear_case")
    if isinstance(bear_case, list):
        for item in [str(b).strip() for b in bear_case if str(b).strip()][:2]:
            blocks.append(
                {
                    "type": "text",
                    "text": f"- {_truncate(item, 140)}",
                    "color": "#F43F5E",
                    "size": "xxs",
                    "wrap": True,
                }
            )

    invalidation = _truncate(report.get("invalidation_trigger"), 160)
    if invalidation:
        blocks.append(
            {
                "type": "text",
                "text": f"Invalidation: {invalidation}",
                "color": "#F59E0B",
                "size": "xxs",
                "wrap": True,
            }
        )

    return blocks


def build_trade_plan_flex(
    pick: dict[str, Any],
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build a dark-styled LINE Flex Message bubble for a Kairo trade plan."""
    symbol = str(pick.get("symbol") or "UNKNOWN").upper()
    market = str(pick.get("market") or "US").upper()
    strategy = str(pick.get("strategy_name") or "Rule Setup")
    win_prob = _fmt_num(pick.get("win_prob"), 1)
    entry_low = _fmt_price(pick.get("entry_low"))
    entry_high = _fmt_price(pick.get("entry_high"))
    stop_loss = _fmt_price(pick.get("stop_loss"))
    target_price = _fmt_price(pick.get("target_price"))
    rr_ratio = _fmt_num(pick.get("rr_ratio"), 2)
    picks_uri = f"{frontend_url.rstrip('/')}/picks"

    gap_accent, gap_label = _gap_badge_meta(pick.get("gap_status"))
    market_badge_bg = "#18181B"
    market_badge_text = "#10B981" if market == "CRYPTO" else "#F59E0B"

    metric_rows: list[dict[str, Any]] = [
        _metric_row("Entry Zone", f"{entry_low} – {entry_high}", "#FAFAFA"),
        _metric_row("Stop-Loss", stop_loss, "#F43F5E"),
        _metric_row("Target Price", target_price, "#10B981"),
        _metric_row("Planned R:R", f"1 : {rr_ratio}", "#F59E0B"),
    ]

    live_price = pick.get("live_price_at_check")
    gap_pct = pick.get("gap_pct")
    effective_rr = pick.get("effective_rr")

    if live_price is not None:
        metric_rows.append(_metric_row("Live Price", _fmt_price(live_price), "#FAFAFA"))
    if gap_pct is not None:
        gap_color = "#10B981" if float(gap_pct) <= 0.02 else "#F59E0B"
        metric_rows.append(_metric_row("Gap %", _fmt_gap_pct(gap_pct), gap_color))
    if effective_rr is not None:
        eff_color = "#10B981" if float(effective_rr) >= 1.5 else "#F59E0B"
        metric_rows.append(
            _metric_row("Effective R:R", f"1 : {_fmt_num(effective_rr, 2)}", eff_color)
        )

    catalyst_blocks = _build_catalyst_section(pick)

    bubble: dict[str, Any] = {
        "type": "bubble",
        "size": "mega",
        "styles": {
            "header": {"backgroundColor": "#09090B"},
            "body": {"backgroundColor": "#111113"},
            "footer": {"backgroundColor": "#09090B"},
        },
        "header": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "spacing": "sm",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "backgroundColor": gap_accent,
                    "cornerRadius": "4px",
                    "paddingStart": "10px",
                    "paddingEnd": "10px",
                    "paddingTop": "4px",
                    "paddingBottom": "4px",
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
                    "type": "box",
                    "layout": "horizontal",
                    "alignItems": "center",
                    "contents": [
                        {
                            "type": "text",
                            "text": symbol,
                            "color": "#FAFAFA",
                            "size": "xl",
                            "weight": "bold",
                            "flex": 1,
                        },
                        {
                            "type": "box",
                            "layout": "vertical",
                            "backgroundColor": market_badge_bg,
                            "borderColor": "#27272A",
                            "borderWidth": "1px",
                            "cornerRadius": "999px",
                            "paddingStart": "10px",
                            "paddingEnd": "10px",
                            "paddingTop": "3px",
                            "paddingBottom": "3px",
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
                    "text": f"{strategy} · Win Prob {win_prob}%",
                    "color": "#A1A1AA",
                    "size": "xs",
                },
            ],
        },
        "body": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "16px",
            "spacing": "md",
            "contents": [
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "sm",
                    "contents": metric_rows,
                },
                {"type": "separator", "color": "#27272A"},
                {
                    "type": "box",
                    "layout": "vertical",
                    "spacing": "xs",
                    "contents": catalyst_blocks,
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "12px",
            "contents": [
                {
                    "type": "button",
                    "style": "primary",
                    "color": "#27272A",
                    "height": "sm",
                    "action": {
                        "type": "uri",
                        "label": "Open in Kairo Picks",
                        "uri": picks_uri,
                    },
                }
            ],
        },
    }

    alt_text = (
        f"[KAIRO] {gap_label} | {symbol} ({market}) "
        f"Entry {entry_low}-{entry_high} | R:R 1:{rr_ratio}"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }
