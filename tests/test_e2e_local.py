"""End-to-end run of the CLI against the offline sandbox backend."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from pmo.cli import main

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        rc = main(list(args))
    return rc, buf.getvalue()


class EndToEnd(unittest.TestCase):
    def setUp(self):
        self.old = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)
        os.environ.pop("PMO_CONFIG", None)

    def tearDown(self):
        os.chdir(self.old)
        self.tmp.cleanup()

    def test_full_lifecycle(self):
        self.assertEqual(run("init", "--local", "--name", "Demo", "--key", "DEM")[0], 0)
        self.assertEqual(run("doctor")[0], 0)
        self.assertEqual(run("sandbox", "seed", "--checkins")[0], 0)
        rc, outp = run("spec", "new", "--brief", str(ROOT / "examples" / "brief.toml"), "--out", "spec.md")
        self.assertEqual(rc, 0)
        rc, outp = run("spec", "lint", "spec.md", "--strict")
        self.assertEqual(rc, 0, outp)
        self.assertEqual(run("spec", "publish", "spec.md")[0], 0)
        self.assertEqual(run("drafts", "apply", "D1")[0], 0)
        rc, outp = run("backlog", "push", "spec.md", "--brief")
        self.assertIn("6 to create", outp)
        self.assertEqual(json.loads(Path(".pmo/sandbox.json").read_text())["seq"], 21)  # nothing written yet
        self.assertEqual(run("drafts", "apply", "D2")[0], 0)
        rc, outp = run("backlog", "push", "spec.md")
        self.assertIn("0 to create, 0 to update", outp)
        self.assertIn("No changes to draft", outp)
        rc, outp = run("checkin", "add", "--person", "Ada", "--done", "DEM-1", "--blockers", "stuck on DEM-24",
                       "--confidence", "2", "--sync")
        self.assertEqual(rc, 0)
        self.assertIn("Comment on Jira issue: DEM-24", outp)
        rc, outp = run("kpi", "--json", "--snapshot")
        m = json.loads(outp[outp.index("{"):])
        self.assertGreater(m["total_items"], 20)
        self.assertIn(m["overall"], ("GREEN", "AMBER", "RED"))
        rc, outp = run("align", "--json")
        findings = json.loads(outp)
        cats = {f["category"] for f in findings}
        self.assertIn("alignment", cats)  # check-in blocker not reflected in Jira
        self.assertIn("team", cats)  # low confidence
        self.assertEqual(run("align", "--apply")[0], 0)
        rc, outp = run("review", "--publish", "--quiet")
        self.assertIn("Create Confluence page", outp)
        self.assertTrue(list(Path(".pmo/reports").glob("status-*.md")))
        self.assertEqual(run("raid", "add", "risk", "Vendor late", "--owner", "Ada")[0], 0)
        self.assertEqual(run("raid", "publish")[0], 0)
        self.assertEqual(run("cycle", "--nudge")[0], 0)
        self.assertEqual(run("kpi", "trend")[0], 0)
        rc, outp = run("drafts", "list")
        pending = [l.split()[0] for l in outp.splitlines() if l.startswith("D")]
        self.assertEqual(len(pending), 4)  # the `align --apply` nudge draft was superseded by `cycle --nudge`
        self.assertIn("superseded", run("drafts", "list", "--all")[1])
        for d in pending:
            self.assertEqual(run("drafts", "apply", d)[0], 0, d)
        self.assertIn("No pending drafts", run("drafts", "list")[1])
        self.assertTrue(list(Path(".pmo/pages").glob("*.html")))


if __name__ == "__main__":
    unittest.main()
