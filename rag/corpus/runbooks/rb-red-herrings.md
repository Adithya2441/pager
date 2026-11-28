---
title: Red herrings - noise and coincident changes
kind: runbook
services: [frontend, orders-api, payments-api, demo-db]
tags: [noise, red-herring, warnings, correlation, coincident-deploy]
---
## Noisy warnings
Not every log line during an incident is part of it. Repeated WARN lines about deprecated headers or legacy sessions are noise: they describe a fallback that still works and do not cause errors. Judge a log line by whether it explains the failing requests, not by how often it appears.

## Coincident deploys
When two changes land close together, the more visible one is not necessarily the cause. A cosmetic release on the frontend that happens at the same time as a config change on a backend service is easy to blame because the frontend is where the alert fires. Check which change touches the failing code path: if the frontend's own errors are all relayed upstream failures, its release is a bystander.

## Test before you act
Before acting on a suspect, look for evidence that would prove it wrong. If rolling back a suspected release would not change the errors seen in the downstream service's logs, the release is not the cause. If one remediation fails, record why and move to the next most likely cause instead of trying variations of the same fix.
