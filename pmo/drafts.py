"""Drafts: every Jira/Confluence write is staged, shown, and applied only on request.

Commands never write to Jira or Confluence directly. They build a draft:

    .pmo/drafts/D<n>-<slug>/
        draft.json     the operations, the state they were drafted against, and per-op status
        op-NN.md       bodies (issue descriptions, comments, page content), editable before applying
        preview.md     human-readable preview, regenerated on every `pmo drafts show`

`pmo drafts apply D<n>` performs the operations. Before overwriting anything it checks
that the target has not changed since the draft was made (Jira `updated`, Confluence
page version) and refuses Confluence pages that pmo did not publish, unless --force.
Issues pmo creates for spec items carry an *identity link*: a remote (web) link back
to the spec requirement whose globalId (e.g. ``pmo:PHX:invites:FR-1``) names the item.
Before creating an issue, apply searches Jira for that globalId and links to an
existing issue instead of creating a duplicate. Applying is resumable: completed
operations are skipped on re-run.

Drafts go stale: a new draft supersedes older pending drafts with an overlapping
``supersede`` key (same status report, same spec backlog, same page...), and drafts
older than ``drafts.max_age_days`` need --force to apply.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .markup import md_to_storage
from .store import Store

# Labels pmo manages on updates. "req-"/"pmo-epic-" were identity labels in earlier versions; listing them
# here removes them from old issues on their next update.
PMO_LABEL_PREFIXES = ("spec-", "req-", "moscow-", "pmo-epic-")
OPEN_STATUSES = ("pending", "partial")


class DraftError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "draft"


def drafts_dir(state_dir: Path) -> Path:
    return state_dir / "drafts"


def published_dir(state_dir: Path) -> Path:
    return state_dir / "published"


# =========================================================================== building


class DraftBuilder:
    def __init__(self, state_dir: Path, store: Store, title: str, command: str, supersede: set[str] | None = None):
        self.state_dir = state_dir
        self.store = store
        self.title = title
        self.command = command
        self.supersede = set(supersede or ())
        self.ops: list[dict] = []
        self.bodies: dict[str, str] = {}

    def __len__(self) -> int:
        return len(self.ops)

    def _add(self, op: dict, body: str | None = None) -> str:
        n = len(self.ops) + 1
        op = {"n": n, "status": "pending", **op}
        if body is not None:
            fname = f"op-{n:02d}.md"
            self.bodies[fname] = body
            op["body_file"] = fname
        self.ops.append(op)
        return f"@{n}"

    # ------------------------------------------------------------------ Jira
    def jira_create(self, issue_type: str, summary: str, description_md: str, *, labels: list[str],
                    parent: str | None = None, points: float | None = None, priority: str | None = None,
                    mapping: dict | None = None, identity: dict | None = None) -> str:
        """``identity`` = {"global_id", "url", "title"}: the remote link that marks the issue as pmo's. At apply
        time an existing issue carrying that globalId is linked instead of creating a duplicate."""
        return self._add({"op": "jira.create", "issue_type": issue_type, "summary": summary, "labels": labels,
                          "parent": parent, "points": points, "priority": priority, "mapping": mapping,
                          "identity": identity}, description_md)

    def jira_link(self, existing: dict, mapping: dict, reason: str) -> str:
        """Record (locally) that a spec item already exists in Jira as ``existing``. No Jira write."""
        return self._add({"op": "local.link", "key": existing["key"], "summary": existing.get("summary", ""),
                          "mapping": mapping, "reason": reason})

    def jira_update(self, current: dict, *, summary: str | None = None, description_md: str | None = None,
                    labels: list[str] | None = None, points: float | None = None, mapping: dict | None = None,
                    identity: dict | None = None) -> str:
        """Stage a field update. ``current`` is the normalised issue as it is now."""
        if labels is not None:
            # Keep labels people added; only replace the ones pmo owns.
            keep = [l for l in current.get("labels", []) if not l.startswith(PMO_LABEL_PREFIXES) and l not in labels]
            labels = keep + labels
        return self._add({"op": "jira.update", "key": current["key"], "summary": summary, "labels": labels,
                          "points": points, "expect_updated": current.get("updated"), "mapping": mapping,
                          "identity": identity,
                          "current": {k: current.get(k) for k in ("summary", "labels", "points", "description")}},
                         description_md)

    def jira_comment(self, key: str, body_md: str) -> str:
        return self._add({"op": "jira.comment", "key": key}, body_md)

    def jira_label(self, key: str, label: str) -> str:
        return self._add({"op": "jira.label", "key": key, "label": label})

    # ------------------------------------------------------------------ Confluence
    def confluence_page(self, conf, title: str, markdown: str, *, labels: list[str],
                        mapping_id: str | None = None) -> str:
        page = None
        m = self.store.get_mapping("confluence", mapping_id) if mapping_id else None
        if m:
            try:
                page = conf.get_page(m["remote_id"])
            except Exception:
                page = None
        if page is None:
            found = conf.find_page(title)
            if found:
                page = {"id": found["id"], "version": found["version"], "url": found.get("url")}
        prev_path = published_dir(self.state_dir) / f"{page['id']}.md" if page else None
        owned = bool(page) and (prev_path.exists() or any(
            x["remote_id"] == page["id"] for x in self.store.mappings("confluence")))
        return self._add({
            "op": "confluence.page", "title": title, "labels": labels, "mapping_id": mapping_id,
            "page_id": page["id"] if page else None, "expect_version": page["version"] if page else None,
            "url": page.get("url") if page else None, "owned": owned,
            "previous_md": prev_path.read_text() if prev_path and prev_path.exists() else None,
        }, markdown)

    # ------------------------------------------------------------------ local side effects
    def local_nudged(self, keys: list[str], day: str) -> str:
        return self._add({"op": "local.nudged", "keys": keys, "day": day})

    # ------------------------------------------------------------------ save
    def _supersede_older(self, new_id: str | None) -> list[str]:
        out = []
        if not self.supersede:
            return out
        for old in list_drafts(self.state_dir):
            if (old.id != new_id and old.data["status"] in OPEN_STATUSES
                    and self.supersede & set(old.data.get("supersede", []))):
                old.data["status"] = "superseded"
                old.data["superseded_by"] = new_id or "a later run that found nothing left to change"
                old.save()
                old.write_preview()
                out.append(old.id)
        return out

    def save(self) -> "Draft | None":
        """Save the draft (None if there is nothing to change). Either way, older pending drafts with an
        overlapping supersede key are retired so they can't be applied by mistake."""
        if not self.ops:
            self.superseded = self._supersede_older(None)
            return None
        on_disk = [int(m.group(1)) for m in (re.match(r"D(\d+)-", x.name)
                                             for x in drafts_dir(self.state_dir).glob("D*")) if m]
        seq = max([int(self.store.get_meta("draft_seq", 0) or 0), *on_disk]) + 1
        self.store.set_meta("draft_seq", seq)
        did = f"D{seq}"
        d = drafts_dir(self.state_dir) / f"{did}-{_slug(self.title)}"
        d.mkdir(parents=True, exist_ok=False)
        for fname, body in self.bodies.items():
            (d / fname).write_text(body)
        data = {"id": did, "title": self.title, "command": self.command, "created": _now(),
                "status": "pending", "supersede": sorted(self.supersede), "ops": self.ops}
        (d / "draft.json").write_text(json.dumps(data, indent=2, default=str))
        draft = Draft(d)
        draft.superseded = self._supersede_older(did)
        draft.write_preview()
        return draft


