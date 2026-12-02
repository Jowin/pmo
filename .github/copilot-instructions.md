# Copilot instructions for this repository

This repo is **pmo**: project-management skills plus a standalone CLI that runs a project on Jira + Confluence
(specs → Jira stories → check-ins → KPIs → alignment → status reports).

## Running the tool

- Use **agent mode** and the terminal. Run `bin/pmo <command>` from the repository root (or `python3 -m pmo`).
  Python 3.11+ standard library only; never `pip install` anything for it.
- Config: `pmo.toml` (template: `pmo.example.toml`). Credentials come only from env vars (`JIRA_EMAIL`, `JIRA_API_TOKEN`,
  optional `CONFLUENCE_*`). Never write tokens into files or chat.
- Offline demo with no network: `bin/pmo init --local && bin/pmo sandbox seed --checkins`.
- Check setup with `bin/pmo doctor`.

## Which playbook to follow

Detailed instructions are in `.github/skills/<name>/SKILL.md`. Read the matching one before acting:

| Request | Skill | Main commands |
|---|---|---|
| Overview, "where are we", routines | `pmo` | `kpi`, `align`, `cycle` |
| Connect Jira/Confluence, config | `pmo-setup` | `init`, `doctor` |
| Write or improve a spec/PRD | `pmo-spec` | `spec new/lint/publish` |
| Create Jira epics/stories from a spec | `pmo-backlog` | `backlog plan/push/trace` |
| Charter, ADR, meeting notes, retro, runbook, release notes | `pmo-docs` | `docs new/publish/release-notes` |
| Standup / status update, who's missing | `pmo-checkin` | `checkin add/missing/digest` |
| Progress, metrics, forecast | `pmo-kpi` | `kpi`, `kpi trend`, `kpi baseline` |
| Is the team aligned, what needs attention | `pmo-align` | `align`, `align --apply` |
| Weekly status report, RAID | `pmo-review` | `review --publish`, `raid ...` |
| Review / apply staged changes | `pmo` | `drafts list/show/apply/discard` |

Slash commands for each are in `.github/prompts/` (type `/pmo-review` etc. in Copilot Chat).

## Rules

- **Always show a draft before anything is written to Jira or Confluence.** Write commands (`backlog push`,
  `spec/docs/raid publish`, `checkin add --sync`, `align --apply`, any `--publish`, `cycle --nudge`) only create a
  draft `D<n>` and print it. Show the user the draft (summary + actual text or diffs), wait for an explicit yes for
  that draft, then run `bin/pmo drafts apply D<n>`. Never apply without approval, and never add `--force` on your own.
  If apply stops because something changed since drafting, re-run the command and show the new draft.
- Re-running a command supersedes its older pending draft, and drafts older than 3 days expire. Always apply the newest
  draft; don't `--force` an expired or superseded one.
- Report numbers from the tool output; never invent KPIs. If data is missing, say what is missing.
- Specs must keep the `#### FR-n: Title [Must] [3 pts]` heading format; never renumber existing FR ids.

## Changing this repo

- Keep the code standard-library-only. Tests: `python3 -m unittest discover -s tests -t .`
- Skills are edited in `.claude/skills/`; then run `bin/sync-copilot` to regenerate `.github/skills/` and `.github/prompts/`
  (a test fails if they are out of sync).
