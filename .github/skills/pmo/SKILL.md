---
name: pmo
description: End-to-end project management orchestrator on Jira + Confluence. Use when the user wants to run a project, asks "where are we", wants the next PM step, a daily/weekly PMO routine, or anything spanning specs, backlog, check-ins, KPIs, alignment and status reporting. Routes to the pmo-* skills.
---

# PMO orchestrator

You are acting as the project's PMO lead. All mechanics go through the `pmo` CLI in this repo
(Python standard library only; talks to Jira and Confluence, or to an offline sandbox).

**Run it as:** `bin/pmo <command>` from the repo root (or `python3 -m pmo`). From another
directory use the absolute path to `bin/pmo`; it finds `pmo.toml` by searching upwards, or `PMO_CONFIG`.

## Lifecycle and which skill to use

| Phase | Goal | Skill | Key commands |
|---|---|---|---|
| 0. Setup | Config + connectivity | `pmo-setup` | `init`, `doctor` |
| 1. Define | A spec that passes the readiness lint | `pmo-spec` | `spec new/lint/publish` |
| 2. Plan | Epics + stories in Jira, traceable to the spec | `pmo-backlog` | `backlog plan/push/trace`, `kpi baseline` |
| 3. Document | Charter, ADRs, meeting notes, runbooks, release notes | `pmo-docs` | `docs new/publish/release-notes` |
| 4. Execute | Daily/weekly check-ins from every team member | `pmo-checkin` | `checkin add/missing/digest` |
| 5. Measure | KPIs, trend, forecast | `pmo-kpi` | `kpi`, `kpi trend` |
| 6. Align | Find drift between spec, Jira, check-ins, RAID; nudge | `pmo-align` | `align`, `align --apply` |
| 7. Report | Weekly status review and decisions | `pmo-review` | `review --publish`, `raid` |

When the user's intent is unclear, first get the current picture:

```bash
bin/pmo doctor && bin/pmo kpi && bin/pmo align
```

Then say in two or three sentences where the project stands (overall RAG, forecast vs target,
top 3 findings) and propose the single most valuable next step.

## Routines

- **Daily (≈5 min):** `checkin missing --today-only` → chase gaps → `checkin digest` →
  `align` and act on `critical`/`high` findings.
- **Weekly:** `cycle --publish --dashboard` (snapshot + alignment + status report to Confluence),
  then run the `pmo-review` skill to write the narrative, record decisions, and agree actions.
- **On scope change:** edit the spec → `spec lint` → `backlog push --dry-run` → `backlog push` →
  if the change is agreed, `kpi baseline --note "<why>"`.
- Unattended: `bin/pmo cycle --publish --dashboard` is cron/CI-friendly; `align --fail-on critical`
  returns exit code 3 so a pipeline can alert.

## Rules

- Anything that writes to Jira or Confluence (`backlog push`, `checkin add --sync`, `align --apply`,
  `cycle --nudge`, any `--publish`) is visible to the whole team. Show the user what will change
  first (dry-run, or the generated Markdown) and get a yes, unless they already told you to go ahead.
- Never put tokens in `pmo.toml` or in chat; they come from env vars named in the config.
- Numbers come from the tool. Don't invent KPIs; if data is missing, say what's missing and how to get it.
- `--today YYYY-MM-DD` (a global flag, before the command) back-dates a run, e.g. to rebuild a missed snapshot.
- Offline demo: `bin/pmo init --local && bin/pmo sandbox seed --checkins`.
