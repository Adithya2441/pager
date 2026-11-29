"""Deploy history, action log and alerts, in SQLite on the control plane's own volume.

Single writer (the control plane process), local disk, WAL mode. Each deploy or config change is a
new immutable revision; rollback re-applies an earlier revision as a new one, like a real deploy tool.
A rollback marks every revision it undid as superseded, so a second rollback never lands on the bad
deploy it just removed.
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
  superseded integer not null default 0,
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
create table if not exists meta (
  key text primary key,
  value text not null
);
create table if not exists approvals (   -- every approval token ever honoured (single-use nonces)
  nonce text primary key,
  ts real not null,
  incident_id text not null,
  approval_id text not null,
  approved_by text not null,
  action text not null,
  status integer,                         -- HTTP status of the execution; null while in flight
  result text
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
        cols = {r[1] for r in self._db.execute("pragma table_info(revisions)")}
        if "superseded" not in cols:  # volumes created before the column existed
            self._db.execute("alter table revisions add column superseded integer not null default 0")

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

    def next(
        self, service: str, version: str, config: dict[str, str], replicas: int, actor: str, reason: str
    ) -> Revision:
        """Build (but do not record) the next revision; record it with commit() once it is running."""
        cur = self.current(service)
        rev = (cur.rev + 1) if cur else 1
        return Revision(service, rev, version, dict(config), replicas, actor, reason, time.time())

    def commit(self, r: Revision, supersedes_after: int | None = None) -> Revision:
        """Record a revision. With supersedes_after=N, revisions N+1..current are marked superseded."""
        with self._lock:
            self._db.execute("begin")
            try:
                if supersedes_after is not None:
                    self._db.execute(
                        "update revisions set superseded=1 where service=? and rev>?",
                        (r.service, supersedes_after),
                    )
                self._db.execute(
                    "insert into revisions(service, rev, version, config, replicas, actor, reason, ts) "
                    "values (?,?,?,?,?,?,?,?)",
                    (
                        r.service,
                        r.rev,
                        r.version,
                        json.dumps(r.config, sort_keys=True),
                        r.replicas,
                        r.actor,
                        r.reason,
                        r.ts,
                    ),
                )
                self._db.execute("commit")
            except Exception:
                self._db.execute("rollback")
                raise
        return r

    def append(
        self, service: str, version: str, config: dict[str, str], replicas: int, actor: str, reason: str
    ) -> Revision:
        return self.commit(self.next(service, version, config, replicas, actor, reason))

    def rollback_target(self, service: str) -> Revision | None:
        """Newest earlier revision that was not undone and differs from what is running now."""
        cur = self.current(service)
        if cur is None:
            return None
        rows = self._db.execute(
            "select service, rev, version, config, replicas, actor, reason, ts from revisions "
            "where service=? and rev<? and superseded=0 order by rev desc",
            (service, cur.rev),
        ).fetchall()
        for row in rows:
            r = _rev(row)
            if r and (r.version, r.config) != (cur.version, cur.config):
                return r
        return None

    def reset(self) -> None:
        with self._lock:
            self._db.execute("delete from revisions")
            self._db.execute("delete from alerts")

    # --- meta ---------------------------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        self._db.execute("insert or replace into meta(key, value) values (?, ?)", (key, value))

    def get_meta(self, key: str, default: str = "") -> str:
        row = self._db.execute("select value from meta where key = ?", (key,)).fetchone()
        return row[0] if row else default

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

    # --- approvals ---------------------------------------------------------------------------

    def approval_use(self, nonce: str) -> dict | None:
        """The earlier use of this token's nonce, if any (for replay)."""
        row = self._db.execute("select status, result from approvals where nonce = ?", (nonce,)).fetchone()
        return None if row is None else {"status": row[0], "result": json.loads(row[1]) if row[1] else None}

    def claim_approval(self, claims: dict) -> None:
        """Record the token's nonce before executing (callers hold the mutation lock)."""
        with self._lock:
            self._db.execute(
                "insert into approvals(nonce, ts, incident_id, approval_id, approved_by, action) "
                "values (?,?,?,?,?,?)",
                (
                    claims["n"],
                    time.time(),
                    claims["iid"],
                    claims["aid"],
                    claims["by"],
                    json.dumps(claims["act"], sort_keys=True),
                ),
            )

    def finish_approval(self, nonce: str, status: int, result: dict) -> None:
        self._db.execute(
            "update approvals set status = ?, result = ? where nonce = ?", (status, json.dumps(result), nonce)
        )

    def recent_changes(self, since: float) -> list[dict]:
        """Agent changes since `since`, for the G4 rate limit: approved actions that may have changed
        something (ok, in flight, or a 5xx: Docker may have recreated containers before it failed; only a
        4xx is a clean refusal), plus unapproved ones that ran while G3 was off (no incident known)."""
        approved = self._db.execute(
            "select ts, incident_id, action from approvals "
            "where ts > ? and (status is null or status < 400 or status >= 500)",
            (since,),
        ).fetchall()
        unapproved = self._db.execute(
            "select ts, service from actions where ts > ? and outcome = 'ok' and actor like '%(UNAPPROVED%'",
            (since,),
        ).fetchall()
        return [
            *(
                {"ts": ts, "incident_id": iid, "service": json.loads(act).get("service")}
                for ts, iid, act in approved
            ),
            *({"ts": ts, "incident_id": None, "service": svc} for ts, svc in unapproved),
        ]

    def approvals(self, limit: int = 50) -> list[dict]:
        rows = self._db.execute(
            "select ts, incident_id, approval_id, approved_by, action, status from approvals "
            "order by ts desc limit ?",
            (limit,),
        ).fetchall()
        keys = ("ts", "incident_id", "approval_id", "approved_by", "action", "status")
        return [{**dict(zip(keys, r, strict=True)), "action": json.loads(r[4])} for r in rows]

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
