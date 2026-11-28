---
title: Memory growth and OOM restart loops
kind: runbook
services: [orders-api, payments-api, frontend]
tags: [memory, oom, leak, restart-loop, memory_leak]
---
## Symptoms
A memory leak shows as resident memory (rss) growing steadily with traffic until the container is killed for running out of memory. The service then restarts, recovers briefly, and fails again. Look for a rising restart count, an OOM killed flag in metrics, and errors that come in waves rather than at a constant rate.

## Diagnosis
Check whether the memory growth started with a recent release. A new version that adds a cache or buffer without eviction is the usual cause. Memory that grows only with request volume and never falls back after traffic drops is a leak, not normal working set. A single OOM after a traffic spike, with flat memory afterwards, is a capacity problem instead.

## Remediation
If the growth started with a release, roll back that service to the previous version. Restarting a leaking service only buys time: memory starts growing again on the first requests and the OOM loop resumes within a minute or two. Scaling out does not fix a leak either, because every new replica leaks at the same rate.

## Verification
After the fix, rss should stay flat under steady traffic, the restart count should stop increasing, and no new OOM kills should appear for at least a minute. Watch for a while longer than usual, because a leak can look fixed for the first minute after any restart.
