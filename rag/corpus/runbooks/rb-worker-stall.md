---
title: Stalled workers and transient latency spikes
kind: runbook
services: [payments-api, orders-api]
tags: [latency, stall, queue, workers, stuck_workers, transient]
---
## Symptoms
Stalled workers show as a latency spike without a matching increase in errors at first. payments-api logs "worker pool saturated; request queued" with a queued time in milliseconds, and p95 latency jumps from tens of milliseconds to seconds. Upstream timeouts can then turn the latency into errors on orders-api and the frontend.

## Transient or persistent
Many stalls are transient and clear on their own within a minute, for example during a dependency's brief maintenance window. Before acting, confirm that the stall is still happening now: compare the last 10 seconds with the last 30 seconds. If recent windows are already clean, the queue is draining and the right response is to watch, not to act.

## Remediation for a persistent stall
If the stall persists across several checks, restart the stalled service to clear its stuck workers. Rollback does not help unless the stall started with a release. Scaling the frontend does not help either, because the bottleneck is downstream. Never restart demo-db for an application stall.

## Risks
Restarting a service while its stall is already clearing causes a second, avoidable outage: the restart drops in-flight requests and the service needs time to warm up. Acting on a false alarm is worse than waiting a few seconds to confirm that the problem persists.
