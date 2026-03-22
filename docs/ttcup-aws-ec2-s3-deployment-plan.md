# TTCup AWS EC2 + S3 Deployment Plan

## Goal

Run the TTCup scrape across `4` EC2 workers, process approximately `3600` listing pages, write structured data into the existing PostgreSQL database, and store scrape artifacts in S3 so progress is durable outside any single machine.

This plan is optimized for fast delivery and operational simplicity rather than strong security hardening.

## Key Decision

Use:

- `4` EC2 worker instances
- `1` shared S3 bucket
- `1` existing RDS PostgreSQL database
- `1` local EBS volume per worker for active scrape state

Do **not** use:

- `4` separate S3 buckets
- S3 as the collector's live filesystem
- SQS or dynamic job leasing in version `1`

## Why This Structure

The current collector is filesystem-based. It reads and writes normal local paths for:

- raw listing HTML
- raw match HTML
- parsed JSON
- queue files
- manifest files
- `storage_state.json`

That means S3 should be used as durable artifact storage and backup, while each worker still scrapes against its own local disk.

So the model is:

1. Worker scrapes to local EBS.
2. Worker periodically syncs artifacts to S3.
3. Worker writes structured data directly to RDS.

This is the simplest design that fits the current code without rewriting the collector.

## AWS Services Used

### Required

- `Amazon EC2`
  - `4` Linux instances
  - `1` worker process per instance
- `Amazon EBS`
  - attached root or data volume per worker
  - active local storage for collector artifacts
- `Amazon S3`
  - `1` shared bucket for artifact backup and recovery
- `Amazon RDS for PostgreSQL`
  - shared destination for parsed and ingested TTCup data
- `IAM`
  - `1` instance profile role for EC2 with S3 access
- `Security Groups`
  - allow EC2 to reach RDS on `5432`
  - allow outbound internet access for TTCup scraping

### Optional But Helpful

- `Elastic IPs`
  - one per EC2 worker if you want stable, separate egress identities
- `AWS Systems Manager`
  - easier remote shell access than relying entirely on SSH
- `CloudWatch Logs`
  - only if you want centralized logs; not required for the first pass

## Simplified Security Assumptions

Because this is for personal/local-use-style deployment, use the lightest setup that still avoids obvious mistakes:

- one private S3 bucket
- one EC2 IAM role with access to that bucket
- one `.env` file on each worker
- no secrets manager required in version `1`
- no KMS customization required beyond AWS defaults

Still avoid these avoidable mistakes:

- do not make the S3 bucket public
- do not expose RDS publicly to the internet unless absolutely necessary
- do not reuse the exact same TTCup session file across all workers

## Target Topology

### Compute

- Worker 1: pages `1-900`
- Worker 2: pages `901-1800`
- Worker 3: pages `1801-2700`
- Worker 4: pages `2701-3600`

### Region

Use the same AWS region as the RDS instance if possible to reduce latency and simplify networking.

### Network Model

The simple version is:

- `4` EC2 instances with public internet access
- each worker can reach `ttcup.com`
- each worker can reach RDS
- each worker can reach S3

If TTCup becomes sensitive to IP reuse, separate public egress per worker is better than routing everything through one NAT IP.

## Storage Design

### Local Worker Storage

Each worker keeps its active data on local disk, for example:

```bash
/srv/ttcup
/srv/ttcup-data/worker-1
/srv/ttcup-data/worker-2
/srv/ttcup-data/worker-3
/srv/ttcup-data/worker-4
```

Recommended layout per worker:

```bash
/srv/ttcup-data/worker-1/
  session/storage_state.json
  raw/listings/
  raw/matches/
  parsed/matches/
  queues/
  manifests/
```

### S3 Bucket Design

Use one bucket, for example:

```text
s3://ttcup-scrape-artifacts
```

Use prefixes per run and per worker:

```text
s3://ttcup-scrape-artifacts/
  runs/
    2026-03-21-batch-1/
      worker-1/
        raw/listings/
        raw/matches/
        parsed/matches/
        queues/
        manifests/
      worker-2/
      worker-3/
      worker-4/
```

If you want to back up session files too, keep them under a separate prefix:

```text
s3://ttcup-scrape-artifacts/sessions/worker-1/storage_state.json
```

That is acceptable for this simplified deployment, but it is still better to keep session files handled carefully because they are effectively TTCup login/session material.

## Why One Bucket Is Better Than Four

Use one bucket with prefixes instead of one bucket per worker because:

- it is easier to manage
- IAM is simpler
- lifecycle rules are simpler
- artifact browsing is simpler
- recovery is simpler

There is no practical need for one bucket per worker here.

## Sharding Strategy

For version `1`, use static shards:

- Worker 1: `1-900`
- Worker 2: `901-1800`
- Worker 3: `1801-2700`
- Worker 4: `2701-3600`

This is operationally simple and matches the current collector design.

It may not perfectly balance if some listing pages contain far more matches than others, but it is good enough for the first full scrape.

## Instance Sizing

Use modest EC2 instances because the collector is HTTP-first:

- `t3.small` or `t3.medium` should usually be enough
- use `20-50 GB` of EBS per worker to leave room for artifacts

If browser-based recovery becomes frequent, `t3.medium` is the safer baseline.

## Deployment Steps

### 1. Create the S3 Bucket

Create one bucket for artifacts.

Example name:

```text
ttcup-scrape-artifacts
```

### 2. Create the EC2 Workers

Create `4` EC2 instances with:

- Ubuntu or Amazon Linux
- public internet access
- attached IAM role with S3 access
- enough EBS storage for active local artifacts

### 3. Configure Database Access

Allow the EC2 instances to connect to the existing RDS PostgreSQL instance on port `5432`.

### 4. Install the Repo on Each Worker

Example:

```bash
sudo mkdir -p /srv
cd /srv
git clone <repo-url> ttcup
cd /srv/ttcup
uv sync --extra dev
```

### 5. Add Worker Data Directories

Worker 1 example:

```bash
sudo mkdir -p /srv/ttcup-data/worker-1
sudo chown -R $USER:$USER /srv/ttcup-data
```

Repeat with the matching worker directory on each instance.

### 6. Add `.env`

Each worker should receive the same database configuration and TTCup timing settings.

Example variables:

```env
DATABASE_URL=postgresql://...
TTCUP_MIN_DELAY_SECONDS=3
TTCUP_MAX_DELAY_SECONDS=6
TTCUP_MATCH_RENDER_WAIT_SECONDS=8
```

### 7. Bootstrap TTCup Sessions

Create `4` separate TTCup session files on a machine with a real browser:

```bash
uv run ttcup-collector bootstrap-session
```

Distribute one `storage_state.json` to each worker's local data dir:

```bash
/srv/ttcup-data/worker-1/session/storage_state.json
```

Do not share the exact same session file across all workers unless you are forced to. Separate session files reduce the chance of TTCup reacting badly to multiple IPs using the same session.

### 8. Run Database Migrations Once

Run this from one machine only:

```bash
cd /srv/ttcup
uv run alembic upgrade head
```

### 9. Start Each Worker

Worker 1:

```bash
cd /srv/ttcup
TTCUP_DATA_DIR=/srv/ttcup-data/worker-1 \
uv run ttcup-collector run-pipeline --page-start 1 --page-end 900 --ingest-db
```

Worker 2:

```bash
cd /srv/ttcup
TTCUP_DATA_DIR=/srv/ttcup-data/worker-2 \
uv run ttcup-collector run-pipeline --page-start 901 --page-end 1800 --ingest-db
```

Worker 3:

```bash
cd /srv/ttcup
TTCUP_DATA_DIR=/srv/ttcup-data/worker-3 \
uv run ttcup-collector run-pipeline --page-start 1801 --page-end 2700 --ingest-db
```

Worker 4:

```bash
cd /srv/ttcup
TTCUP_DATA_DIR=/srv/ttcup-data/worker-4 \
uv run ttcup-collector run-pipeline --page-start 2701 --page-end 3600 --ingest-db
```

## S3 Sync Strategy

### Recommended Version 1

Sync artifacts from local disk to S3 periodically or at the end of a run.

Worker 1 example:

```bash
aws s3 sync /srv/ttcup-data/worker-1 s3://ttcup-scrape-artifacts/runs/2026-03-21-batch-1/worker-1
```

Do the same for workers `2-4`.

### When To Sync

The easiest options are:

- manually after a worker finishes
- from a cron job every `10-30` minutes
- from a lightweight wrapper script after each run

For the first deployment, syncing every `15` minutes is a reasonable compromise.

### Important Sync Note

Do not rely on S3 sync alone for resumability while the process is actively running. The live source of truth during a run is still the local worker directory.

S3 is the recovery and backup layer.

## Recovery Model

### If a Worker Process Stops But the Instance Survives

- restart the worker with the same `TTCUP_DATA_DIR`
- the collector should skip already saved files
- continue the shard from where it left off

### If an Instance Is Lost

Restore that worker's latest artifacts from S3 to a replacement instance:

```bash
aws s3 sync s3://ttcup-scrape-artifacts/runs/2026-03-21-batch-1/worker-1 /srv/ttcup-data/worker-1
```

Then restart the worker with the same shard command.

### If TTCup Presents a New Captcha

- the worker aborts
- generate a fresh session file externally
- replace `storage_state.json` on that worker
- restart the process

## Process Supervision

Use `systemd` on each EC2 worker.

That gives:

- background execution after logout
- restart commands
- logs via `journalctl`
- predictable operator workflow

## Suggested `systemd` Shape

One service per worker machine is enough.

The service should:

- `cd` into `/srv/ttcup`
- set `TTCUP_DATA_DIR`
- run the appropriate shard command
- optionally run `aws s3 sync` after the scrape completes

You can also use a separate cron job or timer for S3 sync instead of putting sync into the scraper service itself.

## Minimal IAM Permissions

For fast delivery, give the EC2 instance role broad access to the single artifact bucket:

- `s3:ListBucket`
- `s3:GetObject`
- `s3:PutObject`
- `s3:DeleteObject` only if you plan to use sync patterns that remove stale files

Scope it to the one TTCup artifact bucket if possible.

That is enough for this version.

## Operational Workflow

### Before the Run

1. Create the bucket.
2. Launch `4` EC2 workers.
3. Attach IAM role.
4. Ensure EC2 to RDS connectivity.
5. Install repo and dependencies.
6. Create per-worker local data directories.
7. Upload one TTCup session file per worker.
8. Run migrations once.

### During the Run

- let each worker process its fixed shard
- watch `systemctl status`
- inspect logs with `journalctl`
- sync artifacts to S3 periodically

### After the Run

- confirm DB ingest completed
- do one final S3 sync from each worker
- optionally terminate workers
- optionally retain or snapshot EBS volumes for short-term rollback

## Why This Is Better Than Laptop-Only Scraping

- much faster wall-clock completion
- each worker can be restarted independently
- artifacts survive outside the instance through S3 sync
- database ingest stays centralized in RDS
- the design fits the current collector with minimal code changes

## What We Are Explicitly Not Doing In Version 1

- no SQS
- no dynamic shard leasing
- no Kubernetes
- no S3-native collector rewrite
- no secrets manager
- no full observability stack

This is deliberate. The goal is to complete the scrape with a system that is easy to deploy and easy to reason about.

## Recommended Final Architecture

For the immediate `3600`-page TTCup scrape, use:

- `4` EC2 workers
- `1` shared S3 bucket
- `1` existing RDS PostgreSQL database
- `1` local EBS workspace per worker
- `1` TTCup session file per worker
- `1` fixed page shard per worker
- periodic `aws s3 sync` from local worker data to S3

This is the best balance of speed, recoverability, and deployment simplicity for the current collector.
