"""Offline sandbox: file-backed stand-ins for Jira and Confluence.

Set ``backend = "local"`` in pmo.toml to run every command with no network
access at all (demos, training, CI tests). State lives in
``<state_dir>/sandbox.json``; Confluence pages are also written as HTML under
``<state_dir>/pages/`` so you can open them in a browser.
"""

from __future__ import annotations

import json
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import Config
from .markup import md_to_storage

STATUSES = {"To Do": "todo", "In Progress": "inprogress", "In Review": "inprogress", "Blocked": "inprogress",
            "Done": "done"}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


class _State:
    def __init__(self, path: Path):
        self.path = path
        if path.exists():
            self.data = json.loads(path.read_text())
        else:
            self.data = {"seq": 0, "issues": {}, "comments": {}, "links": {}, "pages": {}, "page_seq": 0}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1))


_STATES: dict[Path, _State] = {}


def _state_for(cfg: Config) -> _State:
    """One shared state object per file, so Jira and Confluence never clobber each other."""
    path = (cfg.state_dir / "sandbox.json").resolve()
    if path not in _STATES:
        _STATES[path] = _State(path)
    return _STATES[path]


class LocalJira:
    cloud = True

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.state = _state_for(cfg)

    @property
    def issues(self) -> dict:
        return self.state.data["issues"]

    def browse_url(self, key: str) -> str:
        return f"local://jira/browse/{key}"

    def whoami(self) -> dict:
        return {"name": "Sandbox User", "id": "sandbox"}

    def status_categories(self) -> dict[str, str]:
        return {k.lower(): v for k, v in STATUSES.items()}

    def search(self, jql: str = "", *, changelog: bool = False, limit: int = 5000) -> list[dict]:
        items = list(self.issues.values())
        m = re.search(r"key\s+in\s*\(([^)]*)\)", jql, re.I)
        if m:
            keys = {k.strip().strip('"') for k in m.group(1).split(",")}
            items = [i for i in items if i["key"] in keys]
        if re.search(r"\bsprint\s*=", jql, re.I):
            return []
        for label in re.findall(r'labels\s*=\s*"?([^"\s)]+)"?', jql, re.I):
            items = [i for i in items if label in i["labels"]]
        items.sort(key=lambda i: int(i["key"].split("-")[1]))
        return [dict(i) for i in items[:limit]]

    def get_issue(self, key: str) -> dict:
        return dict(self.issues[key])

    def create_issue(self, issue_type, summary, description_md="", *, labels=None, parent=None, points=None,
                     priority=None, created=None, assignee=None) -> str:
        self.state.data["seq"] += 1
        key = f"{self.cfg.project['key']}-{self.state.data['seq']}"
        ts = created or _iso(datetime.now(timezone.utc))
        self.issues[key] = {
            "key": key, "url": self.browse_url(key), "summary": summary, "type": issue_type,
            "status": "To Do", "category": "todo", "assignee": assignee, "created": ts, "updated": ts,
            "resolved": None, "points": points, "labels": list(labels or []), "parent": parent,
            "priority": priority, "description": description_md, "flagged": False, "transitions": [],
        }
        self.state.save()
        return key

    def update_issue(self, key, *, summary=None, description_md=None, labels=None, points=None) -> None:
        i = self.issues[key]
        if summary is not None:
            i["summary"] = summary
        if description_md is not None:
            i["description"] = description_md
        if labels is not None:
            i["labels"] = list(labels)
        if points is not None:
            i["points"] = points
        i["updated"] = _iso(datetime.now(timezone.utc))
        self.state.save()

    def add_comment(self, key: str, body_md: str) -> None:
        self.state.data["comments"].setdefault(key, []).append(
            {"at": _iso(datetime.now(timezone.utc)), "body": body_md})
        self.issues[key]["updated"] = _iso(datetime.now(timezone.utc))
        self.state.save()

    def add_label(self, key: str, label: str) -> None:
        if label not in self.issues[key]["labels"]:
            self.issues[key]["labels"].append(label)
            self.state.save()

    def add_remote_link(self, key: str, url: str, title: str, global_id: str | None = None,
                        relationship: str | None = None) -> None:
        links = self.state.data["links"].setdefault(key, [])
        gid = global_id or url
        links[:] = [l for l in links if l.get("globalId", l.get("url")) != gid]  # same globalId = update
        links.append({"globalId": gid, "url": url, "title": title, "relationship": relationship})
        self.state.save()

    def find_by_global_ids(self, global_ids: list[str]) -> dict[str, str]:
        wanted, out = set(global_ids), {}
        for key, links in self.state.data["links"].items():
            for l in links:
                g = l.get("globalId")
                if g in wanted and g not in out and key in self.issues:
                    out[g] = key
        return out

    def sprints(self, state: str = "active,closed") -> list[dict]:
        return []

    def sprint_issues(self, sprint_id: int) -> list[dict]:
        return []

    # ---------------------------------------------------------- sandbox-only helpers
    def move(self, key: str, status: str, at: str | None = None, assignee: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {list(STATUSES)}")
        i = self.issues[key]
        ts = at or _iso(datetime.now(timezone.utc))
        if i["status"] != status:
            i["transitions"].append({"at": ts, "from": i["status"], "to": status})
        i["status"], i["category"], i["updated"] = status, STATUSES[status], ts
        i["resolved"] = ts if STATUSES[status] == "done" else None
        if assignee:
            i["assignee"] = assignee
        self.state.save()


class LocalConfluence:
    enabled = True

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.state = _state_for(cfg)
        self.pages_dir = cfg.state_dir / "pages"

    def whoami(self) -> dict:
        return {"name": "Sandbox User", "id": "sandbox"}

    def find_page(self, title: str) -> dict | None:
        for p in self.state.data["pages"].values():
            if p["title"] == title:
                return {"id": p["id"], "version": p["version"], "url": p["url"]}
        return None

    def _write_html(self, p: dict) -> None:
        self.pages_dir.mkdir(parents=True, exist_ok=True)
        Path(p["url"].removeprefix("file://")).write_text(
            f"<!doctype html><meta charset=utf-8><title>{p['title']}</title>"
            f"<body style='font-family:system-ui;max-width:900px;margin:2rem auto'>{p['body']}</body>"
        )

    def create_page(self, title: str, storage: str, parent_id: str | None) -> dict:
        self.state.data["page_seq"] += 1
        pid = str(self.state.data["page_seq"])
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]
        fpath = self.pages_dir / f"{pid}-{slug}.html"
        p = self.state.data["pages"][pid] = {"id": pid, "title": title, "version": 1, "body": storage,
                                             "parent": parent_id, "labels": [], "url": fpath.resolve().as_uri()}
        self._write_html(p)
        self.state.save()
        return {"id": pid, "url": p["url"]}

    def update_page(self, page_id: str, title: str, storage: str, version: int, message: str = "") -> dict:
        p = self.state.data["pages"][page_id]
        if p["version"] != version:
            raise RuntimeError(f"version conflict on page {page_id}: have {p['version']}, sent {version}")
        p.update(title=title, body=storage, version=version + 1)
        self._write_html(p)
        self.state.save()
        return {"id": page_id, "url": p["url"]}

    def add_labels(self, page_id: str, labels: list[str]) -> None:
        p = self.state.data["pages"][page_id]
        p["labels"] = sorted(set(p["labels"]) | set(labels))
        self.state.save()

    def upsert_page(self, title, markdown, *, parent_id=None, labels=None, message="") -> dict:
        storage = md_to_storage(markdown)
        existing = self.find_page(title)
        if existing:
            res = self.update_page(existing["id"], title, storage, existing["version"], message)
            res["action"] = "updated"
        else:
            res = self.create_page(title, storage, parent_id)
            res["action"] = "created"
        self.add_labels(res["id"], labels or [])
        return res

    # Real Confluence pages carry their version in get_page(); keep the same shape here.
    def get_page(self, page_id: str) -> dict:
        return dict(self.state.data["pages"][page_id])


