from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.collectors.ttcup.storage import (
    CollectorPaths,
    append_jsonl_record,
    ensure_collector_directories,
    write_json,
)
from app.db.session import get_session_factory
from app.models import League, Match, MatchSet, Player, Point
from app.schemas.ttcup import TtcupPreviewResponse
from app.services.ttcup_preview import TTCUP_BASE_URL, normalize_text, unique_preserve_order

MATCHUP_SPLIT_PATTERN = re.compile(r"\s+vs\s+", re.IGNORECASE)
TRAILING_SCORE_PATTERN = re.compile(r"^(?P<name>.+?)\s+(?P<score>\d+)$")
SET_LABEL_PATTERN = re.compile(r"(?P<set_number>\d+)\s*set", re.IGNORECASE)
SCORE_PATTERN = re.compile(r"^\s*(?P<left>\d+)\s*:\s*(?P<right>\d+)\s*$")
DATE_PATTERN = re.compile(r"\b(?P<date>\d{2}\.\d{2}\.\d{4})\b")


def _load_parsed_match(path: Path) -> TtcupPreviewResponse:
    return TtcupPreviewResponse.model_validate(json.loads(path.read_text(encoding="utf-8")))


def _clean_player_name(value: str | None) -> str | None:
    normalized = normalize_text(value)
    if not normalized:
        return None

    match = TRAILING_SCORE_PATTERN.match(normalized)
    if match:
        return normalize_text(match.group("name"))

    return normalized


def _name_from_profile_url(profile_url: str | None) -> str | None:
    if not profile_url:
        return None

    path_parts = [part for part in urlparse(profile_url).path.strip("/").split("/") if part]
    if len(path_parts) < 2:
        return None

    slug = path_parts[-1]
    slug = re.sub(r"-\d{4}$", "", slug)
    words = [word.capitalize() for word in slug.split("-") if word]
    return normalize_text(" ".join(words))


def extract_player_identities(parsed_match: TtcupPreviewResponse) -> list[dict[str, str | None]]:
    names: list[str | None] = []
    matchup_heading = next(
        (
            heading
            for heading in parsed_match.headings
            if MATCHUP_SPLIT_PATTERN.search(heading)
        ),
        None,
    )
    if matchup_heading:
        names.extend(
            normalize_text(part)
            for part in MATCHUP_SPLIT_PATTERN.split(matchup_heading, maxsplit=1)
        )

    cleaned_player_names = [
        name
        for name in (_clean_player_name(value) for value in parsed_match.player_names)
        if name
    ]
    for name in cleaned_player_names:
        if name not in names:
            names.append(name)

    fallback_names = [_name_from_profile_url(url) for url in parsed_match.player_links]

    identities: list[dict[str, str | None]] = []
    max_length = max(2, len(parsed_match.player_links), len(names), len(fallback_names))
    for index in range(max_length):
        profile_url = parsed_match.player_links[index] if index < len(parsed_match.player_links) else None
        name = names[index] if index < len(names) and names[index] else None
        if not name and index < len(fallback_names):
            name = fallback_names[index]
        if name or profile_url:
            identities.append(
                {
                    "name": name or profile_url or f"Unknown Player {index + 1}",
                    "profile_url": profile_url,
                }
            )

    return identities[:2]


def _parse_score(value: str | None) -> tuple[int, int] | None:
    normalized = normalize_text(value)
    if not normalized:
        return None

    match = SCORE_PATTERN.match(normalized)
    if not match:
        return None

    return int(match.group("left")), int(match.group("right"))


def _parse_point_timestamp(value: str | None) -> dt.datetime | None:
    normalized = normalize_text(value)
    if not normalized:
        return None

    for fmt in ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M"):
        try:
            return dt.datetime.strptime(normalized, fmt).replace(tzinfo=dt.UTC)
        except ValueError:
            continue

    return None


def _extract_match_date(parsed_match: TtcupPreviewResponse, timestamps: list[dt.datetime]) -> dt.date | None:
    if timestamps:
        return min(timestamps).date()

    candidates: list[dt.date] = []
    for source in [parsed_match.raw_text_excerpt, parsed_match.title, parsed_match.meta_title]:
        if not source:
            continue
        for match in DATE_PATTERN.finditer(source):
            try:
                candidates.append(dt.datetime.strptime(match.group("date"), "%d.%m.%Y").date())
            except ValueError:
                continue

    if not candidates:
        return None

    return max(candidates)


def _extract_detailed_point_rows(parsed_match: TtcupPreviewResponse) -> list[list[str]]:
    for table in parsed_match.tables:
        headers = [normalize_text(header).lower() if normalize_text(header) else "" for header in table.headers]
        if len(headers) >= 3 and headers[:3] == ["set", "time", "score"]:
            return table.rows

    return []


def _extract_summary_set_scores(parsed_match: TtcupPreviewResponse) -> dict[int, tuple[int, int]]:
    summary_scores: dict[int, tuple[int, int]] = {}

    for table in parsed_match.tables:
        for row in table.rows:
            if len(row) < 2:
                continue

            set_match = SET_LABEL_PATTERN.search(normalize_text(row[1]) or "")
            score = _parse_score(row[0])
            if not set_match or score is None:
                continue

            summary_scores[int(set_match.group("set_number"))] = score

    return summary_scores


