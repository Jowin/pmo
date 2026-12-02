"""Exercise the real Jira Cloud / Confluence Cloud clients against an in-process mock server."""

import copy
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from pmo.config import DEFAULTS, Config
from pmo.confluence import ConfluenceClient
from pmo.jira import JiraClient


class Mock(BaseHTTPRequestHandler):
    calls: list = []
    pages: dict = {}

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else None

    def do_GET(self):
        Mock.calls.append(("GET", self.path, None, self.headers.get("Authorization")))
        p = self.path
        if p.startswith("/rest/api/3/myself"):
            return self._send(200, {"displayName": "Tester", "accountId": "1"})
        if p.startswith("/rest/api/3/status"):
            return self._send(200, [{"name": "In Progress", "statusCategory": {"key": "indeterminate"}}])
        if p == "/rest/api/3/issue/T-5/remotelink":
            return self._send(200, [{"globalId": "other"}, {"globalId": "pmo:T:s:FR-1"}])
        if p.startswith("/wiki/api/v2/spaces"):
            return self._send(200, {"results": [{"id": 99}]})
        if p.startswith("/wiki/api/v2/pages?"):
            res = [v for v in Mock.pages.values() if f"title={v['title'].replace(' ', '+')}" in p]
            return self._send(200, {"results": res})
        self._send(404, {"error": p})

    def do_POST(self):
        b = self._body()
        Mock.calls.append(("POST", self.path, b, self.headers.get("Authorization")))
        if self.path == "/rest/api/3/search/jql":
            if "issuesWithRemoteLinksByGlobalId" in b["jql"]:
                return self._send(200, {"issues": [_raw("T-5")], "isLast": True})
            if not b.get("nextPageToken"):
                return self._send(200, {"issues": [_raw("T-1")], "nextPageToken": "p2"})
            return self._send(200, {"issues": [_raw("T-2", done=True)], "isLast": True})
        if self.path == "/rest/api/3/issue":
            return self._send(201, {"key": "T-10"})
        if self.path.endswith("/comment") or self.path.endswith("/remotelink"):
            return self._send(201, {})
        if self.path == "/wiki/api/v2/pages":
            pid = str(len(Mock.pages) + 1)
            Mock.pages[pid] = {"id": pid, "title": b["title"], "version": {"number": 1}, "_links": {"webui": f"/p/{pid}"}}
            return self._send(200, Mock.pages[pid])
        if "/label" in self.path:
            return self._send(200, {})
        self._send(404, {})

    def do_PUT(self):
        b = self._body()
        Mock.calls.append(("PUT", self.path, b, self.headers.get("Authorization")))
        if self.path.startswith("/wiki/api/v2/pages/"):
            pid = self.path.rsplit("/", 1)[1]
            Mock.pages[pid]["version"] = b["version"]
            return self._send(200, Mock.pages[pid])
        self._send(204, {})


def _raw(key, done=False):
    return {"key": key, "fields": {
        "summary": "S", "issuetype": {"name": "Story"},
        "status": {"name": "Done" if done else "In Progress",
                   "statusCategory": {"key": "done" if done else "indeterminate"}},
        "assignee": {"displayName": "Ada"}, "created": "2030-01-01T10:00:00.000+0000",
        "updated": "2030-01-02T10:00:00.000+0000", "resolutiondate": "2030-01-05T10:00:00.000+0000" if done else None,
        "labels": ["pmo"], "parent": {"key": "T-0"}, "customfield_10016": 3,
        "description": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Hi"}]}]}},
        "changelog": {"histories": [{"created": "2030-01-02T10:00:00.000+0000",
                                     "items": [{"field": "status", "fromString": "To Do", "toString": "In Progress"}]}]}}


class AtlassianClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Mock)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.srv.server_port}"
        d = copy.deepcopy(DEFAULTS)
        d["project"]["key"] = "T"
        d["jira"]["base_url"] = base
        d["confluence"].update({"base_url": base + "/wiki", "space_key": "T"})
        os.environ.update({"JIRA_EMAIL": "a@b.c", "JIRA_API_TOKEN": "tok"})
        os.environ.pop("CONFLUENCE_API_TOKEN", None)
        cls.cfg = Config(data=d)
        for k in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY"):
            os.environ.pop(k, None)
        os.environ["no_proxy"] = "127.0.0.1"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        Mock.calls.clear()

    def test_jira_search_paginates_and_normalises(self):
        j = JiraClient(self.cfg)
        issues = j.search("project = T", changelog=True)
        self.assertEqual([i["key"] for i in issues], ["T-1", "T-2"])
        i = issues[0]
        self.assertEqual((i["category"], i["assignee"], i["points"], i["parent"]), ("inprogress", "Ada", 3.0, "T-0"))
        self.assertEqual(i["description"].strip(), "Hi")
        self.assertEqual(i["transitions"][0]["to"], "In Progress")
        first = Mock.calls[0]
        self.assertEqual(first[2]["expand"], "changelog")
        self.assertTrue(first[3].startswith("Basic "))

    def test_jira_create_uses_adf_and_parent(self):
        j = JiraClient(self.cfg)
        key = j.create_issue("Story", "Title", "Body **bold**", labels=["a b"], parent="T-0", points=5)
        self.assertEqual(key, "T-10")
        f = Mock.calls[-1][2]["fields"]
        self.assertEqual(f["parent"], {"key": "T-0"})
        self.assertEqual(f["description"]["type"], "doc")
        self.assertEqual(f["labels"], ["a-b"])
        self.assertEqual(f["customfield_10016"], 5)

    def test_identity_links_find_and_set(self):
        j = JiraClient(self.cfg)
        found = j.find_by_global_ids(["pmo:T:s:FR-1", "pmo:T:s:FR-2"])
        self.assertEqual(found, {"pmo:T:s:FR-1": "T-5"})
        jql = [c for c in Mock.calls if c[1] == "/rest/api/3/search/jql"][0][2]["jql"]
        self.assertEqual(jql, 'issue in issuesWithRemoteLinksByGlobalId("pmo:T:s:FR-1", "pmo:T:s:FR-2")')
        j.add_remote_link("T-5", "https://wiki/spec#fr-1", "Spec — FR-1", "pmo:T:s:FR-1", "specified by")
        body = Mock.calls[-1][2]
        self.assertEqual(body["globalId"], "pmo:T:s:FR-1")
        self.assertEqual(body["relationship"], "specified by")
        self.assertEqual(body["object"]["url"], "https://wiki/spec#fr-1")

    def test_confluence_upsert_creates_then_updates(self):
        c = ConfluenceClient(self.cfg)
        r1 = c.upsert_page("Status 1", "# Hi\n\n- a")
        self.assertEqual(r1["action"], "created")
        self.assertTrue(r1["url"].endswith("/wiki/p/1"))
        post = [x for x in Mock.calls if x[0] == "POST" and x[1] == "/wiki/api/v2/pages"][0][2]
        self.assertEqual(post["spaceId"], "99")
        self.assertEqual(post["body"]["representation"], "storage")
        r2 = c.upsert_page("Status 1", "# Hi again")
        self.assertEqual(r2["action"], "updated")
        put = [x for x in Mock.calls if x[0] == "PUT"][0][2]
        self.assertEqual(put["version"]["number"], 2)


if __name__ == "__main__":
    unittest.main()
