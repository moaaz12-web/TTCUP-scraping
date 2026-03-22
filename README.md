# TTCup Backend Foundation

This repository contains the Milestone 1 backend foundation for the TTCup analytics platform. It includes:

- A Dockerized FastAPI service
- A dedicated PostgreSQL database connection configured via `.env`
- SQLAlchemy ORM models for the core schema
- Alembic migrations
- A `/health` endpoint with database readiness checks
- An HTTP-first TTCup collector with Playwright session bootstrap and recovery
- A rendered ERD in [SCHEMA.md](/home/maaz/Desktop/ttcup/SCHEMA.md)

## Project Layout

```text
app/
  api/routers/health.py
  core/config.py
  db/base.py
  db/session.py
  models/
  schemas/health.py
  main.py
alembic/
  env.py
  versions/0001_create_core_schema.py
tests/
Dockerfile
docker-compose.yml
alembic.ini
pyproject.toml
```

## Environment

Copy `.env.example` to `.env` and fill in your PostgreSQL credentials:

```bash
cp .env.example .env
```

Set `.env` to your dedicated PostgreSQL instance. `DATABASE_URL` is the canonical database setting. If you omit `DATABASE_URL`, you must provide `POSTGRES_USER` and `POSTGRES_PASSWORD` explicitly. For RDS-style deployments, keep `?ssl=require` on `DATABASE_URL` and `POSTGRES_SSL=require` so the async app connection and Alembic both use TLS correctly.

## Run With Docker Compose

```bash
docker compose up --build
```

Compose starts the `api` container only.

The `api` container mounts the repo into `/app`, reads environment values from `.env`, runs `alembic upgrade head` on startup against the dedicated PostgreSQL database, and starts Uvicorn with `--reload` so code changes hot-reload automatically.

The API will be available at `http://localhost:8000`, and the health check at `http://localhost:8000/health`.

You can inspect container health with:

```bash
docker compose ps
```

The `api` service now includes a Docker healthcheck that calls `/health` from inside the container.

## TTCup Preview Route

Use this route to fetch a TTCup video page and inspect the structured data that can be extracted without writing anything to the database:

```bash
curl http://localhost:8000/api/v1/ttcup/videos/ba43cbb52e3c3acc2aaee395464374f375535b31/preview
```

The route returns:

- page metadata
- detected player links
- score/date candidates
- extracted HTML tables
- a `captcha_detected` flag when TTCup serves a captcha/interstitial page instead of match data

## TTCup Collector

For large-scale collection, do not rely on the preview API route alone. Use the Playwright collector on your host machine so you can solve TTCup's captcha in a real browser and then reuse that session.

Install dependencies and the Chromium browser once:

```bash
uv sync --extra dev
uv run playwright install chromium
```

The collector now supports two fetch modes:

- `http` (default): reuses cookies from the saved Playwright session and fetches listing/match HTML with `httpx`
- `browser`: forces the original Playwright-driven page collection flow

The intended workflow is:

- use Playwright for `bootstrap-session` and manual captcha recovery
- use HTTP mode for the bulk listing and match fetches
- keep parsing and DB ingestion offline from the saved HTML/JSON artifacts

The collector stores everything under `data/ttcup/` by default:

- `session/storage_state.json`: saved TTCup browser session
- `raw/listings/`: listing page HTML snapshots
- `raw/matches/`: match page HTML snapshots
- `queues/video_page_identifiers.txt`: extracted TTCup video page identifiers
- `parsed/matches/`: structured JSON parsed from saved match HTML
- `manifests/*.jsonl`: append-only collection manifests

Use this sequence for a page range like `1-10`:

1. Bootstrap a TTCup browser session and solve the captcha once:

```bash
uv run ttcup-collector bootstrap-session
```

2. Run the full pipeline for the listing page range:

```bash
uv run ttcup-collector run-pipeline --page-start 1 --page-end 10
```

