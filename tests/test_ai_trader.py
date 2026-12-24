"""Tests for the DeepSeek AI Trader, live research tools, and 5-minute deadline guard."""

from __future__ import annotations

import json
from datetime import date, timedelta

from sentinel import ai_tools, ai_trader, alerts
from sentinel.paper import summarize_portfolio
from sentinel.positions import Position


def _bars(start: date, closes: list[float]) -> list[dict]:
    return [
        {
            "date": start + timedelta(days=i),
            "open": c - 0.5,
            "high": c + 1.0,
            "low": c - 1.0,
            "close": c,
            "volume": 1000.0 + i * 20,
        }
        for i, c in enumerate(closes)
    ]


# --- Research tools ---


def test_ssrf_guard_blocks_private_and_non_http_urls():
    assert ai_tools._is_safe_public_url("http://127.0.0.1/admin") is False
    assert ai_tools._is_safe_public_url("http://localhost:8080") is False
    assert ai_tools._is_safe_public_url("http://169.254.169.254/latest/meta-data/") is False
    assert ai_tools._is_safe_public_url("file:///etc/passwd") is False
    assert ai_tools._is_safe_public_url("ftp://example.com/a") is False


def test_get_stock_candles_normalizes_and_slices():
    candles = {"NSE:INFY": _bars(date(2026, 11, 1), [100.0 + i for i in range(50)])}
    res = ai_tools.get_stock_candles(candles, "INFY", days=10)
    assert res["symbol"] == "NSE:INFY"
    assert res["count"] == 10
    assert res["candles"][-1]["close"] == 149.0


def test_ddg_and_google_news_parsers(monkeypatch):
    rss = (
        '<?xml version="1.0"?><rss><channel>'
        "<item><title>Sonata jumps 10%</title><link>https://example.com/n1</link>"
        "<pubDate>Thu, 24 Dec 2026</pubDate><source>ET</source></item>"
        "</channel></rss>"
    )
    ddg_html = (
        '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fw1">'
        "Sonata Q2 Results</a>"
        '<a class="result__snippet">Revenue grew 35% YoY.</a>'
    )

    class _Resp:
        def __init__(self, text: str) -> None:
            self.text = text

        def raise_for_status(self) -> None:
            return None

    def fake_get(url, **kwargs):
        return _Resp(rss if "news.google.com" in url else ddg_html)

    monkeypatch.setattr(ai_tools.httpx, "get", fake_get)
    out = ai_tools.web_search("SONA NSE results", max_results=3)
    assert out["news"][0]["title"] == "Sonata jumps 10%"
    assert out["web"][0]["url"] == "https://example.com/w1"
    assert "35%" in out["web"][0]["snippet"]


# --- Portfolio ledger, stop enforcement, and decision validation ---


def test_enforce_ai_stops_uses_realistic_gap_down_fill():
    pos = Position(
        symbol="NSE:ABC",
        setup="deepseek",
        entered_on=date(2026, 12, 10),
        entry_price=200.0,
        stop=190.0,
        qty=50,
    )
    candles = {
        "NSE:ABC": [
            {"date": date(2026, 12, 15), "open": 184.0, "high": 188.0, "low": 182.0, "close": 186.0, "volume": 5000.0}
        ]
    }
    actions = ai_trader.enforce_ai_stops([pos], candles)
    assert pos.status == "exited"
    assert pos.exit_price == 184.0  # gap-down open, not optimistic 190 stop
    assert len(actions) == 1


def test_apply_ai_decisions_validates_universe_stops_cash_and_raises():
    today = date(2026, 12, 24)
    candles = {
        "NSE:GOOD": _bars(date(2026, 12, 20), [95.0, 97.0, 98.0, 99.0, 100.0]),
        "NSE:BADSTOP": _bars(date(2026, 12, 20), [95.0, 97.0, 98.0, 99.0, 100.0]),
        "NSE:OPEN1": _bars(date(2026, 12, 20), [100.0, 105.0, 110.0, 115.0, 120.0]),
    }
    positions = [
        Position(
            symbol="NSE:OPEN1",
            setup="deepseek",
            entered_on=date(2026, 12, 1),
            entry_price=100.0,
            stop=95.0,
            qty=100,
            last_price=120.0,
        )
    ]
    decisions = {
        "buys": [
            {"symbol": "NSE:GOOD", "stop": 93.0, "thesis": "Strong earnings + tight base."},
            {"symbol": "NSE:BADSTOP", "stop": 105.0, "thesis": "Invalid stop above close."},
            {"symbol": "NSE:OUTSIDE", "stop": 50.0, "thesis": "Not in watchlist."},
        ],
        "updates": [
            {"symbol": "NSE:OPEN1", "new_stop": 110.0, "reason": "Locking in gains."},
        ],
        "exits": [],
        "market_note": "Selective breakouts today.",
    }
    opened, actions, note = ai_trader.apply_ai_decisions(
        decisions,
        positions,
        candles,
        {"NSE:GOOD": date(2026, 9, 10)},
        today,
        allowed_buy_symbols={"NSE:GOOD", "NSE:BADSTOP"},
    )
    assert [p.symbol for p in opened] == ["NSE:GOOD"]
    assert opened[0].qty == 100
    assert opened[0].stop == 93.0
    assert positions[0].stop == 110.0
    assert [a["kind"] for a in actions] == ["stop_raised"]
    assert note == "Selective breakouts today."


