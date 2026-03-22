from __future__ import annotations

import datetime as dt
import json
import random
import time
from pathlib import Path
from typing import Any, Iterable, Literal

from app.collectors.ttcup.http_fetch import (
    build_http_client,
    persist_storage_state_cookies,
    sync_client_cookies_from_storage_state,
)
from app.collectors.ttcup.progress import TerminalProgress
from app.collectors.ttcup.storage import (
    CollectorPaths,
    append_jsonl_record,
    append_unique_lines,
    ensure_collector_directories,
    listing_snapshot_filename,
    load_jsonl_records,
    overwrite_lines,
    read_lines,
    write_json,
    write_text,
)
from app.core.config import get_settings
from app.services.ttcup_preview import (
    TTCUP_BASE_URL,
    build_ttcup_video_url,
    detect_captcha_response,
    extract_match_video_page_identifiers_from_html,
    parse_ttcup_video_html,
    unique_preserve_order,
)


class CollectorAbort(RuntimeError):
    """Raised when TTCup redirects collection back to captcha."""


FetchMode = Literal["http", "browser"]


def _require_playwright():
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run `uv sync` and then "
            "`uv run playwright install chromium` before using the collector."
        ) from exc

    return sync_playwright, PlaywrightTimeoutError, PlaywrightError


def _timestamp() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _parse_date_input(value: str) -> dt.date:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(value, fmt).date()
        except ValueError:
            continue

    raise ValueError(
        f"Invalid date value: {value}. Use YYYY-MM-DD or DD.MM.YYYY."
    )


def _progress_label(value: str, *, prefix: str | None = None, max_length: int = 28) -> str:
    compact_value = value.strip().strip("/")
    if "/" in compact_value:
        compact_value = compact_value.rsplit("/", 1)[-1]
    if len(compact_value) > max_length:
        compact_value = compact_value[: max_length - 3] + "..."
    if prefix:
        return f"{prefix} {compact_value}"
    return compact_value


def build_ttcup_listing_url(identifier: str) -> str:
    cleaned_identifier = identifier.strip("/")
    return f"{TTCUP_BASE_URL}/videos/{cleaned_identifier}/"


def generate_page_listing_urls(start_page: int, end_page: int) -> list[str]:
    step = 1 if end_page >= start_page else -1
    return [
        build_ttcup_listing_url(str(page_number))
        for page_number in range(start_page, end_page + step, step)
    ]


def generate_date_listing_urls(start_date: str, end_date: str) -> list[str]:
    start = _parse_date_input(start_date)
    end = _parse_date_input(end_date)
    step_days = 1 if end >= start else -1

    current = start
    urls: list[str] = []
    while True:
        urls.append(build_ttcup_listing_url(current.strftime("%d.%m.%Y")))
        if current == end:
            break
        current += dt.timedelta(days=step_days)

    return urls


def write_listing_urls(
    *,
    output_path: Path,
    urls: list[str],
    replace: bool = False,
) -> dict[str, Any]:
    normalized_urls = unique_preserve_order(urls)
    if replace:
        overwrite_lines(output_path, normalized_urls)
        written_urls = normalized_urls
    else:
        written_urls = append_unique_lines(output_path, normalized_urls)

    summary = {
        "output_path": str(output_path),
        "input_url_count": len(normalized_urls),
        "written_url_count": len(written_urls),
        "urls": written_urls,
    }
    write_json(output_path.parent / "listing_url_generation_summary.json", summary)
    return summary


def _sleep_between(page: Any, min_delay_seconds: float, max_delay_seconds: float) -> None:
    if max_delay_seconds < min_delay_seconds:
        min_delay_seconds, max_delay_seconds = max_delay_seconds, min_delay_seconds

    delay_seconds = random.uniform(min_delay_seconds, max_delay_seconds)
    page.wait_for_timeout(int(delay_seconds * 1000))


def _sleep_between_http(min_delay_seconds: float, max_delay_seconds: float) -> None:
    if max_delay_seconds < min_delay_seconds:
        min_delay_seconds, max_delay_seconds = max_delay_seconds, min_delay_seconds

    time.sleep(random.uniform(min_delay_seconds, max_delay_seconds))


def _stabilize_page(page: Any, timeout_ms: int, playwright_timeout_error: type[Exception]) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 8_000))
    except playwright_timeout_error:
        pass

    page.wait_for_timeout(1_500)


