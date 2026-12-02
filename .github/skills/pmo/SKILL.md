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
| Any write | Review and apply staged changes | (this skill) | `drafts list/show/apply/discard` |

When the user's intent is unclear, first get the current picture:

```bash
bin/pmo doctor && bin/pmo kpi && bin/pmo align
```

Then say in two or three sentences where the project stands (overall RAG, forecast vs target,
top 3 findings) and propose the single most valuable next step.

## Routines

- **Daily (≈5 min):** `checkin missing --today-only` → chase gaps → `checkin digest` →
  `align` and act on `critical`/`high` findings.
- **Weekly:** `cycle --publish --dashboard` (snapshot + alignment + a draft of the Confluence status pages),
  then run the `pmo-review` skill to write the narrative, record decisions, agree actions, and get the draft approved.
- **Start of every session:** `drafts list`. Mention any pending drafts (e.g. from cron) and offer to review them.
- **On scope change:** edit the spec → `spec lint` → `backlog push` (draft) → show → `drafts apply` →
  if the change is agreed, `kpi baseline --note "<why>"`.
- Unattended: `bin/pmo cycle --publish --dashboard --nudge` is cron/CI-friendly. It prepares a draft for a person
  to review and apply. `align --fail-on critical` returns exit code 3 so a pipeline can alert.

## Drafts: every Jira/Confluence write is shown first

No command writes to Jira or Confluence directly. `backlog push`, `spec publish`, `docs publish`,
`checkin add --sync`, `checkin digest --publish`, `align --apply`, `review --publish`, `raid publish`,
`docs release-notes --publish` and `cycle --publish/--nudge` only create a **draft** (`D<n>`) and print it.
Always follow these steps:

1. Run the command. It prints the draft: every issue it would create, a current → proposed diff for each update,
   every comment, and every page's content (or a diff against the version pmo last published).
2. **Show the draft to the user**, summarised: what will be created, changed or posted, and where. Quote the actual
   text for anything that goes in front of people (comments, page summaries). For long drafts, give the summary plus
   the path of the `preview.md` file. `bin/pmo drafts show D<n>` re-prints it.
3. If they want changes, either edit the source (spec, Markdown) and re-run the command
   (then `bin/pmo drafts discard D<old>`), or edit `.pmo/drafts/D<n>-*/op-NN.md` directly and re-show.
4. Only after an explicit yes for **that** draft: `bin/pmo drafts apply D<n>`. Approval of one draft never covers another.
5. If apply stops (exit code 4) because the issue or page changed since the draft was made, re-run the command
   to get a fresh draft and show it again. Use `--force` only when the user explicitly says to overwrite. The same applies to
   pages pmo did not publish, which always need `--force`.

`bin/pmo drafts list` shows pending drafts. Unattended runs (`cycle` from cron) only prepare drafts; a person applies them.

Drafts go stale on purpose:
- Re-running a command **supersedes** the older pending draft for the same thing (same spec backlog, status report,
  nudges, or page). A superseded draft can't be applied, so always apply the newest one.
- Drafts older than `drafts.max_age_days` (default 3) are **expired**: re-run the command rather than forcing an old draft.
- `bin/pmo drafts purge` deletes old applied, discarded and superseded draft folders.

## Rules

- Never run `drafts apply` without the user's explicit approval of that draft in this conversation, even if they
  said "go ahead" earlier for something else. Never add `--force` on your own.
- Never put tokens in `pmo.toml` or in chat; they come from env vars named in the config.
- Numbers come from the tool. Don't invent KPIs; if data is missing, say what's missing and how to get it.
- `--today YYYY-MM-DD` (a global flag, before the command) back-dates a run, e.g. to rebuild a missed snapshot.
- Offline demo: `bin/pmo init --local && bin/pmo sandbox seed --checkins`.
