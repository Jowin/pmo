# pmo — agent notes

- Python 3.11+ **standard library only**. Do not add third-party dependencies. The only external systems are the Jira and Confluence REST APIs.
- CLI entry point: `bin/pmo` (or `python3 -m pmo`). Skills are in `.claude/skills/pmo*/SKILL.md`; start with `pmo`.
- Layout: `pmo/jira.py` and `pmo/confluence.py` (REST clients), `pmo/sandbox.py` (offline backend, same interface),
  `pmo/spec.py`, `pmo/backlog.py`, `pmo/checkin.py`, `pmo/kpi.py`, `pmo/align.py`, `pmo/report.py`, `pmo/docs.py`,
  `pmo/store.py` (SQLite state in `.pmo/`), `pmo/markup.py` (Markdown → ADF / wiki / Confluence storage), `pmo/cli.py`.
- Every issue is normalised by `JiraClient.normalize` (the shape is documented there). The KPI and alignment code use only that shape,
  so new backends must produce it.
- Tests: `python3 -m unittest discover -s tests -t .`. These include an end-to-end CLI run on the sandbox and a mock Atlassian HTTP server.
- **Drafts first:** CLI commands never call Jira/Confluence write methods directly. Stage writes with `ctx.draft()` /
  `DraftBuilder` (`pmo/drafts.py`) and `ctx.finish()`. Only `pmo drafts apply` writes. `tests/test_drafts.py` checks
  that every write command leaves Jira/Confluence untouched. Agents must show a draft to the user and get explicit approval
  before `drafts apply`, and never add `--force` on their own.
- Copilot files under `.github/skills/` and `.github/prompts/` are generated: edit `.claude/skills/` and run `bin/sync-copilot`.
