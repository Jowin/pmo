---
description: 'Run the periodic progress review'
agent: 'agent'
---

Follow the instructions in the [pmo-review skill](../skills/pmo-review/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Audience (team / sponsor) and anything to highlight}