# --- Bounded agent loop & hard deadline ---


def test_run_ai_trader_researches_and_locks_trade(monkeypatch, tmp_path):
    today = date(2026, 12, 24)
    candles = {"NSE:NEWIPO": _bars(date(2026, 11, 1), [100.0 + i for i in range(54)])}
    calls = {"n": 0}

    def fake_deepseek(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "reasoning_content": "Let me inspect NEWIPO's recent daily candles.",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "tc_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_stock_candles",
                                        "arguments": json.dumps({"symbol": "NSE:NEWIPO", "days": 10}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        # Verify reasoning_content from thinking mode is preserved in multi-turn history.
        assistant_msgs = [m for m in kwargs["messages"] if m.get("role") == "assistant"]
        assert assistant_msgs and assistant_msgs[-1].get("reasoning_content")
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "tc_2",
                                "type": "function",
                                "function": {
                                    "name": "lock_decisions",
                                    "arguments": json.dumps(
                                        {
                                            "buys": [
                                                {
                                                    "symbol": "NSE:NEWIPO",
                                                    "stop": 145.0,
                                                    "thesis": "Clean uptrend and volume.",
                                                }
                                            ],
                                            "updates": [],
                                            "exits": [],
                                            "market_note": "Bought NEWIPO after checking candles.",
                                        }
                                    ),
                                },
                            }
                        ],
                    }
                }
            ]
        }

    monkeypatch.setattr(ai_trader, "_call_deepseek", fake_deepseek)
    positions: list[Position] = []
    run = ai_trader.run_ai_trader(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
        time_budget_seconds=300,
        watchlist_symbols=["NSE:NEWIPO"],
        candles=candles,
        listed_on_by_symbol={"NSE:NEWIPO": date(2026, 9, 10)},
        deterministic_triggers=[],
        positions=positions,
        scan_day=today,
    )
    assert run.error is None
    assert run.timed_out is False
    assert run.tool_calls == 1
    assert len(run.opened) == 1
    assert run.opened[0].symbol == "NSE:NEWIPO"

    ai_trader.save_ai_positions(str(tmp_path), positions)
    reloaded = ai_trader.load_ai_positions(str(tmp_path))
    assert len(reloaded) == 1
    assert reloaded[0].note == "Clean uptrend and volume."


def test_run_ai_trader_forces_lock_when_deadline_is_close(monkeypatch):
    today = date(2026, 12, 24)
    candles = {"NSE:NEWIPO": _bars(date(2026, 11, 1), [100.0 + i for i in range(54)])}
    seen_choices = []

    # Simulate clock advancing so remaining time is inside the wrap-up window on round 1.
    ticks = iter([0.0, 290.0, 291.0, 292.0, 293.0])
    monkeypatch.setattr(ai_trader.time, "monotonic", lambda: next(ticks))

    def fake_deepseek(**kwargs):
        seen_choices.append(kwargs["tool_choice"])
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "tc_lock",
                                "type": "function",
                                "function": {
                                    "name": "lock_decisions",
                                    "arguments": json.dumps(
                                        {"buys": [], "updates": [], "exits": [], "market_note": "Holding cash."}
                                    ),
                                },
                            }
                        ],
                    }
                }
            ]
        }

    monkeypatch.setattr(ai_trader, "_call_deepseek", fake_deepseek)
    run = ai_trader.run_ai_trader(
        api_key="sk-test",
        base_url="https://api.deepseek.com",
        model="deepseek-flash",
        time_budget_seconds=300,
        watchlist_symbols=["NSE:NEWIPO"],
        candles=candles,
        listed_on_by_symbol={},
        deterministic_triggers=[],
        positions=[],
        scan_day=today,
    )
    assert seen_choices == [{"type": "function", "function": {"name": "lock_decisions"}}]
    assert run.market_note == "Holding cash."
    assert run.timed_out is False


def test_ai_alerts_and_head_to_head_scorecard():
    pos = Position(
        symbol="NSE:M&M",
        setup="deepseek",
        entered_on=date(2026, 12, 24),
        entry_price=3000.0,
        stop=2850.0,
        qty=3,
        last_price=3150.0,
        note="Strong SUV demand & clean breakout.",
    )
    msg = alerts.ai_entry(pos)
    assert "🤖 <b>DeepSeek bought M&amp;M</b>" in msg
    assert "Strong SUV demand" in msg
    assert "Buy 3 shares" in msg

    mech = summarize_portfolio([], as_of=date(2026, 12, 25))
    ai_sum = summarize_portfolio([pos], as_of=date(2026, 12, 25))
    card = alerts.weekly_scorecard(date(2026, 12, 25), mech, ai_paper=ai_sum)
    assert "⚔️ <b>Mechanical vs. DeepSeek AI:</b>" in card
    assert "🤖 DeepSeek:" in card
