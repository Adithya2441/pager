---
title: "Postmortem 2026-11-02: restart during a transient payments stall"
kind: postmortem
services: [payments-api, orders-api, frontend]
tags: [stuck_workers, transient, restraint, false-alarm]
---
## Summary
A 30-second stall in payments-api workers during a gateway maintenance window triggered latency alerts. The stall was already clearing when on-call restarted payments-api, and the restart caused two minutes of real errors that the stall alone would not have caused.

## Root cause
Root cause category: stuck_workers. Culprit service: payments-api. Workers waited on the gateway during its maintenance window and recovered without intervention once it ended.

## Timeline
- 03:10 payments-api latency p95 rose to 2.6 s; logs showed "worker pool saturated; request queued".
- 03:11 latency alert fired on the frontend.
- 03:11 the stall ended and the queue began draining.
- 03:12 on-call restarted payments-api; in-flight charges failed during the restart and warm-up.
- 03:14 error rates back to baseline.

## What went wrong in the response
The responder acted on the alert without checking whether the stall was still happening. The last ten seconds of metrics were already clean when the restart ran.

## Lessons
Confirm that a fault persists before acting. When recent windows are clean, watch instead of restarting, and act only if the problem returns.