# =========================================================================== loading


class Draft:
    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads((path / "draft.json").read_text())

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def ops(self) -> list[dict]:
        return self.data["ops"]

    def age_days(self) -> float:
        created = datetime.fromisoformat(self.data["created"])
        return (datetime.now(timezone.utc) - created).total_seconds() / 86400

    def expired(self, max_age_days: float | None) -> bool:
        return bool(max_age_days) and self.data["status"] in OPEN_STATUSES and self.age_days() > max_age_days

    def display_status(self, max_age_days: float | None) -> str:
        return "expired" if self.expired(max_age_days) else self.data["status"]

    def body(self, op: dict) -> str | None:
        f = op.get("body_file")
        return (self.path / f).read_text() if f else None

    def save(self) -> None:
        (self.path / "draft.json").write_text(json.dumps(self.data, indent=2, default=str))

    def write_preview(self) -> Path:
        p = self.path / "preview.md"
        p.write_text(render_preview(self))
        return p


def list_drafts(state_dir: Path) -> list[Draft]:
    d = drafts_dir(state_dir)
    if not d.exists():
        return []
    out = [Draft(p) for p in d.iterdir() if (p / "draft.json").exists()]
    return sorted(out, key=lambda x: int(x.id[1:]))


def load_draft(state_dir: Path, ref: str) -> Draft:
    ref = ref.upper()
    if not ref.startswith("D"):
        ref = "D" + ref
    for dr in list_drafts(state_dir):
        if dr.id == ref:
            return dr
    raise DraftError(f"No draft {ref}. See `pmo drafts list`.")


