---
title: Database connection exhaustion
kind: runbook
services: [demo-db, payments-api, orders-api]
tags: [postgres, connections, too-many-clients, leak, db_conn_exhaustion]
---
## Symptoms
When demo-db runs out of connection slots, new connections fail with "sorry, too many clients already" or "remaining connection slots are reserved". Every service that writes to the database starts failing at once, so orders-api and payments-api both show "db write failed" errors. The failure often builds up over minutes rather than starting instantly.

## Find who holds the connections
Check the connection count per application on demo-db. In normal operation each service holds a small, stable pool. One application holding far more connections than its pool size, and growing, is leaking connections. The leaking application is the culprit even if other services fail first, because they are the ones that cannot get a slot.

## Common causes
Connection leaks usually come from a new code path that opens its own connection per request and never closes it. Feature flags that enable a reporting or export path are a frequent source. Check recent config changes for a newly enabled feature flag on the service that holds the most connections.

## Remediation
Remove the source of the leak: disable the feature flag that enabled the leaking path, or roll back the change that introduced it. Restarting the leaking service frees its connections for a short time, but the leak resumes as soon as traffic flows through the same path. Do not restart demo-db: it drops every healthy connection, interrupts all services, and does not stop the leak.

## Verification
After the fix, the culprit's connection count should fall back to its normal pool size and stay flat. Database write errors should stop on all services. Allow extra time, because connections already leaked are released only when the leaking process restarts or its pool is rebuilt.
