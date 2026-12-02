---
description: 'Check that the team is aligned and moving forward'
agent: 'agent'
---

Follow the instructions in the [pmo-align skill](../skills/pmo-align/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Focus (a person, epic, or blank for everything)}
