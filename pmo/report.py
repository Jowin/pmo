"""Status reports, RAID log pages and executive summaries (Markdown)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .align import findings_markdown
from .checkin import digest_markdown, missing, summarize
from .config import Config
from .kpi import kpi_table, sparkline

RAG_WORD = {"GREEN": "on track", "AMBER": "at risk", "RED": "off track", "GREY": "no data"}


def epic_progress(cfg: Config, issues: list[dict]) -> list[dict]:
    epic_type = cfg.jira["issue_types"]["epic"].lower()
    epics = {i["key"]: i for i in issues if i["type"].lower() == epic_type}
    acc: dict[str, dict] = defaultdict(lambda: {"total": 0, "done": 0, "pts": 0.0, "done_pts": 0.0, "blocked": 0})
    for i in issues:
        if i["type"].lower() == epic_type:
            continue
        e = acc[i["parent"] or "—"]
        e["total"] += 1
        e["pts"] += i["points"] or 0
        if i["category"] == "done":
            e["done"] += 1
            e["done_pts"] += i["points"] or 0
    out = []
    for key, v in acc.items():
        name = epics[key]["summary"] if key in epics else "No epic"
        pct = 100 * (v["done_pts"] / v["pts"] if v["pts"] else v["done"] / v["total"] if v["total"] else 0)
        out.append({"key": key, "name": name, **v, "pct": round(pct, 1)})
    return sorted(out, key=lambda e: e["name"])


def executive_summary(m: dict, findings: list[dict], prev: dict | None) -> list[str]:
    s = []
    s.append(f"Overall status is **{m['overall']}** ({RAG_WORD[m['overall']]}): {m['pct_complete']:.0f}% complete "
             f"by {m['progress_basis']} ({m['done_items']}/{m['total_items']} items).")
    if m.get("elapsed_pct"):
        sv = m["schedule_variance_pct"]
        s.append(f"{m['elapsed_pct']:.0f}% of the timeline has elapsed, so delivery is "
                 f"{'ahead of' if sv >= 0 else 'behind'} plan by {abs(sv):.0f} percentage points.")
    fc = m.get("forecast")
    if fc and "slip_days_p85" in fc:
        if fc["slip_days_p85"] <= 0:
            s.append(f"At current throughput we are 85% likely to finish by {fc['p85_date']}, "
                     f"{-fc['slip_days_p85']} days before the target.")
        else:
            s.append(f"At current throughput the 85% forecast is {fc['p85_date']} — **{fc['slip_days_p85']} days "
                     f"late** (50% forecast {fc['p50_date']}).")
    elif fc:
        s.append(f"Forecast completion: 50% by {fc['p50_date']}, 85% by {fc['p85_date']}.")
    else:
        s.append("No completed work in the measurement window, so no completion forecast is possible.")
    if prev:
        d = m["pct_complete"] - prev.get("pct_complete", 0)
        s.append(f"Since {prev['day']}: {d:+.1f} pp progress, throughput {prev.get('throughput_avg', 0):.1f} → "
                 f"{m['throughput_avg']:.1f} items/week.")
    crit = [f for f in findings if f["severity"] in ("critical", "high")]
    if m["blocked"]:
        s.append(f"{len(m['blocked'])} item(s) blocked; {len(crit)} high-priority alignment finding(s).")
    elif crit:
        s.append(f"{len(crit)} high-priority alignment finding(s) need action this week.")
    return s


def recommended_actions(findings: list[dict], limit: int = 8) -> list[str]:
    seen, out = set(), []
    for f in findings:
        if f["severity"] not in ("critical", "high", "medium"):
            continue
        sig = (f["category"], f["action"])
        if sig in seen and not f["key"]:
            continue
        seen.add(sig)
        tgt = f" ({f['key']})" if f["key"] else ""
        own = f" — owner: {f['owner']}" if f["owner"] else ""
        out.append(f"[{f['severity'].upper()}] {f['action']}{tgt}{own}")
        if len(out) >= limit:
            break
    return out


def raid_markdown(rows: list[dict]) -> str:
    if not rows:
        return "_No open RAID items._"
    lines = ["| # | Type | Title | Severity | Owner | Due | Status |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['id']} | {r['kind']} | {r['title'].replace('|', '/')} | {r['severity']} | "
                     f"{r['owner'] or '—'} | {r['due'] or '—'} | {r['status']} |")
    return "\n".join(lines)


def status_report(cfg: Config, m: dict, prev: dict | None, issues: list[dict], findings: list[dict],
                  checkins: list[dict], raid_open: list[dict], decisions: list[dict], today: date) -> str:
    p = cfg.project
    out = [f"# {p['name']} — status report {today.isoformat()}", "", f"[[{m['overall']}:Overall {m['overall']}]]", ""]
    out += ["| Dimension | Status |", "|---|---|"]
    out += [f"| {k.capitalize()} | [[{v}]] |" for k, v in m["rag"].items()]
    out += ["", "## Executive summary", ""]
    out += [f"- {s}" for s in executive_summary(m, findings, prev)]

    out += ["", "## KPIs", "", kpi_table(m, prev), ""]
    out.append(f"Throughput, last {len(m['throughput_weekly'])} weeks: `{sparkline(m['throughput_weekly'])}` "
               f"({', '.join(str(x) for x in m['throughput_weekly'])})")
    if m.get("sprint_velocity"):
        out += ["", "| Sprint | Committed | Completed | Say/do |", "|---|---|---|---|"]
        out += [f"| {s['sprint']} | {s['committed_points']:g} | {s['completed_points']:g} | "
                f"{s['say_do_pct'] if s['say_do_pct'] is not None else '—'}% |" for s in m["sprint_velocity"]]

    fc = m.get("forecast")
    out += ["", "## Forecast", ""]
    if fc:
        out += [f"- Remaining items: {fc['remaining_items']}",
                f"- 50% confidence: {fc['p50_date']} ({fc['p50_weeks']} weeks)",
                f"- 85% confidence: {fc['p85_date']} ({fc['p85_weeks']} weeks)"]
        if p.get("target_date"):
            out.append(f"- Target: {p['target_date']} ({fc.get('days_to_target', '?')} days away)")
        out.append("- _Monte Carlo simulation over recent weekly throughput._")
    else:
        out.append("- Not enough completed work to forecast.")

    if m.get("milestones"):
        out += ["", "## Milestones", "", "| Milestone | Date | Days left |", "|---|---|---|"]
        out += [f"| {x['name']} | {x['date']} | {x['days_left']} |" for x in m["milestones"]]

    eps = epic_progress(cfg, issues)
    if eps:
        out += ["", "## Progress by epic", "", "| Epic | Done / total | Points | % |", "|---|---|---|---|"]
        out += [f"| {e['key']} {e['name']} | {e['done']}/{e['total']} | {e['done_pts']:g}/{e['pts']:g} | "
                f"{e['pct']:.0f}% |" for e in eps]

    out += ["", "## Blockers", ""]
    if m["blocked"]:
        out += [f"- **{b['key']}** {b['summary']} — {b['days']} days, owner {b['assignee'] or 'unassigned'}"
                for b in m["blocked"]]
    summ = summarize([c for c in checkins if c["day"] >= (today - timedelta(days=14)).isoformat()])
    out += [f"- (check-in) **{b['person']}**: {b['text'].replace(chr(10), '; ')}" for b in summ["open_blockers"]]
    if not m["blocked"] and not summ["open_blockers"]:
        out.append("- None reported.")

    out += ["", "## Risks, issues & dependencies", "", raid_markdown([r for r in raid_open if r["kind"] != "decision"])]
    if decisions:
        out += ["", "## Recent decisions", ""]
        out += [f"- {d['created'][:10]}: **{d['title']}** {('— ' + d['detail']) if d['detail'] else ''}"
                for d in decisions]

    out += ["", "## Recommended actions", ""]
    acts = recommended_actions(findings)
    out += [f"{n}. {a}" for n, a in enumerate(acts, 1)] or ["- No actions required."]

    out += ["", "## Alignment findings", "", findings_markdown(findings, limit=15)]
    window = int(cfg.kpi["checkin_window_days"])
    recent = [c for c in checkins if c["day"] >= (today - timedelta(days=window * 2)).isoformat()]
    gaps = missing(cfg.team, recent, p.get("checkin_cadence", "daily"), today, window)
    out += ["", digest_markdown(summarize(recent), gaps, (today - timedelta(days=window * 2)).isoformat(),
                                today.isoformat())]
    out.append("\n_Generated by pmo. Numbers come from Jira and team check-ins; see the KPI definitions in the README._")
    return "\n".join(out)
