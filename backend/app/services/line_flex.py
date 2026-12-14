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
    catalyst = str(
        pick.get("catalyst_summary") or "Rule-based setup passed Kairo risk gate."
    )[:260]
    picks_uri = f"{frontend_url.rstrip('/')}/picks"

    market_badge_bg = "#18181B"
    market_badge_text = "#10B981" if market == "CRYPTO" else "#F59E0B"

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
            "spacing": "xs",
            "contents": [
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
                    "contents": [
                        _metric_row("Entry Zone", f"{entry_low} – {entry_high}", "#FAFAFA"),
                        _metric_row("Stop-Loss", stop_loss, "#F43F5E"),
                        _metric_row("Target Price", target_price, "#10B981"),
                        _metric_row("Risk / Reward", f"1 : {rr_ratio}", "#F59E0B"),
                    ],
                },
                {"type": "separator", "color": "#27272A"},
                {
                    "type": "text",
                    "text": catalyst,
                    "color": "#D4D4D8",
                    "size": "xs",
                    "wrap": True,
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

    alt_text = f"[KAIRO] {symbol} ({market}) Entry {entry_low}-{entry_high} | R:R 1:{rr_ratio}"
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }
