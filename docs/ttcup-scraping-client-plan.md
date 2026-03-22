# TTCup Data Collection Plan

## Overview

We have identified a practical path for collecting TTCup data at the required scale in a way that is faster, more sustainable, and easier to operate than running everything from a local laptop.

The core challenge is that TTCup is not a simple website to scrape in bulk. It occasionally presents captcha and access checks, and the total scraping workload is large enough that a single-machine approach becomes too slow and operationally fragile.

To address this, we are proposing a distributed collection setup using multiple cloud-based worker machines. This allows the workload to be split into smaller ranges and processed in parallel, while still retaining a controlled recovery process when TTCup presents a challenge.

## The Current Problem

There are two major constraints:

### 1. The workload is too large for one machine

The total target is approximately `3500` listing pages. Based on observed runtime, a single-machine scrape would take multiple days to complete. That is not ideal for delivery speed, and it also increases the risk that the process fails mid-run due to environment issues, interruptions, or website blocking.

### 2. TTCup presents captcha and access checks

TTCup does not always allow uninterrupted automated access. During scraping, the site can occasionally return a captcha or another kind of access challenge. This means the process cannot be treated as a fully hands-off crawler in the traditional sense.

A simple “run it once and forget it” model is not reliable enough here.

## The Proposed Solution

We propose running the scrape on `4` cloud worker machines instead of a single laptop or server.

Each worker will handle a different slice of the overall page range. For example:

- Worker 1 handles the first portion of pages
- Worker 2 handles the second portion
- Worker 3 handles the third portion
- Worker 4 handles the fourth portion

This parallel setup dramatically reduces the total wall-clock time compared to a single-machine run.

## Why This Is Better

### Faster completion

Instead of processing all pages sequentially on one machine, the workload is split across four machines. This means the collection can proceed in parallel, which should reduce the total scraping duration significantly.

### More sustainable operations

The scraper will not run from a local laptop. It will run from dedicated cloud machines that can stay online continuously, remain connected to the database, and keep working even when no one is actively watching them.

### Better recovery when TTCup blocks access

If one worker encounters a captcha or access challenge, only that worker needs intervention. The others can continue running. This keeps a single interruption from stopping the entire scrape.

## How The System Will Work

### Session preparation

Before the scraping workers begin, each worker will be given its own valid TTCup session. This session is created using a real browser, where any initial captcha or access check is solved manually once.

That solved session is then uploaded to the worker machine so the scraper starts from an already authenticated or accepted state.

### Data collection mode

Once running, the workers will use a lightweight HTTP-based collection approach for most of the workload. This is much more efficient than driving a full browser for every page request.

The real browser is mainly used for initial session setup and for recovery when TTCup decides to challenge access again.

### Parallel page processing

Each worker is assigned a fixed page range. Because the ranges do not overlap, all workers can run independently without duplicating effort.

### Direct database ingestion

The scraped and parsed data can be written into the shared cloud database as the workers progress. This means data becomes available incrementally rather than only at the very end.

## How Captcha Will Be Handled

This is an important part of the operational model.

We are not assuming that captcha can be fully automated away. Instead, we are building around it in a controlled way.

### Normal case

Most of the workload should run without human involvement once a valid session has been established.

### If a worker gets challenged

If TTCup returns a captcha or another access challenge during scraping:

- that specific worker stops cleanly
- previously collected work remains saved
- the other workers continue running
- a fresh session is created manually on a browser-enabled machine
- that refreshed session is uploaded to the affected worker
- the worker is restarted and resumes from where it left off

This is a practical and reliable recovery model.

## Why This Recovery Model Is Acceptable

The scraper is designed to be resumable. That means previously collected pages and parsed outputs are retained, so a restart does not force the whole shard to begin again from scratch.

In operational terms, that means a captcha event is an interruption, not a disaster.

## Deployment Approach

The recommended deployment is:

- `4` EC2 worker instances in AWS
- `1` shared PostgreSQL database on AWS RDS
- `1` independent TTCup session per worker
- each worker running as a background service

Using background services means the workers continue running even after terminal sessions are closed. We do not need to keep SSH windows open for the scrape to continue.

## Operational Monitoring

Each worker will have:

- service status
- runtime logs
- local artifacts showing scraping progress

This makes it possible to check whether a worker is still running, whether it failed, and where it stopped.

This is especially useful because in a captcha-driven workflow, visibility and restartability matter more than pretending the process is fully autonomous.

## What This Means For Delivery

This plan gives us:

- materially faster scraping than a laptop-based approach
- a way to run large workloads continuously
- controlled recovery when TTCup blocks access
- reduced risk of losing progress during interruptions

It is the most practical balance between speed, reliability, and operational complexity for the current TTCup workload.

## Recommended First Version

For the current phase, the recommended production approach is:

- use 4 cloud workers
- split the TTCup page range across those workers
- start each worker with its own pre-solved session
- let workers run independently in the background
- refresh only the affected worker when TTCup presents a new access challenge

This version is intentionally pragmatic. It avoids unnecessary infrastructure complexity while still solving the actual problems of performance and recoverability.

## Future Evolution

If the project later requires larger continuous scraping volumes, we can evolve this into a more automated distributed system with:

- central job queues
- shared artifact storage
- more formal worker orchestration
- proxy or routing strategies if TTCup becomes more restrictive

For the current scope, that is not necessary. The proposed design is sufficient and operationally realistic.

## Conclusion

The key issue is not just scraping speed. It is scraping speed combined with TTCup’s access controls.

The solution is therefore not simply “use a faster machine.” The solution is:

- move the workload off the laptop
- distribute it across multiple worker machines
- begin from valid TTCup sessions
- treat captcha recovery as an operational workflow
- resume cleanly instead of restarting from zero

This gives us a realistic and scalable way to complete the TTCup scrape without depending on a single local machine or an always-open terminal session.
