"""Virtual paper-trading ledger built on top of Sentinel's tracked positions.

Every setup trigger automatically simulates a fixed-rupee equity delivery buy
(default ₹10,000 per trade out of a ₹1,00,000 virtual portfolio) so the group
can track real-world performance, compare setups head-to-head, and learn how
the rules behave before risking real money.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .positions import Position

DEFAULT_CAPITAL = 100_000.0
DEFAULT_ALLOCATION = 10_000.0


def size_position(entry_price: float, allocation: float = DEFAULT_ALLOCATION) -> int:
    """Whole shares to buy for a target rupee allocation (at least 1 if price > 0)."""
    if entry_price <= 0 or allocation <= 0:
        return 0
    return max(1, int(allocation // entry_price))


def effective_qty(p: Position, allocation: float = DEFAULT_ALLOCATION) -> int:
    """Use recorded paper share count, or derive it for legacy positions."""
    if p.qty > 0:
        return p.qty
    return size_position(p.entry_price, allocation)


def effective_exit_price(p: Position) -> float | None:
    """Recorded exit fill, with a clean fallback for pre-paper-lab exited rows."""
    if p.exit_price is not None:
        return p.exit_price
    if p.status != "exited":
        return None
    if p.exit_reason == "closed back inside base" and p.base_top is not None:
        return p.base_top
    return p.stop if p.stop > 0 else p.entry_price


@dataclass
class TradeResult:
    symbol: str
    setup: str
    status: str
    qty: int
    entry_price: float
    current_price: float
    stop: float
    cost: float
    pnl_inr: float
    pnl_pct: float
    days_held: int | None


@dataclass
class SetupStats:
    setup: str
    closed: int = 0
    open_count: int = 0
    wins: int = 0
    realized_pnl: float = 0.0
    unrealized_pnl: float = 0.0

    @property
    def win_rate_pct(self) -> float | None:
        return (self.wins / self.closed * 100) if self.closed else None


@dataclass
class PaperSummary:
    starting_capital: float
    realized_pnl: float
    unrealized_pnl: float
    open_count: int
    closed_count: int
    wins: int
    losses: int
    by_setup: dict[str, SetupStats] = field(default_factory=dict)
    open_trades: list[TradeResult] = field(default_factory=list)
    best_closed: TradeResult | None = None
    worst_closed: TradeResult | None = None

    @property
    def total_pnl(self) -> float:
        return self.realized_pnl + self.unrealized_pnl

    @property
    def equity(self) -> float:
        return self.starting_capital + self.total_pnl

    @property
    def total_return_pct(self) -> float:
        if self.starting_capital <= 0:
            return 0.0
        return self.total_pnl / self.starting_capital * 100

    @property
    def win_rate_pct(self) -> float | None:
        return (self.wins / self.closed_count * 100) if self.closed_count else None


def evaluate_trade(
    p: Position,
    current_price: float | None = None,
    *,
    as_of: date | None = None,
    allocation: float = DEFAULT_ALLOCATION,
) -> TradeResult | None:
    """Compute simulated P&L and holding period for one position."""
    if p.entry_price <= 0:
        return None
    qty = effective_qty(p, allocation)
    if qty <= 0:
        return None

    if p.status == "exited":
        price = effective_exit_price(p)
        if price is None:
            return None
        end_date = p.exited_on
    else:
        price = current_price if current_price is not None else (p.last_price or p.entry_price)
        end_date = as_of

    cost = round(qty * p.entry_price, 2)
    pnl_inr = round((price - p.entry_price) * qty, 2)
    pnl_pct = (price - p.entry_price) / p.entry_price * 100
    days_held = max(0, (end_date - p.entered_on).days) if end_date is not None else None
    return TradeResult(
        symbol=p.symbol,
        setup=p.setup,
        status=p.status,
        qty=qty,
        entry_price=p.entry_price,
        current_price=round(price, 2),
        stop=p.stop,
        cost=cost,
        pnl_inr=pnl_inr,
        pnl_pct=pnl_pct,
        days_held=days_held,
    )


def summarize_portfolio(
    positions: list[Position],
    candles: dict[str, list[dict]] | None = None,
    *,
    as_of: date | None = None,
    starting_capital: float = DEFAULT_CAPITAL,
    allocation: float = DEFAULT_ALLOCATION,
) -> PaperSummary:
    """Aggregate realized + unrealized paper performance across all positions."""
    candles = candles or {}
    realized_pnl = 0.0
    unrealized_pnl = 0.0
    open_count = 0
    closed_count = 0
    wins = 0
    losses = 0
    by_setup: dict[str, SetupStats] = {}
    open_trades: list[TradeResult] = []
    closed_trades: list[TradeResult] = []

    for p in positions:
        bars = candles.get(p.symbol)
        live_close = bars[-1]["close"] if bars else p.last_price
        tr = evaluate_trade(p, live_close, as_of=as_of, allocation=allocation)
        if tr is None:
            continue

        stats = by_setup.setdefault(p.setup, SetupStats(setup=p.setup))
        if p.status == "exited":
            closed_count += 1
            realized_pnl += tr.pnl_inr
            stats.closed += 1
            stats.realized_pnl += tr.pnl_inr
            if tr.pnl_inr > 0:
                wins += 1
                stats.wins += 1
            elif tr.pnl_inr < 0:
                losses += 1
            closed_trades.append(tr)
        else:
            open_count += 1
            unrealized_pnl += tr.pnl_inr
            stats.open_count += 1
            stats.unrealized_pnl += tr.pnl_inr
            open_trades.append(tr)

    open_trades.sort(key=lambda t: t.pnl_pct, reverse=True)
    best_closed = max(closed_trades, key=lambda t: t.pnl_pct) if closed_trades else None
    worst_closed = min(closed_trades, key=lambda t: t.pnl_pct) if closed_trades else None

    return PaperSummary(
        starting_capital=starting_capital,
        realized_pnl=round(realized_pnl, 2),
        unrealized_pnl=round(unrealized_pnl, 2),
        open_count=open_count,
        closed_count=closed_count,
        wins=wins,
        losses=losses,
        by_setup=by_setup,
        open_trades=open_trades,
        best_closed=best_closed,
        worst_closed=worst_closed,
    )