That command uses `--fetch-mode http` by default. If TTCup requires a real browser for a particular run, force the old behavior:

```bash
uv run ttcup-collector run-pipeline --page-start 1 --page-end 10 --fetch-mode browser
```

When match details take a few seconds to hydrate on TTCup, browser mode now waits about `8` seconds before saving each match page snapshot. Override that with `TTCUP_MATCH_RENDER_WAIT_SECONDS` if you need to tune it. HTTP mode still saves the server response immediately, so it will not pick up client-rendered scoreboard updates.

That one command will:

- visit TTCup listing pages `/videos/1/` through `/videos/10/`
- extract real match/video IDs from those listing pages
- visit each match page
- save the raw match HTML
- parse each saved match page into structured JSON

The main outputs are:

- extracted match IDs: `data/ttcup/queues/video_page_identifiers.txt`
- raw match HTML: `data/ttcup/raw/matches/`
- parsed JSON per match: `data/ttcup/parsed/matches/`
- database ingestion manifest: `data/ttcup/manifests/db_ingest.jsonl`

If you want to limit how many match pages are processed from that range:

```bash
uv run ttcup-collector run-pipeline --page-start 1 --page-end 10 --match-limit 100
```

If you already have a saved queue and just want to continue from it:

```bash
uv run ttcup-collector run-pipeline --use-existing-queue --match-limit 1000
```

If you prefer date-based listing pages instead of numeric page ranges:

```bash
uv run ttcup-collector run-pipeline --date-start 2026-03-01 --date-end 2026-03-31 --match-limit 1000
```

If you want the tool to generate a listing URL file for you first:

```bash
uv run ttcup-collector generate-listing-urls --page-start 1 --page-end 10 --replace
```

This writes `data/ttcup/queues/listing_urls.txt`.

To load already parsed match JSON into PostgreSQL:

```bash
uv run ttcup-collector ingest-parsed-matches
```

To run collection, parsing, and DB ingestion in one pass:

```bash
uv run ttcup-collector run-pipeline --page-start 1 --page-end 10 --ingest-db
```

Important notes:

- The collector defaults to a slow crawl using `TTCUP_MIN_DELAY_SECONDS` and `TTCUP_MAX_DELAY_SECONDS` from `.env`.
- `run-pipeline` is resumable for match collection and parsing because archived HTML and parsed JSON are skipped by default on reruns.
- Interactive terminal runs now show per-phase progress bars on `stderr`; the final JSON summary still prints on `stdout`.
- If a new captcha appears during a headed run, solve it in the browser window and press Enter in the terminal when prompted.
- Run the collector on the host machine, not inside the API container, because the initial session bootstrap needs a real browser window.

## Postman

Import the collection from:

- [docs/postman/ttcup-backend.postman_collection.json](/home/maaz/Desktop/ttcup/docs/postman/ttcup-backend.postman_collection.json)

The collection includes all currently implemented API routes:

- `GET /health`
- `GET /api/v1/ttcup/videos/{pageIdentifier}/preview`

The collection already includes `baseUrl` and `pageIdentifier` as variables. If your API is running on a different host or port, update `baseUrl` in Postman after import.

## Run Migrations Manually

Install dependencies locally, then run:

```bash
uv sync --extra dev
alembic upgrade head
```

The migration command uses the database configured in `.env`.

`DATABASE_URL` is the authoritative connection string for migrations and app runtime. The `POSTGRES_*` settings are only component inputs for environments that prefer separate fields, or as fallbacks when `DATABASE_URL` is not set.

## Run Tests

Set an admin DSN for test database creation on the same PostgreSQL server:

```bash
export TEST_ADMIN_DATABASE_URL=postgresql+psycopg://your-db-user:your-db-password@your-rds-endpoint.amazonaws.com:5432/postgres?sslmode=require
```

Run the test suite:

```bash
uv run --extra dev pytest
```
