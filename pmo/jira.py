"""Jira REST client (Cloud v3 and Server/Data Center v2) with issue normalisation.

Every issue leaving this module is a plain dict with a stable shape, so the
KPI / alignment code never touches raw Jira JSON:

    key, url, summary, type, status, category ("todo"|"inprogress"|"done"),
    assignee, created, updated, resolved (ISO strings or None), points,
    labels, parent, priority, description (plain text), flagged,
    transitions [{at, from, to}]
"""

from __future__ import annotations

from typing import Any

from .config import Config
from .http import HttpClient
from .markup import adf_to_text, md_to_adf, md_to_wiki

CATEGORY_MAP = {"new": "todo", "indeterminate": "inprogress", "done": "done", "undefined": "todo"}


class JiraClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        j = cfg.jira
        self.cloud = j.get("deployment", "cloud") == "cloud"
        self.api = "/rest/api/3" if self.cloud else "/rest/api/2"
        self.http = HttpClient(
            j["base_url"],
            auth=j.get("auth", "basic"),
            email=cfg.secret("jira", "email"),
            token=cfg.secret("jira", "token"),
            verify_tls=j.get("verify_tls", True),
        )
        self.points_field = j.get("story_points_field") or ""
        self.flagged_field = j.get("flagged_field") or ""
        self.epic_link = j.get("epic_link", "parent")
        self._status_cats: dict[str, str] | None = None

    # ------------------------------------------------------------------ helpers
    def browse_url(self, key: str) -> str:
        return f"{self.http.base_url}/browse/{key}"

    def _doc(self, md: str) -> Any:
        return md_to_adf(md) if self.cloud else md_to_wiki(md)

    def whoami(self) -> dict:
        me = self.http.get(f"{self.api}/myself")
        return {"name": me.get("displayName"), "id": me.get("accountId") or me.get("name")}

    def status_categories(self) -> dict[str, str]:
        if self._status_cats is None:
            cats: dict[str, str] = {}
            for s in self.http.get(f"{self.api}/status") or []:
                key = (s.get("statusCategory") or {}).get("key", "undefined")
                cats[s["name"].lower()] = CATEGORY_MAP.get(key, "todo")
            self._status_cats = cats
        return self._status_cats

    # ------------------------------------------------------------------ read
    def _fields(self) -> list[str]:
        f = ["summary", "issuetype", "status", "assignee", "created", "updated", "resolutiondate",
             "labels", "parent", "priority", "description"]
        for extra in (self.points_field, self.flagged_field):
            if extra:
                f.append(extra)
        if self.epic_link != "parent":
            f.append(self.epic_link)
        return f

    def search(self, jql: str, *, changelog: bool = False, limit: int = 5000) -> list[dict]:
        raw: list[dict] = []
        if self.cloud:
            token = None
            while len(raw) < limit:
                body: dict[str, Any] = {"jql": jql, "fields": self._fields(), "maxResults": 100}
                if changelog:
                    body["expand"] = "changelog"
                if token:
                    body["nextPageToken"] = token
                page = self.http.post(f"{self.api}/search/jql", body)
                raw += page.get("issues", [])
                token = page.get("nextPageToken")
                if not token or page.get("isLast"):
                    break
        else:
            start = 0
            while len(raw) < limit:
                body = {"jql": jql, "fields": self._fields(), "startAt": start, "maxResults": 100}
                if changelog:
                    body["expand"] = ["changelog"]
                page = self.http.post(f"{self.api}/search", body)
                issues = page.get("issues", [])
                raw += issues
                start += len(issues)
                if not issues or start >= page.get("total", 0):
                    break
        return [self.normalize(i) for i in raw]

    def normalize(self, raw: dict) -> dict:
        f = raw.get("fields", {})
        status = (f.get("status") or {})
        cat_key = (status.get("statusCategory") or {}).get("key", "undefined")
        parent = (f.get("parent") or {}).get("key")
        if self.epic_link != "parent" and f.get(self.epic_link):
            parent = f.get(self.epic_link)
        desc = f.get("description")
        transitions = []
        for h in (raw.get("changelog") or {}).get("histories", []):
            for it in h.get("items", []):
                if it.get("field") == "status":
                    transitions.append({"at": h["created"], "from": it.get("fromString"), "to": it.get("toString")})
        transitions.sort(key=lambda t: t["at"])
        pts = f.get(self.points_field) if self.points_field else None
        flagged = bool(f.get(self.flagged_field)) if self.flagged_field else False
        return {
            "key": raw["key"],
            "url": self.browse_url(raw["key"]),
            "summary": f.get("summary", ""),
            "type": (f.get("issuetype") or {}).get("name", ""),
            "status": status.get("name", ""),
            "category": CATEGORY_MAP.get(cat_key, "todo"),
            "assignee": (f.get("assignee") or {}).get("displayName"),
            "created": f.get("created"),
            "updated": f.get("updated"),
            "resolved": f.get("resolutiondate"),
            "points": float(pts) if isinstance(pts, (int, float)) else None,
            "labels": f.get("labels") or [],
            "parent": parent,
            "priority": (f.get("priority") or {}).get("name"),
            "description": adf_to_text(desc) if isinstance(desc, (dict, list)) else (desc or ""),
            "flagged": flagged,
            "transitions": transitions,
        }

    def get_issue(self, key: str) -> dict:
        raw = self.http.get(f"{self.api}/issue/{key}", fields=",".join(self._fields()), expand="changelog")
        return self.normalize(raw)

    # ------------------------------------------------------------------ write
    def create_issue(
        self,
        issue_type: str,
        summary: str,
        description_md: str = "",
        *,
        labels: list[str] | None = None,
        parent: str | None = None,
        points: float | None = None,
        priority: str | None = None,
    ) -> str:
        fields: dict[str, Any] = {
            "project": {"key": self.cfg.project["key"]},
            "issuetype": {"name": issue_type},
            "summary": summary[:254],
        }
        if description_md:
            fields["description"] = self._doc(description_md)
        if labels:
            fields["labels"] = [l.replace(" ", "-") for l in labels]
        if parent:
            if self.epic_link == "parent":
                fields["parent"] = {"key": parent}
            else:
                fields[self.epic_link] = parent
        if points is not None and self.points_field:
            fields[self.points_field] = points
        if priority:
            fields["priority"] = {"name": priority}
        epic_type = self.cfg.jira["issue_types"]["epic"]
        if issue_type == epic_type and self.cfg.jira.get("epic_name_field"):
            fields[self.cfg.jira["epic_name_field"]] = summary[:254]
        res = self.http.post(f"{self.api}/issue", {"fields": fields})
        return res["key"]

    def update_issue(
        self,
        key: str,
        *,
        summary: str | None = None,
        description_md: str | None = None,
        labels: list[str] | None = None,
        points: float | None = None,
    ) -> None:
        fields: dict[str, Any] = {}
        if summary is not None:
            fields["summary"] = summary[:254]
        if description_md is not None:
            fields["description"] = self._doc(description_md)
        if labels is not None:
            fields["labels"] = [l.replace(" ", "-") for l in labels]
        if points is not None and self.points_field:
            fields[self.points_field] = points
        if fields:
            self.http.put(f"{self.api}/issue/{key}", {"fields": fields})

    def add_comment(self, key: str, body_md: str) -> None:
        self.http.post(f"{self.api}/issue/{key}/comment", {"body": self._doc(body_md)})

    def add_label(self, key: str, label: str) -> None:
        self.http.put(f"{self.api}/issue/{key}", {"update": {"labels": [{"add": label}]}})

    def add_remote_link(self, key: str, url: str, title: str, global_id: str | None = None,
                        relationship: str | None = None) -> None:
        """Create or update (same globalId = same link) a web link on the issue."""
        body: dict[str, Any] = {"globalId": global_id or url, "object": {"url": url, "title": title}}
        if relationship:
            body["relationship"] = relationship
        self.http.post(f"{self.api}/issue/{key}/remotelink", body)

    def find_by_global_ids(self, global_ids: list[str]) -> dict[str, str]:
        """Map remote-link globalIds to the issue keys carrying them.

        pmo marks every issue it creates with a remote link whose globalId identifies the spec item, so the
        issue can be found again without local state. Uses the JQL function issuesWithRemoteLinksByGlobalId,
        then reads each hit's links to see which id it carries.
        """
        out: dict[str, str] = {}
        ids = list(dict.fromkeys(global_ids))
        for i in range(0, len(ids), 50):
            chunk = ids[i : i + 50]
            args = ", ".join('"' + g.replace("\\", "\\\\").replace('"', '\\"') + '"' for g in chunk)
            hits = self.search(f"issue in issuesWithRemoteLinksByGlobalId({args})")
            wanted = set(chunk)
            for issue in hits:
                for link in self.http.get(f"{self.api}/issue/{issue['key']}/remotelink") or []:
                    g = link.get("globalId")
                    if g in wanted and g not in out:
                        out[g] = issue["key"]
        return out

    # ------------------------------------------------------------------ agile
    def sprints(self, state: str = "active,closed") -> list[dict]:
        board = self.cfg.jira.get("board_id")
        if not board:
            return []
        out, start = [], 0
        while True:
            page = self.http.get(f"/rest/agile/1.0/board/{board}/sprint", state=state, startAt=start, maxResults=50)
            vals = page.get("values", [])
            out += [
                {"id": s["id"], "name": s["name"], "state": s["state"], "start": s.get("startDate"),
                 "end": s.get("completeDate") or s.get("endDate"), "goal": s.get("goal", "")}
                for s in vals
            ]
            start += len(vals)
            if page.get("isLast", True) or not vals:
                break
        return out

    def sprint_issues(self, sprint_id: int) -> list[dict]:
        return self.search(f"sprint = {int(sprint_id)}")
