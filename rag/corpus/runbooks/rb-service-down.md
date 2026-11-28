---
title: Service down or container stopped
kind: runbook
services: [frontend, orders-api, payments-api]
tags: [down, stopped, eviction, unreachable, service_down]
---
## Symptoms
A stopped service has zero running replicas and fails every health check. Its own metrics show no requests, because nothing is serving them. Upstream services log connection errors such as "upstream payments unreachable" with ConnectError, and their error rates rise to match.

## Diagnosis
Check the status of the unreachable service: running replicas 0 of 1 and a missing container confirm that it is down. Look at the deploy history to rule out a deliberate removal. Host evictions and crashes leave no deploy record, so an empty history with a stopped container points to the infrastructure, not a release.

## Remediation
Restart the stopped service. Its configuration and version are unchanged, so starting it again restores the previous state. A rollback is also acceptable and recreates the container at the previous revision. Restarting the upstream services that report the error does not help, because they are only relaying it.

## Verification
After the restart, the service should report its replicas running, pass health checks within a few seconds, and upstream connection errors should stop.
