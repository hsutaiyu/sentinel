"""Pydantic models describing the Sentinel rule DSL (YAML).

v1 conditions are tick-only (no historical data needed):
  - ltp thresholds and level crossings
  - pct_change vs previous close or day open

Example
-------
    name: nifty_breakout
    instrument: "NSE:NIFTY 50"
    when:
      ltp: { crosses_above: 25000 }
    cooldown: 30m
    notify:
      channel: telegram
      message: "NIFTY broke above 25000 (ltp={ltp})"
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, model_validator

_DURATION_RE = re.compile(r"^\s*(\d+)\s*([smh])\s*$")


def parse_duration(value: str) -> int:
    """Parse '30s' / '15m' / '2h' into seconds. '0' / '0s' -> 0."""
    value = str(value).strip()
    if value in ("0", ""):
        return 0
    m = _DURATION_RE.match(value)
    if not m:
        raise ValueError(f"invalid duration: {value!r} (use e.g. 30s, 15m, 2h)")
    amount, unit = int(m.group(1)), m.group(2)
    return amount * {"s": 1, "m": 60, "h": 3600}[unit]


class LtpCondition(BaseModel):
    above: float | None = None
    below: float | None = None
    crosses_above: float | None = None
    crosses_below: float | None = None


class PctChangeCondition(BaseModel):
    above: float | None = None
    below: float | None = None
    reference: str = Field(default="prev_close")  # "prev_close" | "day_open"


class When(BaseModel):
    ltp: LtpCondition | None = None
    pct_change: PctChangeCondition | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> "When":
        if self.ltp is None and self.pct_change is None:
            raise ValueError("`when` must define at least one condition (ltp or pct_change)")
        return self


class Notify(BaseModel):
    channel: str = "telegram"
    message: str


class Rule(BaseModel):
    name: str
    description: str = ""
    instrument: str  # "EXCHANGE:TRADINGSYMBOL"
    when: When
    cooldown: str = "0s"
    notify: Notify
    enabled: bool = True

    @property
    def cooldown_seconds(self) -> int:
        return parse_duration(self.cooldown)
