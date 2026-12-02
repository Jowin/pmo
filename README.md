# pmo — end-to-end project management on Jira + Confluence

A set of **Claude Code skills** plus a **standalone CLI** that run a project from idea to delivery:

1. Guide a spec from interview to an implementation-ready score
2. Generate Jira epics and stories from it, idempotently and traceably
3. Write and publish Confluence docs: specs, charter, ADRs, meeting notes, retros, runbooks, release notes, status reports, RAID log
4. Take daily or weekly status check-ins, and sync them to Jira
5. Measure KPIs continuously, with a Monte Carlo forecast and RAG status
6. Check alignment between spec ↔ Jira ↔ check-ins ↔ RAID, and nudge owners
7. Run the weekly progress review and publish it

**Standalone:** Python 3.11+ standard library only. Nothing to `pip install`. The only external systems are the Jira and
Confluence REST APIs (Cloud, or Server/Data Center). A built-in **offline sandbox** backend runs everything with no network.

## Quick start (offline demo, 1 minute)

```bash
mkdir demo && cd demo
../bin/pmo init --local --name Phoenix --key PHX
../bin/pmo sandbox seed --checkins           # realistic mid-flight project
../bin/pmo spec new --brief ../examples/brief.toml --out specs/invites.md
../bin/pmo spec lint specs/invites.md
../bin/pmo backlog push specs/invites.md      # creates draft D1 and shows it; nothing written yet
../bin/pmo drafts apply D1                    # writes it
../bin/pmo checkin add --person Grace --done "PHX-24 API" --blockers "PHX-24 waiting on Platform" --confidence 2
../bin/pmo kpi
../bin/pmo align
../bin/pmo review --publish                   # draft D2
../bin/pmo drafts apply D2                    # "Confluence" pages land in .pmo/pages/*.html
```

## Connect to real Jira + Confluence

```bash
bin/pmo init --name "My Project" --key PROJ   # then edit pmo.toml (see pmo.example.toml)
export JIRA_EMAIL=you@company.com JIRA_API_TOKEN=...   # Confluence reuses these unless CONFLUENCE_* are set
bin/pmo doctor
```

Data Center: set `deployment = "server"`, `auth = "bearer"`, and the Epic Link / Epic Name field ids. See the `pmo-setup` skill.

## Using the skills

Open this repository in Claude Code and ask in plain language, e.g. *"set up pmo for project PHX"*,
*"help me write a spec for team invites"*, *"create the Jira stories"*, *"here's my standup: …"*,
*"are we on track?"*, *"is the team aligned?"*, *"do the weekly status report"*.

| Skill | Purpose |
|---|---|
| `pmo` | Orchestrator: lifecycle map, daily/weekly routines, routing |
| `pmo-setup` | Config, credentials, field mapping, `doctor` |
| `pmo-spec` | Interview → brief → spec → lint loop → publish |
| `pmo-backlog` | Spec → Jira epics/stories (draft, apply, trace, baseline) |
| `pmo-docs` | Charter, ADR, meeting notes, retro, runbook, release notes → Confluence |
| `pmo-checkin` | Take check-ins, sync to Jira, chase gaps, digest |
| `pmo-kpi` | KPI definitions, interpretation, trend, forecast |
| `pmo-align` | Cross-system alignment checks, triage, Jira nudges |
| `pmo-review` | Weekly status report, RAID, decisions, publish |

### GitHub Copilot

The same skills work in GitHub Copilot Chat (VS Code **agent mode**, Copilot CLI, Copilot coding agent):

- `.github/copilot-instructions.md`: always-on instructions that point Copilot to the CLI and the right playbook (works in every Copilot version).
- `.github/skills/pmo*/SKILL.md`: copies of the skills in Agent Skills format (in VS Code you may need a recent version with `chat.useAgentSkills` on).
- `.github/prompts/pmo*.prompt.md`: slash commands. Type `/pmo-review`, `/pmo-checkin`, `/pmo-spec`, … in Copilot Chat.

