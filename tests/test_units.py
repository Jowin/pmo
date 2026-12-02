import unittest
from datetime import date, datetime, timedelta, timezone

from pmo.checkin import build_checkin, missing, parse_checkin_text
from pmo.config import DEFAULTS, Config
from pmo.kpi import compute, monte_carlo, percentile
from pmo.markup import md_to_adf, md_to_storage, md_to_wiki
from pmo.spec import lint_spec, parse_spec, render_spec

import copy


def cfg(**project):
    d = copy.deepcopy(DEFAULTS)
    d["project"].update({"key": "T", "team": ["Ada", "Bo"], **project})
    return Config(data=d)


def iso(dt):
    return dt.isoformat()


class MarkupTest(unittest.TestCase):
    MD = "# Title\n\nSome **bold** and `code` [link](https://x.y)\n\n- a\n  - nested\n- [x] done\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n```py\nprint(1)\n```"

    def test_adf(self):
        doc = md_to_adf(self.MD)
        types = [n["type"] for n in doc["content"]]
        self.assertEqual(types, ["heading", "paragraph", "bulletList", "table", "codeBlock"])
        para = doc["content"][1]["content"]
        self.assertIn({"type": "strong"}, para[1]["marks"])
        nested = doc["content"][2]["content"][0]["content"]
        self.assertEqual(nested[1]["type"], "bulletList")

    def test_storage_and_wiki(self):
        st = md_to_storage(self.MD + "\n\n[[RED:Late]]")
        self.assertIn("<strong>bold</strong>", st)
        self.assertIn('<a href="https://x.y">link</a>', st)
        self.assertIn("<table>", st)
        self.assertIn('ac:name="status"', st)
        self.assertIn("CDATA[print(1)]", st)
        wiki = md_to_wiki(self.MD)
        self.assertIn("h1. Title", wiki)
        self.assertIn("*bold*", wiki)
        self.assertIn("** nested", wiki)
        self.assertIn("||A||B||", wiki)


class SpecTest(unittest.TestCase):
    BRIEF = {"title": "Feature X", "problem": "p", "summary": "s", "goals": ["g"], "non_goals": ["n"],
             "metrics": [{"name": "m", "baseline": "1", "target": "5", "source": "x"}],
             "milestones": [{"name": "Beta", "date": "2030-01-01", "exit": "e"}], "risks": ["r"], "nfrs": ["n"],
             "epics": [{"name": "E1", "requirements": [
                 {"title": "Do A", "priority": "Must", "points": 3, "story": "As a user, I want A so that B.",
                  "acceptance": ["Given x, when y, then z"]},
                 {"title": "Do B", "priority": "Won't", "points": 1, "story": "As a user, I want B so that C.",
                  "acceptance": ["Given a, when b, then c"]}]}]}

    def test_roundtrip(self):
        spec = parse_spec(render_spec(self.BRIEF))
        self.assertEqual(spec.title, "Feature X")
        self.assertEqual([r.id for r in spec.requirements], ["FR-1", "FR-2"])
        r = spec.requirements[0]
        self.assertEqual((r.epic, r.priority, r.points), ("E1", "Must", 3.0))
        self.assertEqual(r.acceptance, ["Given x, when y, then z"])
        self.assertEqual(spec.requirements[1].priority, "Won't")
        self.assertEqual(spec.milestones[0]["date"], "2030-01-01")
        res = lint_spec(spec)
        self.assertTrue(res["ready"], res["findings"])

    def test_lint_catches_problems(self):
        md = "# S\n\n## Functional requirements\n### Epic: E\n#### FR-1: Thing\nIt should be fast and intuitive.\n" \
             "**Acceptance criteria**\n- The page is fast\n#### FR-2: Other\nNo AC here\n"
        res = lint_spec(parse_spec(md))
        msgs = " ".join(f["message"] for f in res["findings"])
        self.assertFalse(res["ready"])
        self.assertIn("No acceptance criteria", msgs)
        self.assertIn("Untestable wording", msgs)
        self.assertIn("Missing section: success metrics", msgs)


