"""Pick the Jira/Confluence implementation for the configured backend."""

from __future__ import annotations

from .config import Config


def get_jira(cfg: Config):
    if cfg.backend == "local":
        from .sandbox import LocalJira

        return LocalJira(cfg)
    from .jira import JiraClient

    return JiraClient(cfg)


def get_confluence(cfg: Config):
    """Return a Confluence client, or None when Confluence is not configured."""
    if cfg.backend == "local":
        from .sandbox import LocalConfluence

        return LocalConfluence(cfg)
    if not cfg.confluence.get("base_url"):
        return None
    from .confluence import ConfluenceClient

    return ConfluenceClient(cfg)