Ask/Edit modes and Copilot Chat on github.com can't run terminal commands, so they can't drive the CLI.
Skills are edited in `.claude/skills/`; run `bin/sync-copilot` afterwards to regenerate the Copilot copies.

To use the skills from another repository, copy `.claude/skills/pmo*` into that repo's `.claude/skills/`
(or `~/.claude/skills/`) and replace `bin/pmo` with the absolute path to this checkout's `bin/pmo`.

## CLI reference

```
pmo init | doctor
pmo spec new|lint|parse|publish
pmo backlog plan|push|trace
pmo checkin add|list|missing|digest
pmo kpi [--snapshot|--json] | kpi baseline | kpi trend
pmo align [--apply] [--fail-on LEVEL]
pmo review [--publish] [--dashboard] [--out FILE]
pmo cycle [--publish] [--dashboard] [--nudge]          # cron/CI routine
pmo raid add|list|update|publish
pmo docs new|publish|release-notes
pmo drafts list|show|apply|discard|purge                # the only way anything is written
pmo sandbox seed|move                                   # offline backend only
```

Global flags: `--config PATH`, `--today YYYY-MM-DD` (back-date a run). Run `bin/pmo <cmd> --help` for details.

### Automating

```cron
# Weekdays 08:30: snapshot KPIs, run alignment, and prepare a draft (status page + nudges) for review
30 8 * * 1-5  cd /path/to/project && /path/to/pmo/bin/pmo cycle --publish --dashboard --nudge
```

Then `pmo drafts list`, `pmo drafts show D<n>`, `pmo drafts apply D<n>`.

`pmo align --fail-on critical` exits 3, so it can gate a CI job.

## How it works

- **Drafts first, always.** No command writes to Jira or Confluence directly. Write commands stage a draft in
  `.pmo/drafts/D<n>-*/` and print it. The draft lists each new issue with its full description, gives a
  current → proposed diff for each update, the text of every comment, and page content (or a diff against what pmo
  last published). The `op-NN.md` files can be edited before applying. `pmo drafts apply` refuses to apply if the
  issue or page changed after the draft was made, or if it would replace a Confluence page pmo didn't create, unless you
  pass `--force`. It is resumable: completed steps are not repeated.
- **Drafts expire and supersede.** Re-running a command retires the older pending draft for the same report, page,
  spec backlog or nudges. Drafts older than `drafts.max_age_days` (default 3) need `--force`. `pmo drafts purge` cleans up.
- **No duplicate issues.** Every issue pmo creates gets a web link back to its spec requirement with a fixed id
  (`pmo:<PROJECT>:<spec-slug>:FR-n`). If the local state is missing (another machine, a fresh CI container),
  `backlog push` finds those issues with the JQL function `issuesWithRemoteLinksByGlobalId` and drafts a link
  instead of a create. Every create also re-checks Jira at apply time. This doesn't depend on labels, so people can change
  them freely. Don't delete the spec link.

- **State** lives in `.pmo/pmo.db` (SQLite): check-ins, KPI snapshots, the RAID log, the scope baseline, and spec→Jira / doc→Confluence mappings
  (this is what makes `backlog push` and `publish` idempotent).
- **Jira**: Cloud uses `/rest/api/3` (`search/jql` with token pagination, ADF descriptions); Server/DC uses `/rest/api/2`
  (wiki markup). The Agile API supplies sprint velocity when `board_id` is set.
- **Confluence**: Cloud uses API v2 pages (+ v1 labels); Server/DC uses `/rest/api/content`. Markdown is converted to storage
  format (tables, task lists, code macros, status lozenges).
- **Spec format**: `#### FR-n: Title [Must] [3 pts]`, followed by the user story and `**Acceptance criteria**` bullets, under
  `### Epic: Name`. Milestones and metrics are tables. `pmo spec new` emits exactly this format.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```
