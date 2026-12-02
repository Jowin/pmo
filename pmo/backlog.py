"""Turn a parsed spec into Jira epics and stories, idempotently, as a draft.

Each epic/requirement is tracked in the local mappings table
(kind="jira", local_id="<spec-slug>:<FR-n>" or "<spec-slug>:epic:<epic-slug>"),
so re-running updates existing issues instead of duplicating them and only
stages issues whose generated content changed. Nothing is written until the
draft is applied (see pmo.drafts).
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


def stage(cfg: Config, store: Store, jira, spec: Spec, draft) -> list[dict]:
    """Stage creates/updates for a spec into ``draft`` (a DraftBuilder). Writes nothing.

    Returns one action row per epic/story: create | update | unchanged | missing | skip (Won't).
    """
    types = cfg.jira["issue_types"]
    base_labels = list(cfg.jira.get("labels", []))
    pmap = cfg.jira.get("priority_map") or {}
    spec_map = store.get_mapping("confluence", f"spec:{spec.slug}")
    spec_url = spec_map["url"] if spec_map else None
    actions: list[dict] = []

    def current(key: str) -> dict | None:
        try:
            return jira.get_issue(key)
        except Exception:
            return None

    # Issues pmo already created for this spec (found by label). Guards against duplicates when the
    # local mapping is missing: lost .pmo folder, another machine, or a fresh CI container.
    project = cfg.project["key"]
    spec_label = f"spec-{spec.slug}"
    try:
        tagged = jira.search(f'project = "{project}" AND labels = "{spec_label}"')
    except Exception:
        tagged = []

    def existing(*labels: str) -> dict | None:
        for i in tagged:
            if all(l in i["labels"] for l in labels):
                return i
        return None

    epic_refs: dict[str, str] = {}
    for epic in spec.epics:
        local = f"{spec.slug}:epic:{slugify(epic)}"
        reqs = [r for r in spec.requirements if r.epic == epic]
        desc = "\n".join(
            [f"Epic from spec **{spec.title}**." + (f" Spec: [{spec.title}]({spec_url})" if spec_url else ""), "",
             "**Requirements in this epic**"] + [f"- {r.id}: {r.title}" for r in reqs]
        )
        epic_label = f"pmo-epic-{slugify(epic)}"
        labels = base_labels + [spec_label, epic_label]
        digest = _h(epic, desc, labels)
        mapping = {"kind": "jira", "local_id": local, "hash": digest}
        m = store.get_mapping("jira", local)
        if m:
            epic_refs[epic] = m["remote_id"]
            if m["hash"] == digest:
                actions.append({"action": "unchanged", "kind": "epic", "key": m["remote_id"], "summary": epic})
                continue
            cur = current(m["remote_id"])
            if cur is None:
                actions.append({"action": "missing", "kind": "epic", "key": m["remote_id"], "summary": epic})
                continue
            draft.jira_update(cur, summary=epic, description_md=desc, labels=labels, mapping=mapping)
            actions.append({"action": "update", "kind": "epic", "key": m["remote_id"], "summary": epic})
            continue
        found = existing(spec_label, epic_label)
        if found:
            draft.jira_link(found, mapping, f"Epic '{epic}' already exists in Jira as {found['key']} (labels "
                                            f"{spec_label}, {epic_label}) but is not in pmo's local records.")
            epic_refs[epic] = found["key"]
            actions.append({"action": "link", "kind": "epic", "key": found["key"], "summary": epic})
            continue
        link = {"url": spec_url, "title": f"Spec: {spec.title}"} if spec_url else None
        epic_refs[epic] = draft.jira_create(types["epic"], epic, desc, labels=labels, remote_link=link,
                                            mapping=mapping,
                                            dedupe={"project": project, "labels": [spec_label, epic_label]})
        actions.append({"action": "create", "kind": "epic", "key": None, "summary": epic})

    for r in spec.requirements:
        local = f"{spec.slug}:{r.id}"
        if r.priority == "Won't":
            actions.append({"action": "skip (Won't)", "kind": "story", "key": None, "summary": r.title})
            continue
        desc = r.story_markdown(spec.title, spec_url)
        labels = base_labels + [f"spec-{spec.slug}", f"req-{r.id.lower()}"]
        if r.priority:
            labels.append(f"moscow-{r.priority.lower().replace(chr(39), '')}")
        parent = epic_refs.get(r.epic)
        digest = _h(r.title, desc, labels, r.points, r.epic)
        mapping = {"kind": "jira", "local_id": local, "hash": digest}
        m = store.get_mapping("jira", local)
        if m:
            if m["hash"] == digest:
                actions.append({"action": "unchanged", "kind": "story", "key": m["remote_id"], "summary": r.title})
                continue
            cur = current(m["remote_id"])
            if cur is None:
                actions.append({"action": "missing", "kind": "story", "key": m["remote_id"], "summary": r.title})
                continue
            draft.jira_update(cur, summary=r.title, description_md=desc, labels=labels, points=r.points,
                              mapping=mapping)
            actions.append({"action": "update", "kind": "story", "key": m["remote_id"], "summary": r.title})
            continue
        req_label = f"req-{r.id.lower()}"
        found = existing(spec_label, req_label)
        if found:
            draft.jira_link(found, mapping, f"{r.id} '{r.title}' already exists in Jira as {found['key']} (labels "
                                            f"{spec_label}, {req_label}) but is not in pmo's local records.")
            actions.append({"action": "link", "kind": "story", "key": found["key"], "summary": r.title})
            continue
        draft.jira_create(types["story"], r.title, desc, labels=labels, parent=parent, points=r.points,
                          priority=pmap.get(r.priority or ""), mapping=mapping,
                          dedupe={"project": project, "labels": [spec_label, req_label]})
        actions.append({"action": "create", "kind": "story", "key": None, "summary": r.title})
    return actions
