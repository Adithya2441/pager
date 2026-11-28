---
title: Capacity saturation under a traffic spike
kind: runbook
services: [frontend]
tags: [capacity, traffic, saturation, scale, concurrency, 503]
---
## Symptoms
When traffic exceeds what the frontend can serve, it rejects requests with 503 and logs "request rejected: concurrency limit reached" with the inflight count and the limit. Latency rises at the same time. Downstream services stay healthy, because the excess requests never reach them.

## Diagnosis
Compare the current request rate with the normal rate. A sharp increase in requests with no deploy or config change, and errors limited to concurrency rejections on the frontend, is a capacity problem, not a defect. One frontend replica with MAX_CONCURRENCY 8 serves normal traffic but not a spike of several times the usual rate.

## Remediation
Scale the frontend out to add replicas; two replicas handle a spike of roughly double the normal concurrency, and more may be needed for larger spikes. Raising MAX_CONCURRENCY to 16 or more on the frontend is an alternative when replicas are not available. Restarting the frontend drops in-flight requests and does not add capacity. Rolling back the frontend removes no load and is harmful during a spike.

## Verification
After scaling, concurrency rejections should stop and p95 latency should return to normal while the higher traffic continues. Plan to scale back once the traffic returns to normal.