def _wait_for_client_render(page: Any, wait_ms: int) -> None:
    if wait_ms <= 0:
        return

    page.wait_for_timeout(wait_ms)


def _read_page_content(
    page: Any,
    *,
    playwright_error: type[Exception],
    playwright_timeout_error: type[Exception],
    timeout_ms: int,
) -> str:
    attempts = 4

    for attempt in range(attempts):
        try:
            return page.content()
        except playwright_error as exc:
            message = str(exc).lower()
            if "page is navigating" not in message and "changing the content" not in message:
                raise

            _stabilize_page(page, timeout_ms=timeout_ms, playwright_timeout_error=playwright_timeout_error)
            if attempt == attempts - 1:
                raise

    raise RuntimeError("Failed to read TTCup page content after multiple retries.")


def _maybe_handle_manual_captcha(
    page: Any,
    *,
    requested_url: str,
    final_url: str,
    html: str,
    captcha_detected: bool,
    allow_manual_captcha: bool,
    timeout_ms: int,
    post_stabilize_wait_ms: int,
    playwright_error: type[Exception],
    playwright_timeout_error: type[Exception],
) -> tuple[str, str, bool]:
    if not captcha_detected or not allow_manual_captcha:
        return final_url, html, captcha_detected

    print(f"Captcha detected while collecting {requested_url}")
    print("Solve it in the browser window, then return here.")
    input("Press Enter once TTCup has loaded the target page... ")

    try:
        page.wait_for_function(
            "() => !window.location.pathname.includes('/captcha/')",
            timeout=timeout_ms,
        )
    except playwright_timeout_error:
        pass

    _stabilize_page(page, timeout_ms=timeout_ms, playwright_timeout_error=playwright_timeout_error)
    _wait_for_client_render(page, post_stabilize_wait_ms)
    refreshed_url = page.url
    refreshed_html = _read_page_content(
        page,
        playwright_error=playwright_error,
        playwright_timeout_error=playwright_timeout_error,
        timeout_ms=timeout_ms,
    )
    return refreshed_url, refreshed_html, detect_captcha_response(refreshed_url, refreshed_html)


def _capture_page(
    page: Any,
    *,
    requested_url: str,
    timeout_ms: int,
    allow_manual_captcha: bool,
    post_stabilize_wait_ms: int = 0,
    playwright_error: type[Exception],
    playwright_timeout_error: type[Exception],
) -> dict[str, Any]:
    response = page.goto(requested_url, wait_until="domcontentloaded", timeout=timeout_ms)
    _stabilize_page(page, timeout_ms=timeout_ms, playwright_timeout_error=playwright_timeout_error)
    _wait_for_client_render(page, post_stabilize_wait_ms)

    final_url = page.url
    html = _read_page_content(
        page,
        playwright_error=playwright_error,
        playwright_timeout_error=playwright_timeout_error,
        timeout_ms=timeout_ms,
    )
    http_status = response.status if response is not None else 0
    captcha_detected = detect_captcha_response(final_url, html)
    final_url, html, captcha_detected = _maybe_handle_manual_captcha(
        page,
        requested_url=requested_url,
        final_url=final_url,
        html=html,
        captcha_detected=captcha_detected,
        allow_manual_captcha=allow_manual_captcha,
        timeout_ms=timeout_ms,
        post_stabilize_wait_ms=post_stabilize_wait_ms,
        playwright_error=playwright_error,
        playwright_timeout_error=playwright_timeout_error,
    )

    return {
        "requested_url": requested_url,
        "final_url": final_url,
        "http_status": http_status,
        "html": html,
        "captcha_detected": captcha_detected,
        "fetched_at": _timestamp(),
    }


