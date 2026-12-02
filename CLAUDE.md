# pmo — agent notes

- Python 3.11+ **standard library only**. Do not add third-party dependencies. The only external systems are the Jira and Confluence REST APIs.
- CLI entry point: `bin/pmo` (or `python3 -m pmo`). Skills are in `.claude/skills/pmo*/SKILL.md`; start with `pmo`.
- Layout: `pmo/jira.py` and `pmo/confluence.py` (REST clients), `pmo/sandbox.py` (offline backend, same interface),
  `pmo/spec.py`, `pmo/backlog.py`, `pmo/checkin.py`, `pmo/kpi.py`, `pmo/align.py`, `pmo/report.py`, `pmo/docs.py`,
  `pmo/store.py` (SQLite state in `.pmo/`), `pmo/markup.py` (Markdown → ADF / wiki / Confluence storage), `pmo/cli.py`.
- Every issue is normalised by `JiraClient.normalize` (the shape is documented there). The KPI and alignment code use only that shape,
  so new backends must produce it.
- Tests: `python3 -m unittest discover -s tests -t .`. These include an end-to-end CLI run on the sandbox and a mock Atlassian HTTP server.
- Commands that write to Jira or Confluence must stay opt-in (`--publish`, `--sync`, `--apply`, `--nudge`, `backlog push` with `--dry-run` available).
- Copilot files under `.github/skills/` and `.github/prompts/` are generated: edit `.claude/skills/` and run `bin/sync-copilot`.
