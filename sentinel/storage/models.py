"""Database models (SQLModel)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WatchlistItem(SQLModel, table=True):
    """A symbol on the shared watchlist. ``symbol`` is 'EXCHANGE:TRADINGSYMBOL'."""

    id: int | None = Field(default=None, primary_key=True)
    symbol: str = Field(index=True, unique=True)
    added_by: str = ""
    created_at: datetime = Field(default_factory=_utcnow)


class AlertLog(SQLModel, table=True):
    """A record of a fired alert, shown in the dashboard log feed."""

    id: int | None = Field(default=None, primary_key=True)
    rule_name: str = Field(index=True)
    symbol: str = Field(index=True)
    message: str
    delivered: bool = False
    created_at: datetime = Field(default_factory=_utcnow, index=True)
