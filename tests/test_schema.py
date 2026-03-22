from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.exc import IntegrityError

from app.models import League, Match, MatchSet, Player, Point


async def create_match_graph(session, suffix: str) -> tuple[Player, Player, League, Match, MatchSet, Point]:
    player1 = Player(
        name=f"Player One {suffix}",
        profile_url=f"https://example.com/players/one-{suffix}",
        nationality="A",
    )
    player2 = Player(
        name=f"Player Two {suffix}",
        profile_url=f"https://example.com/players/two-{suffix}",
        nationality="B",
    )
    league = League(name=f"TT Cup {suffix}", website="https://ttcup.com")
    match = Match(
        league=league,
        player1=player1,
        player2=player2,
        winner=player1,
        match_date=dt.date(2026, 3, 15),
        source_url=f"https://ttcup.com/videos/{suffix}/",
    )
    match_set = MatchSet(match=match, set_number=1, score_p1=11, score_p2=9)
    point = Point(
        set=match_set,
        point_number=1,
        timestamp_ms=1_000,
        score_p1=1,
        score_p2=0,
        winner=player1,
        raw_row={"set": 1, "score": "1:0"},
    )

    session.add_all([player1, player2, league, match, match_set, point])
    await session.commit()

    return player1, player2, league, match, match_set, point


@pytest.mark.asyncio
async def test_alembic_creates_core_tables(async_engine) -> None:
    async with async_engine.connect() as connection:
        table_names = await connection.run_sync(
            lambda sync_connection: set(inspect(sync_connection).get_table_names())
        )

    assert {"alembic_version", "players", "leagues", "matches", "sets", "points"} <= table_names


@pytest.mark.asyncio
async def test_schema_constraints_reject_duplicates(db_sessionmaker) -> None:
    suffix = uuid.uuid4().hex[:8]

    async with db_sessionmaker() as session:
        player1, player2, league, match, match_set, _ = await create_match_graph(session, suffix)
        player1_id = player1.id
        player2_id = player2.id
        league_id = league.id
        set_id = match_set.id
        profile_url = player1.profile_url
        league_name = league.name
        source_url = match.source_url

    async with db_sessionmaker() as session:
        session.add(Player(name="Duplicate Player", profile_url=profile_url))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    async with db_sessionmaker() as session:
        session.add(League(name=league_name))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    async with db_sessionmaker() as session:
        session.add(
            Match(
                league_id=league_id,
                player1_id=player1_id,
                player2_id=player2_id,
                source_url=source_url,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    async with db_sessionmaker() as session:
        session.add(
            MatchSet(
                match_id=match.id,
                set_number=1,
                score_p1=11,
                score_p2=5,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    async with db_sessionmaker() as session:
        session.add(
            Point(
                set_id=set_id,
                point_number=1,
                score_p1=2,
                score_p2=0,
                winner_id=player1_id,
            )
        )
        with pytest.raises(IntegrityError):
            await session.commit()


@pytest.mark.asyncio
async def test_deleting_match_cascades_to_sets_and_points(db_sessionmaker) -> None:
    suffix = uuid.uuid4().hex[:8]

    async with db_sessionmaker() as session:
        _, _, _, match, match_set, point = await create_match_graph(session, suffix)
        match_id = match.id
        set_id = match_set.id
        point_id = point.id

    async with db_sessionmaker() as session:
        await session.execute(delete(Match).where(Match.id == match_id))
        await session.commit()

    async with db_sessionmaker() as session:
        remaining_sets = await session.scalar(
            select(func.count()).select_from(MatchSet).where(MatchSet.id == set_id)
        )
        remaining_points = await session.scalar(
            select(func.count()).select_from(Point).where(Point.id == point_id)
        )

    assert remaining_sets == 0
    assert remaining_points == 0


@pytest.mark.asyncio
async def test_server_defaults_generate_ids_and_timestamps(db_sessionmaker) -> None:
    suffix = uuid.uuid4().hex[:8]

    async with db_sessionmaker() as session:
        player1 = Player(name=f"Default One {suffix}", profile_url=f"https://example.com/default-one-{suffix}")
        player2 = Player(name=f"Default Two {suffix}", profile_url=f"https://example.com/default-two-{suffix}")
        league = League(name=f"Defaults League {suffix}")
        match = Match(
            league=league,
            player1=player1,
            player2=player2,
            winner=player1,
            source_url=f"https://ttcup.com/videos/defaults-{suffix}/",
        )
        match_set = MatchSet(match=match, set_number=1)
        point = Point(
            set=match_set,
            point_number=1,
            score_p1=1,
            score_p2=0,
            winner=player1,
        )

        session.add_all([player1, player2, league, match, match_set, point])
        await session.commit()

    assert isinstance(player1.id, uuid.UUID)
    assert isinstance(match.id, uuid.UUID)
    assert isinstance(match_set.id, uuid.UUID)
    assert isinstance(point.id, uuid.UUID)
    assert player1.created_at is not None
    assert player1.updated_at is not None
    assert match.scraped_at is not None
    assert match.created_at is not None
    assert match_set.created_at is not None
    assert point.created_at is not None
