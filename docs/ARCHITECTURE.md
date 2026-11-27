# Pager architecture

This document grows phase by phase. Sections marked *(P1)* describe what exists now.

## Demo company *(P1)*

| Component | What it is | Managed by |
|---|---|---|
| `frontend` | `/checkout`, 150 ms render work, concurrency limit (`MAX_CONCURRENCY`) | control plane |
| `orders-api` | writes an order row, calls payments with a versioned service credential | control plane |
| `payments-api` | checks the credential, writes a payment row | control plane |
| `demo-db` | Postgres 17.7, `max_connections=40`, 3 slots reserved for the read-only `monitor` role | compose |
| `loadgen` | ~4 req/s synthetic customers, adjustable rate, no keep-alive (so scaled replicas share load) | compose |

The three app services are one image (`demo_stack/app.py`) with the role chosen by `SERVICE_NAME`. Each one exposes:
- `/health`: includes a real DB connection check;
- `/metrics`: a 30 s window of rps, error rate, p50/p95 and RSS;
- structured JSON logs on stdout.

### How faults enter
Faults enter the way real incidents do:

| Path | Who can use it | Used by |
|---|---|---|
| Deploys and config changes (`/admin/deploy`) | `chaos.py`, as `deploy-bot`, `product-team`, `security-bot` | S01–S04, S06, S09 |
| Runtime hooks (`/_chaos/stall`, `/_chaos/noise`), forwarded by the control plane | requires `CHAOS_TOKEN` | S05, S09, S10 |
| Traffic rate (`/admin/loadgen`) and container stop (`/admin/stop`) | requires `CHAOS_TOKEN` | S08, S07 |

Because faults arrive through deploys, the deploy history the agent can read contains real evidence (who changed what, when) alongside the noise.

## Control plane *(P1)*

The control plane is the only process with the Docker socket. Its API has three tiers:

| Tier | Endpoints | Caller | Protection |
|---|---|---|---|
| Read | `/services`, `/services/{s}/status|metrics|logs`, `/deploys`, `/db`, `/alerts`, `/actions/log` | agent tools | none (read-only) |
| Write | `POST /actions` (restart, rollback, scale, set_config) | agent | **scope check (G2)** now; **HMAC approval token (G3)** from P5 |
| Admin | `/admin/*` (deploy, stop, fault, loadgen, reset, log) | `chaos.py`, eval harness | `CHAOS_TOKEN`, never given to agents |

**Scope (G2).** Scope is enforced at two layers:
1. `control_plane/scope.py` validates every write against the catalogue in `specs.py`: which service, which action, which config keys, the replica bounds, and the shape of the value.
2. `docker_ops.py` re-checks the `pager.demo=true` label on every container it touches.

pager-db, the control plane, the dashboard and the agents aren't in the catalogue, so they can't be targeted.

**State.** Deploy revisions (immutable and append-only; a rollback is a new revision), the action audit log and alerts are kept in SQLite. The file lives on the control plane's own Docker volume, with WAL mode and a single writer.

**Monitor.** Every 5 s the monitor probes each replica's `/metrics` and `/health` and reads the Docker state. It then evaluates these SLOs:
- error rate > 5% (with at least 10 requests);
- p95 > 1.5 s;
- no running replica;
- restart count went up;
- a failing health check.

An alert opens after 2 consecutive breaching probes and resolves after 3 clean ones. Open alerts are POSTed to `ALERT_WEBHOOK_URL` (the Commander, from P2).

## Fault scenarios *(P1)*

`chaos/scenarios/S01–S10.yaml` each hold:
- the injection steps;
- the true `root_cause` and the culprit service;
- the acceptable, ineffective and harmful actions (used by `Scenario.classify()` for eval scoring);
- whether the scenario self-heals (S10).

`chaos.py gate` runs reset → inject → alert → ground-truth fix → stable-healthy for every scenario. This is the P1 acceptance gate, and the same loop is what the eval harness drives with the agent in place of the ground-truth fix.

## Networks

- `pager-demo`: demo services, demo-db, loadgen, control plane.
- `pager-core`: control plane and (from P2) agents, dashboard, pager-db.

Agents can't reach demo services directly; everything goes through the control plane API.
