---
name: pmo-align
description: Check that the team is aligned and moving forward - cross-check the spec vs Jira (traceability), Jira vs check-ins (blockers, ownership), WIP and focus, stale or blocked work, schedule and scope drift, and RAID hygiene; then triage findings and optionally nudge owners via Jira comments. Use when the user asks if the team is aligned, what's slipping, what needs attention, or wants to chase owners.
---

# Alignment check

```bash
bin/pmo align                      # prioritised findings table
bin/pmo align --json               # machine-readable
bin/pmo align --fail-on high       # exit 3 if any high or critical finding (CI gate)
```

## What it checks

| Area | Finding |
|---|---|
| traceability | spec requirement with no Jira story; mapped story missing |
| hygiene/readiness | open items with no epic, no acceptance criteria, or no estimate |
| ownership | in progress with no assignee |
| focus/capacity | person over the WIP limit; team member with no open work |
| flow | no status change for `stale_days`; in progress ≥ `aging_wip_days` |
| blocker | blocked ≥ `blocked_days`; check-in blocker with no ticket |
| alignment | check-in says blocked but Jira doesn't; someone working on an issue assigned to someone else; planning work on a Done issue |
| team/cadence | confidence ≤ 2; missed check-ins |
| schedule/scope | P85 forecast after target; no throughput; scope growth beyond threshold |
| raid | risk/issue/action without an owner; overdue items |

## Triage (your job)

1. Group the findings by **owner** and by **theme**, not by row. Five stale tickets of one person is one conversation.
2. For `critical`/`high`: propose a concrete next step, with an owner and a date, and offer to log it as a RAID action.
3. Separate *data hygiene* (Jira doesn't reflect reality; a quick fix) from *delivery problems* (work actually stuck).
4. Recurring findings across weeks (compare with `bin/pmo kpi trend`) point to a process issue; raise it for the retro.

## Nudging (writes to Jira, via a draft)

```bash
bin/pmo align --apply          # drafts the comments + labels; posts nothing
bin/pmo drafts apply D<n>      # only after the user approves the draft
```

The draft has **one consolidated comment per affected issue** (at most every 3 days per issue) plus the
`pmo-attention` label. It covers only issue-level findings (readiness, ownership, flow, blocker, alignment).
Comments post under the user's Jira account and notify watchers, so show the user the exact comment text and the number of
issues, and let them drop issues by editing or deleting lines in the draft's `op-NN.md` files before applying. Turn comments off with
`align.comment_on_issues = false` (then it only labels).

For people-level findings (missed check-ins, low confidence, idle capacity), draft a short message for the user to send.
Don't nag individuals in Jira about those.
