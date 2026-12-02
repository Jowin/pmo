---
name: pmo-backlog
description: Generate Jira epics and user stories from a spec, idempotently, with acceptance criteria, estimates, labels and traceability back to the spec. Use when the user wants Jira stories/tickets/backlog created or updated from a spec or PRD, to refine a backlog, or to check requirement-to-ticket traceability.
---

# Backlog generation (spec → Jira)

## 1. Gate on readiness

```bash
bin/pmo spec lint specs/<slug>.md
```

`backlog push` refuses specs that aren't ready (pass `--force` only if the user explicitly accepts the gaps).

## 2. Preview and refine

```bash
bin/pmo backlog plan specs/<slug>.md
```

Review the plan against INVEST (Independent, Negotiable, Valuable, Estimable, Small, Testable):
- Stories above 8 points, or with more than 6 acceptance criteria: propose a split, by workflow step,
  business rule, data variation, or happy path vs. edge cases.
- Technical-only stories: reframe them around the user outcome, or keep them as enabler stories with a stated reason.
- Missing NFR coverage: add explicit stories, or acceptance criteria, for performance, security and accessibility.

Make all changes **in the spec** (it is the source of truth), not in Jira.

## 3. Dry run, confirm, push

```bash
bin/pmo backlog push specs/<slug>.md --dry-run
bin/pmo backlog push specs/<slug>.md
```

Show the dry-run table to the user and get a yes before the real push. What a push does:
- one Epic per `### Epic:` heading, and one Story per `#### FR-n` (`[Won't]` items are skipped)
- the story description holds the user story, acceptance criteria as a checklist, and a link to the spec
- labels: `pmo`, `spec-<slug>`, `req-fr-n`, `moscow-<priority>`; points go in the story-points field;
  priority follows `jira.priority_map`
- a mapping is stored locally, so re-running updates only changed issues and never duplicates them.
  Jira edits made by hand to generated fields are overwritten on the next push when the spec content changed

## 4. After the push

```bash
bin/pmo spec publish specs/<slug>.md     # annotate the spec page with the Jira keys
bin/pmo backlog trace                    # requirement → key → status → assignee
bin/pmo kpi baseline --note "Backlog for <spec> agreed"   # only when this is the agreed plan
```

## Refinement sessions

Use `bin/pmo align` and filter to the `readiness` findings (missing acceptance criteria or estimate,
no epic). For each one, either fix it in the spec and re-push, or, for tickets created outside the spec,
draft the missing acceptance criteria for the user to paste into Jira.
