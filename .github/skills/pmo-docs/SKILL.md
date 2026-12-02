---
name: pmo-docs
description: Create and publish project documentation to Confluence - project charter, ADRs (architecture decision records), meeting notes, retrospectives, runbooks, release notes from completed Jira work, and any Markdown page. Use when the user asks for a Confluence page, project doc, charter, ADR, meeting notes, retro, runbook or release notes.
---

# Project documentation (Confluence)

Templates live in the CLI. You fill them with real content. Every page is Markdown on disk
(reviewable, diffable). Publishing creates a **draft** (`D<n>`) that shows the full page, or the diff against the
version pmo last published. Nothing reaches Confluence until `bin/pmo drafts apply D<n>`, after the user approves.
If a page with that title exists but pmo didn't create it, the draft warns that it would be replaced; apply then needs
`--force`, which you use only if the user explicitly confirms.

| Doc | Create | Notes |
|---|---|---|
| Project charter | `bin/pmo docs new charter --title "<Project> charter"` | Prefills dates, team, cadence from `pmo.toml` |
| ADR | `bin/pmo docs new adr --title "<decision>"` | Also log it: `bin/pmo raid add decision "<decision>" --detail "<link>"` |
| Meeting notes | `bin/pmo docs new meeting --title "<meeting>"` | Turn each action into `raid add action ... --owner --due` |
| Retrospective | `bin/pmo docs new retro --title "Sprint N"` | Paste the `bin/pmo kpi` table into the Data section |
| Runbook | `bin/pmo docs new runbook --title "<service>"` | |
| Release notes | `bin/pmo docs release-notes --since YYYY-MM-DD [--publish]` | Generated from Jira items resolved in the window, grouped by epic |
| Spec | use the `pmo-spec` skill | `bin/pmo spec publish` |
| Status report / RAID log | use the `pmo-review` skill | `bin/pmo review --publish`, `bin/pmo raid publish` |

Publish any Markdown file:

```bash
bin/pmo docs publish docs/<file>.md [--title "..."] [--label team-x]
```

## Writing guidance

- Fill **every** TODO, or delete the section. Don't publish placeholders.
- Meeting notes and transcripts: extract the decisions, actions (owner + date) and open questions; summarise the
  discussion in at most 5 bullets. Record decisions and actions in RAID so they show up in status reports and
  alignment checks.
- ADRs: state the context neutrally, at least 2 real options with trade-offs, the decision, and the consequences
  (including follow-up Jira tickets).
- Supported Markdown: headings, lists (nested and `- [ ]` task lists, which become Confluence tasks), tables,
  code fences, links, bold/italic/code, `[[GREEN]]`/`[[AMBER]]`/`[[RED]]` status lozenges.
- Always show the user the draft (content or diff) and get a yes before `drafts apply`.