def _extract_match_score(parsed_match: TtcupPreviewResponse) -> tuple[int | None, int | None]:
    scores: list[int] = []
    for value in parsed_match.player_names:
        match = TRAILING_SCORE_PATTERN.match(normalize_text(value) or "")
        if not match:
            continue
        scores.append(int(match.group("score")))
        if len(scores) == 2:
            return scores[0], scores[1]

    return None, None


def _build_match_structure(parsed_match: TtcupPreviewResponse) -> dict[str, Any]:
    players = extract_player_identities(parsed_match)
    if len(players) < 2:
        raise ValueError(f"Parsed match {parsed_match.page_identifier} does not contain two players.")

    detailed_rows = _extract_detailed_point_rows(parsed_match)
    summary_scores = _extract_summary_set_scores(parsed_match)

    point_timestamps: list[dt.datetime] = []
    parsed_rows: list[dict[str, Any]] = []
    for row in detailed_rows:
        if len(row) < 3:
            continue

        try:
            set_number = int((normalize_text(row[0]) or "").strip())
        except ValueError:
            continue

        score = _parse_score(row[2])
        timestamp = _parse_point_timestamp(row[1])
        if score is None:
            continue

        if timestamp is not None:
            point_timestamps.append(timestamp)

        parsed_rows.append(
            {
                "set_number": set_number,
                "timestamp": timestamp,
                "timestamp_text": normalize_text(row[1]),
                "score_p1": score[0],
                "score_p2": score[1],
                "raw_row": row,
            }
        )

    match_date = _extract_match_date(parsed_match, point_timestamps)
    match_start = min(point_timestamps) if point_timestamps else None

    sets: list[dict[str, Any]] = []
    points: list[dict[str, Any]] = []

    grouped_rows: dict[int, list[dict[str, Any]]] = {}
    for row in parsed_rows:
        grouped_rows.setdefault(row["set_number"], []).append(row)

    for set_number in sorted(unique_preserve_order([*grouped_rows.keys(), *summary_scores.keys()])):
        previous_score = (0, 0)
        point_number = 0
        last_valid_score = summary_scores.get(set_number)

        for row in grouped_rows.get(set_number, []):
            current_score = (row["score_p1"], row["score_p2"])
            delta = (
                current_score[0] - previous_score[0],
                current_score[1] - previous_score[1],
            )

            if delta == (0, 0):
                continue

            if delta == (1, 0):
                winner_index = 0
            elif delta == (0, 1):
                winner_index = 1
            else:
                continue

            point_number += 1
            last_valid_score = current_score
            timestamp_ms = None
            if match_start is not None and row["timestamp"] is not None:
                timestamp_ms = int((row["timestamp"] - match_start).total_seconds() * 1000)

            points.append(
                {
                    "set_number": set_number,
                    "point_number": point_number,
                    "score_p1": current_score[0],
                    "score_p2": current_score[1],
                    "winner_index": winner_index,
                    "timestamp_ms": timestamp_ms,
                    "raw_row": {
                        "row": row["raw_row"],
                        "timestamp_text": row["timestamp_text"],
                    },
                }
            )
            previous_score = current_score

        final_score = last_valid_score or previous_score
        if final_score != (0, 0) or set_number in summary_scores or grouped_rows.get(set_number):
            sets.append(
                {
                    "set_number": set_number,
                    "score_p1": final_score[0],
                    "score_p2": final_score[1],
                }
            )

    set_wins_p1 = sum(1 for item in sets if item["score_p1"] > item["score_p2"])
    set_wins_p2 = sum(1 for item in sets if item["score_p2"] > item["score_p1"])

    winner_index: int | None = None
    if set_wins_p1 > set_wins_p2:
        winner_index = 0
    elif set_wins_p2 > set_wins_p1:
        winner_index = 1
    else:
        match_score = _extract_match_score(parsed_match)
        if match_score[0] is not None and match_score[1] is not None:
            if match_score[0] > match_score[1]:
                winner_index = 0
            elif match_score[1] > match_score[0]:
                winner_index = 1

    return {
        "page_identifier": parsed_match.page_identifier,
        "source_url": parsed_match.source_url,
        "video_url": parsed_match.source_url,
        "match_date": match_date,
        "players": players,
        "sets": sets,
        "points": points,
        "winner_index": winner_index,
        "status": parsed_match.status,
    }


async def _get_or_create_league(session: AsyncSession) -> League:
    result = await session.execute(select(League).where(League.name == "TT Cup"))
    league = result.scalar_one_or_none()
    if league is not None:
        if league.website != TTCUP_BASE_URL:
            league.website = TTCUP_BASE_URL
        return league

    league = League(name="TT Cup", website=TTCUP_BASE_URL)
    session.add(league)
    await session.flush()
    return league