# =========================================================================== preview


def _fence(text: str, lang: str = "markdown") -> str:
    return f"~~~~{lang}\n{text.rstrip()}\n~~~~"


def _diff(old: str, new: str, a: str, b: str) -> str:
    lines = list(difflib.unified_diff(old.rstrip().splitlines(), new.rstrip().splitlines(), a, b, lineterm="", n=2))
    return _fence("\n".join(lines), "diff") if lines else "_No textual change._"


def _ref(parent: Any, ops: list[dict]) -> str:
    if isinstance(parent, str) and parent.startswith("@"):
        o = ops[int(parent[1:]) - 1]
        key = (o.get("result") or {}).get("key")
        return key or f"the {o['issue_type']} created by operation {o['n']} (“{o['summary']}”)"
    return parent or "—"


def describe(op: dict, ops: list[dict] | None = None) -> tuple[str, str]:
    """(action, target) one-liners for summary tables."""
    k = op["op"]
    if k == "jira.create":
        return f"Create Jira {op['issue_type']}", op["summary"]
    if k == "jira.update":
        return "Update Jira issue", op["key"]
    if k == "jira.comment":
        return "Comment on Jira issue", op["key"]
    if k == "jira.label":
        return f"Add label `{op['label']}`", op["key"]
    if k == "confluence.page":
        if not op["page_id"]:
            return "Create Confluence page", op["title"]
        warn = "" if op["owned"] else " ⚠ not published by pmo"
        return f"Update Confluence page v{op['expect_version']}{warn}", op["title"]
    if k == "local.nudged":
        return "Record nudge dates (local only)", ", ".join(op["keys"])
    if k == "local.link":
        return "Link to existing Jira issue (no Jira change)", f"{op['key']} {op['summary']}"
    return k, ""


