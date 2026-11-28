---
title: Service-to-service credential mismatch
kind: runbook
services: [orders-api, payments-api]
tags: [auth, token, credentials, rotation, 401, auth_failure]
---
## Symptoms
When a caller presents a credential the callee no longer accepts, the callee answers HTTP 401 and logs a rejected credential. orders-api logs "payments rejected credentials" with upstream_status 401, and payments-api logs "rejected charge: invalid service credential". payments-api itself is healthy for other work, so its own error rate may look low while orders-api fails every request.

## Diagnosis
Check recent config changes on both sides of the call. A credential rotation on the callee (payments-api ACCEPTED_TOKEN_VERSION) that was not matched on the caller (orders-api PAYMENTS_TOKEN_VERSION) is the usual cause. The rotation is the change that triggered the incident, so the triggering service is the callee, even though the fix is applied on the caller.

## Remediation
Prefer updating the caller to present the new credential: set orders-api PAYMENTS_TOKEN_VERSION to the version payments-api now accepts. Rolling back the rotation on payments-api also restores traffic, but it undoes a security change and should only be used if the caller cannot be updated. Restarting either service does not help, because both read the same values on start.

## Verification
After the change, 401 responses and "payments rejected credentials" log lines should stop, and orders-api error rate should return to baseline. Record the rotation gap as a follow-up so the next rotation is done in two phases.