async def _get_or_create_player(
    session: AsyncSession,
    *,
    name: str,
    profile_url: str | None,
) -> Player:
    player: Player | None = None
    if profile_url:
        result = await session.execute(select(Player).where(Player.profile_url == profile_url))
        player = result.scalar_one_or_none()

    if player is None:
        result = await session.execute(
            select(Player).where(Player.name == name).where(Player.profile_url.is_(None))
        )
        player = result.scalar_one_or_none()

    if player is None:
        player = Player(name=name, profile_url=profile_url)
        session.add(player)
        await session.flush()
        return player

    if player.name != name:
        player.name = name
    if profile_url and player.profile_url != profile_url:
        player.profile_url = profile_url

    await session.flush()
    return player


async def ingest_parsed_match_payload(session: AsyncSession, parsed_match: TtcupPreviewResponse) -> dict[str, Any]:
    structure = _build_match_structure(parsed_match)
    league = await _get_or_create_league(session)

    player_entities: list[Player] = []
    for player in structure["players"]:
        player_entities.append(
            await _get_or_create_player(
                session,
                name=player["name"] or "Unknown Player",
                profile_url=player["profile_url"],
            )
        )

    result = await session.execute(select(Match).where(Match.source_url == structure["source_url"]))
    match = result.scalar_one_or_none()
    if match is None:
        match = Match(
            league=league,
            player1=player_entities[0],
            player2=player_entities[1],
            source_url=structure["source_url"],
        )
        session.add(match)
        await session.flush()
    else:
        match.league = league
        match.player1 = player_entities[0]
        match.player2 = player_entities[1]
        await session.execute(delete(MatchSet).where(MatchSet.match_id == match.id))
        await session.flush()

    winner_index = structure["winner_index"]
    match.winner = player_entities[winner_index] if winner_index is not None else None
    match.match_date = structure["match_date"]
    match.video_url = structure["video_url"]

    set_entities: dict[int, MatchSet] = {}
    for set_payload in structure["sets"]:
        set_entity = MatchSet(
            match=match,
            set_number=set_payload["set_number"],
            score_p1=set_payload["score_p1"],
            score_p2=set_payload["score_p2"],
        )
        session.add(set_entity)
        await session.flush()
        set_entities[set_payload["set_number"]] = set_entity

    for point_payload in structure["points"]:
        set_entity = set_entities.get(point_payload["set_number"])
        if set_entity is None:
            continue

        point = Point(
            set=set_entity,
            point_number=point_payload["point_number"],
            timestamp_ms=point_payload["timestamp_ms"],
            score_p1=point_payload["score_p1"],
            score_p2=point_payload["score_p2"],
            winner=player_entities[point_payload["winner_index"]],
            raw_row=point_payload["raw_row"],
        )
        session.add(point)

    await session.flush()
    return {
        "page_identifier": structure["page_identifier"],
        "source_url": structure["source_url"],
        "match_id": str(match.id),
        "player_count": len(player_entities),
        "set_count": len(set_entities),
        "point_count": len(structure["points"]),
        "status": structure["status"],
    }


async def ingest_parsed_match_files(
    *,
    paths: CollectorPaths,
    page_identifiers: list[str] | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict[str, Any]:
    ensure_collector_directories(paths)
    selected_identifiers = page_identifiers or sorted(
        path.stem for path in paths.parsed_match_dir.glob("*.json")
    )
    parsed_paths = [
        paths.parsed_match_dir / f"{page_identifier}.json"
        for page_identifier in unique_preserve_order(selected_identifiers)
    ]

    session_factory = session_factory or get_session_factory()
    manifest_path = paths.manifest_dir / "db_ingest.jsonl"
    summary_path = paths.manifest_dir / "db_ingest_summary.json"

    ingested_records: list[dict[str, Any]] = []
    skipped_records: list[dict[str, Any]] = []

    for parsed_path in parsed_paths:
        if not parsed_path.exists():
            skipped_records.append(
                {
                    "page_identifier": parsed_path.stem,
                    "status": "missing_file",
                    "parsed_path": str(parsed_path),
                }
            )
            continue

        parsed_match = _load_parsed_match(parsed_path)
        async with session_factory() as session:
            try:
                async with session.begin():
                    record = await ingest_parsed_match_payload(session, parsed_match)
                record["parsed_path"] = str(parsed_path)
                append_jsonl_record(manifest_path, record)
                ingested_records.append(record)
            except Exception as exc:
                skipped_record = {
                    "page_identifier": parsed_match.page_identifier,
                    "status": "failed",
                    "parsed_path": str(parsed_path),
                    "error": str(exc),
                }
                append_jsonl_record(manifest_path, skipped_record)
                skipped_records.append(skipped_record)

    summary = {
        "ingested_at": dt.datetime.now(dt.UTC).isoformat(),
        "selected_file_count": len(parsed_paths),
        "ingested_count": len(ingested_records),
        "skipped_count": len(skipped_records),
        "manifest_path": str(manifest_path),
        "items": ingested_records,
        "skipped": skipped_records,
    }
    write_json(summary_path, summary)
    return summary
