---
title: Bad configuration change
kind: runbook
services: [frontend, orders-api, payments-api]
tags: [config, db_host, dns, hostname, bad_config]
---
## Symptoms
A bad config change shows the same sudden onset as a bad deploy, but the version is unchanged and the deploy history shows a config revision instead. A wrong database host produces "db write failed" errors that name the configured host, health checks that fail on the database probe, and connection errors such as "could not translate host name" or "couldn't get a connection" pool timeouts. The database itself stays healthy and other services keep using it normally.

## Diagnosis
Compare the effective configuration of the failing service with its previous revision. A DB_HOST that points at a host other than demo-db is a misconfiguration: there is no replica in this environment, so any other hostname does not resolve. If only one service fails while demo-db is reachable from the others, the problem is that service's configuration, not the database.

## Remediation
Set the changed key back to its last known-good value with set_config, for example DB_HOST back to demo-db. Rolling back the service to its previous revision is also acceptable and restores the old configuration. Restarting the service or the database does not help, because the bad value is read again on start.

## Verification
After the change, the database health check should pass, "db write failed" errors should stop, and the service error rate should return to baseline within a minute. Confirm in the service status that the effective config shows the corrected value.