def _recover_page_with_playwright(
    *,
    requested_url: str,
    storage_state_path: Path,
    timeout_ms: int,
) -> dict[str, Any]:
    sync_playwright, playwright_timeout_error, playwright_error = _require_playwright()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        context_kwargs: dict[str, Any] = {"ignore_https_errors": True}
        if storage_state_path.exists():
            context_kwargs["storage_state"] = str(storage_state_path)
        context = browser.new_context(**context_kwargs)
        page = context.new_page()
        response = page.goto(requested_url, wait_until="domcontentloaded", timeout=timeout_ms)

        print(f"Captcha detected while collecting {requested_url}")
        print("Solve it in the browser window, then return here.")
        input("Press Enter once TTCup has loaded the target page... ")

        try:
            page.wait_for_function(
                "() => !window.location.pathname.includes('/captcha/')",
                timeout=timeout_ms,
            )
        except playwright_timeout_error:
            pass

        _stabilize_page(
            page,
            timeout_ms=timeout_ms,
            playwright_timeout_error=playwright_timeout_error,
        )
        html = _read_page_content(
            page,
            playwright_error=playwright_error,
            playwright_timeout_error=playwright_timeout_error,
            timeout_ms=timeout_ms,
        )
        final_url = page.url
        context.storage_state(path=str(storage_state_path))
        browser.close()

    return {
        "requested_url": requested_url,
        "final_url": final_url,
        "http_status": response.status if response is not None else 0,
        "html": html,
        "captcha_detected": detect_captcha_response(final_url, html),
        "fetched_at": _timestamp(),
    }


def _capture_page_http(
    *,
    client: Any,
    requested_url: str,
    storage_state_path: Path,
    timeout_ms: int,
    allow_manual_captcha: bool,
) -> dict[str, Any]:
    response = client.get(requested_url)
    persist_storage_state_cookies(storage_state_path, client.cookies)

    final_url = str(response.url)
    html = response.text
    challenge_detected = (
        response.status_code in {401, 403, 429}
        or detect_captcha_response(final_url, html)
    )
    capture = {
        "requested_url": requested_url,
        "final_url": final_url,
        "http_status": response.status_code,
        "html": html,
        "captcha_detected": challenge_detected,
        "fetched_at": _timestamp(),
    }

    if capture["captcha_detected"] and allow_manual_captcha:
        recovered_capture = _recover_page_with_playwright(
            requested_url=requested_url,
            storage_state_path=storage_state_path,
            timeout_ms=timeout_ms,
        )
        sync_client_cookies_from_storage_state(client, storage_state_path)
        return recovered_capture

    return capture


def bootstrap_session(
    *,
    start_url: str,
    storage_state_path: Path,
    headless: bool = False,
) -> Path:
    sync_playwright, _, _ = _require_playwright()
    storage_state_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        page.goto(start_url, wait_until="domcontentloaded", timeout=30_000)

        print(f"Opened TTCup bootstrap page: {start_url}")
        print("Solve any captcha/login in the browser window, then return here.")
        input("Press Enter once the session is ready to save storage state... ")

        context.storage_state(path=str(storage_state_path))
        browser.close()

    return storage_state_path


