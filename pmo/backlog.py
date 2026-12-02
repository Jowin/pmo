"""Turn a parsed spec into Jira epics and stories, idempotently, as a draft.

Each epic/requirement is tracked in the local mappings table
(kind="jira", local_id="<spec-slug>:<FR-n>" or "<spec-slug>:epic:<epic-slug>"),
so re-running updates existing issues instead of duplicating them and only
stages issues whose generated content changed. Each issue also carries an
identity link (see ``stage``), so it can be found again without local state. Nothing is written until the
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


def identity_id(project: str, local_id: str) -> str:
    """globalId of the remote link that marks a Jira issue as pmo's copy of a spec item."""
    return f"pmo:{project}:{local_id}"


def stage(cfg: Config, store: Store, jira, spec: Spec, draft) -> list[dict]:
    """Stage creates/updates for a spec into ``draft`` (a DraftBuilder). Writes nothing.

    Returns one action row per epic/story: create | update | link | unchanged | missing | skip (Won't).

    Identity: each created issue gets a web link back to its spec item, with a fixed globalId
    (``pmo:<PROJECT>:<spec-slug>:<FR-n>``, epics ``...:epic:<name>``). When the local mapping is missing (lost
    .pmo folder, another machine, a fresh CI container), issues are found again through that link, so they are
    linked instead of duplicated. Labels play no part in this.
    """
    types = cfg.jira["issue_types"]
    base_labels = list(cfg.jira.get("labels", []))
    pmap = cfg.jira.get("priority_map") or {}
    project = cfg.project["key"]
    spec_map = store.get_mapping("confluence", f"spec:{spec.slug}")
    spec_url = spec_map["url"] if spec_map else None
    actions: list[dict] = []

    def current(key: str) -> dict | None:
        try:
            return jira.get_issue(key)
        except Exception:
            return None

    def identity(local: str, item_id: str, title: str) -> dict:
        anchor = item_id.lower()
        url = f"{spec_url}#{anchor}" if spec_url else jira.browse_url(project)
        label = f"Spec: {spec.title} — {title}" + ("" if spec_url else " (spec not yet published)")
        return {"global_id": identity_id(project, local), "url": url, "title": label[:250]}

    epic_local = {e: f"{spec.slug}:epic:{slugify(e)}" for e in spec.epics}
    story_local = {r.id: f"{spec.slug}:{r.id}" for r in spec.requirements if r.priority != "Won't"}
    unmapped = [l for l in [*epic_local.values(), *story_local.values()] if not store.get_mapping("jira", l)]
    try:
        known = jira.find_by_global_ids([identity_id(project, l) for l in unmapped]) if unmapped else {}
    except Exception:
        known = {}

    def link_existing(local: str, mapping: dict, what: str, kind: str, summary: str) -> str | None:
        key = known.get(identity_id(project, local))
        if not key:
            return None
        draft.jira_link({"key": key, "summary": summary}, mapping,
                        f"{what} already exists in Jira as {key} (it carries pmo's spec link "
                        f"`{identity_id(project, local)}`) but is not in pmo's local records.")
        actions.append({"action": "link", "kind": kind, "key": key, "summary": summary})
        return key

    epic_refs: dict[str, str] = {}
    for epic in spec.epics:
        local = epic_local[epic]
        reqs = [r for r in spec.requirements if r.epic == epic]
        desc = "\n".join(
            [f"Epic from spec **{spec.title}**." + (f" Spec: [{spec.title}]({spec_url})" if spec_url else ""), "",
             "**Requirements in this epic**"] + [f"- {r.id}: {r.title}" for r in reqs]
        )
        labels = base_labels + [f"spec-{spec.slug}"]
        idn = identity(local, f"epic-{slugify(epic)}", f"epic {epic}")
        digest = _h(epic, desc, labels, idn["url"])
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
            draft.jira_update(cur, summary=epic, description_md=desc, labels=labels, mapping=mapping, identity=idn)
            actions.append({"action": "update", "kind": "epic", "key": m["remote_id"], "summary": epic})
            continue
        found = link_existing(local, mapping, f"Epic '{epic}'", "epic", epic)
        if found:
            epic_refs[epic] = found
            continue
        epic_refs[epic] = draft.jira_create(types["epic"], epic, desc, labels=labels, mapping=mapping, identity=idn)
        actions.append({"action": "create", "kind": "epic", "key": None, "summary": epic})

    for r in spec.requirements:
        if r.priority == "Won't":
            actions.append({"action": "skip (Won't)", "kind": "story", "key": None, "summary": r.title})
            continue
        local = story_local[r.id]
        desc = r.story_markdown(spec.title, spec_url)
        labels = base_labels + [f"spec-{spec.slug}"]
        if r.priority:
            labels.append(f"moscow-{r.priority.lower().replace(chr(39), '')}")
        parent = epic_refs.get(r.epic)
        idn = identity(local, r.id, f"{r.id} {r.title}")
        digest = _h(r.title, desc, labels, r.points, r.epic, idn["url"])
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
                              mapping=mapping, identity=idn)
            actions.append({"action": "update", "kind": "story", "key": m["remote_id"], "summary": r.title})
            continue
        if link_existing(local, mapping, f"{r.id} '{r.title}'", "story", r.title):
            continue
        draft.jira_create(types["story"], r.title, desc, labels=labels, parent=parent, points=r.points,
                          priority=pmap.get(r.priority or ""), mapping=mapping, identity=idn)
        actions.append({"action": "create", "kind": "story", "key": None, "summary": r.title})
    return actions
