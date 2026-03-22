from __future__ import annotations

import json
from pathlib import Path

from app.collectors.ttcup.storage import build_collector_paths, ensure_collector_directories
from app.collectors.ttcup import workflow
from app.collectors.ttcup.workflow import (
    generate_date_listing_urls,
    generate_page_listing_urls,
    index_listing_archive,
    parse_archived_match_pages,
    write_listing_urls,
)
from app.services.ttcup_preview import (
    extract_match_video_page_identifiers_from_html,
    extract_video_page_identifiers_from_html,
)


def test_extract_video_page_identifiers_from_html_preserves_order() -> None:
    html = """
    <html>
      <body>
        <a href="/videos/match-one/">Match One</a>
        <a href="https://ttcup.com/videos/match-two/">Match Two</a>
        <a href="/videos/match-one/">Match One Duplicate</a>
        <a href="/players/player-one/">Player One</a>
      </body>
    </html>
    """

    assert extract_video_page_identifiers_from_html(html) == ["match-one", "match-two"]


def test_extract_match_video_page_identifiers_from_html_filters_listing_links() -> None:
    html = """
    <html>
      <body>
        <a href="/videos/16.03.2026/">16</a>
        <a href="/videos/3/">3</a>
        <a href="/videos/36208995f95b5152034456cfa5d8a9e0eddcdd58/">Match</a>
      </body>
    </html>
    """

    assert extract_match_video_page_identifiers_from_html(html) == [
        "36208995f95b5152034456cfa5d8a9e0eddcdd58"
    ]


def test_generate_page_listing_urls_handles_ranges() -> None:
    assert generate_page_listing_urls(2, 4) == [
        "https://ttcup.com/videos/2/",
        "https://ttcup.com/videos/3/",
        "https://ttcup.com/videos/4/",
    ]


def test_generate_date_listing_urls_accepts_iso_dates() -> None:
    assert generate_date_listing_urls("2026-03-15", "2026-03-17") == [
        "https://ttcup.com/videos/15.03.2026/",
        "https://ttcup.com/videos/16.03.2026/",
        "https://ttcup.com/videos/17.03.2026/",
    ]


def test_write_listing_urls_deduplicates_and_writes_summary(tmp_path) -> None:
    output_path = Path(tmp_path) / "listing_urls.txt"
    summary = write_listing_urls(
        output_path=output_path,
        urls=[
            "https://ttcup.com/videos/2/",
            "https://ttcup.com/videos/2/",
            "https://ttcup.com/videos/3/",
        ],
        replace=True,
    )

    assert summary["written_url_count"] == 2
    assert output_path.read_text(encoding="utf-8").splitlines() == [
        "https://ttcup.com/videos/2/",
        "https://ttcup.com/videos/3/",
    ]


def test_index_listing_archive_writes_queue_file(tmp_path) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    (paths.raw_listing_dir / "listing-a.html").write_text(
        """
        <html>
          <body>
            <a href="/videos/16.03.2026/">16</a>
            <a href="/videos/36208995f95b5152034456cfa5d8a9e0eddcdd58/">Match One</a>
            <a href="/videos/7b2ddf4fe113eae38008ac04bcabeef9056eb879/">Match Two</a>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    (paths.raw_listing_dir / "listing-b.html").write_text(
        """
        <html>
          <body>
            <a href="/videos/3/">3</a>
            <a href="/videos/7b2ddf4fe113eae38008ac04bcabeef9056eb879/">Match Two</a>
            <a href="/videos/441df37b1f0ff3611368e0f1e139c18221fe0e49/">Match Three</a>
          </body>
        </html>
        """,
        encoding="utf-8",
    )

    summary = index_listing_archive(paths=paths, replace_queue=True)

    assert summary["listing_file_count"] == 2
    assert summary["unique_video_page_identifier_count"] == 3
    assert paths.video_queue_path.read_text(encoding="utf-8").splitlines() == [
        "36208995f95b5152034456cfa5d8a9e0eddcdd58",
        "7b2ddf4fe113eae38008ac04bcabeef9056eb879",
        "441df37b1f0ff3611368e0f1e139c18221fe0e49",
    ]


def test_parse_archived_match_pages_writes_structured_json(tmp_path) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    (paths.raw_match_dir / "sample-match.html").write_text(
        """
        <html>
          <head><title>Sample Match</title></head>
          <body>
            <h1>Player One vs Player Two</h1>
            <a href="/players/player-one/">Player One</a>
            <a href="/players/player-two/">Player Two</a>
            <table>
              <thead>
                <tr><th>Set</th><th>Time</th><th>Score</th><th>Player</th></tr>
              </thead>
              <tbody>
                <tr><td>1</td><td>00:12</td><td>1:0</td><td>Player One</td></tr>
              </tbody>
            </table>
          </body>
        </html>
        """,
        encoding="utf-8",
    )
    paths.match_manifest_path.write_text(
        json.dumps(
            {
                "page_identifier": "sample-match",
                "final_url": "https://ttcup.com/videos/sample-match/",
                "http_status": 200,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    results = parse_archived_match_pages(paths=paths, page_identifiers=["sample-match"])

    output_path = paths.parsed_match_dir / "sample-match.json"
    payload = json.loads(output_path.read_text(encoding="utf-8"))

    assert len(results) == 1
    assert payload["status"] == "ok"
    assert payload["player_names"] == ["Player One", "Player Two"]


def test_run_collection_pipeline_uses_existing_queue_and_writes_summary(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    paths.video_queue_path.write_text(
        "36208995f95b5152034456cfa5d8a9e0eddcdd58\n"
        "7b2ddf4fe113eae38008ac04bcabeef9056eb879\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        workflow,
        "collect_match_pages",
        lambda **kwargs: [
            {"page_identifier": page_identifier}
            for page_identifier in kwargs["page_identifiers"]
        ],
    )
    monkeypatch.setattr(
        workflow,
        "parse_archived_match_pages",
        lambda **kwargs: [
            {"page_identifier": page_identifier, "status": "ok"}
            for page_identifier in kwargs["page_identifiers"]
        ],
    )

    summary = workflow.run_collection_pipeline(
        paths=paths,
        listing_urls=None,
        use_existing_queue=True,
        min_delay_seconds=1.0,
        max_delay_seconds=1.0,
        match_limit=1,
    )

    saved_summary = json.loads((paths.manifest_dir / "pipeline_summary.json").read_text(encoding="utf-8"))

    assert summary["queue_page_identifier_count"] == 1
    assert summary["match_records_written"] == 1
    assert summary["parsed_match_count"] == 1
    assert saved_summary["queue_page_identifier_count"] == 1