def collect_listing_pages(
    *,
    urls: list[str],
    paths: CollectorPaths,
    min_delay_seconds: float,
    max_delay_seconds: float,
    headless: bool = False,
    stop_on_captcha: bool = True,
    overwrite: bool = False,
    timeout_ms: int = 30_000,
    fetch_mode: FetchMode = "http",
    progress: TerminalProgress | None = None,
) -> list[dict[str, Any]]:
    if not urls:
        return []

    ensure_collector_directories(paths)
    pending_urls = [
        requested_url
        for requested_url in unique_preserve_order(urls)
        if overwrite or not (paths.raw_listing_dir / listing_snapshot_filename(requested_url)).exists()
    ]
    if not pending_urls:
        return []

    records: list[dict[str, Any]] = []
    if progress is not None:
        progress.start_phase("Listing pages", len(pending_urls))

    try:
        if fetch_mode == "browser":
            sync_playwright, playwright_timeout_error, playwright_error = _require_playwright()

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=headless)
                context = browser.new_context(
                    storage_state=str(paths.storage_state_path),
                    ignore_https_errors=True,
                )
                page = context.new_page()

                for index, requested_url in enumerate(pending_urls):
                    capture = _capture_page(
                        page,
                        requested_url=requested_url,
                        timeout_ms=timeout_ms,
                        allow_manual_captcha=not headless,
                        playwright_error=playwright_error,
                        playwright_timeout_error=playwright_timeout_error,
                    )
                    html_path = paths.raw_listing_dir / listing_snapshot_filename(requested_url)
                    write_text(html_path, capture["html"])
                    video_page_identifiers = extract_match_video_page_identifiers_from_html(capture["html"])
                    queued_identifiers = append_unique_lines(paths.video_queue_path, video_page_identifiers)
                    record = {
                        "requested_url": requested_url,
                        "final_url": capture["final_url"],
                        "http_status": capture["http_status"],
                        "fetched_at": capture["fetched_at"],
                        "captcha_detected": capture["captcha_detected"],
                        "html_path": str(html_path),
                        "video_page_identifier_count": len(video_page_identifiers),
                        "video_page_identifiers": video_page_identifiers,
                        "new_video_page_identifiers": queued_identifiers,
                    }
                    append_jsonl_record(paths.listing_manifest_path, record)
                    records.append(record)
                    context.storage_state(path=str(paths.storage_state_path))
                    if progress is not None:
                        progress.advance(
                            detail=(
                                f"{_progress_label(requested_url)} "
                                f"+{len(queued_identifiers)} ids"
                            )
                        )

                    if capture["captcha_detected"] and stop_on_captcha:
                        browser.close()
                        raise CollectorAbort(
                            f"TTCup redirected listing collection to captcha at {capture['final_url']}."
                        )

                    if index < len(pending_urls) - 1:
                        _sleep_between(
                            page,
                            min_delay_seconds=min_delay_seconds,
                            max_delay_seconds=max_delay_seconds,
                        )

                browser.close()
        else:
            with build_http_client(storage_state_path=paths.storage_state_path, timeout_ms=timeout_ms) as client:
                for index, requested_url in enumerate(pending_urls):
                    capture = _capture_page_http(
                        client=client,
                        requested_url=requested_url,
                        storage_state_path=paths.storage_state_path,
                        timeout_ms=timeout_ms,
                        allow_manual_captcha=not headless,
                    )
                    html_path = paths.raw_listing_dir / listing_snapshot_filename(requested_url)

                    write_text(html_path, capture["html"])
                    video_page_identifiers = extract_match_video_page_identifiers_from_html(capture["html"])
                    queued_identifiers = append_unique_lines(paths.video_queue_path, video_page_identifiers)
                    record = {
                        "requested_url": requested_url,
                        "final_url": capture["final_url"],
                        "http_status": capture["http_status"],
                        "fetched_at": capture["fetched_at"],
                        "captcha_detected": capture["captcha_detected"],
                        "html_path": str(html_path),
                        "video_page_identifier_count": len(video_page_identifiers),
                        "video_page_identifiers": video_page_identifiers,
                        "new_video_page_identifiers": queued_identifiers,
                    }
                    append_jsonl_record(paths.listing_manifest_path, record)
                    records.append(record)
                    if progress is not None:
                        progress.advance(
                            detail=(
                                f"{_progress_label(requested_url)} "
                                f"+{len(queued_identifiers)} ids"
                            )
                        )

                    if capture["captcha_detected"] and stop_on_captcha:
                        raise CollectorAbort(
                            f"TTCup redirected listing collection to captcha at {capture['final_url']}."
                        )

                    if index < len(pending_urls) - 1:
                        _sleep_between_http(
                            min_delay_seconds=min_delay_seconds,
                            max_delay_seconds=max_delay_seconds,
                        )
    except Exception:
        if progress is not None:
            progress.finish_phase(detail="aborted", complete=False)
        raise

    if progress is not None:
        progress.finish_phase(detail=f"saved {len(records)}", complete=True)
    return records


def load_queue_page_identifiers(
    *,
    paths: CollectorPaths,
    match_limit: int | None = None,
) -> list[str]:
    page_identifiers = read_lines(paths.video_queue_path)
    if match_limit is None:
        return page_identifiers
    return page_identifiers[:match_limit]


def index_listing_archive(
    *,
    paths: CollectorPaths,
    replace_queue: bool = False,
    progress: TerminalProgress | None = None,
) -> dict[str, Any]:
    ensure_collector_directories(paths)

    listing_files = sorted(paths.raw_listing_dir.glob("*.html"))
    all_video_page_identifiers: list[str] = []
    summary_items: list[dict[str, Any]] = []
    if progress is not None and listing_files:
        progress.start_phase("Listing archive", len(listing_files))

    try:
        for html_path in listing_files:
            html = html_path.read_text(encoding="utf-8")
            video_page_identifiers = extract_match_video_page_identifiers_from_html(html)
            all_video_page_identifiers.extend(video_page_identifiers)
            summary_items.append(
                {
                    "html_path": str(html_path),
                    "video_page_identifier_count": len(video_page_identifiers),
                    "video_page_identifiers": video_page_identifiers,
                }
            )
            if progress is not None and listing_files:
                progress.advance(detail=html_path.name)
    except Exception:
        if progress is not None and listing_files:
            progress.finish_phase(detail="aborted", complete=False)
        raise

    unique_identifiers = unique_preserve_order(all_video_page_identifiers)
    if replace_queue:
        overwrite_lines(paths.video_queue_path, unique_identifiers)
        queued_identifiers = unique_identifiers
    else:
        queued_identifiers = append_unique_lines(paths.video_queue_path, unique_identifiers)

    summary = {
        "indexed_at": _timestamp(),
        "listing_file_count": len(listing_files),
        "unique_video_page_identifier_count": len(unique_identifiers),
        "queued_video_page_identifier_count": len(queued_identifiers),
        "video_queue_path": str(paths.video_queue_path),
        "items": summary_items,
    }
    write_json(paths.manifest_dir / "listing_index_summary.json", summary)
    if progress is not None and listing_files:
        progress.finish_phase(detail=f"{len(unique_identifiers)} ids", complete=True)
    return summary


