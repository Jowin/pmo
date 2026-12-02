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

## 3. Draft, show, apply

```bash
bin/pmo backlog push specs/<slug>.md          # creates draft D<n>; writes nothing to Jira
bin/pmo drafts show D<n>                      # full preview: each new issue's description, update diffs
bin/pmo drafts apply D<n>                     # only after the user approves this draft
```

Pushing again supersedes the previous pending draft for that spec, so after any spec edit, show the new draft.

Show the user the draft. Give the summary table, then the full text of a representative story, and **every update diff**
(updates overwrite text people may have refined in Jira). Wait for an explicit yes. If they want wording changes,
change the spec and re-push (and discard the old draft), so the spec stays the source of truth. What the push stages:
- one Epic per `### Epic:` heading, and one Story per `#### FR-n` (`[Won't]` items are skipped)
- the story description holds the user story, acceptance criteria as a checklist, and a link to the spec
- labels: `pmo`, `spec-<slug>`, `moscow-<priority>` (for filtering only; nothing depends on them); points go in the
  story-points field; priority follows `jira.priority_map`
- a **spec link** on every issue (Jira "Web links": “Spec … — FR-n …”), pointing at the spec page. It carries a fixed id,
  `pmo:<PROJECT>:<spec-slug>:FR-n` (epics `…:epic:<name>`), which is how pmo recognises its issues
- a mapping is stored locally (on apply), so re-running stages only changed issues
- **no duplicates even without that local record** (new laptop, teammate's machine, CI): before drafting a create, pmo
  searches Jira for the spec link's id (`issue in issuesWithRemoteLinksByGlobalId(...)`) and drafts a "link to existing issue"
  instead. It searches again at apply time, just before each create. People can edit labels freely, but **don't delete the
  spec link**. If a draft shows links, apply it, then push again to see any content differences.
- updates replace summary, description and points, and keep labels people added. The preview shows current → proposed.
  If the issue was edited in Jira after the draft was made, apply refuses; re-push for a fresh draft

## 4. After the push

```bash
bin/pmo spec publish specs/<slug>.md     # draft: annotate the spec page with the Jira keys (show, then apply)
bin/pmo backlog trace                    # requirement → key → status → assignee
bin/pmo kpi baseline --note "Backlog for <spec> agreed"   # only when this is the agreed plan
```

## Refinement sessions

Use `bin/pmo align` and filter to the `readiness` findings (missing acceptance criteria or estimate,
no epic). For each one, either fix it in the spec and re-push, or, for tickets created outside the spec,
draft the missing acceptance criteria for the user to paste into Jira.
