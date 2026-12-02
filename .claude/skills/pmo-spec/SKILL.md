---
name: pmo-spec
description: Guide the user from an idea to an implementation-ready spec/PRD - interview, draft a brief, generate the spec, lint it to a readiness score, iterate, and publish it to Confluence. Use when the user wants to write, review, improve or publish a spec, PRD, requirements or feature definition.
---

# Spec authoring

Goal: a spec that scores **≥ 80 with zero errors** on `bin/pmo spec lint`. Only then does it go to Jira.

## 1. Interview (one short round, then draft)

Ask only for what's missing. Cluster the questions; don't ask them one at a time:

1. **Problem & evidence**: who hurts, how often, which data shows it?
2. **Outcome**: what changes for the user? Which 1-3 metrics, with baseline and target numbers?
3. **Scope**: what's in, and explicitly what's out (non-goals)?
4. **Users**: the personas.
5. **Capabilities**: the list of things the user can do, grouped into epics.
6. **Constraints**: deadline, milestones, dependencies, NFRs (performance, security, accessibility).
7. **Risks and open questions.**

If the user hands you a document, notes or a ticket dump, extract the answers from it and ask only about the gaps.

## 2. Write the brief, then generate

Write a brief TOML (copy the shape of `examples/brief.toml`) to `specs/<slug>.brief.toml`, then:

```bash
bin/pmo spec new --brief specs/<slug>.brief.toml --out specs/<slug>.md
```

For each requirement, write:
- **Story**: "As a <persona>, I want <capability> so that <benefit>."
- **MoSCoW priority**: keep Musts at 60% or less of the requirements, so there is room to cut.
- **Estimate** in points (1, 2, 3, 5, 8). Anything above 8: split it.
- **Acceptance criteria**: 1-6 per story, Given/When/Then, observable and measurable. No "fast",
  "intuitive", "robust", "etc." Use numbers ("within 2 s at P95") and named states.

## 3. Lint loop

```bash
bin/pmo spec lint specs/<slug>.md
```

Fix every `error`, then the `warning`s, by editing the Markdown directly (keep the
`#### FR-n: Title [Must] [3 pts]` heading format, since the parser depends on it). Show the user the score
and the remaining open questions. Don't invent answers to business questions; leave them in
**Open questions** and tell the user.

## 4. Review with the user

Summarise: the problem, the metric targets, the epics with story counts and points, the Must/Should/Could
split, the milestones vs. the target date, and the open questions. Get explicit sign-off.

## 5. Publish and hand off

```bash
bin/pmo spec publish specs/<slug>.md     # drafts the Confluence page; registers the spec for traceability
bin/pmo drafts apply D<n>                # after the user approves the draft
```

Then hand off to the `pmo-backlog` skill. After the backlog is pushed, re-run `spec publish` so the page shows the
Jira keys next to each requirement.

## Changing a spec later

Edit the Markdown, then `lint` → `publish` (draft) → `backlog push` (draft) → show both → `drafts apply`. Never renumber
existing FR ids: they are the link to Jira. Add new ones at the end, and mark dropped ones `[Won't]`.
