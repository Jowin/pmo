---
description: 'Create and publish project documentation to Confluence'
agent: 'agent'
---

Follow the instructions in the [pmo-docs skill](../skills/pmo-docs/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Before any command that writes to Jira or Confluence, show what will change and wait for my confirmation.

Request: ${input:request:Which doc (charter, ADR, meeting notes, retro, runbook, release notes) and its topic}