class CheckinTest(unittest.TestCase):
    def test_parse(self):
        c = parse_checkin_text("Person: Ada\nYesterday:\n- did PROJ-1\n## Today\nPROJ-2\nBlockers: none\nConfidence: 4")
        self.assertEqual(c["person"], "Ada")
        self.assertEqual(c["done"], "did PROJ-1")
        self.assertEqual(c["next"], "PROJ-2")
        self.assertEqual(c["blockers"], "")
        self.assertEqual(c["confidence"], 4)
        self.assertEqual(build_checkin("Ada", "2030-01-01", "PROJ-1", "PROJ-2")["issues"], ["PROJ-1", "PROJ-2"])

    def test_missing(self):
        end = date(2030, 1, 4)  # Friday
        rows = [{"person": "Ada", "day": d} for d in ["2029-12-31", "2030-01-01", "2030-01-02", "2030-01-03", "2030-01-04"]]
        rows.append({"person": "Bo", "day": "2030-01-04"})
        gaps = missing(["Ada", "Bo"], rows, "daily", end, 5)
        self.assertNotIn("Ada", gaps)
        self.assertEqual(len(gaps["Bo"]), 4)
        self.assertEqual(missing(["Bo"], rows, "weekly", end, 5), {})


class KpiTest(unittest.TestCase):
    def test_percentile_and_mc(self):
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2.5)
        self.assertIsNone(monte_carlo(5, [0, 0], 100, 1))
        mc = monte_carlo(10, [2, 2, 2], 100, 1)
        self.assertEqual(mc["p50_weeks"], 5)

    def test_compute(self):
        today = date(2030, 3, 1)
        now = datetime(2030, 3, 1, 12, tzinfo=timezone.utc)

        def issue(key, cat, status, days_ago_created, done_days_ago=None, pts=2, assignee="Ada", desc="Acceptance criteria: x"):
            tr = [{"at": iso(now - timedelta(days=days_ago_created - 1)), "from": "To Do", "to": "In Progress"}] if cat != "todo" else []
            res = iso(now - timedelta(days=done_days_ago)) if done_days_ago is not None else None
            if res:
                tr.append({"at": res, "from": "In Progress", "to": "Done"})
            return {"key": key, "summary": key, "type": "Story", "status": status, "category": cat,
                    "assignee": assignee if cat != "todo" else None, "created": iso(now - timedelta(days=days_ago_created)),
                    "updated": iso(now - timedelta(days=1)), "resolved": res, "points": pts, "labels": [],
                    "parent": "T-0", "priority": None, "description": desc, "flagged": False, "transitions": tr}

        issues = [issue("T-1", "done", "Done", 20, 10), issue("T-2", "done", "Done", 15, 3),
                  issue("T-3", "inprogress", "Blocked", 8), issue("T-4", "todo", "To Do", 5, desc=""),
                  {**issue("T-0", "todo", "To Do", 30), "type": "Epic"}]
        c = cfg(start_date="2030-01-01", target_date="2030-04-01")
        m = compute(c, issues, [], today=today, status_cats={"in progress": "inprogress", "done": "done"},
                    baseline={"total_items": 3, "total_points": 6})
        self.assertEqual(m["total_items"], 4)
        self.assertEqual(m["pct_complete"], 50.0)
        self.assertEqual([b["key"] for b in m["blocked"]], ["T-3"])
        self.assertEqual(m["scope_growth_pct"], 33.3)
        self.assertEqual(m["readiness_pct"], 50.0)
        self.assertIsNotNone(m["forecast"])
        self.assertEqual(m["rag"]["scope"], "RED")
        self.assertEqual(m["overall"], "RED")


if __name__ == "__main__":
    unittest.main()