def render_preview(draft: Draft) -> str:
    d = draft.data
    pending = [o for o in draft.ops if o["status"] != "done"]
    status = {"pending": "PENDING — nothing has been written to Jira or Confluence yet.",
              "applied": "APPLIED.", "partial": "PARTIALLY APPLIED — re-run apply to finish.",
              "discarded": "DISCARDED.",
              "superseded": f"SUPERSEDED by {d.get('superseded_by')} — this draft can no longer be applied."}[d["status"]]
    out = [f"# Draft {d['id']}: {d['title']}", "",
           f"- Created: {d['created']} by `{d['command']}`",
           f"- Status: **{status}**",
           f"- Folder: `{draft.path}` (edit the `op-NN.md` files to change content before applying)"]
    if d["status"] in ("pending", "partial"):
        out += [f"- Apply: `bin/pmo drafts apply {d['id']}`  ·  Discard: `bin/pmo drafts discard {d['id']}`"]
        if any(o["op"] == "confluence.page" and o["page_id"] and not o["owned"] for o in pending):
            out.append("- ⚠ Overwrites at least one Confluence page pmo did not publish: apply needs `--force`.")
    out += ["", "## Changes", "", "| # | Action | Target | Status |", "|---|---|---|---|"]
    for o in draft.ops:
        a, t = describe(o)
        out.append(f"| {o['n']} | {a} | {t.replace('|', '/')} | {o['status']} |")

    for o in draft.ops:
        a, t = describe(o)
        out += ["", f"## {o['n']}. {a}: {t}", ""]
        body = draft.body(o)
        k = o["op"]
        if k == "jira.create":
            out += [f"- Parent: {_ref(o['parent'], draft.ops)}",
                    f"- Labels: {', '.join(o['labels']) or '—'}",
                    f"- Points: {o['points'] if o['points'] is not None else '—'}",
                    f"- Priority: {o['priority'] or '(project default)'}"]
            if o.get("identity"):
                idn = o["identity"]
                out += [f"- Spec link: “{idn['title']}” → {idn['url']}",
                        f"- Duplicate guard: just before creating, Jira is searched for an issue whose links carry id "
                        f"`{idn['global_id']}`; if one exists it is linked instead of created."]
            out += ["", f"Description (`{o['body_file']}`):", "", _fence(body or "")]
        elif k == "jira.update":
            cur = o["current"]
            rows = []
            if o["summary"] is not None and o["summary"] != cur["summary"]:
                rows.append(("Summary", cur["summary"], o["summary"]))
            if o["labels"] is not None and sorted(o["labels"]) != sorted(cur["labels"] or []):
                rows.append(("Labels", ", ".join(cur["labels"] or []), ", ".join(o["labels"])))
            if o["points"] is not None and o["points"] != cur["points"]:
                rows.append(("Points", cur["points"], o["points"]))
            if rows:
                out += ["| Field | Current | Proposed |", "|---|---|---|"]
                out += [f"| {f} | {c if c not in (None, '') else '—'} | {p} |" for f, c, p in rows]
            if body is not None:
                out += ["", f"Description (`{o['body_file']}`), current → proposed:", "",
                        _diff(cur.get("description") or "", body, f"{o['key']} (current)", "proposed")]
            if o.get("identity"):
                out.append(f"\nSpec link set/refreshed: “{o['identity']['title']}” → {o['identity']['url']} "
                           f"(id `{o['identity']['global_id']}`).")
            out.append(f"\n_Drafted against Jira `updated` = {o['expect_updated']}; apply refuses if it changed._")
        elif k == "jira.comment":
            out += [f"Comment (`{o['body_file']}`):", "", _fence(body or "")]
        elif k == "jira.label":
            out.append("Adds one label; existing labels are kept.")
        elif k == "confluence.page":
            if not o["page_id"]:
                out += [f"New page in space. Labels: {', '.join(o['labels'])}", "", f"Content (`{o['body_file']}`):",
                        "", _fence(body or "")]
            elif o["previous_md"] is not None:
                out += [f"Page {o['url'] or o['page_id']} — changes since pmo last published it:", "",
                        _diff(o["previous_md"], body or "", "published", "proposed")]
            else:
                out += [f"⚠ Page {o['url'] or o['page_id']} exists but was not published by pmo. Its current content "
                        "will be **replaced entirely** by the content below.", "",
                        f"Content (`{o['body_file']}`):", "", _fence(body or "")]
        elif k == "local.nudged":
            out.append("Stores today's date so the same issues are not nudged again for 3 days.")
        elif k == "local.link":
            out.append(f"{o['reason']} pmo will track `{o['mapping']['local_id']}` as {o['key']} instead of creating a "
                       "new issue. Its content is not changed; run the command again after applying to see any "
                       "differences as an update.")
        if o.get("result"):
            out.append(f"\n**Result:** {o['result']}")
        if o.get("error"):
            out.append(f"\n**Error:** {o['error']}")
    return "\n".join(out) + "\n"


