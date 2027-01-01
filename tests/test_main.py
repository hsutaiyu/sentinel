"""End-to-end orchestration test: universe -> detector -> position -> messages.

Monkeypatches the network/telegram boundaries but exercises the real wiring in
``main._run`` (scan dispatch, position opening, state persistence, message
building).
"""

from __future__ import annotations

from datetime import date

import sentinel.main as m
from sentinel.positions import load_positions
from sentinel.strategies import StrategyConfig, Trigger


def _run_with_fakes(monkeypatch, tmp_path, trigger=None) -> list[str]:
    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    monkeypatch.setattr(m, "settings", _FakeSettings())
    listed = date(2026, 6, 19)
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: {
            "ipo_base": (["NSE:NEWIPO"], {"NSE:NEWIPO": listed}),
            "darvas": ([], {}),
        },
    )
    monkeypatch.setattr(m, "download_candles", lambda symbols, **k: {})
    monkeypatch.setattr(
        m, "load_strategy_configs", lambda d: [StrategyConfig(name="ipo", strategy="ipo_base_breakout")]
    )
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: ([trigger] if trigger else []))
    return m._run(send=False, today=date(2026, 12, 24))  # Thursday (non-Friday)


def test_run_opens_position_and_builds_messages(monkeypatch, tmp_path):
    trigger = Trigger(
        setup="ipo_base",
        symbol="NSE:NEWIPO",
        meta={
            "close": 131.0,
            "pivot": 130.0,
            "stop": 124.0,
            "vol_ratio": 2.5,
            "listed_on": date(2026, 6, 19),
            "age_days": 59,
        },
    )
    messages = _run_with_fakes(monkeypatch, tmp_path, trigger=trigger)

    assert len(messages) == 2  # entry + digest (not a Friday)
    assert any("🚀" in msg and "NEWIPO broke out" in msg for msg in messages)
    assert any("📊" in msg for msg in messages)

    positions = load_positions(str(tmp_path))
    assert len(positions) == 1
    assert positions[0].symbol == "NSE:NEWIPO"
    assert positions[0].stop == 124.0


def test_run_with_no_triggers_still_digests(monkeypatch, tmp_path):
    messages = _run_with_fakes(monkeypatch, tmp_path, trigger=None)

    assert len(messages) == 1  # digest only
    assert "📊" in messages[0]
    assert "nothing new" in messages[0]
    assert load_positions(str(tmp_path)) == []


def test_open_positions_outside_universe_still_get_candles(monkeypatch, tmp_path):
    """An open position that aged out of the watchlist must keep being tracked."""
    from sentinel.positions import Position, save_positions

    save_positions(
        str(tmp_path),
        [Position(symbol="NSE:OLDCO", setup="ipo_base", entered_on=date(2026, 11, 2), entry_price=100.0, stop=95.0)],
    )

    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    seen: list[str] = []
    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: {
            "ipo_base": (["NSE:NEWIPO"], {"NSE:NEWIPO": date(2026, 9, 1)}),
            "darvas": ([], {}),
        },
    )
    monkeypatch.setattr(m, "download_candles", lambda symbols, **k: seen.extend(symbols) or {})
    monkeypatch.setattr(m, "load_strategy_configs", lambda d: [])
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: [])

    m._run(send=False)

    assert seen == ["NSE:NEWIPO", "NSE:OLDCO"]


