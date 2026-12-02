"""`pmo` command line interface. Run `python -m pmo --help`."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config, validate
from .drafts import DraftError
from .http import HttpError
from .store import RAID_KINDS, Store

CONFIG_TEMPLATE = """# pmo configuration. Secrets are NOT stored here: set the env vars named below.
backend = "{backend}"   # "atlassian" for real Jira/Confluence, "local" for the offline sandbox
state_dir = ".pmo"

[project]
name = "{name}"
key = "{key}"                     # Jira project key
start_date = "{start}"
target_date = "{target}"
team = ["Ada", "Grace", "Linus", "Margaret"]   # display names exactly as in Jira
checkin_cadence = "daily"         # daily | weekly
milestones = [
  {{ name = "Beta", date = "{beta}" }},
  {{ name = "GA", date = "{target}" }},
]

[jira]
base_url = "https://your-site.atlassian.net"
deployment = "cloud"              # cloud | server (Data Center)
auth = "basic"                    # basic = email + API token, bearer = personal access token
email_env = "JIRA_EMAIL"
token_env = "JIRA_API_TOKEN"
board_id = 0                      # set to enable sprint velocity / say-do
# scope_jql = "project = {key} AND labels = pmo"
story_points_field = "customfield_10016"
epic_link = "parent"              # Data Center: the Epic Link field id, e.g. "customfield_10014"
blocked_statuses = ["Blocked"]
# priority_map = {{ Must = "High", Should = "Medium", Could = "Low" }}

[confluence]
base_url = "https://your-site.atlassian.net/wiki"
deployment = "cloud"
space_key = "{key}"
parent_page_id = ""               # page under which reports/specs are created
# email_env / token_env default to the Jira ones

[kpi]
throughput_weeks = 6
wip_limit_per_person = 3
stale_days = 5
blocked_days = 2
aging_wip_days = 10
checkin_window_days = 5

[align]
comment_on_issues = true
attention_label = "pmo-attention"

