from app.services.line_client import LinePushClient
from app.services.line_flex import build_trade_plan_flex


def test_build_trade_plan_flex_structure() -> None:
    pick = {
        "symbol": "NVDA",
        "market": "US",
        "strategy_name": "EMA20/50 Pullback",
        "win_prob": 68.5,
        "entry_low": 134.2,
        "entry_high": 136.0,
        "stop_loss": 129.5,
        "target_price": 152.25,
        "rr_ratio": 2.5,
        "catalyst_summary": "Uptrend pullback holding EMA20 with healthy RSI(14) at 54.2.",
    }
    msg = build_trade_plan_flex(pick, frontend_url="https://kairo.example.com")

    assert msg["type"] == "flex"
    assert "NVDA" in msg["altText"]
    assert len(msg["altText"]) <= 400

    bubble = msg["contents"]
    assert bubble["type"] == "bubble"
    assert "header" in bubble
    assert "body" in bubble
    assert "footer" in bubble

    # Verify CTA URI button points to ${FRONTEND_URL}/picks
    footer_btn = bubble["footer"]["contents"][0]
    assert footer_btn["type"] == "button"
    assert footer_btn["action"]["type"] == "uri"
    assert footer_btn["action"]["uri"] == "https://kairo.example.com/picks"


def test_line_push_client_graceful_dry_run() -> None:
    with LinePushClient(channel_access_token="") as client:
        assert client.is_dry_run is True
        result = client.push_messages("U123456", [{"type": "text", "text": "hello"}])
        assert result["status"] == "dry_run"
        assert result["message_count"] == 1