def summary_text(draft: Draft) -> str:
    lines = [f"Draft {draft.id}: {draft.data['title']} — {len(draft.ops)} change(s), nothing written yet."]
    if getattr(draft, "superseded", None):
        lines.append(f"  (Replaces older pending draft(s) {', '.join(draft.superseded)}, which can no longer be applied.)")
    for o in draft.ops:
        a, t = describe(o)
        lines.append(f"  {o['n']:>2}. {a}: {t}")
    lines.append(f"Review:  bin/pmo drafts show {draft.id}   (full content: {draft.path / 'preview.md'})")
    lines.append(f"Apply:   bin/pmo drafts apply {draft.id}")
    return "\n".join(lines)


# =========================================================================== applying


def apply(draft: Draft, *, jira, conf, store: Store, state_dir: Path, force: bool = False,
          max_age_days: float | None = None, log=print) -> bool:
    """Apply pending operations in order. Stops at the first failure. Returns True if all done."""
    if draft.data["status"] == "discarded":
        raise DraftError(f"Draft {draft.id} was discarded.")
    if draft.data["status"] == "superseded":
        raise DraftError(f"Draft {draft.id} was superseded by {draft.data.get('superseded_by')}; "
                         "review and apply that one instead.")
    if not force and draft.expired(max_age_days):
        raise DraftError(f"Draft {draft.id} is {draft.age_days():.1f} days old (limit {max_age_days:g}). Re-run "
                         f"`{draft.data['command']}` for a fresh draft, or apply with --force after re-checking it.")
    if draft.data["status"] == "applied":
        log(f"Draft {draft.id} is already applied.")
        return True
    # Pre-flight: refuse before writing anything if a Confluence target is unowned.
    if not force:
        for o in draft.ops:
            if o["status"] != "done" and o["op"] == "confluence.page" and o["page_id"] and not o["owned"]:
                raise DraftError(f"Operation {o['n']} replaces Confluence page '{o['title']}', which pmo did not "
                                 "publish. Review the preview, then re-run with --force if that is intended.")
    ok = True
    for o in draft.ops:
        if o["status"] == "done":
            continue
        try:
            o["result"] = _apply_op(o, draft, jira=jira, conf=conf, store=store, state_dir=state_dir, force=force)
            o["status"] = "done"
            o.pop("error", None)
            a, t = describe(o)
            res = o["result"] if isinstance(o["result"], dict) else {}
            note = " (already existed in Jira: linked, not created)" if res.get("linked_existing") and \
                o["op"] == "jira.create" else ""
            log(f"  ✓ {o['n']:>2}. {a}: {t} → {res.get('key') or res.get('url') or ''}{note}")
        except Exception as e:  # stop here; remaining ops stay pending
            o["status"] = "failed"
            o["error"] = str(e)[:500]
            a, t = describe(o)
            log(f"  ✗ {o['n']:>2}. {a}: {t}: {o['error']}")
            ok = False
            break
        finally:
            draft.save()
    draft.data["status"] = "applied" if ok else "partial"
    draft.data["applied"] = _now() if ok else None
    draft.save()
    draft.write_preview()
    return ok


