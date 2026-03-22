from __future__ import annotations

import datetime as dt
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.match_set import MatchSet
    from app.models.player import Player


class Point(Base):
    __tablename__ = "points"
    __table_args__ = (
        UniqueConstraint("set_id", "point_number", name="uq_points_set_id_point_number"),
        Index("ix_points_set_id", "set_id"),
        Index("ix_points_winner_id", "winner_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    set_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sets.id", ondelete="CASCADE"),
        nullable=False,
    )
    point_number: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    timestamp_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_p1: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    score_p2: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    winner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("players.id"),
        nullable=False,
    )
    raw_row: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )

    set: Mapped["MatchSet"] = relationship("MatchSet", back_populates="points")
    winner: Mapped["Player"] = relationship("Player", back_populates="points_won")
