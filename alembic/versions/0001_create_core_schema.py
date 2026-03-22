from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0001_create_core_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')

    op.create_table(
        "players",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("profile_url", sa.Text(), nullable=True),
        sa.Column("nationality", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("profile_url", name="uq_players_profile_url"),
    )

    op.create_table(
        "leagues",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("website", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("name", name="uq_leagues_name"),
    )

    op.create_table(
        "matches",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("league_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("player1_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("player2_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("winner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("match_date", sa.Date(), nullable=True),
        sa.Column("video_url", sa.Text(), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column(
            "scraped_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["league_id"], ["leagues.id"], name="fk_matches_league_id_leagues"),
        sa.ForeignKeyConstraint(["player1_id"], ["players.id"], name="fk_matches_player1_id_players"),
        sa.ForeignKeyConstraint(["player2_id"], ["players.id"], name="fk_matches_player2_id_players"),
        sa.ForeignKeyConstraint(["winner_id"], ["players.id"], name="fk_matches_winner_id_players"),
        sa.UniqueConstraint("source_url", name="uq_matches_source_url"),
    )
    op.create_index("ix_matches_league_id", "matches", ["league_id"])
    op.create_index("ix_matches_player1_id", "matches", ["player1_id"])
    op.create_index("ix_matches_player2_id", "matches", ["player2_id"])
    op.create_index("ix_matches_match_date", "matches", ["match_date"])

    op.create_table(
        "sets",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("match_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("set_number", sa.SmallInteger(), nullable=False),
        sa.Column("score_p1", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("score_p2", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("set_number BETWEEN 1 AND 7", name="ck_sets_set_number_range"),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name="fk_sets_match_id_matches",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("match_id", "set_number", name="uq_sets_match_id_set_number"),
    )
    op.create_index("ix_sets_match_id", "sets", ["match_id"])

    op.create_table(
        "points",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("set_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("point_number", sa.SmallInteger(), nullable=False),
        sa.Column("timestamp_ms", sa.Integer(), nullable=True),
        sa.Column("score_p1", sa.SmallInteger(), nullable=False),
        sa.Column("score_p2", sa.SmallInteger(), nullable=False),
        sa.Column("winner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("raw_row", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["set_id"],
            ["sets.id"],
            name="fk_points_set_id_sets",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["winner_id"],
            ["players.id"],
            name="fk_points_winner_id_players",
        ),
        sa.UniqueConstraint("set_id", "point_number", name="uq_points_set_id_point_number"),
    )
    op.create_index("ix_points_set_id", "points", ["set_id"])
    op.create_index("ix_points_winner_id", "points", ["winner_id"])


def downgrade() -> None:
    op.drop_index("ix_points_winner_id", table_name="points")
    op.drop_index("ix_points_set_id", table_name="points")
    op.drop_table("points")

    op.drop_index("ix_sets_match_id", table_name="sets")
    op.drop_table("sets")

    op.drop_index("ix_matches_match_date", table_name="matches")
    op.drop_index("ix_matches_player2_id", table_name="matches")
    op.drop_index("ix_matches_player1_id", table_name="matches")
    op.drop_index("ix_matches_league_id", table_name="matches")
    op.drop_table("matches")

    op.drop_table("leagues")
    op.drop_table("players")
