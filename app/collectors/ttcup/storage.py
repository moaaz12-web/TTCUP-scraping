from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


@dataclass(frozen=True)
class CollectorPaths:
    root: Path
    session_dir: Path
    raw_listing_dir: Path
    raw_match_dir: Path
    parsed_match_dir: Path
    manifest_dir: Path
    queue_dir: Path
    storage_state_path: Path
    listing_manifest_path: Path
    match_manifest_path: Path
    video_queue_path: Path


def build_collector_paths(
    root: Path,
    storage_state_path: Path | None = None,
) -> CollectorPaths:
    resolved_root = root.resolve()
    resolved_storage_state = (
        storage_state_path.resolve()
        if storage_state_path is not None
        else resolved_root / "session" / "storage_state.json"
    )

    return CollectorPaths(
        root=resolved_root,
        session_dir=resolved_root / "session",
        raw_listing_dir=resolved_root / "raw" / "listings",
        raw_match_dir=resolved_root / "raw" / "matches",
        parsed_match_dir=resolved_root / "parsed" / "matches",
        manifest_dir=resolved_root / "manifests",
        queue_dir=resolved_root / "queues",
        storage_state_path=resolved_storage_state,
        listing_manifest_path=resolved_root / "manifests" / "listings.jsonl",
        match_manifest_path=resolved_root / "manifests" / "matches.jsonl",
        video_queue_path=resolved_root / "queues" / "video_page_identifiers.txt",
    )


def ensure_collector_directories(paths: CollectorPaths) -> None:
    directories = [
        paths.root,
        paths.session_dir,
        paths.raw_listing_dir,
        paths.raw_match_dir,
        paths.parsed_match_dir,
        paths.manifest_dir,
        paths.queue_dir,
        paths.storage_state_path.parent,
    ]

    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def append_jsonl_record(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=True) + "\n")


def load_jsonl_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []

    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        records.append(json.loads(line))
    return records


def append_unique_lines(path: Path, values: list[str]) -> list[str]:
    existing = set(read_lines(path))
    new_values = [value for value in values if value not in existing]

    if not new_values:
        return []

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for value in new_values:
            handle.write(f"{value}\n")

    return new_values


def overwrite_lines(path: Path, values: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "\n".join(values)
    if payload:
        payload += "\n"
    path.write_text(payload, encoding="utf-8")


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []

    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def listing_snapshot_filename(url: str) -> str:
    parsed = urlparse(url)
    path_fragment = parsed.path.strip("/") or "root"
    path_fragment = re.sub(r"[^a-zA-Z0-9]+", "-", path_fragment).strip("-") or "root"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    return f"{path_fragment}-{digest}.html"
