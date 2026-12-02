---
description: 'Generate Jira epics and user stories from a spec, idempotently, with acceptance criteria, estimates, labels and traceability back to the spec'
agent: 'agent'
---

Follow the instructions in the [pmo-backlog skill](../skills/pmo-backlog/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Before any command that writes to Jira or Confluence, show what will change and wait for my confirmation.

Request: ${input:request:Path to the spec, e.g. specs/feature.md}
