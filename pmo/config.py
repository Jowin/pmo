"""Configuration loading.

Config lives in ``pmo.toml`` (or the file named by ``PMO_CONFIG``). Secrets are
never stored in the file: tokens and emails are read from environment
variables whose *names* the config points at.
"""

from __future__ import annotations

import copy
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "backend": "atlassian",  # "atlassian" (real Jira+Confluence) or "local" (offline sandbox)
    "state_dir": ".pmo",
    "project": {
        "name": "My Project",
        "key": "PROJ",
        "start_date": "",
        "target_date": "",
        "team": [],
        "checkin_cadence": "daily",  # daily | weekly
        "milestones": [],  # [{name=..., date=..., jql=...}]
    },
    "jira": {
        "base_url": "",
        "deployment": "cloud",  # cloud | server (Data Center)
        "auth": "basic",  # basic (email + API token) | bearer (PAT)
        "email_env": "JIRA_EMAIL",
        "token_env": "JIRA_API_TOKEN",
        "board_id": 0,
        "scope_jql": "",  # defaults to "project = <key>"
        "story_points_field": "customfield_10016",
        "epic_link": "parent",  # "parent" or an Epic Link custom field id (Data Center)
        "epic_name_field": "",  # Data Center only: Epic Name custom field id
        "flagged_field": "customfield_10021",
        "issue_types": {"epic": "Epic", "story": "Story", "task": "Task", "bug": "Bug"},
        "blocked_statuses": ["Blocked"],
        "blocked_labels": ["blocked"],
        "priority_map": {},  # e.g. {Must = "High", Should = "Medium", Could = "Low"}
        "labels": ["pmo"],
        "verify_tls": True,
    },
    "confluence": {
        "base_url": "",  # e.g. https://acme.atlassian.net/wiki
        "deployment": "cloud",
        "auth": "basic",
        "email_env": "CONFLUENCE_EMAIL",  # falls back to jira.email_env
        "token_env": "CONFLUENCE_API_TOKEN",  # falls back to jira.token_env
        "space_key": "",
        "parent_page_id": "",
        "verify_tls": True,
    },
    "kpi": {
        "throughput_weeks": 6,
        "forecast_simulations": 2000,
        "wip_limit_per_person": 3,
        "stale_days": 5,
        "blocked_days": 2,
        "aging_wip_days": 10,
        "checkin_window_days": 5,
        "min_confidence": 3,
        "thresholds": {
            # forecast slip (days past target at P85) -> amber / red
            "slip_amber_days": 0,
            "slip_red_days": 14,
            "scope_growth_amber_pct": 10,
            "scope_growth_red_pct": 25,
            "checkin_compliance_amber_pct": 80,
            "checkin_compliance_red_pct": 50,
            "story_readiness_amber_pct": 80,
            "story_readiness_red_pct": 60,
        },
    },
    "align": {
        "comment_on_issues": True,
        "attention_label": "pmo-attention",
    },
    "drafts": {
        "max_age_days": 3,  # older drafts need --force to apply
    },
}


class ConfigError(Exception):
    pass


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    data: dict
    path: Path | None = None
    root: Path = field(default_factory=Path.cwd)

    # -- convenience accessors -------------------------------------------------
    @property
    def backend(self) -> str:
        return self.data["backend"]

    @property
    def project(self) -> dict:
        return self.data["project"]

    @property
    def jira(self) -> dict:
        return self.data["jira"]

    @property
    def confluence(self) -> dict:
        return self.data["confluence"]

    @property
    def kpi(self) -> dict:
        return self.data["kpi"]

    @property
    def align(self) -> dict:
        return self.data["align"]

    @property
    def state_dir(self) -> Path:
        p = Path(self.data["state_dir"])
        return p if p.is_absolute() else self.root / p

    @property
    def scope_jql(self) -> str:
        return self.jira.get("scope_jql") or f'project = "{self.project["key"]}"'

    @property
    def team(self) -> list[str]:
        return [str(t) for t in self.project.get("team", [])]

    def secret(self, section: str, kind: str) -> str:
        """Read the email/token for jira|confluence from the environment."""
        sec = self.data[section]
        env_name = sec.get(f"{kind}_env", "")
        val = os.environ.get(env_name, "") if env_name else ""
        if not val and section == "confluence":
            val = os.environ.get(self.jira.get(f"{kind}_env", ""), "")
        return val


def find_config_path(start: Path | None = None) -> Path | None:
    env = os.environ.get("PMO_CONFIG")
    if env:
        return Path(env)
    cur = (start or Path.cwd()).resolve()
    for d in [cur, *cur.parents]:
        cand = d / "pmo.toml"
        if cand.exists():
            return cand
    return None


def load_config(path: str | Path | None = None) -> Config:
    p = Path(path) if path else find_config_path()
    if p is None:
        # Usable defaults so `pmo init` and `--help` work before a config exists.
        return Config(data=copy.deepcopy(DEFAULTS), path=None, root=Path.cwd())
    if not p.exists():
        raise ConfigError(f"Config file not found: {p}")
    with open(p, "rb") as fh:
        try:
            user = tomllib.load(fh)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"Invalid TOML in {p}: {e}") from e
    return Config(data=_merge(DEFAULTS, user), path=p, root=p.resolve().parent)


def validate(cfg: Config) -> list[str]:
    """Return a list of human-readable config problems (empty = OK)."""
    problems: list[str] = []
    if cfg.backend not in ("atlassian", "local"):
        problems.append(f"backend must be 'atlassian' or 'local', got {cfg.backend!r}")
    if not cfg.project.get("key"):
        problems.append("project.key is required (Jira project key)")
    if cfg.backend == "atlassian":
        if not cfg.jira.get("base_url"):
            problems.append("jira.base_url is required")
        if not cfg.secret("jira", "token"):
            problems.append(f"env var {cfg.jira['token_env']} (Jira token) is not set")
        if cfg.jira.get("auth") == "basic" and not cfg.secret("jira", "email"):
            problems.append(f"env var {cfg.jira['email_env']} (Jira email) is not set")
        if cfg.confluence.get("base_url"):
            if not cfg.confluence.get("space_key"):
                problems.append("confluence.space_key is required when confluence.base_url is set")
            if not cfg.secret("confluence", "token"):
                problems.append("Confluence token env var is not set")
    for d in ("start_date", "target_date"):
        v = cfg.project.get(d)
        if v:
            from datetime import date

            try:
                date.fromisoformat(str(v))
            except ValueError:
                problems.append(f"project.{d} must be YYYY-MM-DD, got {v!r}")
    return problems
