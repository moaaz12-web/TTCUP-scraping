# TTCup Scraping Deployment Plan

## Goal

Run the TTCup scraping workload outside the local laptop, distribute the work across multiple machines, and make the process operationally manageable when TTCup presents captcha or access challenges.

The target workload is approximately `3500` listing pages, which is too slow for a single laptop-based run. The plan is to split the load across `4` worker machines so the scrape completes materially faster.

## Chosen Architecture

### Summary

- `1` shared PostgreSQL database on AWS RDS
- `4` EC2 worker instances
- `1` scraper process per EC2 instance
- `1` TTCup browser session file per worker
- Direct writes from each worker into the same RDS database
- Bulk fetching done in HTTP-first mode
- Playwright used only for session bootstrap and manual recovery

### Why This Architecture

- The laptop is too slow for a multi-day scrape.
- The collector is already resumable, so stopping and restarting a worker is acceptable.
- The collector now runs in HTTP-first mode, which is lighter than browser-only scraping.
- Captcha still exists, so the system must support manual session refresh instead of pretending scraping is fully autonomous.
- Separate EC2 instances are better than multiple processes on one machine because each instance can have its own network identity and independent recovery path.

## Worker Layout

### Worker Count

Use `4` EC2 instances.

### Sharding Strategy

Split the `3500` listing pages into fixed page ranges:

- Worker 1: pages `1-875`
- Worker 2: pages `876-1750`
- Worker 3: pages `1751-2625`
- Worker 4: pages `2626-3500`

This is the simplest version of distributed scraping. No queue system is needed initially.

### Region

Run the workers in `eu-north-1` so they are near the existing RDS instance.

## Infrastructure Components

### Required

- `4` EC2 instances
- `1` RDS PostgreSQL instance
- security group access from EC2 to RDS on `5432`
- outbound internet access from each EC2 instance

### Recommended

- `1` Elastic IP or otherwise distinct public egress per EC2 worker
- AWS Systems Manager Session Manager for remote shell access
- EBS storage large enough for:
  - raw listing HTML
  - raw match HTML
  - parsed match JSON
  - manifests and queue files

### Important Networking Note

Do not rely on all workers sharing a single outbound NAT IP if avoiding TTCup challenges matters. If TTCup sees all traffic as coming from one source IP, the benefit of multiple workers is reduced.

The preferred setup is:

- `1` worker per EC2 instance
- each worker has its own public egress IP

## Repository Setup On Each Worker

Each EC2 instance should have:

- the full repo checked out
- the same `.env` database configuration
- its own TTCup session file at:
  - `data/ttcup/session/storage_state.json`

Example base path:

```bash
/srv/ttcup
```

## Database Setup

Run database migrations once from one machine only:

```bash
cd /srv/ttcup
uv sync --extra dev
uv run alembic upgrade head
```

All workers can then write into the same RDS database.

Do not run migrations independently from every worker.

## Session Bootstrap Plan

### Principle

Each worker should start with an already solved TTCup session.

### Recommended Approach

Create `4` separate session files manually on a machine with a real browser:

```bash
uv run ttcup-collector bootstrap-session
```

Repeat this process so that each worker gets its own `storage_state.json`.

### Why Separate Session Files Are Better

Using the exact same TTCup session on multiple EC2 instances may increase the chance of extra access challenges because the same session could appear from multiple IPs. Separate session files reduce that risk.

### Distribution

After creating each session file locally, upload it to the corresponding EC2 instance as:

```bash
data/ttcup/session/storage_state.json
```

## Scraping Execution Model

### Fetch Mode

Use the default `http` fetch mode.

That means:

- `httpx` handles the bulk page fetching
- Playwright is retained for session bootstrap and manual recovery
- CPU and memory usage are lower than browser-only scraping

### Standard Worker Command

Worker 1:

```bash
cd /srv/ttcup
uv run ttcup-collector run-pipeline --page-start 1 --page-end 875 --ingest-db
```

Worker 2:

```bash
cd /srv/ttcup
uv run ttcup-collector run-pipeline --page-start 876 --page-end 1750 --ingest-db
```

Worker 3:

```bash
cd /srv/ttcup
uv run ttcup-collector run-pipeline --page-start 1751 --page-end 2625 --ingest-db
```

Worker 4:

```bash
cd /srv/ttcup
uv run ttcup-collector run-pipeline --page-start 2626 --page-end 3500 --ingest-db
```

### What Each Worker Does