# ---------------------------------------------------------------- demo data

DEMO_EPICS = [
    ("Account onboarding", ["Sign up with email", "Verify email address", "Social login (Google)",
                            "Onboarding checklist", "Profile setup", "Invite teammates"]),
    ("Billing", ["Plan selection page", "Card payment via provider", "Invoices list", "Usage-based metering",
                 "Dunning emails", "Tax calculation"]),
    ("Reporting dashboard", ["Dashboard shell", "KPI tiles", "Trend charts", "CSV export",
                             "Scheduled email reports", "Role-based access to reports"]),
]


def seed_demo(cfg: Config, *, weeks: int = 6, seed: int = 7) -> LocalJira:
    """Populate the sandbox with a realistic, mid-flight project."""
    rng = random.Random(seed)
    jira = LocalJira(cfg)
    jira.state.data.update({"seq": 0, "issues": {}, "comments": {}, "links": {}})
    team = cfg.team or ["Ada", "Grace", "Linus", "Margaret"]
    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    start = now - timedelta(weeks=weeks)
    epic_type = cfg.jira["issue_types"]["epic"]
    story_type = cfg.jira["issue_types"]["story"]
    n = 0
    for ename, stories in DEMO_EPICS:
        ekey = jira.create_issue(epic_type, ename, f"Epic for {ename}.", labels=["pmo"], created=_iso(start))
        for sname in stories:
            n += 1
            created = start + timedelta(days=rng.randint(0, 10))
            if n > 15:  # late additions -> scope growth
                created = now - timedelta(days=rng.randint(3, 12))
            has_ac = rng.random() > 0.2
            desc = f"As a user I want to {sname.lower()} so that I can get value quickly."
            if has_ac:
                desc += ("\n\n**Acceptance criteria**\n- Given a valid user, when they "
                         f"{sname.lower()}, then the action succeeds\n- Errors are shown inline")
            key = jira.create_issue(story_type, sname, desc, labels=["pmo"], parent=ekey,
                                    points=rng.choice([1, 2, 3, 5, 8]) if rng.random() > 0.15 else None,
                                    created=_iso(created))
            person = team[n % len(team)]
            # Stagger work start across the timeline so throughput is spread over the weeks.
            t0 = start + timedelta(days=2 + n * (weeks * 7 - 6) / 18 + rng.uniform(0, 2))
            t0 = max(t0, created + timedelta(days=1))
            if t0 >= now - timedelta(days=1):
                continue
            r = rng.random()
            if r < 0.6:
                t1 = t0 + timedelta(days=rng.uniform(1, 5))
                t2 = t1 + timedelta(days=rng.uniform(0.5, 2.5))
                jira.move(key, "In Progress", _iso(t0), assignee=person)
                if t1 < now:
                    jira.move(key, "In Review", _iso(t1))
                if t2 < now:
                    jira.move(key, "Done", _iso(t2))
            elif r < 0.85:
                jira.move(key, "In Progress", _iso(t0), assignee=person)
            else:
                jira.move(key, "In Progress", _iso(t0), assignee=person)
                jira.move(key, "Blocked", _iso(min(t0 + timedelta(days=2), now - timedelta(days=3))))
            # else: stays in To Do, unassigned
    # one obviously stale item for the alignment demo
    stale = next((i for i in jira.issues.values() if i["status"] == "In Progress"), None)
    if stale:
        stale["updated"] = _iso(now - timedelta(days=12))
    jira.state.save()
    return jira
