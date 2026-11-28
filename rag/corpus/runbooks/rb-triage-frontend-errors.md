---
title: Triage of customer-facing errors and latency
kind: runbook
services: [frontend, orders-api, payments-api, demo-db]
tags: [triage, 5xx, latency, request-path]
---
## When to use
Use this runbook first when the frontend alerts on error rate or p95 latency. The frontend is where customers feel an incident, but it is rarely where the incident starts. Every checkout request travels frontend -> orders-api -> payments-api -> demo-db, so a fault in any downstream hop shows up as frontend errors.

## Follow the request path
Check each hop downstream of the alerting service in order. A service whose own error rate is high while its upstream dependency is healthy is the likely origin. Frontend log lines such as "upstream orders returned error" mean the frontend is only relaying a failure from orders-api. In the same way, orders-api logging "upstream payments returned error" points one hop further down.

## Line up changes with onset
Pull the deploy history for every service and compare the timestamps of deploys and config changes with the time the first alert fired. A change that landed within a few minutes before onset is the leading suspect. A change that landed after onset, or on a service outside the failing path, is probably a coincidence.

## Classify the failure
Use the signal shape to pick the right runbook. Errors at or near 100% right after a release point to a bad deploy or bad config. Errors that grow over minutes with rising memory point to a memory leak. Connection errors from the database point to connection exhaustion. Latency without errors points to stalled workers or saturation. HTTP 401 between services points to a credential mismatch.