def _latest_match_manifest_index(paths: CollectorPaths) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for record in load_jsonl_records(paths.match_manifest_path):
        page_identifier = record.get("page_identifier")
        if page_identifier:
            index[page_identifier] = record
    return index


def _pending_match_identifiers(
    *,
    requested_identifiers: list[str],
    paths: CollectorPaths,
    overwrite: bool,
) -> list[str]:
    unique_identifiers = unique_preserve_order(requested_identifiers)
    if overwrite:
        return unique_identifiers

    existing = {path.stem for path in paths.raw_match_dir.glob("*.html")}
    return [page_identifier for page_identifier in unique_identifiers if page_identifier not in existing]


def collect_match_pages(
    *,
    page_identifiers: list[str],
    paths: CollectorPaths,
    min_delay_seconds: float,
    max_delay_seconds: float,
    headless: bool = False,
    stop_on_captcha: bool = True,
    overwrite: bool = False,
    timeout_ms: int = 30_000,
    fetch_mode: FetchMode = "http",
    progress: TerminalProgress | None = None,
) -> list[dict[str, Any]]:
    ensure_collector_directories(paths)
    pending_identifiers = _pending_match_identifiers(
        requested_identifiers=page_identifiers,
        paths=paths,
        overwrite=overwrite,
    )
    if not pending_identifiers:
        return []

    records: list[dict[str, Any]] = []
    if progress is not None:
        progress.start_phase("Match pages", len(pending_identifiers))

    try:
        if fetch_mode == "browser":
            settings = get_settings()
            match_render_wait_ms = int(max(settings.ttcup_match_render_wait_seconds, 0) * 1000)
            sync_playwright, playwright_timeout_error, playwright_error = _require_playwright()

            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=headless)
                context = browser.new_context(
                    storage_state=str(paths.storage_state_path),
                    ignore_https_errors=True,
                )
                page = context.new_page()

                for index, page_identifier in enumerate(pending_identifiers):
                    requested_url = build_ttcup_video_url(page_identifier)
                    capture = _capture_page(
                        page,
                        requested_url=requested_url,
                        timeout_ms=timeout_ms,
                        allow_manual_captcha=not headless,
                        post_stabilize_wait_ms=match_render_wait_ms,
                        playwright_error=playwright_error,
                        playwright_timeout_error=playwright_timeout_error,
                    )
                    html_path = paths.raw_match_dir / f"{page_identifier}.html"
                    write_text(html_path, capture["html"])

                    parsed_preview = parse_ttcup_video_html(
                        page_identifier=page_identifier,
                        source_url=capture["final_url"],
                        html=capture["html"],
                        http_status=capture["http_status"],
                    )
                    record = {
                        "page_identifier": page_identifier,
                        "requested_url": requested_url,
                        "final_url": capture["final_url"],
                        "http_status": capture["http_status"],
                        "fetched_at": capture["fetched_at"],
                        "captcha_detected": capture["captcha_detected"],
                        "html_path": str(html_path),
                        "parse_status": parsed_preview.status,
                        "field_stats": parsed_preview.field_stats.model_dump(mode="json"),
                    }
                    append_jsonl_record(paths.match_manifest_path, record)
                    records.append(record)
                    context.storage_state(path=str(paths.storage_state_path))
                    if progress is not None:
                        progress.advance(
                            detail=f"{_progress_label(page_identifier)} {parsed_preview.status}"
                        )

                    if capture["captcha_detected"] and stop_on_captcha:
                        browser.close()
                        raise CollectorAbort(
                            f"TTCup redirected match collection to captcha at {capture['final_url']}."
                        )

                    if index < len(pending_identifiers) - 1:
                        _sleep_between(
                            page,
                            min_delay_seconds=min_delay_seconds,
                            max_delay_seconds=max_delay_seconds,
                        )

                browser.close()
        else:
            with build_http_client(storage_state_path=paths.storage_state_path, timeout_ms=timeout_ms) as client:
                for index, page_identifier in enumerate(pending_identifiers):
                    requested_url = build_ttcup_video_url(page_identifier)
                    capture = _capture_page_http(
                        client=client,
                        requested_url=requested_url,
                        storage_state_path=paths.storage_state_path,
                        timeout_ms=timeout_ms,
                        allow_manual_captcha=not headless,
                    )
                    html_path = paths.raw_match_dir / f"{page_identifier}.html"
                    write_text(html_path, capture["html"])

                    parsed_preview = parse_ttcup_video_html(
                        page_identifier=page_identifier,
                        source_url=capture["final_url"],
                        html=capture["html"],
                        http_status=capture["http_status"],
                    )
                    record = {
                        "page_identifier": page_identifier,
                        "requested_url": requested_url,
                        "final_url": capture["final_url"],
                        "http_status": capture["http_status"],
                        "fetched_at": capture["fetched_at"],
                        "captcha_detected": capture["captcha_detected"],
                        "html_path": str(html_path),
                        "parse_status": parsed_preview.status,
                        "field_stats": parsed_preview.field_stats.model_dump(mode="json"),
                    }
                    append_jsonl_record(paths.match_manifest_path, record)
                    records.append(record)
                    if progress is not None:
                        progress.advance(
                            detail=f"{_progress_label(page_identifier)} {parsed_preview.status}"
                        )

                    if capture["captcha_detected"] and stop_on_captcha:
                        raise CollectorAbort(
                            f"TTCup redirected match collection to captcha at {capture['final_url']}."
                        )

                    if index < len(pending_identifiers) - 1:
                        _sleep_between_http(
                            min_delay_seconds=min_delay_seconds,
                            max_delay_seconds=max_delay_seconds,
                        )
    except Exception:
        if progress is not None:
            progress.finish_phase(detail="aborted", complete=False)
        raise

    if progress is not None:
        progress.finish_phase(detail=f"saved {len(records)}", complete=True)
    return records