def _apply_op(o: dict, draft: Draft, *, jira, conf, store: Store, state_dir: Path, force: bool) -> dict:
    k = o["op"]
    body = draft.body(o)
    if k == "jira.create":
        idn = o.get("identity")
        key = o.get("created_key")  # set if an earlier attempt created the issue but failed afterwards
        if idn and not key:
            found = jira.find_by_global_ids([idn["global_id"]]).get(idn["global_id"])
            if found:
                if o.get("mapping"):
                    m = o["mapping"]
                    store.set_mapping(m["kind"], m["local_id"], found, jira.browse_url(found), "")
                return {"key": found, "url": jira.browse_url(found), "linked_existing": True}
        if not key:
            parent = o["parent"]
            if isinstance(parent, str) and parent.startswith("@"):
                parent = (draft.ops[int(parent[1:]) - 1].get("result") or {}).get("key")
                if not parent:
                    raise DraftError("parent epic was not created")
            key = jira.create_issue(o["issue_type"], o["summary"], body or "", labels=o["labels"], parent=parent,
                                    points=o["points"], priority=o["priority"])
            o["created_key"] = key
            draft.save()  # never create twice, even if the identity link below fails
        url = jira.browse_url(key)
        if idn:
            # Required, not best-effort: without it the issue can't be recognised later. On failure the op stays
            # retryable and the retry only re-adds the link.
            jira.add_remote_link(key, idn["url"], idn["title"], idn["global_id"], "specified by")
        if o.get("mapping"):
            m = o["mapping"]
            store.set_mapping(m["kind"], m["local_id"], key, url, m.get("hash", ""))
        return {"key": key, "url": url}
    if k == "jira.update":
        current = jira.get_issue(o["key"])
        if not force and o["expect_updated"] and current.get("updated") != o["expect_updated"]:
            raise DraftError(f"{o['key']} changed in Jira since this draft was made "
                             f"({o['expect_updated']} → {current.get('updated')}). Re-run the command for a fresh "
                             "draft, or apply with --force to overwrite.")
        jira.update_issue(o["key"], summary=o["summary"], description_md=body, labels=o["labels"], points=o["points"])
        if o.get("identity"):
            idn = o["identity"]
            jira.add_remote_link(o["key"], idn["url"], idn["title"], idn["global_id"], "specified by")
        if o.get("mapping"):
            m = o["mapping"]
            store.set_mapping(m["kind"], m["local_id"], o["key"], jira.browse_url(o["key"]), m.get("hash", ""))
        return {"key": o["key"]}
    if k == "jira.comment":
        jira.add_comment(o["key"], body or "")
        return {"key": o["key"]}
    if k == "jira.label":
        jira.add_label(o["key"], o["label"])
        return {"key": o["key"]}
    if k == "confluence.page":
        if conf is None:
            raise DraftError("Confluence is not configured")
        storage = md_to_storage(body or "")
        if o["page_id"]:
            cur = conf.get_page(o["page_id"])
            if not force and cur["version"] != o["expect_version"]:
                raise DraftError(f"Page '{o['title']}' was edited since this draft was made (version "
                                 f"{o['expect_version']} → {cur['version']}). Re-run the command for a fresh draft, "
                                 "or apply with --force to overwrite.")
            res = conf.update_page(o["page_id"], o["title"], storage, cur["version"], "Updated by pmo")
        else:
            if not force and conf.find_page(o["title"]):
                raise DraftError(f"A page titled '{o['title']}' appeared since this draft was made. "
                                 "Re-run the command for a fresh draft.")
            res = conf.create_page(o["title"], storage, getattr(conf, "default_parent", None))
        try:
            conf.add_labels(res["id"], o["labels"])
        except Exception:
            pass
        pub = published_dir(state_dir)
        pub.mkdir(parents=True, exist_ok=True)
        (pub / f"{res['id']}.md").write_text(body or "")
        if o.get("mapping_id"):
            store.set_mapping("confluence", o["mapping_id"], res["id"], res["url"])
        return {"id": res["id"], "url": res["url"]}
    if k == "local.link":
        m = o["mapping"]
        store.set_mapping(m["kind"], m["local_id"], o["key"], jira.browse_url(o["key"]), "")
        return {"key": o["key"], "linked_existing": True}
    if k == "local.nudged":
        nudged = store.get_meta("nudged", {}) or {}
        nudged.update({key: o["day"] for key in o["keys"]})
        store.set_meta("nudged", nudged)
        return {"keys": len(o["keys"])}
    raise DraftError(f"unknown operation {k}")


def discard(draft: Draft) -> None:
    if draft.data["status"] == "applied":
        raise DraftError(f"Draft {draft.id} is already applied; nothing to discard.")
    draft.data["status"] = "discarded"
    draft.save()
    draft.write_preview()


def purge(state_dir: Path, keep_days: int = 30) -> int:
    """Delete applied/discarded drafts older than keep_days. Returns count removed."""
    n = 0
    cutoff = datetime.now(timezone.utc).timestamp() - keep_days * 86400
    for dr in list_drafts(state_dir):
        if dr.data["status"] in ("applied", "discarded", "superseded") and dr.path.stat().st_mtime < cutoff:
            shutil.rmtree(dr.path)
            n += 1
    return n
