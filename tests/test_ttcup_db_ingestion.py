from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from app.collectors.ttcup.ingestion import ingest_parsed_match_files
from app.collectors.ttcup.storage import build_collector_paths, ensure_collector_directories
from app.models import League, Match, MatchSet, Player, Point


def _write_sample_parsed_match(path, *, last_score: str = "2:1") -> None:
    payload = {
        "page_identifier": "sample-match",
        "source_url": "https://ttcup.com/videos/sample-match/",
        "http_status": 200,
        "status": "ok",
        "captcha_detected": False,
        "title": "Open table tennis tournament TT-Cup. Video - Player One vs Player Two",
        "meta_title": "Open table tennis tournament TT-Cup. Video - Player One vs Player Two",
        "meta_description": "Weekly online video broadcast of TT-Cup matches.",
        "headings": ["Player One vs Player Two", "Player One", "VS", "Player Two"],
        "player_names": ["Player One 1", "Player Two 0"],
        "player_links": [
            "https://ttcup.com/players/player-one-1990/",
            "https://ttcup.com/players/player-two-1991/",
        ],
        "score_candidates": [],
        "date_candidates": [],
        "tables": [
            {
                "index": 1,
                "headers": ["11 : 9", "1 set", "11 : 9"],
                "rows": [["11 : 9", "1 set", "11 : 9"]],
                "row_count": 1,
            },
            {
                "index": 2,
                "headers": ["Set", "Time", "Score", "Pitcher"],
                "rows": [
                    ["1", "16.03.2026 02:25:36", "0:0", "Player One", "Player Two"],
                    ["1", "16.03.2026 02:26:08", "1:0", "Player One", "Player Two"],
                    ["1", "16.03.2026 02:26:17", "1:1", "Player One", "Player Two"],
                    ["1", "16.03.2026 02:26:32", last_score, "Player One", "Player Two"],
                ],
                "row_count": 4,
            },
        ],
        "field_stats": {
            "heading_count": 4,
            "table_count": 2,
            "player_link_count": 2,
            "score_candidate_count": 0,
            "date_candidate_count": 0,
        },
        "raw_text_excerpt": "16.03.2026 02:25 Player One 1 VS Player Two 0",
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.asyncio
async def test_ingest_parsed_match_files_populates_database(db_sessionmaker, tmp_path) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    _write_sample_parsed_match(paths.parsed_match_dir / "sample-match.json")

    summary = await ingest_parsed_match_files(
        paths=paths,
        session_factory=db_sessionmaker,
    )

    assert summary["ingested_count"] == 1
    assert summary["skipped_count"] == 0

    async with db_sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(Player)) == 2
        assert await session.scalar(select(func.count()).select_from(League)) == 1
        assert await session.scalar(select(func.count()).select_from(Match)) == 1
        assert await session.scalar(select(func.count()).select_from(MatchSet)) == 1
        assert await session.scalar(select(func.count()).select_from(Point)) == 3

        match = await session.scalar(select(Match))
        assert match is not None
        assert match.match_date is not None
        assert match.winner_id == match.player1_id
        assert match.source_url == "https://ttcup.com/videos/sample-match/"


@pytest.mark.asyncio
async def test_ingest_parsed_match_files_is_idempotent_for_matches(db_sessionmaker, tmp_path) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    parsed_path = paths.parsed_match_dir / "sample-match.json"
    _write_sample_parsed_match(parsed_path, last_score="2:1")

    await ingest_parsed_match_files(paths=paths, session_factory=db_sessionmaker)

    _write_sample_parsed_match(parsed_path, last_score="2:2")
    await ingest_parsed_match_files(paths=paths, session_factory=db_sessionmaker)

    async with db_sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(Match)) == 1
        assert await session.scalar(select(func.count()).select_from(MatchSet)) == 1
        assert await session.scalar(select(func.count()).select_from(Point)) == 2

        match_set = await session.scalar(select(MatchSet))
        assert match_set is not None
        assert (match_set.score_p1, match_set.score_p2) == (11, 9)
