from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

from app.engine.us_calendar import count_us_trading_days_between


def _fmt_price(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "-"
    decimals = 4 if num < 10.0 else 2
    return f"{num:,.{decimals}f}"


def _fmt_plain_price(val: Any) -> str:
    """Return unformatted numeric price string (no commas or currency sign) for Dime! clipboard paste."""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    decimals = 4 if num < 10.0 else 2
    return f"{num:.{decimals}f}"


def _fmt_num(val: Any, digits: int = 2) -> str:
    try:
        return f"{float(val):.{digits}f}"
    except (TypeError, ValueError):
        return "-"


def _fmt_signed_usd(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "$0.00"
    sign = "+" if num >= 0 else "-"
    return f"{sign}${abs(num):,.2f}"


def _fmt_signed_pct(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "+0.00%"
    return f"{num:+.2f}%"


def _fmt_signed_r(val: Any) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "+0.00R"
    return f"{num:+.2f}R"


def _truncate(text: Any, limit: int) -> str:
    raw = " ".join(str(text or "").split()).strip()
    if len(raw) <= limit:
        return raw
    return raw[: max(1, limit - 3)].rstrip() + "..."


def _gap_pill_meta(gap_status: str | None) -> tuple[str, str]:
    """Return (accent_hex, compact_label) for LINE Flex status pill."""
    norm = str(gap_status or "").upper().strip()
    if norm == "ACTIONABLE":
        return "#10B981", "ACTIONABLE"
    if norm == "WAIT_PULLBACK":
        return "#F59E0B", "WAIT PULLBACK"
    return "#64748B", "CHECK LIVE"


def _exit_pill_meta(exit_reason: str | None) -> tuple[str, str]:
    """Return (accent_hex, label) for position exit trigger pill."""
    norm = str(exit_reason or "").upper().strip()
    if norm == "TP_HIT":
        return "#10B981", "EXIT: TP_HIT"
    if norm == "SL_HIT":
        return "#F43F5E", "EXIT: SL_HIT"
    if norm == "TIME_STOP_25TD":
        return "#F59E0B", "EXIT: TIME_STOP_25TD"
    return "#F59E0B", f"EXIT: {norm or 'TRIGGER'}"


def _clipboard_button(
    label: str,
    clipboard_text: str,
    *,
    color: str = "#18181B",
) -> dict[str, Any]:
    """Build a LINE Messaging API native Clipboard Action button."""
    safe_label = str(label or "Copy").strip()[:20]
    safe_text = str(clipboard_text or "").strip()[:1000]
    return {
        "type": "button",
        "style": "primary",
        "color": color,
        "height": "sm",
        "action": {
            "type": "clipboard",
            "label": safe_label,
            "clipboardText": safe_text,
        },
    }


def _uri_button(
    label: str,
    uri: str,
    *,
    color: str = "#27272A",
) -> dict[str, Any]:
    safe_label = str(label or "Open").strip()[:20]
    return {
        "type": "button",
        "style": "primary",
        "color": color,
        "height": "sm",
        "action": {
            "type": "uri",
            "label": safe_label,
            "uri": uri,
        },
    }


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


def _sl_tp_row(stop_loss: str, target_price: str) -> dict[str, Any]:
    return {
        "type": "box",
        "layout": "baseline",
        "spacing": "sm",
        "contents": [
            {
                "type": "text",
                "text": "SL -> TP",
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
                    {"type": "span", "text": " -> ", "color": "#71717A"},
                    {"type": "span", "text": target_price, "color": "#10B981"},
                ],
            },
        ],
    }


def _build_score_strip(pick: dict[str, Any]) -> str:
    """Build 1-line score strip: Strategy | AI X/5 | ML XX%."""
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


def _compute_hold_days(entry_date_raw: Any, exit_date_raw: Any) -> int:
    """Compute US trading days held between entry_date and exit_date (minimum 0)."""
    try:
        start_d = date.fromisoformat(str(entry_date_raw)[:10])
        end_d = date.fromisoformat(str(exit_date_raw)[:10])
        if end_d < start_d:
            return 0
        td = count_us_trading_days_between(start_d, end_d)
        return max(0, int(td))
    except Exception:
        return 0


def build_trade_plan_flex(
    pick: dict[str, Any],
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build executive Buy Signal LINE Flex card with /desk deep link and Clipboard actions."""
    symbol = str(pick.get("symbol") or "UNKNOWN").upper().strip()
    market = str(pick.get("market") or "US").upper().strip()
    entry_low = _fmt_price(pick.get("entry_low"))
    entry_high = _fmt_price(pick.get("entry_high"))
    stop_loss = _fmt_price(pick.get("stop_loss"))
    target_price = _fmt_price(pick.get("target_price"))
    sl_plain = _fmt_plain_price(pick.get("stop_loss")) or stop_loss
    tp_plain = _fmt_plain_price(pick.get("target_price")) or target_price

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
    desk_confirm_uri = (
        f"{frontend_url.rstrip('/')}/desk?symbol={quote(symbol)}&action=confirm"
    )

    clipboard_row = {
        "type": "box",
        "layout": "horizontal",
        "spacing": "xs",
        "contents": [
            _clipboard_button("Copy Ticker", symbol, color="#18181B"),
            _clipboard_button("Copy SL", sl_plain, color="#18181B"),
            _clipboard_button("Copy TP", tp_plain, color="#18181B"),
        ],
    }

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
            "spacing": "xs",
            "contents": [
                clipboard_row,
                _uri_button("Open Desk to Confirm", desk_confirm_uri, color="#27272A"),
            ],
        },
    }

    alt_text = (
        f"[KAIRO] {gap_label} | {symbol} ({market}) "
        f"Entry {entry_low}-{entry_high} | SL {stop_loss} | TP {target_price} | Net R:R 1:{net_rr_str}"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }


def build_entry_confirmed_flex(
    position: dict[str, Any],
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build green-accented Entry Confirmed Receipt Flex card with 1-tap SL/TP clipboard buttons."""
    symbol = str(position.get("symbol") or "UNKNOWN").upper().strip()
    actual_entry = _fmt_price(position.get("actual_entry_price"))
    stop_loss = _fmt_price(position.get("stop_loss"))
    target_price = _fmt_price(position.get("target_price"))
    sl_plain = _fmt_plain_price(position.get("stop_loss")) or stop_loss
    tp_plain = _fmt_plain_price(position.get("target_price")) or target_price
    notional = _fmt_price(position.get("notional_usd"))
    shares_str = _fmt_num(position.get("shares"), 4)
    ts_date = str(position.get("time_stop_date") or "-")[:10]
    ts_days = int(position.get("time_stop_trading_days") or 25)
    desk_uri = f"{frontend_url.rstrip('/')}/desk?symbol={quote(symbol)}"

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
                            "backgroundColor": "#10B981",
                            "cornerRadius": "4px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px",
                            "paddingTop": "2px",
                            "paddingBottom": "2px",
                            "flex": 0,
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "ENTRY CONFIRMED",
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
                            "borderColor": "#10B981",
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
                                    "text": "1-SLOT",
                                    "color": "#10B981",
                                    "size": "xxs",
                                    "weight": "bold",
                                }
                            ],
                        },
                    ],
                },
                {
                    "type": "text",
                    "text": "Pure 3-Exit Active (-2.0 ATR SL / +5.0 ATR TP)",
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
            "spacing": "xs",
            "contents": [
                _metric_row("Actual Entry", f"${actual_entry}", "#FAFAFA"),
                _metric_row("Size", f"{shares_str} sh (${notional})", "#D4D4D8"),
                _metric_row("Stop-Loss (-2 ATR)", f"${stop_loss}", "#F43F5E"),
                _metric_row("Target (+5 ATR)", f"${target_price}", "#10B981"),
                {"type": "separator", "color": "#27272A"},
                _metric_row("Time-Stop", f"{ts_date} ({ts_days}td)", "#F59E0B"),
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "10px",
            "spacing": "xs",
            "contents": [
                {
                    "type": "box",
                    "layout": "horizontal",
                    "spacing": "xs",
                    "contents": [
                        _clipboard_button("Copy SL", sl_plain, color="#18181B"),
                        _clipboard_button("Copy TP", tp_plain, color="#18181B"),
                    ],
                },
                _uri_button("Open Desk", desk_uri, color="#27272A"),
            ],
        },
    }

    alt_text = (
        f"[KAIRO] ENTRY CONFIRMED | {symbol} @ ${actual_entry} "
        f"({shares_str} sh / ${notional}) | SL ${stop_loss} | TP ${target_price} | TS {ts_date}"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }


