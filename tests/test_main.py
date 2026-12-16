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
    return m._run(send=False)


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

    assert len(messages) == 2  # entry + digest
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
