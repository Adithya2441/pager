---
title: "Postmortem 2026-10-11: export feature leaked database connections"
kind: postmortem
services: [payments-api, demo-db, orders-api, frontend]
tags: [db_conn_exhaustion, feature-flag, connections, set_config]
---
## Summary
For 40 minutes order writes failed intermittently and then completely. A newly enabled export feature on payments-api opened a database connection per charge and never closed it, until demo-db refused new clients. Disabling the feature flag and letting the pool recycle restored service.

## Root cause
Root cause category: db_conn_exhaustion. Culprit service: payments-api. The export path created its own connection outside the pool. demo-db reached its connection limit, so orders-api failed too, although it was not leaking.

## Timeline
- 16:05 product-team enabled the export feature flag on payments-api.
- 16:20 orders-api and payments-api began logging "db write failed: sorry, too many clients already".
- 16:27 on-call restarted demo-db; every service dropped its connections, and the leak filled the slots again within minutes.
- 16:38 on-call found payments-api holding most connections and disabled the export flag.
- 16:45 connection counts back to normal pool sizes.

## What went wrong in the response
Restarting demo-db caused a full outage and did not stop the leak. The per-application connection count showed payments-api far above its pool size well before the restart.

## Lessons
Check connections per application before acting on database errors. Turn off the leaking feature, and never restart the database for an application leak.
