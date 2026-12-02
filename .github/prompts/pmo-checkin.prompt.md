---
description: 'Take team status check-ins (standups or weekly updates)'
agent: 'agent'
---

Follow the instructions in the [pmo-checkin skill](../skills/pmo-checkin/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Your name and update (done / next / blockers / confidence), or blank to be interviewed}
