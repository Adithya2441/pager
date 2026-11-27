"""Commander service: receives monitor alerts and runs one incident at a time.

POST /alerts           webhook from the control plane monitor
POST /incidents        start an incident manually (body = trigger)
GET  /incidents        recent incidents
GET  /incidents/{id}   one incident with its event trace and LLM usage
"""

from __future__ import annotations

import logging
import threading

from fastapi import FastAPI, HTTPException

from commander import db
from commander.graph import run_incident

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("commander")
app = FastAPI(title="pager commander")
_busy = threading.Lock()  # one incident at a time; later alerts attach to it


def _run(trigger: dict, incident_id: str) -> None:
    try:
        run_incident(trigger, incident_id)
    except Exception:
        log.exception("incident %s failed", incident_id)
    finally:
        _busy.release()


def _start(trigger: dict) -> dict:
    if not _busy.acquire(blocking=False):
        current = db.open_incident()
        if current:
            db.event(str(current["id"]), "server", "related_alert", trigger)
            return {"attached_to": str(current["id"])}
        return {"ignored": "busy"}
    try:
        incident_id = db.new_incident(trigger)
        threading.Thread(target=_run, args=(trigger, incident_id), daemon=True).start()
    except Exception:
        _busy.release()  # never leave the Commander wedged as "busy"
        raise
    log.info("incident %s opened for %s", incident_id, trigger.get("service"))
    return {"incident_id": incident_id}


@app.on_event("startup")
def _startup() -> None:
    db.pool()
    # Incidents left open by a crash are marked failed for now; P5 resumes them from the checkpoint.
    while (stale := db.open_incident()) is not None:
        db.close_incident(str(stale["id"]), "failed", summary="commander restarted mid-incident")


@app.get("/healthz")
def healthz():
    return {"ok": True, "busy": _busy.locked()}


@app.post("/alerts")
def alerts(alert: dict):
    return _start(alert)


@app.post("/incidents")
def start_incident(trigger: dict):
    return _start(trigger)


@app.get("/incidents")
def incidents(limit: int = 20):
    return {"incidents": db.list_incidents(limit)}


@app.get("/incidents/{incident_id}")
def incident(incident_id: str):
    inc = db.get_incident(incident_id)
    if inc is None:
        raise HTTPException(404)
    return inc