def load_page_identifiers(
    *,
    inline_values: Iterable[str] | None = None,
    file_path: Path | None = None,
) -> list[str]:
    page_identifiers = list(inline_values or [])
    if file_path is not None:
        page_identifiers.extend(read_lines(file_path))
    return unique_preserve_order(page_identifiers)


def parse_archived_match_pages(
    *,
    paths: CollectorPaths,
    page_identifiers: list[str] | None = None,
    overwrite: bool = False,
    progress: TerminalProgress | None = None,
) -> list[dict[str, Any]]:
    ensure_collector_directories(paths)
    manifest_index = _latest_match_manifest_index(paths)
    selected_identifiers = page_identifiers or sorted(path.stem for path in paths.raw_match_dir.glob("*.html"))
    results: list[dict[str, Any]] = []
    identifiers_to_process = unique_preserve_order(selected_identifiers)
    if progress is not None and identifiers_to_process:
        progress.start_phase("Parsing matches", len(identifiers_to_process))

    try:
        for page_identifier in identifiers_to_process:
            html_path = paths.raw_match_dir / f"{page_identifier}.html"
            if not html_path.exists():
                if progress is not None and identifiers_to_process:
                    progress.advance(detail=f"{_progress_label(page_identifier)} missing")
                continue

            output_path = paths.parsed_match_dir / f"{page_identifier}.json"
            if output_path.exists() and not overwrite:
                if progress is not None and identifiers_to_process:
                    progress.advance(detail=f"{_progress_label(page_identifier)} skipped")
                continue

            manifest_record = manifest_index.get(page_identifier, {})
            html = html_path.read_text(encoding="utf-8")
            http_status = int(manifest_record.get("http_status", 200))
            source_url = manifest_record.get("final_url", build_ttcup_video_url(page_identifier))
            parsed = parse_ttcup_video_html(
                page_identifier=page_identifier,
                source_url=source_url,
                html=html,
                http_status=http_status,
            )
            write_json(output_path, parsed.model_dump(mode="json"))
            results.append(
                {
                    "page_identifier": page_identifier,
                    "output_path": str(output_path),
                    "status": parsed.status,
                }
            )
            if progress is not None and identifiers_to_process:
                progress.advance(detail=f"{_progress_label(page_identifier)} {parsed.status}")
    except Exception:
        if progress is not None and identifiers_to_process:
            progress.finish_phase(detail="aborted", complete=False)
        raise

    write_json(
        paths.manifest_dir / "parse_summary.json",
        {
            "parsed_at": _timestamp(),
            "parsed_match_count": len(results),
            "items": results,
        },
    )
    if progress is not None and identifiers_to_process:
        progress.finish_phase(detail=f"saved {len(results)}", complete=True)
    return results


