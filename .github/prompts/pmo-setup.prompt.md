---
description: 'Set up the pmo toolkit for a project'
agent: 'agent'
---

Follow the instructions in the [pmo-setup skill](../skills/pmo-setup/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Project name, Jira key, Cloud or Data Center}
