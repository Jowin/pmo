"""Turn a parsed spec into Jira epics and stories, idempotently.

Each epic/requirement is tracked in the local mappings table
(kind="jira", local_id="<spec-slug>:<FR-n>" or "<spec-slug>:epic:<epic-slug>"),
so re-running ``push`` updates existing issues instead of duplicating them and
only touches issues whose generated content changed.
"""

from __future__ import annotations

import hashlib

from .config import Config
from .spec import Spec, slugify
from .store import Store


def _h(*parts) -> str:
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:16]


def plan(spec: Spec) -> dict:
    epics = []
    for e in spec.epics:
        reqs = [r for r in spec.requirements if r.epic == e]
        epics.append({
            "epic": e,
            "stories": [
                {"id": r.id, "title": r.title, "priority": r.priority, "points": r.points,
                 "acceptance": len(r.acceptance)} for r in reqs
            ],
            "points": sum(r.points or 0 for r in reqs),
        })
    return {"spec": spec.title, "slug": spec.slug, "epics": epics,
            "stories": len(spec.requirements), "points": sum(r.points or 0 for r in spec.requirements),
            "unestimated": [r.id for r in spec.requirements if r.points is None],
            "no_acceptance": [r.id for r in spec.requirements if not r.acceptance]}


def push(cfg: Config, store: Store, jira, spec: Spec, *, dry_run: bool = False) -> list[dict]:
    types = cfg.jira["issue_types"]
    base_labels = list(cfg.jira.get("labels", []))
    pmap = cfg.jira.get("priority_map") or {}
    spec_map = store.get_mapping("confluence", f"spec:{spec.slug}")
    spec_url = spec_map["url"] if spec_map else None
    actions: list[dict] = []

    epic_keys: dict[str, str] = {}
    for epic in spec.epics:
        local = f"{spec.slug}:epic:{slugify(epic)}"
        reqs = [r for r in spec.requirements if r.epic == epic]
        desc = "\n".join(
            [f"Epic from spec **{spec.title}**." + (f" Spec: [{spec.title}]({spec_url})" if spec_url else ""), "",
             "**Requirements in this epic**"] + [f"- {r.id}: {r.title}" for r in reqs]
        )
        labels = base_labels + [f"spec-{spec.slug}"]
        digest = _h(epic, desc, labels)
        m = store.get_mapping("jira", local)
        if m:
            epic_keys[epic] = m["remote_id"]
            if m["hash"] != digest:
                if not dry_run:
                    jira.update_issue(m["remote_id"], summary=epic, description_md=desc, labels=labels)
                    store.set_mapping("jira", local, m["remote_id"], m["url"], digest)
                actions.append({"action": "update", "kind": "epic", "id": local, "key": m["remote_id"], "summary": epic})
            else:
                actions.append({"action": "unchanged", "kind": "epic", "id": local, "key": m["remote_id"], "summary": epic})
            continue
        if dry_run:
            epic_keys[epic] = f"(new epic: {epic})"
            actions.append({"action": "create", "kind": "epic", "id": local, "key": None, "summary": epic})
            continue
        key = jira.create_issue(types["epic"], epic, desc, labels=labels)
        url = jira.browse_url(key)
        store.set_mapping("jira", local, key, url, digest)
        epic_keys[epic] = key
        if spec_url:
            try:
                jira.add_remote_link(key, spec_url, f"Spec: {spec.title}")
            except Exception:
                pass
        actions.append({"action": "create", "kind": "epic", "id": local, "key": key, "summary": epic})

    for r in spec.requirements:
        local = f"{spec.slug}:{r.id}"
        if r.priority == "Won't":
            actions.append({"action": "skip (Won't)", "kind": "story", "id": local, "key": None, "summary": r.title})
            continue
        summary = f"{r.title}"
        desc = r.story_markdown(spec.title, spec_url)
        labels = base_labels + [f"spec-{spec.slug}", f"req-{r.id.lower()}"]
        if r.priority:
            labels.append(f"moscow-{r.priority.lower().replace(chr(39), '')}")
        digest = _h(summary, desc, labels, r.points, epic_keys.get(r.epic))
        m = store.get_mapping("jira", local)
        if m:
            if m["hash"] != digest:
                if not dry_run:
                    jira.update_issue(m["remote_id"], summary=summary, description_md=desc, labels=labels,
                                      points=r.points)
                    store.set_mapping("jira", local, m["remote_id"], m["url"], digest)
                actions.append({"action": "update", "kind": "story", "id": local, "key": m["remote_id"], "summary": summary})
            else:
                actions.append({"action": "unchanged", "kind": "story", "id": local, "key": m["remote_id"], "summary": summary})
            continue
        if dry_run:
            actions.append({"action": "create", "kind": "story", "id": local, "key": None, "summary": summary,
                            "epic": epic_keys.get(r.epic)})
            continue
        key = jira.create_issue(types["story"], summary, desc, labels=labels, parent=epic_keys.get(r.epic),
                                points=r.points, priority=pmap.get(r.priority or ""))
        store.set_mapping("jira", local, key, jira.browse_url(key), digest)
        actions.append({"action": "create", "kind": "story", "id": local, "key": key, "summary": summary})
    return actions
