---
title: Bad deploy - detect and roll back a broken release
kind: runbook
services: [frontend, orders-api, payments-api]
tags: [deploy, release, rollback, 5xx, bad_deploy]
---
## Symptoms
A bad release usually shows a sharp step in error rate on one service, starting within a minute or two of its deploy. Logs show "unhandled exception" lines with a Python error such as AttributeError, TypeError or KeyError in code paths that worked before. Memory and database connections look normal. Upstream services relay the failure as 5xx.

## Confirm the culprit
Confirm that the failing service has a new version in its deploy history and that the onset of errors follows that deploy. Confirm that the exception names code rather than infrastructure: a missing method or attribute in the new client code is a code defect, not a network problem. If two services deployed at the same time, the one whose own logs show the exception is the culprit.

## Remediation
Roll back the culprit service to its previous known-good revision. Rollback is the preferred fix for a bad release because it removes the defect without guessing at a config change. Do not restart the service as a fix: a restart reloads the same broken code and the errors return immediately. Do not restart the database for an application exception.

## Verification
After the rollback, the culprit's error rate should drop to near zero within one or two minutes and the upstream services should recover with it. Confirm that the running version in metrics matches the previous version. If errors persist after a clean rollback, the release was not the cause and the hypothesis should be revisited.
