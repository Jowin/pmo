---
description: 'Measure and interpret project KPIs from Jira and check-ins'
agent: 'agent'
---

Follow the instructions in the [pmo-kpi skill](../skills/pmo-kpi/SKILL.md).
Run the `pmo` CLI with `bin/pmo` from the repository root, using the terminal tool.
Commands that write to Jira or Confluence only create a draft (`D<n>`). Show me the draft and wait for my explicit
approval before running `bin/pmo drafts apply D<n>`. Never add `--force` unless I say so.

Request: ${input:request:Question about progress, or blank for the full KPI picture}