[drafts]
max_age_days = 3                  # older drafts need --force to apply; re-run the command instead
"""


class Ctx:
    def __init__(self, args):
        self.args = args
        self.cfg = load_config(args.config)
        self.store = Store(self.cfg.state_dir)
        self.today = date.fromisoformat(args.today) if args.today else date.today()
        self._jira = self._conf = None
        self.command = "pmo " + " ".join(getattr(args, "_argv", []))

    @property
    def jira(self):
        if self._jira is None:
            from .backends import get_jira

            self._jira = get_jira(self.cfg)
        return self._jira

    @property
    def conf(self):
        if self._conf is None:
            from .backends import get_confluence

            self._conf = get_confluence(self.cfg)
        return self._conf

    def require_conf(self):
        if self.conf is None:
            raise SystemExit("Confluence is not configured (confluence.base_url). Use --out to write a file instead.")
        return self.conf

    def issues(self) -> list[dict]:
        return self.jira.search(self.cfg.scope_jql, changelog=True)

    def status_cats(self) -> dict[str, str]:
        try:
            return self.jira.status_categories()
        except Exception:
            return {}

    # ---------------------------------------------------------------- drafts
    # Nothing in the CLI writes to Jira or Confluence directly: writes are staged
    # in a draft, shown, and performed only by `pmo drafts apply <id>`.
    def draft(self, title: str, *supersede: str):
        """Start a draft. ``supersede`` keys name what it replaces: an older pending draft sharing a key is retired."""
        from .drafts import DraftBuilder

        return DraftBuilder(self.cfg.state_dir, self.store, title, self.command, set(supersede))

    def stage_page(self, builder, title: str, md: str, labels: list[str], mapping_id: str | None = None) -> None:
        builder.confluence_page(self.require_conf(), title, md, labels=labels, mapping_id=mapping_id)

    def finish(self, builder, *, brief: bool = False):
        """Save the draft and show it. Returns the Draft, or None if there was nothing to change."""
        from .drafts import summary_text

        d = builder.save()
        if d is None:
            print("No changes to draft: Jira/Confluence are already up to date.")
            if getattr(builder, "superseded", None):
                print(f"(Retired older pending draft(s) {', '.join(builder.superseded)}: they are no longer needed.)")
            return None
        if not brief:
            print((d.path / "preview.md").read_text())
        print(summary_text(d))
        return d


def out(obj, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, default=str))
    else:
        print(obj)


# ============================================================================ setup


def cmd_init(a) -> int:
    path = Path(a.path)
    if path.exists() and not a.force:
        print(f"{path} already exists (use --force to overwrite)")
        return 1
    today = date.today()
    path.write_text(CONFIG_TEMPLATE.format(
        backend="local" if a.local else "atlassian", name=a.name, key=a.key.upper(),
        start=(today - timedelta(weeks=6) if a.local else today).isoformat(),  # sandbox demo data spans 6 weeks
        target=(today + timedelta(weeks=12)).isoformat(), beta=(today + timedelta(weeks=8)).isoformat()))
    gi = path.parent / ".gitignore"
    lines = gi.read_text().splitlines() if gi.exists() else []
    if ".pmo/" not in lines:
        gi.write_text("\n".join(lines + [".pmo/"]) + "\n")
    print(f"Wrote {path}. Next: edit it, export credentials, then run `pmo doctor`.")
    return 0


def cmd_doctor(ctx: Ctx) -> int:
    cfg = ctx.cfg
    print(f"Config: {cfg.path or '(none found — using defaults)'}")
    print(f"Backend: {cfg.backend}   State: {ctx.store.path}")
    problems = validate(cfg)
    for p in problems:
        print(f"  ✗ {p}")
    ok = not problems
    if ok:
        try:
            me = ctx.jira.whoami()
            n = len(ctx.jira.search(cfg.scope_jql, limit=100))
            print(f"  ✓ Jira: authenticated as {me['name']}; scope JQL '{cfg.scope_jql}' matches ≥{n} issues")
        except Exception as e:
            ok = False
            print(f"  ✗ Jira: {e}")
        if ctx.conf is not None:
            try:
                me = ctx.conf.whoami()
                print(f"  ✓ Confluence: authenticated as {me['name']}; space {cfg.confluence.get('space_key') or 'sandbox'}")
                if cfg.backend != "local":
                    ctx.conf.space_id() if ctx.conf.cloud else None
            except Exception as e:
                ok = False
                print(f"  ✗ Confluence: {e}")
        else:
            print("  - Confluence: not configured (reports can still be written to files)")
    if not cfg.team:
        print("  ! project.team is empty — check-in compliance and capacity checks are disabled")
    print("OK" if ok else "Problems found.")
    return 0 if ok else 1


# ============================================================================ specs


def cmd_spec_new(ctx: Ctx) -> int:
    from .spec import load_brief, render_spec, slugify

    a = ctx.args
    brief = load_brief(a.brief) if a.brief else {}
    if a.title:
        brief["title"] = a.title
    brief.setdefault("jira_project", ctx.cfg.project["key"])
    brief.setdefault("target_date", ctx.cfg.project.get("target_date") or "TODO")
    md = render_spec(brief)
    dest = Path(a.out or f"specs/{slugify(brief.get('title', 'spec'))}.md")
    if dest.exists() and not a.force:
        print(f"{dest} exists (use --force)")
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(md)
    print(f"Wrote {dest}. Fill the TODOs, then `pmo spec lint {dest}`.")
    return 0


def cmd_spec_lint(ctx: Ctx) -> int:
    from .spec import lint_spec, parse_spec

    a = ctx.args
    spec = parse_spec(Path(a.file).read_text())
    res = lint_spec(spec, ctx.cfg.project.get("target_date") or None)
    if a.json:
        out(res, True)
    else:
        print(f"Spec: {spec.title}\nScore: {res['score']}/100   Ready for backlog: {'YES' if res['ready'] else 'NO'}")
        print(f"{res['requirements']} requirements in {res['epics']} epics, {res['points']:g} points estimated\n")
        for f in res["findings"]:
            print(f"  [{f['severity']:7}] {f['where'] + ': ' if f['where'] else ''}{f['message']}")
    return 0 if (res["ready"] or not a.strict) else 2


def cmd_spec_parse(ctx: Ctx) -> int:
    from dataclasses import asdict

    from .spec import parse_spec

    spec = parse_spec(Path(ctx.args.file).read_text())
    out({"title": spec.title, "slug": spec.slug, "epics": spec.epics, "milestones": spec.milestones,
         "metrics": spec.metrics, "requirements": [asdict(r) for r in spec.requirements]}, True)
    return 0


def _register_spec(ctx: Ctx, slug: str, path: str) -> None:
    specs = ctx.store.get_meta("specs", {}) or {}
    p = Path(path).resolve()
    try:
        rel = str(p.relative_to(ctx.cfg.root.resolve()))
    except ValueError:
        rel = str(p)
    specs[slug] = rel
    ctx.store.set_meta("specs", specs)


def cmd_spec_publish(ctx: Ctx) -> int:
    from .spec import parse_spec

    a = ctx.args
    md = Path(a.file).read_text()
    spec = parse_spec(md)
    _register_spec(ctx, spec.slug, a.file)
    # Annotate requirements with their Jira keys, if pushed.
    lines = []
    for ln in md.splitlines():
        lines.append(ln)
        for r in spec.requirements:
            if ln.startswith("####") and r.id in ln:
                m = ctx.store.get_mapping("jira", f"{spec.slug}:{r.id}")
                if m:
                    lines.append(f"_Jira: [{m['remote_id']}]({m['url']})_")
    title = a.title or f"Spec: {spec.title}"
    b = ctx.draft(f"Publish {title}", f"page:spec:{spec.slug}")
    ctx.stage_page(b, title, "\n".join(lines), ["pmo", "spec"], f"spec:{spec.slug}")
    ctx.finish(b)
    return 0


# ============================================================================ backlog


def cmd_backlog_plan(ctx: Ctx) -> int:
    from .backlog import plan
    from .spec import parse_spec

    p = plan(parse_spec(Path(ctx.args.file).read_text()))
    if ctx.args.json:
        out(p, True)
        return 0
    print(f"Backlog plan for '{p['spec']}': {p['stories']} stories, {p['points']:g} points")
    for e in p["epics"]:
        print(f"\nEPIC  {e['epic']}  ({e['points']:g} pts)")
        for s in e["stories"]:
            pts = f"{s['points']:g}" if s["points"] is not None else "?"
            print(f"  {s['id']:6} {s['title'][:60]:60} {s['priority'] or '-':7} {pts:>4} pts  AC:{s['acceptance']}")
    if p["no_acceptance"]:
        print(f"\n! Missing acceptance criteria: {', '.join(p['no_acceptance'])}")
    if p["unestimated"]:
        print(f"! Unestimated: {', '.join(p['unestimated'])}")
    return 0


def cmd_backlog_push(ctx: Ctx) -> int:
    from .backlog import stage
    from .spec import lint_spec, parse_spec

    a = ctx.args
    spec = parse_spec(Path(a.file).read_text())
    lint = lint_spec(spec)
    if not lint["ready"] and not a.force:
        print(f"Spec is not ready (score {lint['score']}, "
              f"{sum(1 for f in lint['findings'] if f['severity'] == 'error')} errors). "
              f"Run `pmo spec lint {a.file}` or pass --force.")
        return 2
    _register_spec(ctx, spec.slug, a.file)
    b = ctx.draft(f"Backlog for spec {spec.title}", f"backlog:{spec.slug}")
    actions = stage(ctx.cfg, ctx.store, ctx.jira, spec, b)
    created = sum(1 for x in actions if x["action"] == "create")
    updated = sum(1 for x in actions if x["action"] == "update")
    ctx.finish(b, brief=a.brief)
    for x in actions:
        if x["action"] == "missing":
            print(f"! {x['key']} ({x['summary']}) is mapped but no longer found in Jira — not recreated.")
    linked = sum(1 for x in actions if x["action"] == "link")
    print(f"{created} to create, {updated} to update, "
          + (f"{linked} to link to existing issues, " if linked else "")
          + f"{len(actions) - created - updated - linked} unchanged/skipped")
    return 0


def cmd_backlog_trace(ctx: Ctx) -> int:
    issues = {i["key"]: i for i in ctx.issues()}
    rows = [m for m in ctx.store.mappings("jira")]
    if not rows:
        print("No spec requirements have been pushed yet.")
        return 0
    print(f"{'Requirement':40} {'Jira':10} {'Status':14} Assignee")
    for m in rows:
        i = issues.get(m["remote_id"])
        print(f"{m['local_id'][:40]:40} {m['remote_id']:10} {(i or {}).get('status', '(not in scope)'):14} "
              f"{(i or {}).get('assignee') or '—'}")
    return 0


# ============================================================================ check-ins


def cmd_checkin_add(ctx: Ctx) -> int:
    from .checkin import build_checkin, jira_comment, parse_checkin_text

    a = ctx.args
    fields = {"done": a.done or "", "next": a.next or "", "blockers": a.blockers or "", "confidence": a.confidence}
    person = a.person
    if a.file or a.stdin:
        text = sys.stdin.read() if a.stdin else Path(a.file).read_text()
        parsed = parse_checkin_text(text)
        person = person or parsed["person"]
        for k in ("done", "next", "blockers"):
            fields[k] = fields[k] or parsed[k]
        fields["confidence"] = fields["confidence"] or parsed["confidence"]
    if not person:
        print("--person is required (or include 'Person: <name>' in the text)")
        return 1
    c = build_checkin(person, a.day or ctx.today.isoformat(), fields["done"], fields["next"], fields["blockers"],
                      fields["confidence"], source="file" if a.file else "stdin" if a.stdin else "cli")
    if ctx.cfg.team and person.lower() not in {t.lower() for t in ctx.cfg.team}:
        print(f"! {person} is not in project.team — compliance tracking will ignore them")
    cid = ctx.store.add_checkin(c)
    print(f"Check-in #{cid} recorded for {c['person']} on {c['day']}"
          + (f" (issues: {', '.join(c['issues'])})" if c["issues"] else ""))
    if c["blockers"]:
        print(f"  Blocker noted: {c['blockers']}")
    if a.sync and c["issues"]:
        b = ctx.draft(f"Check-in from {c['person']} {c['day']}")
        for key in c["issues"]:
            b.jira_comment(key, jira_comment(c))
        ctx.finish(b)
    return 0


def cmd_checkin_list(ctx: Ctx) -> int:
    a = ctx.args
    since = (ctx.today - timedelta(days=a.days)).isoformat()
    rows = ctx.store.checkins(since=since, person=a.person)
    if a.json:
        out(rows, True)
        return 0
    for c in rows:
        print(f"{c['day']} {c['person']:12} conf={c['confidence'] or '-'}  done: {c['done'][:60]!r}  "
              f"next: {c['next'][:40]!r}  blockers: {c['blockers'][:40] or '-'}")
    if not rows:
        print("No check-ins in range.")
    return 0


def cmd_checkin_missing(ctx: Ctx) -> int:
    from .checkin import missing

    w = int(ctx.cfg.kpi["checkin_window_days"])
    rows = ctx.store.checkins(since=(ctx.today - timedelta(days=w * 2)).isoformat())
    gaps = missing(ctx.cfg.team, rows, ctx.cfg.project.get("checkin_cadence", "daily"), ctx.today,
                   1 if ctx.args.today_only else w)
    if not ctx.cfg.team:
        print("project.team is empty — nothing to check.")
    elif not gaps:
        print("Everyone has checked in. ✅")
    for p, d in gaps.items():
        print(f"{p}: missing {', '.join(d)}")
    return 0


def cmd_checkin_digest(ctx: Ctx) -> int:
    from .checkin import digest_markdown, missing, summarize

    a = ctx.args
    since = (ctx.today - timedelta(days=a.days)).isoformat()
    rows = ctx.store.checkins(since=since)
    gaps = missing(ctx.cfg.team, rows, ctx.cfg.project.get("checkin_cadence", "daily"), ctx.today,
                   int(ctx.cfg.kpi["checkin_window_days"]))
    md = digest_markdown(summarize(rows), gaps, since, ctx.today.isoformat())
    print(md)
    if a.publish:
        monday = ctx.today - timedelta(days=ctx.today.weekday())
        title = f"{ctx.cfg.project['name']} check-ins — week of {monday.isoformat()}"
        b = ctx.draft(f"Publish {title}", f"page:checkins:{monday.isoformat()}")
        ctx.stage_page(b, title, md, ["pmo", "checkin"], f"checkins:{monday.isoformat()}")
        ctx.finish(b)
    return 0


# ============================================================================ KPIs


def _compute(ctx: Ctx, with_velocity: bool = True):
    from .kpi import compute, sprint_velocity

    issues = ctx.issues()
    checkins = ctx.store.checkins(since=(ctx.today - timedelta(days=60)).isoformat())
    baseline = ctx.store.get_meta("baseline")
    vel = sprint_velocity(ctx.jira, ctx.cfg) if with_velocity and ctx.cfg.jira.get("board_id") else []
    m = compute(ctx.cfg, issues, checkins, today=ctx.today, status_cats=ctx.status_cats(), baseline=baseline,
                sprint_velocity=vel)
    if baseline is None and m["total_items"]:
        ctx.store.set_meta("baseline", {"day": ctx.today.isoformat(), "total_items": m["total_items"],
                                         "total_points": m["total_points"]})
        print(f"(No scope baseline existed — baselined at {m['total_items']} items / {m['total_points']:g} points.)",
              file=sys.stderr)
    return m, issues, checkins


def _snapshot_view(m: dict) -> dict:
    keep = ["overall", "rag", "total_items", "done_items", "total_points", "done_points", "pct_complete",
            "elapsed_pct", "schedule_variance_pct", "throughput_avg", "cycle_time_p50", "cycle_time_p85",
            "lead_time_p50", "wip", "scope_growth_pct", "added_last_7d", "readiness_pct", "open_bugs",
            "checkin_compliance_pct", "avg_confidence", "open_checkin_blockers"]
    snap = {k: m.get(k) for k in keep}
    snap["blocked"] = len(m["blocked"])
    fc = m.get("forecast") or {}
    snap["forecast_p85"] = fc.get("p85_date")
    snap["slip_days_p85"] = fc.get("slip_days_p85")
    return snap


def cmd_kpi(ctx: Ctx) -> int:
    from .kpi import kpi_table, sparkline

    a = ctx.args
    m, _, _ = _compute(ctx)
    prev = ctx.store.previous_snapshot(ctx.today.isoformat())
    if a.snapshot:
        ctx.store.save_snapshot(ctx.today.isoformat(), _snapshot_view(m))
    if a.json:
        out(m, True)
        return 0
    print(f"{ctx.cfg.project['name']} — KPIs {m['date']}   overall: {m['overall']}   "
          + "  ".join(f"{k}={v}" for k, v in m["rag"].items()))
    print(kpi_table(m, prev))
    print(f"\nThroughput/week: {sparkline(m['throughput_weekly'])} {m['throughput_weekly']}")
    fc = m.get("forecast")
    if fc:
        print(f"Forecast: P50 {fc['p50_date']}  P85 {fc['p85_date']}"
              + (f"  (target slip at P85: {fc['slip_days_p85']:+d} days)" if "slip_days_p85" in fc else ""))
    if m["blocked"]:
        print("Blocked: " + ", ".join(f"{b['key']}({b['days']}d)" for b in m["blocked"]))
    if a.snapshot:
        print(f"Snapshot saved for {ctx.today.isoformat()}.")
    return 0


def cmd_kpi_baseline(ctx: Ctx) -> int:
    m, _, _ = _compute(ctx, with_velocity=False)
    ctx.store.set_meta("baseline", {"day": ctx.today.isoformat(), "total_items": m["total_items"],
                                    "total_points": m["total_points"], "note": ctx.args.note or ""})
    print(f"Scope baseline set: {m['total_items']} items / {m['total_points']:g} points on {ctx.today}.")
    if ctx.args.note:
        ctx.store.add_raid("decision", f"Re-baselined scope: {m['total_items']} items", detail=ctx.args.note,
                           status="closed")
    return 0


def cmd_kpi_trend(ctx: Ctx) -> int:
    snaps = ctx.store.snapshots(ctx.args.limit)
    if not snaps:
        print("No snapshots yet. Run `pmo kpi --snapshot` or `pmo review`.")
        return 0
    cols = ["overall", "pct_complete", "throughput_avg", "cycle_time_p50", "wip", "blocked", "scope_growth_pct",
            "readiness_pct", "checkin_compliance_pct", "avg_confidence", "forecast_p85"]
    print("day         " + " ".join(f"{c[:12]:>12}" for c in cols))
    for s in snaps:
        print(f"{s['day']:12}" + " ".join(f"{str(s.get(c) if s.get(c) is not None else '—')[:12]:>12}" for c in cols))
    return 0


# ============================================================================ alignment / review


def cmd_align(ctx: Ctx) -> int:
    from .align import SEV_ORDER, check, findings_markdown, stage_nudges

    a = ctx.args
    m, issues, checkins = _compute(ctx, with_velocity=False)
    findings = check(ctx.cfg, ctx.store, issues, checkins, m, ctx.today)
    if a.json:
        out(findings, True)
    else:
        print(findings_markdown(findings))
    if a.apply:
        b = ctx.draft(f"Alignment nudges {ctx.today.isoformat()}", "nudges")
        stage_nudges(ctx.cfg, ctx.store, findings, b, ctx.today)
        print()
        ctx.finish(b)
    if a.fail_on:
        worst = min((SEV_ORDER[f["severity"]] for f in findings), default=99)
        if worst <= SEV_ORDER[a.fail_on]:
            return 3
    return 0


def _build_review(ctx: Ctx):
    from .align import check
    from .report import status_report

    a = ctx.args
    m, issues, checkins = _compute(ctx)
    prev = ctx.store.previous_snapshot(ctx.today.isoformat())
    findings = check(ctx.cfg, ctx.store, issues, checkins, m, ctx.today)
    raid_open = ctx.store.raid()
    decisions = [d for d in ctx.store.raid(kind="decision", status=None)
                 if d["created"][:10] >= (ctx.today - timedelta(days=14)).isoformat()]
    md = status_report(ctx.cfg, m, prev, issues, findings, checkins, raid_open, decisions, ctx.today)
    if not a.no_snapshot:
        ctx.store.save_snapshot(ctx.today.isoformat(), _snapshot_view(m))
    dest = Path(a.out) if a.out else ctx.cfg.state_dir / "reports" / f"status-{ctx.today.isoformat()}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(md)
    print(f"Report written to {dest}", file=sys.stderr)
    return md, findings


def _stage_report_pages(ctx: Ctx, b, md: str) -> None:
    name = ctx.cfg.project["name"]
    ctx.stage_page(b, f"{name} status report {ctx.today.isoformat()}", md, ["pmo", "status-report"],
                   f"report:{ctx.today.isoformat()}")
    if ctx.args.dashboard:
        ctx.stage_page(b, f"{name} — PMO dashboard", md, ["pmo", "dashboard"], "dashboard")


def cmd_review(ctx: Ctx) -> int:
    a = ctx.args
    md, _ = _build_review(ctx)
    if a.publish:
        b = ctx.draft(f"Status report {ctx.today.isoformat()}", "report")
        _stage_report_pages(ctx, b, md)
        ctx.finish(b, brief=a.quiet)  # the preview contains the full report
    elif not a.quiet:
        print(md)
    return 0


def cmd_cycle(ctx: Ctx) -> int:
    """The routine: snapshot KPIs, run alignment, write the report, and stage a draft of any Jira/Confluence writes."""
    from .align import stage_nudges

    a = ctx.args
    a.no_snapshot, a.out = False, None
    md, findings = _build_review(ctx)
    if a.publish or a.nudge:
        b = ctx.draft(f"PMO cycle {ctx.today.isoformat()}", *(["report"] if a.publish else []),
                      *(["nudges"] if a.nudge else []))
        if a.publish:
            _stage_report_pages(ctx, b, md)
        if a.nudge:
            stage_nudges(ctx.cfg, ctx.store, findings, b, ctx.today)
        ctx.finish(b, brief=True)
    snap = ctx.store.snapshots(1)[-1]
    print(f"Overall {snap['overall']} | {snap['pct_complete']}% complete | forecast P85 {snap['forecast_p85']} | "
          f"blocked {snap['blocked']}")
    return 0


# ============================================================================ RAID


def cmd_raid_add(ctx: Ctx) -> int:
    a = ctx.args
    rid = ctx.store.add_raid(a.kind, a.title, detail=a.detail or "", owner=a.owner or "", severity=a.severity,
                             due=a.due or "", status="closed" if a.kind == "decision" else "open")
    print(f"RAID #{rid} ({a.kind}) added: {a.title}")
    return 0


def cmd_raid_list(ctx: Ctx) -> int:
    from .report import raid_markdown

    a = ctx.args
    rows = ctx.store.raid(kind=a.kind, status=None if a.all else "open")
    out(rows, True) if a.json else print(raid_markdown(rows))
    return 0


def cmd_raid_update(ctx: Ctx) -> int:
    a = ctx.args
    ctx.store.update_raid(a.id, status=a.status, owner=a.owner, severity=a.severity, due=a.due, detail=a.detail)
    print(f"RAID #{a.id} updated.")
    return 0


def cmd_raid_publish(ctx: Ctx) -> int:
    from .report import raid_markdown

    parts = [f"# {ctx.cfg.project['name']} RAID log", "", f"_Updated {ctx.today.isoformat()} by pmo._"]
    for kind in RAID_KINDS:
        rows = ctx.store.raid(kind=kind, status=None)
        if rows:
            parts += ["", f"## {kind.capitalize()}s", "", raid_markdown(rows)]
    b = ctx.draft("Publish RAID log", "page:raid")
    ctx.stage_page(b, f"{ctx.cfg.project['name']} RAID log", "\n".join(parts), ["pmo", "raid"], "raid")
    ctx.finish(b)
    return 0


# ============================================================================ docs


def cmd_docs_new(ctx: Ctx) -> int:
    from .docs import render_template
    from .spec import slugify

    a = ctx.args
    md = render_template(a.kind, ctx.cfg, a.title)
    dest = Path(a.out or f"docs/{a.kind}-{slugify(a.title)}.md")
    if dest.exists() and not a.force:
        print(f"{dest} exists (use --force)")
        return 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(md)
    print(f"Wrote {dest}")
    return 0


def cmd_docs_publish(ctx: Ctx) -> int:
    a = ctx.args
    md = Path(a.file).read_text()
    title = a.title or next((l[2:].strip() for l in md.splitlines() if l.startswith("# ")), Path(a.file).stem)
    b = ctx.draft(f"Publish {title}", f"page:doc:{Path(a.file).as_posix()}")
    ctx.stage_page(b, title, md, ["pmo"] + (a.label or []), f"doc:{Path(a.file).as_posix()}")
    ctx.finish(b)
    return 0


def cmd_docs_release_notes(ctx: Ctx) -> int:
    from .docs import release_notes

    a = ctx.args
    since = a.since or (ctx.today - timedelta(days=14)).isoformat()
    md = release_notes(ctx.cfg, ctx.issues(), since, ctx.today.isoformat(), a.title or "")
    print(md)
    if a.publish:
        title = a.title or f"{ctx.cfg.project['name']} release notes {ctx.today.isoformat()}"
        b = ctx.draft(f"Publish {title}", f"page:release-notes:{title}")
        ctx.stage_page(b, title, md, ["pmo", "release-notes"], f"release-notes:{title}")
        print()
        ctx.finish(b, brief=True)  # notes were printed above
    return 0


# ============================================================================ drafts


def cmd_drafts_list(ctx: Ctx) -> int:
    from .drafts import describe, list_drafts

    max_age = ctx.cfg.data["drafts"]["max_age_days"]
    rows = list_drafts(ctx.cfg.state_dir)
    if not ctx.args.all:
        rows = [d for d in rows if d.data["status"] in ("pending", "partial")]
    if not rows:
        print("No pending drafts." if not ctx.args.all else "No drafts.")
        return 0
    for d in rows:
        kinds = sorted({describe(o)[0].split(":")[0] for o in d.ops})
        print(f"{d.id:5} {d.display_status(max_age):10} {d.age_days():4.1f}d  {d.data['title']}  "
              f"({len(d.ops)} change(s): {'; '.join(kinds)[:80]})")
    if any(d.expired(max_age) for d in rows):
        print(f"\nExpired drafts are older than {max_age:g} days: re-run their command for a fresh draft.")
    return 0


def cmd_drafts_show(ctx: Ctx) -> int:
    from .drafts import load_draft

    d = load_draft(ctx.cfg.state_dir, ctx.args.id)
    print(d.write_preview().read_text())
    return 0


def cmd_drafts_apply(ctx: Ctx) -> int:
    from .drafts import apply, load_draft

    d = load_draft(ctx.cfg.state_dir, ctx.args.id)
    print(f"Applying draft {d.id}: {d.data['title']}")
    ok = apply(d, jira=ctx.jira, conf=ctx.conf, store=ctx.store, state_dir=ctx.cfg.state_dir, force=ctx.args.force,
               max_age_days=ctx.cfg.data["drafts"]["max_age_days"])
    if ok:
        print(f"Draft {d.id} applied.")
        return 0
    print(f"Draft {d.id} stopped at a failure. Fix it, then re-run `pmo drafts apply {d.id}` to continue "
          "(completed changes are not repeated).")
    return 4


def cmd_drafts_purge(ctx: Ctx) -> int:
    from .drafts import purge

    n = purge(ctx.cfg.state_dir, ctx.args.days)
    print(f"Removed {n} applied/discarded/superseded draft folder(s) older than {ctx.args.days} days.")
    return 0


def cmd_drafts_discard(ctx: Ctx) -> int:
    from .drafts import discard, load_draft

    d = load_draft(ctx.cfg.state_dir, ctx.args.id)
    discard(d)
    print(f"Draft {d.id} discarded. Nothing was written.")
    return 0


# ============================================================================ sandbox


def cmd_sandbox(ctx: Ctx) -> int:
    a = ctx.args
    if ctx.cfg.backend != "local":
        print("sandbox commands need backend = \"local\" in pmo.toml")
        return 1
    from .sandbox import LocalJira, seed_demo

    if a.sandbox_cmd == "seed":
        jira = seed_demo(ctx.cfg)
        print(f"Seeded {len(jira.issues)} issues into the sandbox.")
        if a.checkins:
            _seed_checkins(ctx)
    elif a.sandbox_cmd == "move":
        LocalJira(ctx.cfg).move(a.key, a.status, assignee=a.assignee)
        print(f"{a.key} → {a.status}")
    return 0


def _seed_checkins(ctx: Ctx) -> None:
    import random

    from .checkin import build_checkin, working_days

    rng = random.Random(3)
    issues = [i for i in ctx.issues() if i["category"] == "inprogress"]
    team = ctx.cfg.team or ["Ada", "Grace", "Linus", "Margaret"]
    n = 0
    for d in working_days(ctx.today, 5):
        for p in team:
            if rng.random() < 0.15:
                continue  # missed check-in
            mine = [i for i in issues if i["assignee"] == p] or issues
            i = rng.choice(mine)
            blk = f"Waiting on API keys from vendor for {i['key']}" if rng.random() < 0.12 else ""
            ctx.store.add_checkin(build_checkin(p, d.isoformat(), f"Progress on {i['key']} {i['summary']}",
                                                f"Continue {i['key']}", blk, rng.choice([3, 4, 4, 5, 2])))
            n += 1
    print(f"Seeded {n} check-ins.")


# ============================================================================ parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pmo", description="End-to-end project management on Jira + Confluence.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", help="path to pmo.toml (default: search upwards, or $PMO_CONFIG)")
    p.add_argument("--today", help="override today's date (YYYY-MM-DD) for back-dated runs")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="write a starter pmo.toml")
    s.add_argument("--name", default="My Project")
    s.add_argument("--key", default="PROJ")
    s.add_argument("--local", action="store_true", help="use the offline sandbox backend")
    s.add_argument("--path", default="pmo.toml")
    s.add_argument("--force", action="store_true")

    sub.add_parser("doctor", help="validate config and test Jira/Confluence connectivity")

    # spec
    sp = sub.add_parser("spec", help="generate, lint, parse and publish specs").add_subparsers(dest="spec_cmd", required=True)
    s = sp.add_parser("new", help="create a spec from the template (optionally from a brief .toml/.json)")
    s.add_argument("--title")
    s.add_argument("--brief")
    s.add_argument("--out")
    s.add_argument("--force", action="store_true")
    s = sp.add_parser("lint", help="score a spec for implementation readiness")
    s.add_argument("file")
    s.add_argument("--json", action="store_true")
    s.add_argument("--strict", action="store_true", help="exit 2 if not ready")
    s = sp.add_parser("parse", help="print the structured requirements as JSON")
    s.add_argument("file")
    s = sp.add_parser("publish", help="publish/update the spec page in Confluence")
    s.add_argument("file")
    s.add_argument("--title")

    # backlog
    bp = sub.add_parser("backlog", help="spec → Jira epics/stories").add_subparsers(dest="backlog_cmd", required=True)
    s = bp.add_parser("plan", help="preview epics/stories derived from a spec")
    s.add_argument("file")
    s.add_argument("--json", action="store_true")
    s = bp.add_parser("push", help="draft Jira creates/updates from a spec (apply with `pmo drafts apply`)")
    s.add_argument("file")
    s.add_argument("--brief", action="store_true", help="print only the change summary, not every description")
    s.add_argument("--force", action="store_true", help="push even if the spec lint is not ready")
    bp.add_parser("trace", help="requirement → Jira → status traceability")

    # checkin
    cp = sub.add_parser("checkin", help="team status check-ins").add_subparsers(dest="checkin_cmd", required=True)
    s = cp.add_parser("add", help="record a check-in")
    s.add_argument("--person")
    s.add_argument("--done")
    s.add_argument("--next")
    s.add_argument("--blockers")
    s.add_argument("--confidence", type=int, help="1 (won't make it) – 5 (certain)")
    s.add_argument("--day", help="YYYY-MM-DD (default today)")
    s.add_argument("--file", help="parse a free-form check-in from a file")
    s.add_argument("--stdin", action="store_true", help="parse a free-form check-in from stdin")
    s.add_argument("--sync", action="store_true", help="draft a comment on each referenced Jira issue")
    s = cp.add_parser("list")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--person")
    s.add_argument("--json", action="store_true")
    s = cp.add_parser("missing", help="who hasn't checked in")
    s.add_argument("--today-only", action="store_true")
    s = cp.add_parser("digest", help="team digest (optionally publish to Confluence)")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--publish", action="store_true", help="draft the Confluence page (apply with `pmo drafts apply`)")

    # kpi
    s = sub.add_parser("kpi", help="compute KPIs (subcommands: baseline, trend)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--snapshot", action="store_true", help="save today's snapshot for trend tracking")
    kp = s.add_subparsers(dest="kpi_cmd")
    k = kp.add_parser("baseline", help="set the scope baseline to current scope")
    k.add_argument("--note", help="reason; also logged as a RAID decision")
    k = kp.add_parser("trend", help="show KPI snapshots over time")
    k.add_argument("--limit", type=int, default=20)

    s = sub.add_parser("align", help="alignment checks across spec, Jira, check-ins and RAID")
    s.add_argument("--json", action="store_true")
    s.add_argument("--apply", action="store_true", help="draft comments + labels on affected Jira issues")
    s.add_argument("--fail-on", choices=["critical", "high", "medium", "low"], help="exit 3 if findings at/above")

    s = sub.add_parser("review", help="full progress review → status report")
    s.add_argument("--publish", action="store_true", help="draft the Confluence page(s)")
    s.add_argument("--dashboard", action="store_true", help="also draft an update to a standing dashboard page")
    s.add_argument("--out", help="write the report here (default .pmo/reports/status-<date>.md)")
    s.add_argument("--no-snapshot", action="store_true")
    s.add_argument("--quiet", action="store_true")

    s = sub.add_parser("cycle", help="routine run: snapshot + align + report (cron-friendly)")
    s.add_argument("--publish", action="store_true", help="draft the Confluence page (apply with `pmo drafts apply`)")
    s.add_argument("--dashboard", action="store_true")
    s.add_argument("--nudge", action="store_true", help="draft comments/labels on issues that need attention")

    rp = sub.add_parser("raid", help="risks, assumptions, issues, dependencies, decisions, actions").add_subparsers(
        dest="raid_cmd", required=True)
    s = rp.add_parser("add")
    s.add_argument("kind", choices=RAID_KINDS)
    s.add_argument("title")
    s.add_argument("--detail")
    s.add_argument("--owner")
    s.add_argument("--severity", default="medium", choices=["low", "medium", "high", "critical"])
    s.add_argument("--due")
    s = rp.add_parser("list")
    s.add_argument("--kind", choices=RAID_KINDS)
    s.add_argument("--all", action="store_true")
    s.add_argument("--json", action="store_true")
    s = rp.add_parser("update")
    s.add_argument("id", type=int)
    s.add_argument("--status", choices=["open", "closed", "mitigated", "accepted"])
    s.add_argument("--owner")
    s.add_argument("--severity", choices=["low", "medium", "high", "critical"])
    s.add_argument("--due")
    s.add_argument("--detail")
    rp.add_parser("publish", help="publish the RAID log to Confluence")

    dp = sub.add_parser("docs", help="Confluence documents").add_subparsers(dest="docs_cmd", required=True)
    s = dp.add_parser("new", help="create a doc from a template")
    s.add_argument("kind", choices=["charter", "adr", "meeting", "retro", "runbook"])
    s.add_argument("--title", required=True)
    s.add_argument("--out")
    s.add_argument("--force", action="store_true")
    s = dp.add_parser("publish", help="publish any Markdown file to Confluence (create or update by title)")
    s.add_argument("file")
    s.add_argument("--title")
    s.add_argument("--label", action="append")
    s = dp.add_parser("release-notes", help="release notes from Jira items completed in a period")
    s.add_argument("--since")
    s.add_argument("--title")
    s.add_argument("--publish", action="store_true", help="draft the Confluence page (apply with `pmo drafts apply`)")

    dr = sub.add_parser("drafts", help="review and apply staged Jira/Confluence changes").add_subparsers(
        dest="drafts_cmd", required=True)
    s = dr.add_parser("list", help="pending drafts")
    s.add_argument("--all", action="store_true", help="include applied and discarded drafts")
    s = dr.add_parser("show", help="full preview: content, diffs, targets")
    s.add_argument("id")
    s = dr.add_parser("apply", help="write the draft to Jira/Confluence")
    s.add_argument("id")
    s.add_argument("--force", action="store_true",
                   help="apply even if the draft is expired, the target changed since drafting, "
                        "or the page was not published by pmo")
    s = dr.add_parser("discard", help="drop a draft without writing anything")
    s.add_argument("id")
    s = dr.add_parser("purge", help="delete old applied/discarded/superseded draft folders")
    s.add_argument("--days", type=int, default=30)

    sb = sub.add_parser("sandbox", help="offline sandbox (backend = local)").add_subparsers(dest="sandbox_cmd",
                                                                                           required=True)
    s = sb.add_parser("seed", help="load a realistic demo project")
    s.add_argument("--checkins", action="store_true", help="also seed a week of check-ins")
    s = sb.add_parser("move", help="transition an issue")
    s.add_argument("key")
    s.add_argument("status", choices=["To Do", "In Progress", "In Review", "Blocked", "Done"])
    s.add_argument("--assignee")
    return p


DISPATCH = {
    ("doctor", None): cmd_doctor,
    ("spec", "new"): cmd_spec_new, ("spec", "lint"): cmd_spec_lint, ("spec", "parse"): cmd_spec_parse,
    ("spec", "publish"): cmd_spec_publish,
    ("backlog", "plan"): cmd_backlog_plan, ("backlog", "push"): cmd_backlog_push, ("backlog", "trace"): cmd_backlog_trace,
    ("checkin", "add"): cmd_checkin_add, ("checkin", "list"): cmd_checkin_list,
    ("checkin", "missing"): cmd_checkin_missing, ("checkin", "digest"): cmd_checkin_digest,
    ("kpi", None): cmd_kpi, ("kpi", "baseline"): cmd_kpi_baseline, ("kpi", "trend"): cmd_kpi_trend,
    ("align", None): cmd_align, ("review", None): cmd_review, ("cycle", None): cmd_cycle,
    ("raid", "add"): cmd_raid_add, ("raid", "list"): cmd_raid_list, ("raid", "update"): cmd_raid_update,
    ("raid", "publish"): cmd_raid_publish,
    ("docs", "new"): cmd_docs_new, ("docs", "publish"): cmd_docs_publish,
    ("docs", "release-notes"): cmd_docs_release_notes,
    ("drafts", "list"): cmd_drafts_list, ("drafts", "show"): cmd_drafts_show,
    ("drafts", "apply"): cmd_drafts_apply, ("drafts", "discard"): cmd_drafts_discard,
    ("drafts", "purge"): cmd_drafts_purge,
    ("sandbox", "seed"): cmd_sandbox, ("sandbox", "move"): cmd_sandbox,
}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = build_parser().parse_args(argv)
    args._argv = argv
    if args.cmd == "init":
        return cmd_init(args)
    sub = getattr(args, f"{args.cmd}_cmd", None)
    fn = DISPATCH.get((args.cmd, sub))
    if fn is None:
        print(f"unknown command {args.cmd} {sub}")
        return 1
    try:
        ctx = Ctx(args)
        try:
            return fn(ctx) or 0
        finally:
            ctx.store.close()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 1
    except HttpError as e:
        print(f"API error: {e}", file=sys.stderr)
        if e.status in (401, 403):
            print("Check your credentials env vars and permissions (`pmo doctor`).", file=sys.stderr)
        return 1
    except DraftError as e:
        print(f"Draft error: {e}", file=sys.stderr)
        return 4
    except FileNotFoundError as e:
        print(f"File not found: {e.filename}", file=sys.stderr)
        return 1
