---
description: 'Create and publish project documentation to Confluence'
agent: 'agent'
---

Follow the instructions in the [pmo-docs skill](../skills/pmo-docs/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Which doc (charter, ADR, meeting notes, retro, runbook, release notes) and its topic}
