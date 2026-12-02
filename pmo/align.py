"""Alignment checks: is the team working on the right things, in the right way?

Cross-references spec ↔ Jira ↔ check-ins ↔ RAID and produces prioritised,
actionable findings. ``stage_nudges`` drafts one consolidated comment per
affected Jira issue (rate-limited) plus an attention label; nothing is posted
until the draft is applied.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .checkin import missing, summarize
from .config import Config
from .kpi import has_acceptance, is_blocked
from .spec import parse_spec
from .store import Store

SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _f(sev, cat, msg, action, key=None, owner=None) -> dict:
    return {"severity": sev, "category": cat, "message": msg, "action": action, "key": key, "owner": owner}


def check(cfg: Config, store: Store, issues: list[dict], checkins: list[dict], kpis: dict,
          today: date | None = None) -> list[dict]:
    today = today or date.today()
    k = cfg.kpi
    out: list[dict] = []
    epic_type = cfg.jira["issue_types"]["epic"].lower()
    items = [i for i in issues if i["type"].lower() != epic_type]
    by_key = {i["key"]: i for i in issues}
    open_items = [i for i in items if i["category"] != "done"]

    # 1. spec ↔ Jira traceability
    for slug, path in (store.get_meta("specs", {}) or {}).items():
        p = Path(path)
        if not p.is_absolute():
            p = cfg.root / p
        if not p.exists():
            out.append(_f("medium", "traceability", f"Spec file for '{slug}' not found at {path}",
                          "Restore the spec or re-register it with `pmo spec publish`"))
            continue
        spec = parse_spec(p.read_text())
        for r in spec.requirements:
            if r.priority == "Won't":
                continue
            m = store.get_mapping("jira", f"{slug}:{r.id}")
            if not m:
                out.append(_f("high", "traceability", f"{r.id} '{r.title}' in spec '{spec.title}' has no Jira story",
                              f"Run `pmo backlog push {path}`"))
            elif m["remote_id"] not in by_key and cfg.backend == "local":
                out.append(_f("medium", "traceability", f"{r.id} maps to {m['remote_id']} which is not in scope",
                              "Check the issue was not moved or deleted", m["remote_id"]))

    # 2-4. backlog hygiene
    no_epic = [i for i in open_items if not i["parent"]]
    if no_epic:
        out.append(_f("medium", "hygiene", f"{len(no_epic)} open item(s) not linked to an epic: "
                      + ", ".join(i["key"] for i in no_epic[:10]), "Link each to an epic so progress rolls up"))
    for i in open_items:
        if i["category"] == "todo" and not has_acceptance(i):
            out.append(_f("medium", "readiness", f"{i['key']} '{i['summary']}' has no acceptance criteria",
                          "Add testable acceptance criteria before it enters a sprint", i["key"], i["assignee"]))
        if i["category"] == "todo" and i["points"] is None and i["type"].lower() != cfg.jira["issue_types"]["bug"].lower():
            out.append(_f("low", "readiness", f"{i['key']} '{i['summary']}' is not estimated",
                          "Estimate in the next refinement session", i["key"], i["assignee"]))
        if i["category"] == "inprogress" and not i["assignee"]:
            out.append(_f("high", "ownership", f"{i['key']} '{i['summary']}' is in progress with no assignee",
                          "Assign an owner", i["key"]))

    # 5-6. load balance
    limit = k["wip_limit_per_person"]
    for person, n in kpis.get("wip_by_person", {}).items():
        if person != "Unassigned" and n > limit:
            out.append(_f("medium", "focus", f"{person} has {n} items in progress (limit {limit})",
                          "Finish or hand off work before starting more", owner=person))
    active = {(i["assignee"] or "").lower() for i in open_items if i["assignee"]}
    for person in cfg.team:
        if person.lower() not in active:
            out.append(_f("low", "capacity", f"{person} has no open Jira work assigned",
                          "Confirm what they are working on; pull the next ready story", owner=person))

    # 7-8. flow (blocked items are reported once, as blockers)
    blocked_keys = {b["key"] for b in kpis.get("blocked", [])}
    for s in kpis.get("stale", []):
        if s["key"] in blocked_keys:
            continue
        out.append(_f("medium", "flow", f"{s['key']} '{s['summary']}' has had no status change for {s['idle_days']} days",
                      "Ask for a status update or move it back to To Do", s["key"], s["assignee"]))
    for a in kpis.get("aging_wip", []):
        if a["key"] in blocked_keys:
            continue
        out.append(_f("medium", "flow", f"{a['key']} has been in progress {a['age_days']} days",
                      "Split the story or swarm on it", a["key"], a["assignee"]))
    for b in kpis.get("blocked", []):
        if (b["days"] or 0) >= k["blocked_days"]:
            out.append(_f("high", "blocker", f"{b['key']} '{b['summary']}' blocked for {b['days']} days",
                          "Escalate: name an owner for the unblock and a date", b["key"], b["assignee"]))

    # 9-13. check-ins vs Jira
    window = int(k["checkin_window_days"])
    recent = [c for c in checkins if c["day"] >= (today - timedelta(days=window * 2)).isoformat()]
    summ = summarize(recent)
    for b in summ["open_blockers"]:
        keys = b["issues"]
        if not keys:
            out.append(_f("medium", "blocker", f"{b['person']} reported a blocker with no ticket: "
                          f"'{b['text'][:100]}'", "Create a Jira issue or RAID item so it is tracked",
                          owner=b["person"]))
        for key in keys:
            i = by_key.get(key)
            if i and not is_blocked(i, cfg):
                out.append(_f("medium", "alignment", f"{b['person']} reported {key} as blocked but Jira shows "
                              f"'{i['status']}'", "Flag the issue or set it to Blocked so the board is truthful",
                              key, b["person"]))
    for person, c in summ["people"].items():
        for key in c["issues"]:
            i = by_key.get(key)
            if i and i["assignee"] and i["assignee"].lower() != person.lower() and i["category"] != "done":
                out.append(_f("medium", "alignment", f"{person} says they are working on {key} but it is assigned "
                              f"to {i['assignee']}", "Reassign or clarify who owns it", key, person))
            if i and i["category"] == "done" and key in (c.get("next") or ""):
                out.append(_f("low", "alignment", f"{person} plans work on {key} but it is already Done",
                              "Reopen it or create a follow-up ticket", key, person))
        if c.get("confidence") and c["confidence"] <= 2:
            out.append(_f("high", "team", f"{person} reported low confidence ({c['confidence']}/5)",
                          "1:1 to understand the risk; log it in RAID", owner=person))
    gaps = missing(cfg.team, recent, cfg.project.get("checkin_cadence", "daily"), today, window)
    for person, days in gaps.items():
        sev = "medium" if len(days) >= 3 else "low"
        out.append(_f(sev, "cadence", f"{person} missed {len(days)} check-in(s) in the last {window} working days",
                      "Remind them; check if they are blocked or overloaded", owner=person))

    # 14-15. plan health
    fc = kpis.get("forecast") or {}
    th = k["thresholds"]
    if fc.get("slip_days_p85") is not None and fc["slip_days_p85"] > th["slip_amber_days"]:
        sev = "critical" if fc["slip_days_p85"] >= th["slip_red_days"] else "high"
        out.append(_f(sev, "schedule", f"85% forecast completes {fc['p85_date']}, {fc['slip_days_p85']} days after "
                      f"target", "Cut scope (drop Could/Should), add capacity, or re-baseline the date with stakeholders"))
    if kpis.get("forecast") is None and kpis.get("todo_items", 0) + kpis.get("inprogress_items", 0) > 0:
        out.append(_f("high", "schedule", "No items completed recently — cannot forecast a finish date",
                      "Check the team is moving tickets to Done; break work into smaller stories"))
    sg = kpis.get("scope_growth_pct")
    if sg is not None and sg > th["scope_growth_amber_pct"]:
        out.append(_f("high" if sg >= th["scope_growth_red_pct"] else "medium", "scope",
                      f"Scope grew {sg:+.1f}% since baseline", "Review new items against the spec; trade off or re-baseline"))

    # 16. RAID hygiene
    for r in store.raid():
        if r["kind"] in ("risk", "issue", "action") and not r["owner"]:
            out.append(_f("medium", "raid", f"RAID #{r['id']} {r['kind']} '{r['title']}' has no owner",
                          "Assign an owner", owner=None))
        if r["due"] and r["due"] < today.isoformat():
            out.append(_f("high" if r["severity"] in ("high", "critical") else "medium", "raid",
                          f"RAID #{r['id']} {r['kind']} '{r['title']}' was due {r['due']}",
                          "Close it, or agree a new date", owner=r["owner"]))

    out.sort(key=lambda f: (SEV_ORDER[f["severity"]], f["category"], f["key"] or ""))
    return out


def findings_markdown(findings: list[dict], limit: int | None = None) -> str:
    if not findings:
        return "No alignment issues found. ✅"
    counts = defaultdict(int)
    for f in findings:
        counts[f["severity"]] += 1
    head = ", ".join(f"{counts[s]} {s}" for s in SEV_ORDER if counts[s])
    lines = [f"**{len(findings)} findings** ({head})", "", "| Sev | Area | Finding | Owner | Action |",
             "|---|---|---|---|---|"]
    for f in findings[:limit] if limit else findings:
        lines.append(f"| {f['severity']} | {f['category']} | {f['message'].replace('|', '/')} | {f['owner'] or '—'} "
                     f"| {f['action'].replace('|', '/')} |")
    if limit and len(findings) > limit:
        lines.append(f"\n_…and {len(findings) - limit} more (run `pmo align`)._")
    return "\n".join(lines)


NUDGE_CATEGORIES = {"readiness", "ownership", "flow", "blocker", "alignment"}


def stage_nudges(cfg: Config, store: Store, findings: list[dict], draft, today: date | None = None,
                 cooldown_days: int = 3) -> list[str]:
    """Stage one comment per issue (at most every ``cooldown_days``) plus the attention label into ``draft``."""
    today = today or date.today()
    per_issue: dict[str, list[dict]] = defaultdict(list)
    for f in findings:
        if f["key"] and f["category"] in NUDGE_CATEGORIES:
            per_issue[f["key"]].append(f)
    nudged = store.get_meta("nudged", {}) or {}
    label = cfg.align.get("attention_label", "pmo-attention")
    staged = []
    for key, fs in per_issue.items():
        last = nudged.get(key)
        if last and (today - date.fromisoformat(last)).days < cooldown_days:
            continue
        if cfg.align.get("comment_on_issues", True):
            body = "**PMO check — this issue needs attention**\n\n" + "\n".join(
                f"- {f['message']} → _{f['action']}_" for f in fs)
            draft.jira_comment(key, body)
        if label:
            draft.jira_label(key, label)
        staged.append(key)
    if staged:
        draft.local_nudged(staged, today.isoformat())
    return staged