def build_exit_trigger_flex(
    position: dict[str, Any],
    decision: Any,
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build color-coded Exit Trigger Flex card (TP_HIT, SL_HIT, TIME_STOP_25TD)."""
    symbol = str(position.get("symbol") or "UNKNOWN").upper().strip()
    entry_p = _fmt_price(position.get("actual_entry_price"))
    sl = _fmt_price(position.get("stop_loss"))
    tp = _fmt_price(position.get("target_price"))
    ts_date = str(position.get("time_stop_date") or "-")[:10]

    if isinstance(decision, dict):
        exit_reason = str(decision.get("exit_reason") or "EXIT")
        trigger_raw = decision.get("trigger_price")
        est_usd_raw = decision.get("est_pnl_usd")
        est_pct_raw = decision.get("est_pnl_pct")
        est_r_raw = decision.get("est_r")
    else:
        exit_reason = str(getattr(decision, "exit_reason", None) or "EXIT")
        trigger_raw = getattr(decision, "trigger_price", None)
        est_usd_raw = getattr(decision, "est_pnl_usd", None)
        est_pct_raw = getattr(decision, "est_pnl_pct", None)
        est_r_raw = getattr(decision, "est_r", None)

    accent_hex, header_pill = _exit_pill_meta(exit_reason)
    trigger_str = _fmt_price(trigger_raw)
    est_usd_str = _fmt_signed_usd(est_usd_raw)
    est_pct_str = _fmt_signed_pct(est_pct_raw)
    est_r_str = _fmt_signed_r(est_r_raw)
    try:
        pnl_color = "#10B981" if float(est_usd_raw or 0.0) >= 0.0 else "#F43F5E"
    except (TypeError, ValueError):
        pnl_color = "#FAFAFA"

    desk_close_uri = (
        f"{frontend_url.rstrip('/')}/desk?symbol={quote(symbol)}&action=close"
    )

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
                            "backgroundColor": accent_hex,
                            "cornerRadius": "4px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px",
                            "paddingTop": "2px",
                            "paddingBottom": "2px",
                            "flex": 0,
                            "contents": [
                                {
                                    "type": "text",
                                    "text": header_pill,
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
                    ],
                },
                {
                    "type": "text",
                    "text": f"US Conviction Desk | Reason: {exit_reason}",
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
            "spacing": "xs",
            "contents": [
                _metric_row("Trigger Price", f"${trigger_str}", accent_hex),
                _metric_row("Actual Entry", f"${entry_p}", "#D4D4D8"),
                _metric_row("Est. Net PnL", f"{est_usd_str} ({est_pct_str})", pnl_color),
                _metric_row("Est. R-Multiple", est_r_str, pnl_color),
                {"type": "separator", "color": "#27272A"},
                _metric_row("Plan Levels", f"SL ${sl} | TP ${tp}", "#A1A1AA"),
                _metric_row("Time-Stop", ts_date, "#A1A1AA"),
                {
                    "type": "text",
                    "text": "Execute sell order on Dime!, then confirm close on /desk.",
                    "color": "#D4D4D8",
                    "size": "xs",
                    "wrap": True,
                    "margin": "sm",
                },
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "10px",
            "spacing": "xs",
            "contents": [
                _clipboard_button("Copy Ticker", symbol, color="#18181B"),
                _uri_button("Open Desk to Close", desk_close_uri, color="#27272A"),
            ],
        },
    }

    alt_text = (
        f"[KAIRO] EXIT ALERT: {exit_reason} | {symbol} @ ${trigger_str} "
        f"| Est. {est_usd_str} ({est_pct_str}, {est_r_str})"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }


def build_position_closed_flex(
    position: dict[str, Any],
    pnl: dict[str, Any] | None = None,
    frontend_url: str = "http://127.0.0.1:3000",
) -> dict[str, Any]:
    """Build Position Closed Receipt Flex card summarizing realized PnL, hold days, and exit reason."""
    symbol = str(position.get("symbol") or "UNKNOWN").upper().strip()
    entry_p = _fmt_price(position.get("actual_entry_price"))
    exit_p = _fmt_price(position.get("actual_exit_price"))

    pnl_src = pnl or {}
    realized_usd_raw = pnl_src.get("realized_pnl_usd", position.get("realized_pnl_usd"))
    realized_pct_raw = pnl_src.get("realized_pnl_pct", position.get("realized_pnl_pct"))
    realized_r_raw = pnl_src.get("realized_r", position.get("realized_r"))
    fee_usd_raw = pnl_src.get("dime_fee_usd", position.get("dime_fee_usd"))
    close_reason = str(position.get("close_reason") or "MANUAL_CLOSE").upper().strip()
    used_free_leg = bool(position.get("used_free_quota_leg"))
    hold_td = _compute_hold_days(
        position.get("entry_date"),
        position.get("actual_exit_date"),
    )

    try:
        is_win = float(realized_usd_raw or 0.0) >= 0.0
    except (TypeError, ValueError):
        is_win = True
    accent_hex = "#10B981" if is_win else "#F43F5E"

    realized_usd_str = _fmt_signed_usd(realized_usd_raw)
    realized_pct_str = _fmt_signed_pct(realized_pct_raw)
    realized_r_str = _fmt_signed_r(realized_r_raw)
    fee_str = f"${_fmt_price(fee_usd_raw)}" + (" (Free Leg)" if used_free_leg else "")
    desk_uri = f"{frontend_url.rstrip('/')}/desk"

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
                            "backgroundColor": accent_hex,
                            "cornerRadius": "4px",
                            "paddingStart": "8px",
                            "paddingEnd": "8px",
                            "paddingTop": "2px",
                            "paddingBottom": "2px",
                            "flex": 0,
                            "contents": [
                                {
                                    "type": "text",
                                    "text": "POSITION CLOSED",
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
                                    "text": "SLOT FREE",
                                    "color": "#A1A1AA",
                                    "size": "xxs",
                                    "weight": "bold",
                                }
                            ],
                        },
                    ],
                },
                {
                    "type": "text",
                    "text": f"Exit Reason: {close_reason}",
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
            "spacing": "xs",
            "contents": [
                _metric_row("Entry -> Exit", f"${entry_p} -> ${exit_p}", "#FAFAFA"),
                _metric_row(
                    "Realized Net PnL",
                    f"{realized_usd_str} ({realized_pct_str})",
                    accent_hex,
                ),
                _metric_row("Realized R", realized_r_str, accent_hex),
                _metric_row("Hold Duration", f"{hold_td} US td", "#D4D4D8"),
                {"type": "separator", "color": "#27272A"},
                _metric_row("Dime! Fee", fee_str, "#A1A1AA"),
            ],
        },
        "footer": {
            "type": "box",
            "layout": "vertical",
            "paddingAll": "10px",
            "contents": [
                _uri_button("View Desk Ledger", desk_uri, color="#27272A"),
            ],
        },
    }

    alt_text = (
        f"[KAIRO] POSITION CLOSED | {symbol} {realized_usd_str} "
        f"({realized_pct_str}, {realized_r_str}) | {hold_td}td | {close_reason}"
    )
    return {
        "type": "flex",
        "altText": alt_text[:400],
        "contents": bubble,
    }


__all__ = [
    "build_entry_confirmed_flex",
    "build_exit_trigger_flex",
    "build_position_closed_flex",
    "build_trade_plan_flex",
]
