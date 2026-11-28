---
title: "Postmortem 2026-09-03: orders-api cache exhausted memory"
kind: postmortem
services: [orders-api, frontend]
tags: [memory_leak, oom, rollback, orders-api]
---
## Summary
For 35 minutes checkouts failed in waves. orders-api v1.2 introduced a lookup cache without eviction, and each replica grew until it was OOM killed, restarted and grew again. Rolling back orders-api to v1.1 ended the restart loop.

## Root cause
Root cause category: memory_leak. Culprit service: orders-api. The new cache stored every order it saw and never evicted entries, so memory grew linearly with traffic.

## Timeline
- 09:40 deploy-bot deployed orders-api v1.2.
- 09:52 first OOM kill of orders-api; frontend errors spiked and recovered.
- 09:58 on-call restarted orders-api; it recovered for about a minute, then OOM killed again.
- 10:05 on-call scaled orders-api out; every replica leaked and failed in turn.
- 10:15 on-call rolled back orders-api to v1.1; memory stayed flat afterwards.

## What went wrong in the response
Two actions treated the symptom: a restart and a scale-out. Both bought a minute or two and then failed the same way. The memory graph showed steady growth from the moment of the release.

## Lessons
Rising memory that starts with a release is a leak in that release. Roll back; do not restart or scale around a leak.
