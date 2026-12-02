"""Nothing reaches Jira/Confluence without a reviewed draft; apply is safe against drift."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from pmo.cli import main
from pmo.config import load_config
from pmo.sandbox import LocalConfluence, _STATES

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = main(list(args))
    return rc, buf.getvalue()


def sandbox():
    return json.loads(Path(".pmo/sandbox.json").read_text())


def patch_sandbox(fn):
    _STATES.clear()  # drop the in-process cache so the CLI re-reads the file
    p = Path(".pmo/sandbox.json")
    d = json.loads(p.read_text())
    fn(d)
    p.write_text(json.dumps(d))


class DraftSafety(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        os.environ.pop("PMO_CONFIG", None)
        _STATES.clear()
        run("init", "--local", "--key", "DEM")
        run("sandbox", "seed")
        run("spec", "new", "--brief", str(ROOT / "examples" / "brief.toml"), "--out", "spec.md")

    def tearDown(self):
        _STATES.clear()
        os.chdir(self.old)
        self.tmp.cleanup()

    def test_every_write_command_only_drafts(self):
        before = Path(".pmo/sandbox.json").read_text()
        Path("doc.md").write_text("# Doc\n\nhello")
        for cmd in (["spec", "publish", "spec.md"], ["backlog", "push", "spec.md"], ["docs", "publish", "doc.md"],
                    ["checkin", "add", "--person", "Ada", "--done", "DEM-2", "--sync"],
                    ["checkin", "digest", "--publish"], ["align", "--apply"], ["review", "--publish", "--quiet"],
                    ["raid", "publish"], ["docs", "release-notes", "--publish"], ["cycle", "--publish", "--nudge"]):
            rc, outp = run(*cmd)
            self.assertEqual(rc, 0, (cmd, outp))
            self.assertIn("nothing written yet", outp, cmd)
        self.assertEqual(Path(".pmo/sandbox.json").read_text(), before)
        self.assertFalse(Path(".pmo/pages").exists())

    def test_edited_draft_body_is_what_gets_written(self):
        run("backlog", "push", "spec.md")
        d = next(Path(".pmo/drafts").glob("D1-*"))
        body = (d / "op-03.md").read_text().replace("within 60 seconds", "within 5 seconds")
        (d / "op-03.md").write_text(body)
        self.assertEqual(run("drafts", "apply", "D1")[0], 0)
        story = next(i for i in sandbox()["issues"].values() if i["summary"] == "Invite by email")
        self.assertIn("within 5 seconds", story["description"])

    def test_update_refused_if_issue_changed_since_draft_and_keeps_human_labels(self):
        run("backlog", "push", "spec.md")
        run("drafts", "apply", "D1")
        Path("spec.md").write_text(Path("spec.md").read_text().replace("within 60 seconds", "within 30 seconds"))
        run("backlog", "push", "spec.md")  # D2: update
        key = next(k for k, i in sandbox()["issues"].items() if i["summary"] == "Invite by email")

        def edit(d):
            d["issues"][key]["updated"] = "2099-01-01T00:00:00+00:00"
            d["issues"][key]["labels"].append("team-web")
        patch_sandbox(edit)
        rc, outp = run("drafts", "apply", "D2")
        self.assertEqual(rc, 4)
        self.assertIn("changed in Jira since this draft", outp)
        self.assertNotIn("30 seconds", sandbox()["issues"][key]["description"])
        run("drafts", "discard", "D2")
        run("backlog", "push", "spec.md")  # D3: fresh draft
        self.assertEqual(run("drafts", "apply", "D3")[0], 0)
        issue = sandbox()["issues"][key]
        self.assertIn("30 seconds", issue["description"])
        self.assertIn("team-web", issue["labels"])

    def test_foreign_confluence_page_needs_force_and_version_drift_is_caught(self):
        LocalConfluence(load_config()).create_page("Handbook", "<p>written by a human</p>", None)
        Path("hb.md").write_text("# Handbook\n\nnew")
        rc, outp = run("docs", "publish", "hb.md")
        self.assertIn("not published by pmo", outp)
        rc, outp = run("drafts", "apply", "D1")
        self.assertEqual(rc, 4)
        self.assertIn("--force", outp)
        self.assertEqual(run("drafts", "apply", "D1", "--force")[0], 0)
        # Now pmo owns it: the next draft shows a diff, and a human edit in between blocks the apply.
        Path("hb.md").write_text("# Handbook\n\nnewer")
        rc, outp = run("docs", "publish", "hb.md")
        self.assertIn("+newer", outp)
        self.assertNotIn("not published by pmo", outp)
        patch_sandbox(lambda d: d["pages"]["1"].update(version=d["pages"]["1"]["version"] + 1))
        rc, outp = run("drafts", "apply", "D2")
        self.assertEqual(rc, 4)
        self.assertIn("was edited since this draft", outp)

    def test_discarded_draft_cannot_be_applied(self):
        run("spec", "publish", "spec.md")
        run("drafts", "discard", "D1")
        rc, outp = run("drafts", "apply", "D1")
        self.assertEqual(rc, 4)
        self.assertFalse(Path(".pmo/pages").exists())


    def test_new_draft_supersedes_older_pending_one(self):
        run("review", "--publish", "--quiet")                 # D1 report
        run("align", "--apply")                               # D2 nudges
        rc, outp = run("cycle", "--publish", "--nudge")       # D3 replaces both
        self.assertIn("Replaces older pending draft(s) D1, D2", outp)
        rc, outp = run("drafts", "apply", "D1")
        self.assertEqual(rc, 4)
        self.assertIn("superseded by D3", outp)
        self.assertEqual(run("drafts", "apply", "D3")[0], 0)

    def test_draft_with_nothing_left_to_do_retires_older_one(self):
        run("backlog", "push", "spec.md")      # D1
        run("backlog", "push", "spec.md")      # D2 supersedes D1
        self.assertEqual(run("drafts", "apply", "D2")[0], 0)
        Path("spec.md").write_text(Path("spec.md").read_text().replace("within 60 seconds", "within 30 seconds"))
        run("backlog", "push", "spec.md")      # D3 update
        Path("spec.md").write_text(Path("spec.md").read_text().replace("within 30 seconds", "within 60 seconds"))
        rc, outp = run("backlog", "push", "spec.md")  # reverted: nothing to do, D3 must not stay applicable
        self.assertIn("Retired older pending draft(s) D3", outp)
        self.assertEqual(run("drafts", "apply", "D3")[0], 4)

    def test_expired_draft_needs_force(self):
        run("raid", "publish")
        d = next(Path(".pmo/drafts").glob("D1-*")) / "draft.json"
        data = json.loads(d.read_text())
        data["created"] = "2000-01-01T00:00:00+00:00"
        d.write_text(json.dumps(data))
        self.assertIn("expired", run("drafts", "list")[1])
        rc, outp = run("drafts", "apply", "D1")
        self.assertEqual(rc, 4)
        self.assertIn("days old", outp)
        self.assertEqual(run("drafts", "apply", "D1", "--force")[0], 0)

    def test_issues_carry_identity_links_not_identity_labels(self):
        run("backlog", "push", "spec.md")
        run("drafts", "apply", "D1")
        s = sandbox()
        story = next(i for i in s["issues"].values() if i["summary"] == "Invite by email")
        self.assertFalse([l for l in story["labels"] if l.startswith(("req-", "pmo-epic-"))])
        links = s["links"][story["key"]]
        self.assertEqual([l["globalId"] for l in links], ["pmo:DEM:self-serve-team-invitations:FR-1"])

    def test_lost_local_state_links_existing_issues_instead_of_duplicating(self):
        run("backlog", "push", "spec.md")
        run("drafts", "apply", "D1")
        n_issues = len(sandbox()["issues"])
        # Someone strips every label: identity must not depend on labels.
        patch_sandbox(lambda d: [i.update(labels=[]) for i in d["issues"].values()])
        import sqlite3
        db = sqlite3.connect(".pmo/pmo.db")
        db.execute("DELETE FROM mappings WHERE kind = 'jira'")  # e.g. a new laptop or CI container
        db.execute("DELETE FROM meta")  # including the draft counter
        db.commit()
        db.close()
        rc, outp = run("backlog", "push", "spec.md")
        self.assertIn("0 to create", outp)
        self.assertIn("Link to existing Jira issue", outp)
        self.assertEqual(run("drafts", "apply", "D2")[0], 0)
        self.assertEqual(len(sandbox()["issues"]), n_issues)
        rc, outp = run("backlog", "trace")
        self.assertNotIn("(not in scope)", outp)

    def test_create_links_if_issue_appeared_after_drafting(self):
        run("backlog", "push", "spec.md")                       # D1 drafted on "this machine"
        draft = next(Path(".pmo/drafts").glob("D1-*")) / "draft.json"
        snapshot = draft.read_text()
        run("drafts", "apply", "D1")                            # "another machine" creates the issues
        n_issues = len(sandbox()["issues"])
        import sqlite3
        db = sqlite3.connect(".pmo/pmo.db")
        db.execute("DELETE FROM mappings WHERE kind = 'jira'")
        db.commit()
        db.close()
        draft.write_text(snapshot)                               # the stale, still-pending draft
        rc, outp = run("drafts", "apply", "D1")
        self.assertEqual(rc, 0, outp)
        self.assertIn("already existed in Jira", outp)
        self.assertEqual(len(sandbox()["issues"]), n_issues)


    def test_retry_after_identity_link_failure_does_not_create_twice(self):
        from pmo.drafts import apply, load_draft
        from pmo.sandbox import LocalJira
        from pmo.store import Store

        run("backlog", "push", "spec.md")
        cfg = load_config()
        jira = LocalJira(cfg)
        store = Store(cfg.state_dir)
        real = jira.add_remote_link
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 3:  # fails right after the first story is created
                raise RuntimeError("network blip")
            return real(*a, **k)

        jira.add_remote_link = flaky
        d = load_draft(cfg.state_dir, "D1")
        self.assertFalse(apply(d, jira=jira, conf=None, store=store, state_dir=cfg.state_dir, log=lambda *_: None))
        n = len(jira.issues)
        self.assertTrue(apply(load_draft(cfg.state_dir, "D1"), jira=jira, conf=None, store=store,
                              state_dir=cfg.state_dir, log=lambda *_: None))
        self.assertEqual(len(jira.issues), n + 3)  # the 3 remaining stories; the failed one was not re-created
        self.assertEqual(len(jira.state.data["links"]), 6)
        store.close()


if __name__ == "__main__":
    unittest.main()
