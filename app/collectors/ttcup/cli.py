from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Sequence

from app.collectors.ttcup.ingestion import ingest_parsed_match_files
from app.collectors.ttcup.progress import TerminalProgress
from app.collectors.ttcup.storage import build_collector_paths
from app.collectors.ttcup.workflow import (
    CollectorAbort,
    bootstrap_session,
    generate_date_listing_urls,
    generate_page_listing_urls,
    collect_listing_pages,
    collect_match_pages,
    index_listing_archive,
    load_page_identifiers,
    parse_archived_match_pages,
    print_json,
    run_collection_pipeline,
    write_listing_urls,
)
from app.core.config import get_settings


def _build_paths(data_dir: Path | None, storage_state: Path | None):
    settings = get_settings()
    resolved_data_dir = data_dir or settings.ttcup_data_dir
    resolved_storage_state = storage_state or settings.ttcup_storage_state_path
    return build_collector_paths(
        root=Path(resolved_data_dir),
        storage_state_path=Path(resolved_storage_state) if resolved_storage_state is not None else None,
    )


def _read_urls(args: argparse.Namespace, parser: argparse.ArgumentParser) -> list[str]:
    urls = list(args.url or [])
    if args.urls_file is not None:
        urls.extend(
            [
                line.strip()
                for line in Path(args.urls_file).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        )

    page_start = getattr(args, "page_start", None)
    page_end = getattr(args, "page_end", None)
    if page_start is not None or page_end is not None:
        if page_start is None or page_end is None:
            parser.error("Provide both --page-start and --page-end.")
        urls.extend(generate_page_listing_urls(page_start, page_end))

    date_start = getattr(args, "date_start", None)
    date_end = getattr(args, "date_end", None)
    if date_start is not None or date_end is not None:
        if date_start is None or date_end is None:
            parser.error("Provide both --date-start and --date-end.")
        try:
            urls.extend(generate_date_listing_urls(date_start, date_end))
        except ValueError as exc:
            parser.error(str(exc))

    urls = list(dict.fromkeys(urls))
    if not urls:
        parser.error(
            "Provide at least one listing input: --url, --urls-file, "
            "--page-start/--page-end, or --date-start/--date-end."
        )

    return urls


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="TTCup collector workflow.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    fetch_mode_choices = ("http", "browser")

    bootstrap_parser = subparsers.add_parser(
        "bootstrap-session",
        help="Open TTCup in a headed browser and save authenticated storage state.",
    )
    bootstrap_parser.add_argument("--start-url", default=settings.ttcup_bootstrap_url)
    bootstrap_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    bootstrap_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    bootstrap_parser.add_argument("--headless", action="store_true", default=False)

    listings_parser = subparsers.add_parser(
        "collect-listings",
        help="Collect TTCup listing pages, save HTML snapshots, and queue match page identifiers.",
    )
    listings_parser.add_argument("--url", action="append", default=[])
    listings_parser.add_argument("--urls-file", type=Path)
    listings_parser.add_argument("--page-start", type=int)
    listings_parser.add_argument("--page-end", type=int)
    listings_parser.add_argument("--date-start")
    listings_parser.add_argument("--date-end")
    listings_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    listings_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    listings_parser.add_argument("--headless", action="store_true", default=False)
    listings_parser.add_argument(
        "--fetch-mode",
        choices=fetch_mode_choices,
        default="http",
        help="Use session-backed HTTP fetching by default, or force browser fetching.",
    )
    listings_parser.add_argument("--overwrite", action="store_true", default=False)
    listings_parser.add_argument("--continue-on-captcha", action="store_true", default=False)
    listings_parser.add_argument("--min-delay", type=float, default=settings.ttcup_min_delay_seconds)
    listings_parser.add_argument("--max-delay", type=float, default=settings.ttcup_max_delay_seconds)

    index_parser = subparsers.add_parser(
        "index-listings",
        help="Extract TTCup video page identifiers from saved listing HTML and write the queue file.",
    )
    index_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    index_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    index_parser.add_argument("--replace-queue", action="store_true", default=False)

    matches_parser = subparsers.add_parser(
        "collect-matches",
        help="Collect TTCup match pages from queued or inline page identifiers.",
    )
    matches_parser.add_argument("--page-identifier", action="append", default=[])
    matches_parser.add_argument("--page-identifiers-file", type=Path)
    matches_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    matches_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    matches_parser.add_argument("--headless", action="store_true", default=False)
    matches_parser.add_argument(
        "--fetch-mode",
        choices=fetch_mode_choices,
        default="http",
        help="Use session-backed HTTP fetching by default, or force browser fetching.",
    )
    matches_parser.add_argument("--overwrite", action="store_true", default=False)
    matches_parser.add_argument("--continue-on-captcha", action="store_true", default=False)
    matches_parser.add_argument("--min-delay", type=float, default=settings.ttcup_min_delay_seconds)
    matches_parser.add_argument("--max-delay", type=float, default=settings.ttcup_max_delay_seconds)

    parse_parser = subparsers.add_parser(
        "parse-match-archive",
        help="Parse saved match HTML files into structured JSON outputs.",
    )
    parse_parser.add_argument("--page-identifier", action="append", default=[])
    parse_parser.add_argument("--page-identifiers-file", type=Path)
    parse_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    parse_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    parse_parser.add_argument("--overwrite", action="store_true", default=False)

    ingest_parser = subparsers.add_parser(
        "ingest-parsed-matches",
        help="Load parsed TTCup match JSON into the PostgreSQL schema.",
    )
    ingest_parser.add_argument("--page-identifier", action="append", default=[])
    ingest_parser.add_argument("--page-identifiers-file", type=Path)
    ingest_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    ingest_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)

    generate_parser = subparsers.add_parser(
        "generate-listing-urls",
        help="Generate TTCup listing URLs from direct inputs, page ranges, or date ranges.",
    )
    generate_parser.add_argument("--url", action="append", default=[])
    generate_parser.add_argument("--urls-file", type=Path)
    generate_parser.add_argument("--page-start", type=int)
    generate_parser.add_argument("--page-end", type=int)
    generate_parser.add_argument("--date-start")
    generate_parser.add_argument("--date-end")
    generate_parser.add_argument(
        "--output-file",
        type=Path,
        default=settings.ttcup_data_dir / "queues" / "listing_urls.txt",
    )
    generate_parser.add_argument("--replace", action="store_true", default=False)

    pipeline_parser = subparsers.add_parser(
        "run-pipeline",
        help="Run listing collection, queue indexing, match collection, and offline parsing in one command.",
    )
    pipeline_parser.add_argument("--url", action="append", default=[])
    pipeline_parser.add_argument("--urls-file", type=Path)
    pipeline_parser.add_argument("--page-start", type=int)
    pipeline_parser.add_argument("--page-end", type=int)
    pipeline_parser.add_argument("--date-start")
    pipeline_parser.add_argument("--date-end")
    pipeline_parser.add_argument("--use-existing-queue", action="store_true", default=False)
    pipeline_parser.add_argument("--data-dir", type=Path, default=settings.ttcup_data_dir)
    pipeline_parser.add_argument("--storage-state", type=Path, default=settings.ttcup_storage_state_path)
    pipeline_parser.add_argument("--headless", action="store_true", default=False)
    pipeline_parser.add_argument(
        "--fetch-mode",
        choices=fetch_mode_choices,
        default="http",
        help="Use session-backed HTTP fetching by default, or force browser fetching.",
    )
    pipeline_parser.add_argument("--overwrite-listings", action="store_true", default=False)
    pipeline_parser.add_argument("--overwrite-matches", action="store_true", default=False)
    pipeline_parser.add_argument("--overwrite-parsed", action="store_true", default=False)
    pipeline_parser.add_argument("--continue-on-captcha", action="store_true", default=False)
    pipeline_parser.add_argument("--min-delay", type=float, default=settings.ttcup_min_delay_seconds)
    pipeline_parser.add_argument("--max-delay", type=float, default=settings.ttcup_max_delay_seconds)
    pipeline_parser.add_argument("--match-limit", type=int)
    pipeline_parser.add_argument("--ingest-db", action="store_true", default=False)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = _build_paths(args.data_dir, args.storage_state)
    progress = TerminalProgress()

    try:
        if args.command == "bootstrap-session":
            output_path = bootstrap_session(
                start_url=args.start_url,
                storage_state_path=paths.storage_state_path,
                headless=args.headless,
            )
            print(f"Saved TTCup storage state to {output_path}")
            return 0

        if args.command == "collect-listings":
            urls = _read_urls(args, parser)
            records = collect_listing_pages(
                urls=urls,
                paths=paths,
                min_delay_seconds=args.min_delay,
                max_delay_seconds=args.max_delay,
                headless=args.headless,
                fetch_mode=args.fetch_mode,
                stop_on_captcha=not args.continue_on_captcha,
                overwrite=args.overwrite,
                progress=progress,
            )
            print_json(records)
            return 0

        if args.command == "index-listings":
            summary = index_listing_archive(
                paths=paths,
                replace_queue=args.replace_queue,
                progress=progress,
            )
            print_json(summary)
            return 0

        if args.command == "collect-matches":
            page_identifiers = load_page_identifiers(
                inline_values=args.page_identifier,
                file_path=args.page_identifiers_file or paths.video_queue_path,
            )
            if not page_identifiers:
                parser.error(
                    "No page identifiers found. Provide --page-identifier, "
                    "--page-identifiers-file, or populate the queue via collect-listings/index-listings."
                )
            records = collect_match_pages(
                page_identifiers=page_identifiers,
                paths=paths,
                min_delay_seconds=args.min_delay,
                max_delay_seconds=args.max_delay,
                headless=args.headless,
                fetch_mode=args.fetch_mode,
                stop_on_captcha=not args.continue_on_captcha,
                overwrite=args.overwrite,
                progress=progress,
            )
            print_json(records)
            return 0

        if args.command == "parse-match-archive":
            page_identifiers = load_page_identifiers(
                inline_values=args.page_identifier,
                file_path=args.page_identifiers_file,
            )
            records = parse_archived_match_pages(
                paths=paths,
                page_identifiers=page_identifiers or None,
                overwrite=args.overwrite,
                progress=progress,
            )
            print_json(records)
            return 0

        if args.command == "ingest-parsed-matches":
            page_identifiers = load_page_identifiers(
                inline_values=args.page_identifier,
                file_path=args.page_identifiers_file,
            )
            summary = asyncio.run(
                ingest_parsed_match_files(
                    paths=paths,
                    page_identifiers=page_identifiers or None,
                )
            )
            print_json(summary)
            return 0

        if args.command == "generate-listing-urls":
            urls = _read_urls(args, parser)
            summary = write_listing_urls(
                output_path=args.output_file,
                urls=urls,
                replace=args.replace,
            )
            print_json(summary)
            return 0

        if args.command == "run-pipeline":
            has_listing_inputs = any(
                (
                    args.url,
                    args.urls_file,
                    args.page_start is not None,
                    args.page_end is not None,
                    args.date_start is not None,
                    args.date_end is not None,
                )
            )
            listing_urls = _read_urls(args, parser) if has_listing_inputs else []
            if not listing_urls and not args.use_existing_queue:
                parser.error(
                    "Provide listing inputs or set --use-existing-queue to run the pipeline."
                )
            if args.match_limit is not None and args.match_limit <= 0:
                parser.error("--match-limit must be greater than 0.")

            summary = run_collection_pipeline(
                paths=paths,
                listing_urls=listing_urls or None,
                use_existing_queue=args.use_existing_queue,
                min_delay_seconds=args.min_delay,
                max_delay_seconds=args.max_delay,
                headless=args.headless,
                fetch_mode=args.fetch_mode,
                stop_on_captcha=not args.continue_on_captcha,
                overwrite_listings=args.overwrite_listings,
                overwrite_matches=args.overwrite_matches,
                overwrite_parsed=args.overwrite_parsed,
                match_limit=args.match_limit,
                progress=progress,
            )
            if args.ingest_db:
                page_identifiers = load_page_identifiers(
                    file_path=paths.video_queue_path,
                )
                db_summary = asyncio.run(
                    ingest_parsed_match_files(
                        paths=paths,
                        page_identifiers=page_identifiers[: args.match_limit] if args.match_limit else page_identifiers,
                    )
                )
                summary["db_ingest"] = db_summary
            print_json(summary)
            return 0
    except CollectorAbort as exc:
        parser.exit(status=2, message=f"{exc}\n")

    return 1
