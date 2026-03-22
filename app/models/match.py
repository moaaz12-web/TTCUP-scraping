from __future__ import annotations

import datetime as dt
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Date, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.league import League
    from app.models.match_set import MatchSet
    from app.models.player import Player


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        Index("ix_matches_league_id", "league_id"),
        Index("ix_matches_player1_id", "player1_id"),
        Index("ix_matches_player2_id", "player2_id"),
        Index("ix_matches_match_date", "match_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    league_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leagues.id"),
        nullable=False,
    )
    player1_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("players.id"),
        nullable=False,
    )
    player2_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("players.id"),
        nullable=False,
    )
    winner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("players.id"),
        nullable=True,
    )
    match_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    scraped_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    league: Mapped["League"] = relationship("League", back_populates="matches")
    player1: Mapped["Player"] = relationship(
        "Player",
        back_populates="matches_as_player1",
        foreign_keys=[player1_id],
    )
    player2: Mapped["Player"] = relationship(
        "Player",
        back_populates="matches_as_player2",
        foreign_keys=[player2_id],
    )
    winner: Mapped["Player"] = relationship(
        "Player",
        back_populates="matches_won",
        foreign_keys=[winner_id],
    )
    sets: Mapped[list["MatchSet"]] = relationship(
        "MatchSet",
        back_populates="match",
        passive_deletes=True,
    )
