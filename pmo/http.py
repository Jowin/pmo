"""Tiny JSON-over-HTTP client built on urllib (no third-party packages)."""

from __future__ import annotations

import base64
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class HttpError(Exception):
    def __init__(self, status: int, method: str, url: str, body: str):
        self.status = status
        self.method = method
        self.url = url
        self.body = body
        super().__init__(f"{method} {url} -> HTTP {status}: {body[:500]}")


class HttpClient:
    def __init__(
        self,
        base_url: str,
        *,
        auth: str = "basic",
        email: str = "",
        token: str = "",
        verify_tls: bool = True,
        timeout: float = 30.0,
        max_retries: int = 4,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.headers = {"Accept": "application/json", "User-Agent": "pmo-toolkit/0.1"}
        if token:
            if auth == "bearer":
                self.headers["Authorization"] = f"Bearer {token}"
            else:
                raw = f"{email}:{token}".encode()
                self.headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        self._ctx = ssl.create_default_context()
        if not verify_tls:
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE

    def url(self, path: str, params: dict | None = None) -> str:
        u = path if path.startswith("http") else f"{self.base_url}{path}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            u += ("&" if "?" in u else "?") + urllib.parse.urlencode(clean, doseq=True)
        return u

    def request(self, method: str, path: str, *, params: dict | None = None, body: Any = None) -> Any:
        url = self.url(path, params)
        data = None
        headers = dict(self.headers)
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if method in ("POST", "PUT", "DELETE"):
            headers["X-Atlassian-Token"] = "no-check"
        attempt = 0
        while True:
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                    raw = resp.read().decode("utf-8") if resp.status != 204 else ""
                    return json.loads(raw) if raw.strip() else None
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")
                if e.code in (429, 502, 503, 504) and attempt < self.max_retries:
                    retry_after = e.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else 2**attempt
                    time.sleep(min(delay, 30))
                    attempt += 1
                    continue
                raise HttpError(e.code, method, url, text) from None
            except urllib.error.URLError as e:
                if attempt < self.max_retries:
                    time.sleep(2**attempt)
                    attempt += 1
                    continue
                raise HttpError(0, method, url, str(e.reason)) from None

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params or None)

    def post(self, path: str, body: Any = None, params: dict | None = None) -> Any:
        return self.request("POST", path, params=params, body=body)

    def put(self, path: str, body: Any = None, params: dict | None = None) -> Any:
        return self.request("PUT", path, params=params, body=body)
