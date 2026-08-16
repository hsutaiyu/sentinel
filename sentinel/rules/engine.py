"""Evaluate rules against live ticks.

A *tick* is a plain dict with at least:
    {
        "instrument": "NSE:NIFTY 50",  # resolved symbol
        "ltp": 25012.5,
        "prev_close": 24800.0,   # optional
        "day_open": 24950.0,     # optional
    }

The engine is intentionally simple and stateful: it remembers the previous ltp
per instrument (to detect crossings) and the last time each rule fired (to honor
cooldowns).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .models import Rule

log = logging.getLogger(__name__)


@dataclass
class Alert:
    rule_name: str
    instrument: str
    message: str


class RuleEngine:
    def __init__(self, rules: list[Rule]) -> None:
        self.rules = [r for r in rules if r.enabled]
        self._last_ltp: dict[str, float] = {}
        self._last_fired: dict[str, float] = {}

    def _in_cooldown(self, rule: Rule, now: float) -> bool:
        last = self._last_fired.get(rule.name)
        return last is not None and (now - last) < rule.cooldown_seconds

    def evaluate(self, tick: dict) -> list[Alert]:
        """Return the alerts triggered by a single tick."""
        instrument = tick.get("instrument")
        ltp = tick.get("ltp")
        if instrument is None or ltp is None:
            return []

        prev_ltp = self._last_ltp.get(instrument)
        now = time.monotonic()
        alerts: list[Alert] = []

        for rule in self.rules:
            if rule.instrument != instrument:
                continue
            if self._condition_met(rule, tick, ltp, prev_ltp) and not self._in_cooldown(rule, now):
                self._last_fired[rule.name] = now
                alerts.append(
                    Alert(
                        rule_name=rule.name,
                        instrument=instrument,
                        message=self._format(rule, tick),
                    )
                )

        self._last_ltp[instrument] = ltp
        return alerts

    def _condition_met(
        self, rule: Rule, tick: dict, ltp: float, prev_ltp: float | None
    ) -> bool:
        w = rule.when
        if w.ltp is not None:
            c = w.ltp
            if c.above is not None and not (ltp > c.above):
                return False
            if c.below is not None and not (ltp < c.below):
                return False
            if c.crosses_above is not None:
                if prev_ltp is None or not (prev_ltp <= c.crosses_above < ltp):
                    return False
            if c.crosses_below is not None:
                if prev_ltp is None or not (prev_ltp >= c.crosses_below > ltp):
                    return False

        if w.pct_change is not None:
            c = w.pct_change
            ref = tick.get("prev_close" if c.reference == "prev_close" else "day_open")
            if not ref:
                return False
            pct = (ltp - ref) / ref * 100.0
            if c.above is not None and not (pct > c.above):
                return False
            if c.below is not None and not (pct < c.below):
                return False

        return True

    @staticmethod
    def _format(rule: Rule, tick: dict) -> str:
        try:
            return rule.notify.message.format(**tick)
        except (KeyError, IndexError, ValueError):
            return rule.notify.message
