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


if __name__ == "__main__":
    unittest.main()
