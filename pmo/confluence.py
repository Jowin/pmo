"""Confluence REST client: Cloud (API v2 + v1 labels) and Server/Data Center (v1)."""

from __future__ import annotations

from typing import Any

from .config import Config
from .http import HttpClient
from .markup import md_to_storage


class ConfluenceClient:
    def __init__(self, cfg: Config):
        c = cfg.confluence
        self.cfg = cfg
        self.cloud = c.get("deployment", "cloud") == "cloud"
        self.space_key = c.get("space_key", "")
        self.default_parent = str(c.get("parent_page_id") or "") or None
        self.http = HttpClient(
            c["base_url"],
            auth=c.get("auth", "basic"),
            email=cfg.secret("confluence", "email"),
            token=cfg.secret("confluence", "token"),
            verify_tls=c.get("verify_tls", True),
        )
        self._space_id: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.confluence.get("base_url"))

    def _abs(self, webui: str) -> str:
        return f"{self.http.base_url}{webui}" if webui and webui.startswith("/") else webui

    def whoami(self) -> dict:
        me = self.http.get("/rest/api/user/current")
        return {"name": me.get("displayName"), "id": me.get("accountId") or me.get("username")}

    # ------------------------------------------------------------------ cloud v2
    def space_id(self) -> str:
        if self._space_id is None:
            res = self.http.get("/api/v2/spaces", keys=self.space_key)
            items = res.get("results", [])
            if not items:
                raise RuntimeError(f"Confluence space {self.space_key!r} not found")
            self._space_id = str(items[0]["id"])
        return self._space_id

    def find_page(self, title: str) -> dict | None:
        if self.cloud:
            res = self.http.get("/api/v2/pages", **{"space-id": self.space_id(), "title": title})
            items = res.get("results", [])
            if not items:
                return None
            p = items[0]
            return {"id": str(p["id"]), "version": p["version"]["number"], "url": self._abs(p["_links"]["webui"])}
        res = self.http.get("/rest/api/content", spaceKey=self.space_key, title=title, expand="version")
        items = res.get("results", [])
        if not items:
            return None
        p = items[0]
        return {"id": str(p["id"]), "version": p["version"]["number"], "url": self._abs(p["_links"]["webui"])}

    def get_page(self, page_id: str) -> dict:
        if self.cloud:
            p = self.http.get(f"/api/v2/pages/{page_id}", **{"body-format": "storage"})
            return {"id": str(p["id"]), "title": p["title"], "version": p["version"]["number"],
                    "body": p["body"]["storage"]["value"], "url": self._abs(p["_links"]["webui"])}
        p = self.http.get(f"/rest/api/content/{page_id}", expand="version,body.storage")
        return {"id": str(p["id"]), "title": p["title"], "version": p["version"]["number"],
                "body": p["body"]["storage"]["value"], "url": self._abs(p["_links"]["webui"])}

    def create_page(self, title: str, storage: str, parent_id: str | None) -> dict:
        if self.cloud:
            body: dict[str, Any] = {
                "spaceId": self.space_id(), "status": "current", "title": title,
                "body": {"representation": "storage", "value": storage},
            }
            if parent_id:
                body["parentId"] = parent_id
            p = self.http.post("/api/v2/pages", body)
        else:
            body = {"type": "page", "title": title, "space": {"key": self.space_key},
                    "body": {"storage": {"value": storage, "representation": "storage"}}}
            if parent_id:
                body["ancestors"] = [{"id": parent_id}]
            p = self.http.post("/rest/api/content", body)
        return {"id": str(p["id"]), "url": self._abs(p["_links"]["webui"])}

    def update_page(self, page_id: str, title: str, storage: str, version: int, message: str = "") -> dict:
        if self.cloud:
            p = self.http.put(f"/api/v2/pages/{page_id}", {
                "id": page_id, "status": "current", "title": title,
                "body": {"representation": "storage", "value": storage},
                "version": {"number": version + 1, "message": message},
            })
        else:
            p = self.http.put(f"/rest/api/content/{page_id}", {
                "id": page_id, "type": "page", "title": title,
                "body": {"storage": {"value": storage, "representation": "storage"}},
                "version": {"number": version + 1, "message": message},
            })
        return {"id": str(p["id"]), "url": self._abs(p["_links"]["webui"])}

    def add_labels(self, page_id: str, labels: list[str]) -> None:
        if not labels:
            return
        path = f"/rest/api/content/{page_id}/label"
        self.http.post(path, [{"prefix": "global", "name": l.replace(" ", "-").lower()} for l in labels])

    # ------------------------------------------------------------------ high level
    def upsert_page(
        self, title: str, markdown: str, *, parent_id: str | None = None, labels: list[str] | None = None,
        message: str = "Updated by pmo",
    ) -> dict:
        storage = md_to_storage(markdown)
        parent = parent_id or self.default_parent
        existing = self.find_page(title)
        if existing:
            res = self.update_page(existing["id"], title, storage, existing["version"], message)
            res["action"] = "updated"
        else:
            res = self.create_page(title, storage, parent)
            res["action"] = "created"
        try:
            self.add_labels(res["id"], labels or [])
        except Exception:  # labels are best-effort
            pass
        return res
