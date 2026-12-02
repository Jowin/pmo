---
description: 'Generate Jira epics and user stories from a spec, idempotently, with acceptance criteria, estimates, labels and traceability back to the spec'
agent: 'agent'
---

Follow the instructions in the [pmo-backlog skill](../skills/pmo-backlog/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Path to the spec, e.g. specs/feature.md}
