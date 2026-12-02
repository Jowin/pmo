---
name: pmo-setup
description: Set up the pmo toolkit for a project - create pmo.toml, connect Jira and Confluence (Cloud or Data Center), map custom fields, verify connectivity, or start an offline sandbox demo. Use when pmo is not configured yet, `pmo doctor` fails, or the user asks to connect Jira/Confluence.
---

# PMO setup

## 1. Create the config

```bash
bin/pmo init --name "<Project name>" --key <JIRAKEY>      # real Jira/Confluence
bin/pmo init --local --name Demo --key DEM               # offline sandbox, no network
```

This writes `pmo.toml` and adds `.pmo/` (local state: SQLite DB, reports, sandbox) to `.gitignore`.

## 2. Ask the user for (don't guess)

- Jira site URL, and whether it is **Cloud** or **Server/Data Center**
- Jira project key, and the board id if they use sprints (in the board URL, `.../boards/<id>`)
- Confluence space key, and the parent page id under which pages should go
- Team members' **display names exactly as Jira shows them** → `project.team`
- Start date, target date, milestones, check-in cadence (`daily` or `weekly`)

## 3. Credentials (env vars only, never in the file or chat)

Cloud: an Atlassian API token from id.atlassian.com → Security → API tokens.

```bash
export JIRA_EMAIL="you@company.com"
export JIRA_API_TOKEN="..."
# Optional; otherwise the Jira values are reused:
export CONFLUENCE_EMAIL="..." CONFLUENCE_API_TOKEN="..."
```

Data Center: set `auth = "bearer"` and put a personal access token in `JIRA_API_TOKEN`.

## 4. Field mapping (the usual cause of wrong numbers)

| Setting | Cloud default | How to find it |
|---|---|---|
| `jira.story_points_field` | `customfield_10016` | `GET /rest/api/3/field`, look for "Story point estimate" / "Story Points" |
| `jira.epic_link` | `parent` | Data Center: the "Epic Link" field id |
| `jira.epic_name_field` | (empty) | Data Center only: the "Epic Name" field id |
| `jira.flagged_field` | `customfield_10021` | "Flagged" field id |
| `jira.blocked_statuses` | `["Blocked"]` | Status names in their workflow that mean blocked |
| `jira.scope_jql` | `project = KEY` | Narrow it, e.g. `project = KEY AND fixVersion = "2.0"` |
| `jira.priority_map` | none | Map MoSCoW to their priority names, e.g. `{Must="High"}` |

## 5. Verify

```bash
bin/pmo doctor
```

Every line must be ✓. Common failures: 401 means wrong email/token pair; 403 means the account
lacks project or space permission; 404 on the space means a wrong `space_key`; "matches ≥0 issues"
means the scope JQL is wrong or empty.

## 6. First data

Run `bin/pmo kpi`. The first run records the scope **baseline**. If the backlog isn't complete yet,
re-baseline once planning is done: `bin/pmo kpi baseline --note "Initial plan agreed"`.