def print_json(payload: dict[str, Any] | list[dict[str, Any]]) -> None:
    print(json.dumps(payload, indent=2, ensure_ascii=True))


def run_collection_pipeline(
    *,
    paths: CollectorPaths,
    listing_urls: list[str] | None,
    use_existing_queue: bool,
    min_delay_seconds: float,
    max_delay_seconds: float,
    headless: bool = False,
    stop_on_captcha: bool = True,
    overwrite_listings: bool = False,
    overwrite_matches: bool = False,
    overwrite_parsed: bool = False,
    match_limit: int | None = None,
    fetch_mode: FetchMode = "http",
    progress: TerminalProgress | None = None,
) -> dict[str, Any]:
    ensure_collector_directories(paths)

    if not listing_urls and not use_existing_queue:
        raise ValueError("Provide listing URLs or set use_existing_queue=True.")

    listing_records: list[dict[str, Any]] = []

    if listing_urls:
        listing_records = collect_listing_pages(
            urls=listing_urls,
            paths=paths,
            min_delay_seconds=min_delay_seconds,
            max_delay_seconds=max_delay_seconds,
            headless=headless,
            stop_on_captcha=stop_on_captcha,
            overwrite=overwrite_listings,
            fetch_mode=fetch_mode,
            progress=progress,
        )
        queue_summary = index_listing_archive(paths=paths, replace_queue=True, progress=progress)
    else:
        queued_identifiers = load_queue_page_identifiers(paths=paths, match_limit=None)
        if progress is not None:
            progress.note(
                f"Using existing queue from {paths.video_queue_path} "
                f"({len(queued_identifiers)} ids)."
            )
        queue_summary = {
            "indexed_at": _timestamp(),
            "listing_file_count": 0,
            "unique_video_page_identifier_count": len(queued_identifiers),
            "queued_video_page_identifier_count": len(queued_identifiers),
            "video_queue_path": str(paths.video_queue_path),
            "items": [],
            "used_existing_queue": True,
        }

    target_page_identifiers = load_queue_page_identifiers(paths=paths, match_limit=match_limit)
    match_records = collect_match_pages(
        page_identifiers=target_page_identifiers,
        paths=paths,
        min_delay_seconds=min_delay_seconds,
        max_delay_seconds=max_delay_seconds,
        headless=headless,
        stop_on_captcha=stop_on_captcha,
        overwrite=overwrite_matches,
        fetch_mode=fetch_mode,
        progress=progress,
    )
    parsed_records = (
        parse_archived_match_pages(
            paths=paths,
            page_identifiers=target_page_identifiers,
            overwrite=overwrite_parsed,
            progress=progress,
        )
        if target_page_identifiers
        else []
    )

    summary = {
        "completed_at": _timestamp(),
        "listing_url_count": len(listing_urls or []),
        "queue_page_identifier_count": len(target_page_identifiers),
        "listing_records_written": len(listing_records),
        "match_records_written": len(match_records),
        "parsed_match_count": len(parsed_records),
        "fetch_mode": fetch_mode,
        "queue_summary": queue_summary,
        "video_queue_path": str(paths.video_queue_path),
        "listing_manifest_path": str(paths.listing_manifest_path),
        "match_manifest_path": str(paths.match_manifest_path),
        "parse_summary_path": str(paths.manifest_dir / "parse_summary.json"),
        "pipeline_summary_path": str(paths.manifest_dir / "pipeline_summary.json"),
    }
    write_json(paths.manifest_dir / "pipeline_summary.json", summary)
    return summary
