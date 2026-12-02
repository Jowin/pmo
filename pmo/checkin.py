"""Status check-ins: capture, parse, find who's missing, summarise, sync to Jira."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta

ISSUE_KEY = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d+\b")

_SECTION_ALIASES = {
    "done": ("done", "yesterday", "completed", "progress", "since last"),
    "next": ("next", "today", "plan", "planned", "doing"),
    "blockers": ("blockers", "blocked", "impediments", "risks", "help needed"),
    "confidence": ("confidence",),
    "person": ("person", "name", "who"),
}


def parse_checkin_text(text: str) -> dict:
    """Parse a free-form check-in.

    Accepts "Done: ...", "## Today", "Blockers -" style headings, one per
    section, with bullets or prose beneath. Unlabelled text counts as "done".
    """
    out: dict[str, list[str]] = defaultdict(list)
    current = "done"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        head, rest = None, ""
        hm = re.match(r"^#+\s*(.+?)\s*:?\s*$", line)
        im = re.match(r"^\**([A-Za-z][A-Za-z /]*?)\**\s*[:\-\u2013]\s*(.*)$", line)
        if hm:
            head = hm.group(1)
        elif im:
            head, rest = im.group(1), im.group(2).strip()
        label = None
        if head:
            h = head.strip("* ").lower()
            for key, aliases in _SECTION_ALIASES.items():
                if any(h == a or h.startswith(a + " ") for a in aliases):
                    label = key
                    break
        if label:
            current = label
            if rest:
                out[current].append(rest)
            continue
        out[current].append(re.sub(r"^[-*+]\s+", "", line))
    conf = None
    if out.get("confidence"):
        cm = re.search(r"([1-5])", " ".join(out["confidence"]))
        conf = int(cm.group(1)) if cm else None
    blockers = [b for b in out.get("blockers", []) if b.lower() not in ("none", "n/a", "no", "-", "nothing")]
    return {
        "person": " ".join(out.get("person", [])).strip() or None,
        "done": "\n".join(out.get("done", [])),
        "next": "\n".join(out.get("next", [])),
        "blockers": "\n".join(blockers),
        "confidence": conf,
    }


def build_checkin(person: str, day: str, done: str = "", next_: str = "", blockers: str = "",
                  confidence: int | None = None, source: str = "cli") -> dict:
    if blockers.strip().lower() in ("none", "n/a", "no", "-", "nothing"):
        blockers = ""
    if confidence is not None and not 1 <= confidence <= 5:
        raise ValueError("confidence must be 1-5")
    issues = sorted(set(ISSUE_KEY.findall(" ".join([done, next_, blockers]))))
    return {"person": person.strip(), "day": day, "done": done.strip(), "next": next_.strip(),
            "blockers": blockers.strip(), "confidence": confidence, "issues": issues, "source": source}


def working_days(end: date, n: int) -> list[date]:
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def expected_days(cadence: str, end: date, window_days: int) -> list[date]:
    if cadence == "weekly":
        weeks = max(1, window_days // 5)
        return [end - timedelta(weeks=w) for w in range(weeks)][::-1]
    return working_days(end, window_days)


def missing(team: list[str], checkins: list[dict], cadence: str, end: date, window_days: int) -> dict[str, list[str]]:
    """Who missed which expected check-in in the window (weekly cadence = any check-in that week)."""
    by_person: dict[str, set[str]] = defaultdict(set)
    for c in checkins:
        by_person[c["person"].lower()].add(c["day"])
    gaps: dict[str, list[str]] = {}
    for p in team:
        have = by_person.get(p.lower(), set())
        if cadence == "weekly":
            miss = []
            for d in expected_days(cadence, end, window_days):
                wk_start = d - timedelta(days=6)
                if not any(wk_start.isoformat() <= h <= d.isoformat() for h in have):
                    miss.append(f"week ending {d.isoformat()}")
        else:
            miss = [d.isoformat() for d in expected_days(cadence, end, window_days) if d.isoformat() not in have]
        if miss:
            gaps[p] = miss
    return gaps


def compliance(team: list[str], checkins: list[dict], cadence: str, end: date, window_days: int) -> float | None:
    if not team:
        return None
    exp = len(expected_days(cadence, end, window_days)) * len(team)
    gaps = missing(team, checkins, cadence, end, window_days)
    miss = sum(len(v) for v in gaps.values())
    return round(100 * (exp - miss) / exp, 1) if exp else None


def summarize(checkins: list[dict]) -> dict:
    """Per-person latest status, open blockers, confidence trend."""
    people: dict[str, dict] = {}
    blockers = []
    conf_by_day: dict[str, list[int]] = defaultdict(list)
    for c in checkins:
        people[c["person"]] = c  # latest wins (input is chronological)
        if c.get("confidence"):
            conf_by_day[c["day"]].append(c["confidence"])
    for p, c in people.items():
        if c.get("blockers"):
            blockers.append({"person": p, "day": c["day"], "text": c["blockers"],
                             "issues": ISSUE_KEY.findall(c["blockers"])})
    trend = [{"day": d, "avg": round(sum(v) / len(v), 2)} for d, v in sorted(conf_by_day.items())]
    latest_conf = [c["confidence"] for c in people.values() if c.get("confidence")]
    return {
        "people": people,
        "open_blockers": blockers,
        "confidence_trend": trend,
        "avg_confidence": round(sum(latest_conf) / len(latest_conf), 2) if latest_conf else None,
        "low_confidence": [p for p, c in people.items() if c.get("confidence") and c["confidence"] <= 2],
    }


def digest_markdown(summary: dict, gaps: dict[str, list[str]], since: str, until: str) -> str:
    lines = [f"## Check-in digest {since} → {until}", ""]
    if summary["avg_confidence"] is not None:
        lines.append(f"**Team confidence (latest):** {summary['avg_confidence']}/5")
        lines.append("")
    lines += ["| Person | Last check-in | Done | Next | Blockers | Confidence |", "|---|---|---|---|---|---|"]
    for p, c in sorted(summary["people"].items()):
        def cell(s):
            return (s or "—").replace("\n", "; ").replace("|", "/")[:160]
        lines.append(f"| {p} | {c['day']} | {cell(c['done'])} | {cell(c['next'])} | {cell(c['blockers'])} | "
                     f"{c['confidence'] or '—'} |")
    lines.append("")
    if summary["open_blockers"]:
        lines.append("### Open blockers")
        lines += [f"- **{b['person']}** ({b['day']}): {b['text'].replace(chr(10), '; ')}" for b in summary["open_blockers"]]
        lines.append("")
    if gaps:
        lines.append("### Missing check-ins")
        lines += [f"- {p}: {', '.join(d)}" for p, d in sorted(gaps.items())]
        lines.append("")
    return "\n".join(lines)


def jira_comment(c: dict) -> str:
    parts = [f"**Status check-in from {c['person']} ({c['day']})**"]
    if c.get("done"):
        parts += ["", "*Done:* " + c["done"].replace("\n", "; ")]
    if c.get("next"):
        parts += ["", "*Next:* " + c["next"].replace("\n", "; ")]
    if c.get("blockers"):
        parts += ["", "**Blockers:** " + c["blockers"].replace("\n", "; ")]
    if c.get("confidence"):
        parts += ["", f"*Confidence:* {c['confidence']}/5"]
    return "\n".join(parts)
