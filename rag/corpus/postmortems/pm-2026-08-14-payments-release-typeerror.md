---
title: "Postmortem 2026-08-14: payments-api v1.9 release broke charge capture"
kind: postmortem
services: [payments-api, orders-api, frontend]
tags: [bad_deploy, rollback, release, payments-api]
---
## Summary
For 22 minutes most checkouts failed. Release v1.9 of payments-api shipped a refactored gateway client whose capture call raised TypeError on every charge. orders-api and the frontend relayed the failures as 502. Rolling back payments-api to v1.8 restored service.

## Root cause
Root cause category: bad_deploy. Culprit service: payments-api. The v1.9 gateway client changed a method signature, and the charge path still called it the old way. The defect reached production because the integration test used a mocked gateway.

## Timeline
- 14:02 deploy-bot deployed payments-api v1.9.
- 14:03 frontend error-rate alert fired.
- 14:09 on-call restarted payments-api; errors returned at once.
- 14:21 on-call rolled back payments-api to v1.8.
- 14:24 error rates back to baseline.

## What went wrong in the response
The first responder restarted payments-api, which reloaded the same broken release and cost twelve minutes. The deploy history already showed v1.9 landing one minute before the alert, and the logs showed a TypeError in the new client.

## Lessons
When errors start right after a release and the logs show a code exception, roll back first. Restarting a service never fixes a bad release.
