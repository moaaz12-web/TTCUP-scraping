from __future__ import annotations

import json

from app.collectors.ttcup.http_fetch import load_storage_state_cookies
from app.collectors.ttcup.storage import build_collector_paths, ensure_collector_directories
from app.collectors.ttcup import workflow


def test_load_storage_state_cookies_reads_playwright_cookie_payload(tmp_path) -> None:
    storage_state_path = tmp_path / "storage_state.json"
    storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "sessionid",
                        "value": "abc123",
                        "domain": ".ttcup.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    cookies = load_storage_state_cookies(storage_state_path)

    assert cookies.get("sessionid", domain=".ttcup.com", path="/") == "abc123"


def test_load_storage_state_cookies_requires_ttcup_session_cookie(tmp_path) -> None:
    storage_state_path = tmp_path / "storage_state.json"
    storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "other",
                        "value": "abc123",
                        "domain": ".example.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    try:
        load_storage_state_cookies(storage_state_path)
    except ValueError as exc:
        assert "bootstrap-session" in str(exc)
    else:
        raise AssertionError("Expected TTCup session validation to fail.")


def test_collect_listing_pages_http_mode_writes_queue_and_manifest(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    paths.storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "sessionid",
                        "value": "abc123",
                        "domain": ".ttcup.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        workflow,
        "_capture_page_http",
        lambda **kwargs: {
            "requested_url": kwargs["requested_url"],
            "final_url": kwargs["requested_url"],
            "http_status": 200,
            "html": """
                <html>
                  <body>
                    <a href="/videos/36208995f95b5152034456cfa5d8a9e0eddcdd58/">Match One</a>
                  </body>
                </html>
            """,
            "captcha_detected": False,
            "fetched_at": "2026-03-17T00:00:00+00:00",
        },
    )

    records = workflow.collect_listing_pages(
        urls=["https://ttcup.com/videos/16.03.2026/"],
        paths=paths,
        min_delay_seconds=0,
        max_delay_seconds=0,
        fetch_mode="http",
    )

    assert len(records) == 1
    assert records[0]["video_page_identifiers"] == ["36208995f95b5152034456cfa5d8a9e0eddcdd58"]
    assert paths.video_queue_path.read_text(encoding="utf-8").splitlines() == [
        "36208995f95b5152034456cfa5d8a9e0eddcdd58"
    ]


def test_collect_listing_pages_skips_existing_snapshot_before_fetch(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    existing_url = "https://ttcup.com/videos/16.03.2026/"
    html_path = paths.raw_listing_dir / "videos-16-03-2026-dummy.html"
    html_path.write_text("<html></html>", encoding="utf-8")

    monkeypatch.setattr(
        workflow,
        "listing_snapshot_filename",
        lambda requested_url: "videos-16-03-2026-dummy.html",
    )
    monkeypatch.setattr(
        workflow,
        "_capture_page_http",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("fetch should have been skipped")),
    )

    records = workflow.collect_listing_pages(
        urls=[existing_url],
        paths=paths,
        min_delay_seconds=0,
        max_delay_seconds=0,
        fetch_mode="http",
    )

    assert records == []


def test_collect_match_pages_http_mode_writes_archive_and_manifest(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    paths.storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "sessionid",
                        "value": "abc123",
                        "domain": ".ttcup.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        workflow,
        "_capture_page_http",
        lambda **kwargs: {
            "requested_url": kwargs["requested_url"],
            "final_url": kwargs["requested_url"],
            "http_status": 200,
            "html": """
                <html>
                  <head><title>Sample Match</title></head>
                  <body>
                    <h1>Player One vs Player Two</h1>
                    <a href="/players/player-one/">Player One</a>
                    <a href="/players/player-two/">Player Two</a>
                    <table>
                      <tbody>
                        <tr><td>1</td><td>00:12</td><td>1:0</td><td>Player One</td></tr>
                      </tbody>
                    </table>
                  </body>
                </html>
            """,
            "captcha_detected": False,
            "fetched_at": "2026-03-17T00:00:00+00:00",
        },
    )

    records = workflow.collect_match_pages(
        page_identifiers=["36208995f95b5152034456cfa5d8a9e0eddcdd58"],
        paths=paths,
        min_delay_seconds=0,
        max_delay_seconds=0,
        fetch_mode="http",
    )

    assert len(records) == 1
    assert records[0]["parse_status"] == "ok"
    assert (paths.raw_match_dir / "36208995f95b5152034456cfa5d8a9e0eddcdd58.html").exists()


def test_capture_page_http_treats_429_as_access_challenge(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    paths.storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "sessionid",
                        "value": "abc123",
                        "domain": ".ttcup.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    class _FakeResponse:
        def __init__(self, url: str):
            self.url = url
            self.status_code = 429
            self.text = "<html><body>Too Many Requests</body></html>"

    class _FakeClient:
        def __init__(self):
            self.cookies = object()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, requested_url: str):
            return _FakeResponse(requested_url)

    monkeypatch.setattr(
        workflow,
        "build_http_client",
        lambda **kwargs: _FakeClient(),
    )
    monkeypatch.setattr(
        workflow,
        "persist_storage_state_cookies",
        lambda *args, **kwargs: None,
    )

    capture = workflow._capture_page_http(
        client=_FakeClient(),
        requested_url="https://ttcup.com/videos/16.03.2026/",
        storage_state_path=paths.storage_state_path,
        timeout_ms=30_000,
        allow_manual_captcha=False,
    )

    assert capture["http_status"] == 429
    assert capture["captcha_detected"] is True


def test_collect_listing_pages_http_mode_reuses_one_client_per_batch(tmp_path, monkeypatch) -> None:
    paths = build_collector_paths(tmp_path)
    ensure_collector_directories(paths)
    paths.storage_state_path.write_text(
        json.dumps(
            {
                "cookies": [
                    {
                        "name": "sessionid",
                        "value": "abc123",
                        "domain": ".ttcup.com",
                        "path": "/",
                    }
                ],
                "origins": [],
            }
        ),
        encoding="utf-8",
    )

    build_calls: list[str] = []

    class _FakeResponse:
        def __init__(self, url: str):
            self.url = url
            self.status_code = 200
            self.text = """
                <html>
                  <body>
                    <a href="/videos/36208995f95b5152034456cfa5d8a9e0eddcdd58/">Match One</a>
                  </body>
                </html>
            """

    class _FakeClient:
        def __init__(self):
            self.cookies = object()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, requested_url: str):
            return _FakeResponse(requested_url)

    monkeypatch.setattr(
        workflow,
        "build_http_client",
        lambda **kwargs: build_calls.append("build") or _FakeClient(),
    )
    monkeypatch.setattr(
        workflow,
        "persist_storage_state_cookies",
        lambda *args, **kwargs: None,
    )

    records = workflow.collect_listing_pages(
        urls=[
            "https://ttcup.com/videos/16.03.2026/",
            "https://ttcup.com/videos/17.03.2026/",
        ],
        paths=paths,
        min_delay_seconds=0,
        max_delay_seconds=0,
        fetch_mode="http",
    )

    assert len(records) == 2
    assert build_calls == ["build"]
