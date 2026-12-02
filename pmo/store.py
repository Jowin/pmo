"""Local state in SQLite: check-ins, KPI snapshots, RAID log, Jira/Confluence mappings."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS mappings (
    kind TEXT NOT NULL, local_id TEXT NOT NULL, remote_id TEXT NOT NULL,
    url TEXT, hash TEXT, updated_at TEXT,
    PRIMARY KEY (kind, local_id)
);
CREATE TABLE IF NOT EXISTS checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL, ts TEXT NOT NULL, person TEXT NOT NULL,
    done TEXT, next TEXT, blockers TEXT, confidence INTEGER, issues TEXT, source TEXT
);
CREATE INDEX IF NOT EXISTS checkins_day ON checkins(day);
CREATE TABLE IF NOT EXISTS kpi_snapshots (
    day TEXT PRIMARY KEY, ts TEXT NOT NULL, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS raid (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT, owner TEXT,
    severity TEXT, status TEXT NOT NULL DEFAULT 'open', due TEXT,
    created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

RAID_KINDS = ("risk", "assumption", "issue", "dependency", "decision", "action")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, state_dir: Path):
        state_dir.mkdir(parents=True, exist_ok=True)
        self.path = state_dir / "pmo.db"
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ----------------------------------------------------------- meta
    def get_meta(self, k: str, default: Any = None) -> Any:
        r = self.db.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def set_meta(self, k: str, v: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)", (k, json.dumps(v)))
        self.db.commit()

    # ----------------------------------------------------------- mappings
    def get_mapping(self, kind: str, local_id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM mappings WHERE kind=? AND local_id=?", (kind, local_id)).fetchone()
        return dict(r) if r else None

    def set_mapping(self, kind: str, local_id: str, remote_id: str, url: str = "", hash_: str = "") -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO mappings (kind, local_id, remote_id, url, hash, updated_at) VALUES (?,?,?,?,?,?)",
            (kind, local_id, remote_id, url, hash_, now_iso()),
        )
        self.db.commit()

    def mappings(self, kind: str | None = None) -> list[dict]:
        if kind:
            rows = self.db.execute("SELECT * FROM mappings WHERE kind=? ORDER BY local_id", (kind,))
        else:
            rows = self.db.execute("SELECT * FROM mappings ORDER BY kind, local_id")
        return [dict(r) for r in rows]

    # ----------------------------------------------------------- check-ins
    def add_checkin(self, c: dict) -> int:
        cur = self.db.execute(
            "INSERT INTO checkins (day, ts, person, done, next, blockers, confidence, issues, source)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (c["day"], c.get("ts") or now_iso(), c["person"], c.get("done", ""), c.get("next", ""),
             c.get("blockers", ""), c.get("confidence"), json.dumps(c.get("issues", [])), c.get("source", "cli")),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def checkins(self, since: str | None = None, until: str | None = None, person: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM checkins WHERE 1=1", []
        if since:
            q += " AND day >= ?"
            args.append(since)
        if until:
            q += " AND day <= ?"
            args.append(until)
        if person:
            q += " AND lower(person) = lower(?)"
            args.append(person)
        q += " ORDER BY day, ts"
        out = []
        for r in self.db.execute(q, args):
            d = dict(r)
            d["issues"] = json.loads(d["issues"] or "[]")
            out.append(d)
        return out

    # ----------------------------------------------------------- KPI snapshots
    def save_snapshot(self, day: str, data: dict) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO kpi_snapshots (day, ts, data) VALUES (?,?,?)", (day, now_iso(), json.dumps(data))
        )
        self.db.commit()

    def snapshots(self, limit: int = 30) -> list[dict]:
        rows = self.db.execute("SELECT day, data FROM kpi_snapshots ORDER BY day DESC LIMIT ?", (limit,))
        return [{"day": r["day"], **json.loads(r["data"])} for r in rows][::-1]

    def previous_snapshot(self, before_day: str) -> dict | None:
        r = self.db.execute(
            "SELECT day, data FROM kpi_snapshots WHERE day < ? ORDER BY day DESC LIMIT 1", (before_day,)
        ).fetchone()
        return {"day": r["day"], **json.loads(r["data"])} if r else None

    # ----------------------------------------------------------- RAID
    def add_raid(self, kind: str, title: str, *, detail: str = "", owner: str = "", severity: str = "medium",
                 due: str = "", status: str = "open") -> int:
        if kind not in RAID_KINDS:
            raise ValueError(f"kind must be one of {RAID_KINDS}")
        ts = now_iso()
        cur = self.db.execute(
            "INSERT INTO raid (kind, title, detail, owner, severity, status, due, created, updated)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (kind, title, detail, owner, severity, status, due, ts, ts),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def update_raid(self, rid: int, **fields: Any) -> None:
        allowed = {"title", "detail", "owner", "severity", "status", "due"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return
        sets["updated"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in sets)
        self.db.execute(f"UPDATE raid SET {cols} WHERE id=?", (*sets.values(), rid))
        self.db.commit()

    def raid(self, kind: str | None = None, status: str | None = "open") -> list[dict]:
        q, args = "SELECT * FROM raid WHERE 1=1", []
        if kind:
            q += " AND kind=?"
            args.append(kind)
        if status:
            q += " AND status=?"
            args.append(status)
        q += " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, id"
        return [dict(r) for r in self.db.execute(q, args)]
