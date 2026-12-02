"""Confluence document templates and generators (charter, ADR, meeting notes, retro, runbook, release notes)."""

from __future__ import annotations

from datetime import date

from .config import Config
from .kpi import parse_ts

TEMPLATES = {
    "charter": """# {title}

| Field | Value |
|---|---|
| Sponsor | TODO |
| Project lead | TODO |
| Start date | {start} |
| Target date | {target} |
| Jira project | {key} |

## Purpose
TODO: why this project exists and the outcome it must deliver.

## Objectives and key results
| Objective | Key result | Baseline | Target |
|---|---|---|---|
| TODO | TODO | TODO | TODO |

## Scope
### In scope
- TODO
### Out of scope
- TODO

## Team and roles (RACI)
| Person | Role | Responsible for |
|---|---|---|
{team_rows}

## Ways of working
- Check-ins: {cadence}, captured with `pmo checkin`
- Status report: weekly, published to Confluence by `pmo review --publish`
- Definition of ready: user story, testable acceptance criteria, estimate, linked epic
- Definition of done: code reviewed, tests passing, acceptance criteria verified, docs updated

## Milestones
| Milestone | Date | Exit criteria |
|---|---|---|
| TODO | YYYY-MM-DD | TODO |

## Risks and assumptions
- TODO

## Communication plan
| Audience | What | When | Channel |
|---|---|---|---|
| Sponsor | Status report | Weekly | Confluence |
| Team | Check-in digest | {cadence} | Confluence |
""",
    "adr": """# ADR: {title}

| Field | Value |
|---|---|
| Status | Proposed |
| Date | {today} |
| Deciders | TODO |

## Context
TODO: the forces at play and the problem that needs a decision.

## Options considered
1. **Option A** — pros / cons
2. **Option B** — pros / cons

## Decision
TODO: the option chosen and why.

## Consequences
- TODO: what becomes easier, what becomes harder, follow-up work (with Jira keys).
""",
    "meeting": """# {title} — {today}

**Attendees:** TODO

## Agenda
1. TODO

## Notes
- TODO

## Decisions
- TODO (log each with `pmo raid add decision "..."`)

## Action items
- [ ] TODO — owner — due YYYY-MM-DD
""",
    "retro": """# Retrospective: {title} — {today}

## What went well
- TODO

## What didn't go well
- TODO

## Data
- Throughput, cycle time and say/do from `pmo kpi`

## Actions
- [ ] TODO — owner — due YYYY-MM-DD (track with `pmo raid add action ...`)
""",
    "runbook": """# Runbook: {title}

## Service overview
TODO

## Dashboards and alerts
- TODO

## Common procedures
### TODO procedure
1. TODO

## Escalation
| Level | Who | How |
|---|---|---|
| 1 | TODO | TODO |

## Rollback
TODO
""",
}


def render_template(kind: str, cfg: Config, title: str) -> str:
    if kind not in TEMPLATES:
        raise ValueError(f"unknown template {kind!r}; choose from {sorted(TEMPLATES)}")
    p = cfg.project
    team_rows = "\n".join(f"| {t} | TODO | TODO |" for t in cfg.team) or "| TODO | TODO | TODO |"
    return TEMPLATES[kind].format(title=title, today=date.today().isoformat(), start=p.get("start_date") or "TODO",
                                  target=p.get("target_date") or "TODO", key=p.get("key"), team_rows=team_rows,
                                  cadence=p.get("checkin_cadence", "daily"))


def release_notes(cfg: Config, issues: list[dict], since: str, until: str | None = None, title: str = "") -> str:
    until = until or date.today().isoformat()
    epic_type = cfg.jira["issue_types"]["epic"].lower()
    bug_type = cfg.jira["issue_types"]["bug"].lower()
    epics = {i["key"]: i["summary"] for i in issues if i["type"].lower() == epic_type}
    shipped = []
    for i in issues:
        r = parse_ts(i["resolved"])
        if i["category"] == "done" and i["type"].lower() != epic_type and r and since <= r.date().isoformat() <= until:
            shipped.append(i)
    out = [f"# {title or cfg.project['name'] + ' release notes'} ({since} → {until})", ""]
    if not shipped:
        return "\n".join(out + ["_Nothing completed in this period._"])
    features = [i for i in shipped if i["type"].lower() != bug_type]
    fixes = [i for i in shipped if i["type"].lower() == bug_type]
    by_epic: dict[str, list[dict]] = {}
    for i in features:
        by_epic.setdefault(epics.get(i["parent"], "Other"), []).append(i)
    out += ["## New and improved", ""]
    for e, its in sorted(by_epic.items()):
        out.append(f"### {e}")
        out += [f"- {i['summary']} ([{i['key']}]({i['url']}))" for i in its]
        out.append("")
    if fixes:
        out += ["## Fixes", ""] + [f"- {i['summary']} ([{i['key']}]({i['url']}))" for i in fixes]
    return "\n".join(out)
