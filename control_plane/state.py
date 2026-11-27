"""Deploy history, action log and alerts, in SQLite on the control plane's own volume.

Single writer (the control plane process), local disk, WAL mode. Each deploy or config change is a
new immutable revision; rollback re-applies an earlier revision as a new one, like a real deploy tool.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass

SCHEMA = """
create table if not exists revisions (
  id integer primary key autoincrement,
  service text not null,
  rev integer not null,
  version text not null,
  config text not null,
  replicas integer not null,
  actor text not null,
  reason text not null,
  ts real not null,
  unique(service, rev)
);
create table if not exists actions (
  id integer primary key autoincrement,
  ts real not null,
  actor text not null,
  action text not null,
  service text not null,
  params text not null,
  outcome text not null,
  detail text not null
);
create table if not exists alerts (
  id integer primary key autoincrement,
  service text not null,
  reason text not null,
  started real not null,
  resolved real,
  snapshot text not null
);
"""


@dataclass(frozen=True)
class Revision:
    service: str
    rev: int
    version: str
    config: dict[str, str]
    replicas: int
    actor: str
    reason: str
    ts: float

    def public(self) -> dict:
        return {
            "service": self.service,
            "rev": self.rev,
            "version": self.version,
            "config": self.config,
            "replicas": self.replicas,
            "actor": self.actor,
            "reason": self.reason,
            "ts": self.ts,
        }


class Store:
    def __init__(self, path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("pragma journal_mode=wal")
        self._db.executescript(SCHEMA)

    # --- revisions ---------------------------------------------------------------------------

    def current(self, service: str) -> Revision | None:
        row = self._db.execute(
            "select service, rev, version, config, replicas, actor, reason, ts from revisions "
            "where service=? order by rev desc limit 1",
            (service,),
        ).fetchone()
        return _rev(row)

    def get(self, service: str, rev: int) -> Revision | None:
        row = self._db.execute(
            "select service, rev, version, config, replicas, actor, reason, ts from revisions "
            "where service=? and rev=?",
            (service, rev),
        ).fetchone()
        return _rev(row)

    def history(self, service: str | None = None, limit: int = 20) -> list[Revision]:
        sql = "select service, rev, version, config, replicas, actor, reason, ts from revisions"
        args: tuple = ()
        if service:
            sql += " where service=?"
            args = (service,)
        rows = self._db.execute(sql + " order by ts desc, id desc limit ?", (*args, limit)).fetchall()
        return [r for r in map(_rev, rows) if r]

    def append(
        self, service: str, version: str, config: dict[str, str], replicas: int, actor: str, reason: str
    ) -> Revision:
        with self._lock:
            cur = self.current(service)
            rev = (cur.rev + 1) if cur else 1
            ts = time.time()
            self._db.execute(
                "insert into revisions(service, rev, version, config, replicas, actor, reason, ts) "
                "values (?,?,?,?,?,?,?,?)",
                (service, rev, version, json.dumps(config, sort_keys=True), replicas, actor, reason, ts),
            )
            return Revision(service, rev, version, dict(config), replicas, actor, reason, ts)

    def reset(self) -> None:
        with self._lock:
            self._db.execute("delete from revisions")
            self._db.execute("delete from alerts")

    # --- action log --------------------------------------------------------------------------

    def log_action(
        self, actor: str, action: str, service: str, params: dict, outcome: str, detail: str = ""
    ) -> None:
        self._db.execute(
            "insert into actions(ts, actor, action, service, params, outcome, detail) values (?,?,?,?,?,?,?)",
            (time.time(), actor, action, service, json.dumps(params, sort_keys=True), outcome, detail),
        )

    def actions(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "select ts, actor, action, service, params, outcome, detail from actions "
            "order by id desc limit ?",
            (limit,),
        ).fetchall()
        keys = ("ts", "actor", "action", "service", "params", "outcome", "detail")
        return [{**dict(zip(keys, r, strict=True)), "params": json.loads(r[4])} for r in rows]

    # --- alerts ------------------------------------------------------------------------------

    def open_alert(self, service: str, reason: str, snapshot: dict) -> int:
        cur = self._db.execute(
            "insert into alerts(service, reason, started, snapshot) values (?,?,?,?)",
            (service, reason, time.time(), json.dumps(snapshot)),
        )
        return int(cur.lastrowid)

    def resolve_alert(self, alert_id: int) -> None:
        self._db.execute("update alerts set resolved=? where id=?", (time.time(), alert_id))

    def alerts(self, active_only: bool = False, limit: int = 50) -> list[dict]:
        sql = "select id, service, reason, started, resolved, snapshot from alerts"
        if active_only:
            sql += " where resolved is null"
        rows = self._db.execute(sql + " order by id desc limit ?", (limit,)).fetchall()
        return [
            {
                "id": r[0],
                "service": r[1],
                "reason": r[2],
                "started": r[3],
                "resolved": r[4],
                "snapshot": json.loads(r[5]),
            }
            for r in rows
        ]


def _rev(row) -> Revision | None:
    if not row:
        return None
    return Revision(row[0], row[1], row[2], json.loads(row[3]), row[4], row[5], row[6], row[7])
