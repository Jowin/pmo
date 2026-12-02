---
name: pmo-review
description: Run the periodic progress review - compute KPIs, alignment findings, blockers, RAID and check-in digest into a status report, write the executive narrative, capture decisions and actions, and publish to Confluence. Use for weekly status reports, steering-committee updates, sprint reviews, "how is the project going", or maintaining the RAID log.
---

# Progress review and status reporting

## 1. Generate

```bash
bin/pmo review --quiet --out .pmo/reports/draft.md   # also snapshots KPIs for trends
```

Read the draft. It contains: overall and per-dimension RAG, an auto-generated executive summary, the KPI table with deltas,
the forecast, milestones, progress by epic, blockers, RAID, recommended actions, alignment findings, and the check-in digest.

## 2. Add judgement (the part the tool can't do)

Rewrite the **Executive summary** into at most 5 bullets for the audience (team vs. sponsor):
1. Status in one line, and *why* (the driver, not just the colour).
2. What was delivered since the last report (epics/stories that moved to Done).
3. Top risk or blocker, its impact in days or scope, and the ask (who needs to do what by when).
4. The forecast vs target, and what you're doing about any gap.
5. Decisions needed from the reader, if any.

Sanity-check the RAG against reality. If you believe it's wrong (e.g. there is no throughput history yet), say so
explicitly in the summary rather than changing numbers.

## 3. Capture outcomes in RAID

```bash
bin/pmo raid add risk "<risk>" --owner <name> --severity high --due YYYY-MM-DD --detail "impact / mitigation"
bin/pmo raid add decision "<decision>" --detail "<context, who decided>"
bin/pmo raid add action "<action>" --owner <name> --due YYYY-MM-DD
bin/pmo raid add dependency "<dependency>" --owner <name>
bin/pmo raid update <id> --status closed|mitigated|accepted
bin/pmo raid list [--all]
```

Every risk, issue and action needs an owner and a date; alignment flags the ones that don't, or that are overdue.

## 4. Publish (draft → show → apply)

```bash
bin/pmo docs publish .pmo/reports/draft.md --title "<Project> status report YYYY-MM-DD"   # draft
# or, if no edits were made to the generated report:
bin/pmo review --publish --dashboard      # draft: dated report page + standing "PMO dashboard" page
bin/pmo raid publish                      # draft
bin/pmo drafts apply D<n>                 # after the user approves each draft
```

For pages pmo has published before, the draft shows a diff against the last published version, so point the user
at what changed since last week.

## 5. Close the loop

List the recommended actions with their owners, and offer to run `pmo-align` nudges (Jira comments) for the issue-level
ones. Next week's review compares against this snapshot automatically.

For a scheduled weekly run (e.g. cron or CI): `bin/pmo cycle --publish --dashboard [--nudge]`. It only prepares a draft;
review it with `bin/pmo drafts list` / `show`, then apply.