For its assigned page range, the worker:

- fetches listing pages
- extracts match/video identifiers
- fetches match pages
- writes raw HTML to disk
- parses match HTML into JSON
- ingests parsed results into RDS

## Background Execution

### Do Not Use Plain SSH Shells

Do not rely on keeping a normal SSH terminal open. If the shell exits, the scrape process will usually stop.

### Recommended Runtime

Use `systemd` on each worker so the scraper continues running after logout.

This gives:

- process survives shell disconnect
- simple start/stop/restart commands
- built-in status checks
- centralized logs via `journalctl`

### Operator Commands

Check worker status:

```bash
sudo systemctl status ttcup-worker
```

Read recent logs:

```bash
journalctl -u ttcup-worker -n 100 --no-pager
```

Restart a worker:

```bash
sudo systemctl restart ttcup-worker
```

Stop a worker:

```bash
sudo systemctl stop ttcup-worker
```

## How Captcha / Access Challenges Are Handled

### Current Behavior

If a worker encounters captcha or an access challenge:

- the collector detects the blocked response
- the worker aborts cleanly
- already saved HTML, JSON, manifests, and queue files remain on disk

This is acceptable because the collector is resumable.

### Important Constraint

The EC2 workers are not expected to solve captcha interactively.

Although the code supports Playwright-assisted recovery when a real browser is available, that is not the primary server operating model. On EC2, the practical assumption is:

- challenge detected
- worker stops
- operator refreshes session externally
- worker is restarted

### Recovery Procedure

If one worker fails due to captcha or access challenge:

1. Log into that specific EC2 instance.
2. Confirm the worker stopped:

```bash
sudo systemctl status ttcup-worker
```

3. Inspect logs:

```bash
journalctl -u ttcup-worker -n 200 --no-pager
```

4. On a machine with a real browser, generate a new TTCup session file:

```bash
uv run ttcup-collector bootstrap-session
```

5. Upload the new `storage_state.json` to the failed worker.
6. Restart only that worker:

```bash
sudo systemctl restart ttcup-worker
```

7. The worker resumes and skips already processed content.

### Why Resume Works

The collector now avoids refetching already saved listing snapshots and already saved match HTML when rerun without overwrite flags. That means restarting a failed shard should continue from the remaining unprocessed work rather than starting over.

## Monitoring Plan

### Minimum Version 1 Monitoring

For the first version, monitor using:

- `systemctl status`
- `journalctl`
- existing manifest and queue files under `data/ttcup/manifests/`

### Optional Improvement

Add a lightweight wrapper script later that writes a `worker-status.json` file with:

- current state
- shard range
- last known URL/page
- last error
- timestamp

This is a useful operational enhancement, but it is not required for the initial deployment.

## Data and Artifact Layout

Each worker stores local artifacts under:

- `data/ttcup/session/storage_state.json`
- `data/ttcup/raw/listings/`
- `data/ttcup/raw/matches/`
- `data/ttcup/parsed/matches/`
- `data/ttcup/queues/`
- `data/ttcup/manifests/`

These artifacts are useful for:

- resumability
- audit/debugging
- replaying parse/ingest without refetching

## Operational Workflow

### Initial Deployment

1. Launch 4 EC2 instances.
2. Install repo and dependencies on all 4.
3. Apply `.env` on all 4.
4. Run `uv run alembic upgrade head` once.
5. Create 4 TTCup session files locally.
6. Upload one session file to each worker.
7. Start one shard per worker.
8. Monitor logs and service status.

### During Normal Runs

- workers run independently
- workers ingest directly into RDS
- no laptop needs to remain online

### If One Worker Fails

- refresh only that worker’s session file
- restart only that worker
- leave the other workers running

## Future Improvements

If this grows beyond a one-time or small-batch scrape, consider:

- a central queue system such as SQS
- dynamic job leasing instead of fixed shard ranges
- artifact backup to S3
- health/status file output per worker
- automatic worker restart policies
- optional proxy rotation

These are phase-2 improvements. They are not required to execute the initial `3500`-page scrape.

## Final Operating Recommendation

For the current TTCup workload, the recommended deployment is:

- `4` EC2 workers
- `1` worker process per EC2 instance
- `1` dedicated TTCup session file per worker
- `systemd` for background execution
- `http` fetch mode for bulk work
- manual session refresh when a worker is challenged
- direct writes to the existing RDS database

This is the simplest architecture that is operationally sustainable and materially faster than running the scrape from a single laptop.
