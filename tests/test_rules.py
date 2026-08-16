"""Smoke tests for the rule DSL, loader, and engine."""

from sentinel.rules import RuleEngine, load_rules
from sentinel.rules.models import parse_duration


def test_parse_duration():
    assert parse_duration("30s") == 30
    assert parse_duration("15m") == 900
    assert parse_duration("2h") == 7200
    assert parse_duration("0") == 0


def test_load_example_rules():
    rules = load_rules("rules")
    names = {r.name for r in rules}
    assert "nifty_breakout" in names
    assert "infy_intraday_drop" in names


def test_crosses_above_fires_once():
    rules = load_rules("rules")
    engine = RuleEngine([r for r in rules if r.name == "nifty_breakout"])

    # First tick establishes prior price; no crossing yet.
    assert engine.evaluate({"instrument": "NSE:NIFTY 50", "ltp": 24990.0}) == []
    # Crosses 25000 -> fires.
    fired = engine.evaluate({"instrument": "NSE:NIFTY 50", "ltp": 25010.0})
    assert len(fired) == 1
    assert fired[0].rule_name == "nifty_breakout"
    # Still above but no new crossing -> silent.
    assert engine.evaluate({"instrument": "NSE:NIFTY 50", "ltp": 25020.0}) == []


def test_pct_change_below_prev_close():
    rules = load_rules("rules")
    engine = RuleEngine([r for r in rules if r.name == "infy_intraday_drop"])
    tick = {"instrument": "NSE:INFY", "ltp": 970.0, "prev_close": 1000.0}
    fired = engine.evaluate(tick)  # -3% -> fires
    assert len(fired) == 1
