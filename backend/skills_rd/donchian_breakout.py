from __future__ import annotations

from typing import Any

from app.engine.rules.ema_pullback import compute_atr, compute_ema
from app.engine.skill_registry import SkillMetadata


def _normalize_market(asset_class: str) -> str:
    norm = asset_class.upper().strip()
    if norm in ("US", "US_EQUITY", "EQUITY", "STOCK", "ETF"):
        return "US"
    if norm == "CRYPTO":
        return "CRYPTO"
    return norm


class DonchianBreakoutSkill:
    """Experimental R&D zero-look-ahead 20-bar Donchian breakout strategy."""

    metadata = SkillMetadata(
        skill_id="donchian_breakout_rd",
        name="Donchian 20-Bar Breakout (R&D)",
        version="0.1.0",
        source="skills_rd",
        description=(
            "Experimental breakout: Close > prior 20-bar high while Close > EMA50, "
            "with swing/ATR stop-loss and >= 2.2R target."
        ),
        enabled_for_live=False,
    )

    def evaluate(
        self,
        candles: list[dict[str, Any]],
        symbol: str,
        asset_class: str,
    ) -> dict[str, Any] | None:
        market_norm = _normalize_market(asset_class)
        if market_norm not in ("US", "CRYPTO"):
            return None
        if len(candles) < 55:
            return None

        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        lows = [float(c["low"]) for c in candles]

        ema50_series = compute_ema(closes, 50)
        atr14 = compute_atr(candles, 14)
        if not ema50_series or atr14 is None or atr14 <= 0.0:
            return None

        close = closes[-1]
        ema50 = ema50_series[-1]
        prior_high_20 = max(highs[-21:-1])

        # Strictly zero-look-ahead breakout condition
        if not (close > prior_high_20 and close > ema50):
            return None

        decimals = 4 if close < 10.0 else 2
        entry_low = round(prior_high_20, decimals)
        entry_high = round(max(close, prior_high_20) + 0.15 * atr14, decimals)
        if entry_high < entry_low:
            entry_high = entry_low

        swing_low = min(lows[-10:])
        atr_stop = entry_low - 1.5 * atr14
        raw_stop = min(swing_low, atr_stop) if swing_low < entry_low else atr_stop
        stop_loss = round(raw_stop, decimals)

        risk = entry_high - stop_loss
        if stop_loss <= 0.0 or risk <= 0.0:
            return None

        target_price = round(entry_high + 2.5 * risk, decimals)
        rr_ratio = round((target_price - entry_high) / risk, 2)

        breakout_strength_atr = (close - prior_high_20) / atr14
        trend_spread_pct = ((close - ema50) / ema50) * 100.0
        win_prob = round(
            min(
                74.0,
                max(54.0, 56.0 + min(8.0, trend_spread_pct * 1.5) + min(6.0, breakout_strength_atr * 3.0)),
            ),
            2,
        )

        catalyst_summary = (
            f"Donchian 20-bar breakout: Close {close:.{decimals}f} > 20-bar High "
            f"{prior_high_20:.{decimals}f} & EMA50 {ema50:.{decimals}f}, "
            f"ATR(14) {atr14:.{decimals}f}."
        )

        return {
            "symbol": symbol.upper().strip(),
            "market": market_norm,
            "strategy_name": self.metadata.name,
            "win_prob": win_prob,
            "entry_low": entry_low,
            "entry_high": entry_high,
            "stop_loss": stop_loss,
            "target_price": target_price,
            "rr_ratio": rr_ratio,
            "catalyst_summary": catalyst_summary,
            "indicators": {
                "close": round(close, decimals),
                "prior_high_20": round(prior_high_20, decimals),
                "ema50": round(ema50, decimals),
                "atr14": round(atr14, decimals),
            },
        }
