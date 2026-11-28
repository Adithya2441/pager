---
title: "Postmortem 2026-09-22: credential rotation left orders-api with a stale token"
kind: postmortem
services: [payments-api, orders-api, frontend]
tags: [auth_failure, rotation, token, set_config]
---
## Summary
For 18 minutes every order failed with 502. The security team rotated the service credential that payments-api accepts, but orders-api still sent the previous token version. payments-api answered 401 to every charge. Updating PAYMENTS_TOKEN_VERSION on orders-api to the new version restored traffic.

## Root cause
Root cause category: auth_failure. Culprit service: payments-api, where the rotation was applied. The triggering change was the credential rotation on payments-api; the fix was applied on the caller, orders-api, by presenting the new token version.

## Timeline
- 11:30 security-bot rotated ACCEPTED_TOKEN_VERSION on payments-api.
- 11:31 orders-api alerted with errors near 100%; logs showed "payments rejected credentials".
- 11:38 on-call restarted orders-api; no change.
- 11:46 on-call set PAYMENTS_TOKEN_VERSION on orders-api to the new version.
- 11:48 errors back to baseline.

## What went wrong in the response
The restart was wasted because the token version is read from configuration on start. The 401 status in the orders-api logs pointed to credentials from the first minute.

## Lessons
Rotate credentials in two phases: first let the callee accept both versions, then move the caller, then retire the old version. During an incident, update the caller rather than undoing the rotation.
