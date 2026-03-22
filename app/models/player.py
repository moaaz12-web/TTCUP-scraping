from __future__ import annotations

import datetime as dt
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.match import Match
    from app.models.point import Point


class Player(Base):
    __tablename__ = "players"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    profile_url: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    nationality: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    deleted_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    matches_as_player1: Mapped[list["Match"]] = relationship(
        "Match",
        back_populates="player1",
        foreign_keys="Match.player1_id",
    )
    matches_as_player2: Mapped[list["Match"]] = relationship(
        "Match",
        back_populates="player2",
        foreign_keys="Match.player2_id",
    )
    matches_won: Mapped[list["Match"]] = relationship(
        "Match",
        back_populates="winner",
        foreign_keys="Match.winner_id",
    )
    points_won: Mapped[list["Point"]] = relationship(
        "Point",
        back_populates="winner",
    )
