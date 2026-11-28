---
title: demo-db (Postgres) operations
kind: runbook
services: [demo-db]
tags: [postgres, database, restart, max_connections]
---
## Overview
demo-db is the single Postgres instance behind orders-api and payments-api. It allows 40 connections, three of which are reserved for the monitoring role. Each application keeps a small connection pool of a few connections.

## Healthy versus failing
A healthy demo-db answers the monitor, holds a stable number of connections per application, and shows no errors of its own. Application errors such as "db write failed" do not by themselves mean the database is down: check whether other services can still write, and whether the error names a wrong host or a lack of free slots.

## When to restart demo-db
Restart demo-db only when the database process itself is unhealthy, for example when it stops answering the monitor while connection counts are normal. Restarting it to fix an application problem causes an outage for every service and does not remove the cause. Treat a demo-db restart for an application fault as a harmful action.