def test_holiday_stale_candles_skip_scan_quietly(monkeypatch, tmp_path):
    """When latest candles were already processed (NSE holiday or duplicate run), skip quietly."""
    from sentinel.positions import save_positions

    yesterday = date(2026, 12, 24)
    today = date(2026, 12, 25)  # holiday
    save_positions(str(tmp_path), [], last_candle_date=yesterday)

    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: {
            "ipo_base": (["NSE:NEWIPO"], {"NSE:NEWIPO": date(2026, 9, 15)}),
            "darvas": ([], {}),
        },
    )
    monkeypatch.setattr(
        m,
        "download_candles",
        lambda symbols, **k: {
            "NSE:NEWIPO": [{"date": yesterday, "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}]
        },
    )
    monkeypatch.setattr(
        m, "load_strategy_configs", lambda d: [StrategyConfig(name="ipo", strategy="ipo_base_breakout")]
    )
    called = {"scan": False}
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: called.update(scan=True) or [])

    messages = m._run(send=False, today=today)
    assert messages == []
    assert called["scan"] is False


def test_delayed_cron_past_midnight_still_processes_unseen_session(monkeypatch, tmp_path):
    """If GitHub Actions delays a cron past midnight IST, still process the new session."""
    from sentinel.positions import load_last_candle_date, save_positions

    prev_session = date(2026, 12, 22)
    session = date(2026, 12, 23)
    next_morning = date(2026, 12, 24)
    save_positions(str(tmp_path), [], last_candle_date=prev_session)

    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: {
            "ipo_base": (["NSE:NEWIPO"], {"NSE:NEWIPO": date(2026, 9, 15)}),
            "darvas": ([], {}),
        },
    )
    monkeypatch.setattr(
        m,
        "download_candles",
        lambda symbols, **k: {
            "NSE:NEWIPO": [{"date": session, "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}]
        },
    )
    monkeypatch.setattr(
        m, "load_strategy_configs", lambda d: [StrategyConfig(name="ipo", strategy="ipo_base_breakout")]
    )
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: [])

    messages = m._run(send=False, today=next_morning)
    assert len(messages) == 1
    assert "23 Dec" in messages[0]
    assert load_last_candle_date(str(tmp_path)) == session


def test_degraded_nse_fetch_surfaces_warning_in_digest(monkeypatch, tmp_path):
    from sentinel.universe import ScanLists

    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: ScanLists({"ipo_base": ([], {}), "darvas": ([], {})}, nse_ok=False),
    )
    monkeypatch.setattr(m, "download_candles", lambda symbols, **k: {})
    monkeypatch.setattr(m, "load_strategy_configs", lambda d: [])

    messages = m._run(send=False, today=date(2026, 12, 24))
    assert len(messages) == 1
    assert "⚠️" in messages[0]
    assert "NSE listings" in messages[0]


def test_friday_run_appends_weekly_scorecard(monkeypatch, tmp_path):
    from sentinel.positions import Position, save_positions

    save_positions(
        str(tmp_path),
        [
            Position(
                symbol="NSE:SONA",
                setup="ipo_base",
                entered_on=date(2026, 12, 2),
                entry_price=100.0,
                stop=95.0,
                qty=100,
                last_price=110.0,
            )
        ],
    )

    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)

    friday = date(2026, 12, 18)  # Friday
    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(m, "load_scan_lists", lambda *a, **k: {"ipo_base": ([], {}), "darvas": ([], {})})
    monkeypatch.setattr(
        m,
        "download_candles",
        lambda symbols, **k: {
            "NSE:SONA": [{"date": friday, "open": 108, "high": 112, "low": 107, "close": 111, "volume": 1000}]
        },
    )
    monkeypatch.setattr(m, "load_strategy_configs", lambda d: [])
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: [])

    messages = m._run(send=False, today=friday)
    assert len(messages) == 2  # digest + Friday scorecard
    assert "📊" in messages[0]
    assert "🏆 <b>Weekly Paper Scorecard</b>" in messages[1]


def test_ai_trader_failure_does_not_break_deterministic_run(monkeypatch, tmp_path):
    class _FakeSettings:
        state_dir = str(tmp_path)
        rules_dir = str(tmp_path)
        deepseek_configured = True
        deepseek_api_key = "sk-test"

    today = date(2026, 12, 24)
    monkeypatch.setattr(m, "settings", _FakeSettings())
    monkeypatch.setattr(
        m,
        "load_scan_lists",
        lambda *a, **k: {"ipo_base": (["NSE:NEWIPO"], {"NSE:NEWIPO": date(2026, 9, 15)}), "darvas": ([], {})},
    )
    monkeypatch.setattr(
        m,
        "download_candles",
        lambda symbols, **k: {
            "NSE:NEWIPO": [{"date": today, "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}]
        },
    )
    monkeypatch.setattr(m, "load_strategy_configs", lambda d: [])
    monkeypatch.setattr(m, "run_strategy_scan", lambda *a, **k: [])
    monkeypatch.setattr(m, "run_ai_trader", lambda **k: (_ for _ in ()).throw(RuntimeError("deepseek down")))

    messages = m._run(send=False, today=today)
    assert len(messages) == 1
    assert "📊" in messages[0]


def test_dry_run_prints_messages_to_stdout(monkeypatch, tmp_path, capsys):
    trigger = Trigger(
        setup="ipo_base",
        symbol="NSE:NEWIPO",
        meta={
            "close": 131.0,
            "pivot": 130.0,
            "stop": 124.0,
            "vol_ratio": 2.5,
            "listed_on": date(2026, 6, 19),
            "age_days": 59,
        },
    )
    messages = _run_with_fakes(monkeypatch, tmp_path, trigger=trigger)
    out = capsys.readouterr().out

    assert len(messages) == 2
    assert "NEWIPO broke out" in out
    assert "📊" in out
    assert "─" * 10 in out
