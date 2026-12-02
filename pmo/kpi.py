"""KPI engine: delivery, flow, quality, schedule forecast and team health.

Pure functions over normalised issues and check-ins so they are easy to test.
"""

from __future__ import annotations

import random
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from .checkin import compliance, summarize
from .config import Config

AC_PATTERN = re.compile(r"acceptance criteria|\bgiven\b.+\bwhen\b|\bthen\b", re.I | re.S)


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    # Jira: 2024-01-02T10:20:30.000+0000 -> make offset ISO compatible
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = datetime.fromisoformat(s[:10])
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def percentile(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def is_blocked(i: dict, cfg: Config) -> bool:
    j = cfg.jira
    blocked_statuses = {s.lower() for s in j.get("blocked_statuses", [])}
    blocked_labels = {l.lower() for l in j.get("blocked_labels", [])}
    return (i["category"] != "done") and (
        i["status"].lower() in blocked_statuses or bool(blocked_labels & {l.lower() for l in i["labels"]})
        or i.get("flagged", False)
    )


def has_acceptance(i: dict) -> bool:
    return bool(AC_PATTERN.search(i.get("description") or ""))


def work_start(i: dict, cats: dict[str, str]) -> datetime | None:
    for t in i.get("transitions", []):
        if cats.get((t["to"] or "").lower(), "todo") in ("inprogress", "done"):
            return parse_ts(t["at"])
    return None


def monte_carlo(remaining: int, weekly: list[int], sims: int, seed: int) -> dict | None:
    if remaining <= 0:
        return {"p50_weeks": 0, "p85_weeks": 0, "p95_weeks": 0}
    if not weekly or sum(weekly) == 0:
        return None
    rng = random.Random(seed)
    results = []
    for _ in range(sims):
        left, weeks = remaining, 0
        while left > 0 and weeks < 520:
            left -= rng.choice(weekly)
            weeks += 1
        results.append(weeks)
    return {"p50_weeks": percentile(results, 50), "p85_weeks": percentile(results, 85),
            "p95_weeks": percentile(results, 95)}


def _rag(value: float | None, amber: float, red: float, higher_is_worse: bool = True) -> str:
    if value is None:
        return "GREY"
    if higher_is_worse:
        return "RED" if value >= red else "AMBER" if value > amber else "GREEN"
    return "RED" if value < red else "AMBER" if value < amber else "GREEN"


def compute(cfg: Config, issues: list[dict], checkins: list[dict], *, today: date | None = None,
            status_cats: dict[str, str] | None = None, baseline: dict | None = None,
            sprint_velocity: list[dict] | None = None) -> dict:
    today = today or date.today()
    now = datetime.combine(today, datetime.max.time()).replace(tzinfo=timezone.utc)
    k = cfg.kpi
    th = k["thresholds"]
    cats = status_cats or {}
    epic_type = cfg.jira["issue_types"]["epic"].lower()
    bug_type = cfg.jira["issue_types"]["bug"].lower()
    items = [i for i in issues if i["type"].lower() != epic_type]
    done = [i for i in items if i["category"] == "done"]
    doing = [i for i in items if i["category"] == "inprogress"]
    todo = [i for i in items if i["category"] == "todo"]

    # ---------------------------------------------------------------- progress
    total_pts = sum(i["points"] or 0 for i in items)
    done_pts = sum(i["points"] or 0 for i in done)
    estimated = [i for i in items if i["points"] is not None]
    use_points = bool(items) and len(estimated) / len(items) >= 0.7 and total_pts > 0
    pct_complete = (100 * done_pts / total_pts) if use_points else (100 * len(done) / len(items) if items else 0)

    # ---------------------------------------------------------------- throughput / velocity
    n_weeks = int(k["throughput_weeks"])
    week_end = now
    weekly_counts, weekly_points = [], []
    for w in range(n_weeks):
        hi = week_end - timedelta(weeks=w)
        lo = hi - timedelta(weeks=1)
        in_week = [i for i in done if (r := parse_ts(i["resolved"])) and lo < r <= hi]
        weekly_counts.append(len(in_week))
        weekly_points.append(sum(i["points"] or 0 for i in in_week))
    weekly_counts.reverse()
    weekly_points.reverse()

    # ---------------------------------------------------------------- flow
    cycle, lead = [], []
    horizon = now - timedelta(weeks=n_weeks * 2)
    for i in done:
        r = parse_ts(i["resolved"])
        if not r or r < horizon:
            continue
        c = parse_ts(i["created"])
        if c:
            lead.append((r - c).total_seconds() / 86400)
        s = work_start(i, cats)
        if s:
            cycle.append(max(0.0, (r - s).total_seconds() / 86400))
    aging, stale, blocked = [], [], []
    for i in doing:
        s = work_start(i, cats) or parse_ts(i["created"])
        age = (now - s).days if s else 0
        if age >= k["aging_wip_days"]:
            aging.append({"key": i["key"], "summary": i["summary"], "age_days": age, "assignee": i["assignee"]})
        # Staleness = no status change, so bot/PMO comments don't reset the clock.
        u = parse_ts(i["transitions"][-1]["at"]) if i.get("transitions") else parse_ts(i["updated"])
        if u and (now - u).days >= k["stale_days"]:
            stale.append({"key": i["key"], "summary": i["summary"], "idle_days": (now - u).days,
                          "assignee": i["assignee"]})
    for i in items:
        if is_blocked(i, cfg):
            since = next((parse_ts(t["at"]) for t in reversed(i.get("transitions", []))
                          if (t["to"] or "").lower() == i["status"].lower()), None) or parse_ts(i["updated"])
            blocked.append({"key": i["key"], "summary": i["summary"], "assignee": i["assignee"],
                            "days": (now - since).days if since else None})
    wip_by_person = Counter(i["assignee"] or "Unassigned" for i in doing)

    # ---------------------------------------------------------------- scope
    added_7d = [i for i in items if (c := parse_ts(i["created"])) and (now - c).days < 7]
    base_items = (baseline or {}).get("total_items")
    base_pts = (baseline or {}).get("total_points")
    if base_pts and use_points:
        scope_growth = round(100 * (total_pts - base_pts) / base_pts, 1)
    elif base_items:
        scope_growth = round(100 * (len(items) - base_items) / base_items, 1)
    else:
        scope_growth = None

    # ---------------------------------------------------------------- readiness / quality
    open_stories = [i for i in todo + doing]
    ready = [i for i in open_stories if has_acceptance(i) and i["points"] is not None and i["parent"]]
    readiness = round(100 * len(ready) / len(open_stories), 1) if open_stories else None
    bugs_open = [i for i in items if i["type"].lower() == bug_type and i["category"] != "done"]

    # ---------------------------------------------------------------- forecast
    remaining = len(todo) + len(doing)
    sims = int(k["forecast_simulations"])
    mc = monte_carlo(remaining, weekly_counts, sims, seed=today.toordinal())
    forecast = None
    target = cfg.project.get("target_date")
    if mc:
        p50 = today + timedelta(weeks=mc["p50_weeks"])
        p85 = today + timedelta(weeks=mc["p85_weeks"])
        forecast = {**mc, "p50_date": p50.isoformat(), "p85_date": p85.isoformat(), "remaining_items": remaining}
        if target:
            t = date.fromisoformat(str(target))
            forecast["slip_days_p50"] = (p50 - t).days
            forecast["slip_days_p85"] = (p85 - t).days
            forecast["days_to_target"] = (t - today).days
    elapsed_pct = None
    start = cfg.project.get("start_date")
    if start and target:
        s, t = date.fromisoformat(str(start)), date.fromisoformat(str(target))
        if t > s:
            elapsed_pct = round(100 * min(1, max(0, (today - s).days / (t - s).days)), 1)

    # ---------------------------------------------------------------- team
    window = int(k["checkin_window_days"])
    recent = [c for c in checkins if c["day"] >= (today - timedelta(days=window * 2)).isoformat()]
    summ = summarize(recent)
    comp = compliance(cfg.team, recent, cfg.project.get("checkin_cadence", "daily"), today, window)

    # ---------------------------------------------------------------- milestones
    milestones = []
    for m in cfg.project.get("milestones", []):
        try:
            d = date.fromisoformat(str(m["date"]))
        except (KeyError, ValueError):
            continue
        milestones.append({"name": m.get("name", "?"), "date": d.isoformat(), "days_left": (d - today).days})

    # ---------------------------------------------------------------- RAG
    slip = forecast.get("slip_days_p85") if forecast else None
    rag = {
        "schedule": "GREY" if slip is None else ("RED" if slip >= th["slip_red_days"] else
                                                 "AMBER" if slip > th["slip_amber_days"] else "GREEN"),
        "scope": _rag(scope_growth, th["scope_growth_amber_pct"], th["scope_growth_red_pct"]),
        "readiness": _rag(readiness, th["story_readiness_amber_pct"], th["story_readiness_red_pct"], False),
        "team": _rag(comp, th["checkin_compliance_amber_pct"], th["checkin_compliance_red_pct"], False),
        "flow": ("RED" if len([b for b in blocked if (b["days"] or 0) >= k["blocked_days"]]) >= 3
                 else "AMBER" if blocked or stale else "GREEN"),
    }
    if summ["avg_confidence"] is not None and summ["avg_confidence"] < k["min_confidence"] and rag["team"] == "GREEN":
        rag["team"] = "AMBER"
    order = {"RED": 3, "AMBER": 2, "GREEN": 1, "GREY": 0}
    overall = max(rag.values(), key=lambda v: order[v])
    if overall == "GREY":
        overall = "GREEN"

    return {
        "date": today.isoformat(),
        "overall": overall,
        "rag": rag,
        "total_items": len(items),
        "done_items": len(done),
        "inprogress_items": len(doing),
        "todo_items": len(todo),
        "total_points": total_pts,
        "done_points": done_pts,
        "pct_complete": round(pct_complete, 1),
        "progress_basis": "points" if use_points else "items",
        "elapsed_pct": elapsed_pct,
        "schedule_variance_pct": round(pct_complete - elapsed_pct, 1) if elapsed_pct is not None else None,
        "throughput_weekly": weekly_counts,
        "throughput_avg": round(sum(weekly_counts) / len(weekly_counts), 2) if weekly_counts else 0,
        "velocity_weekly_points": weekly_points,
        "sprint_velocity": sprint_velocity or [],
        "cycle_time_p50": percentile(cycle, 50),
        "cycle_time_p85": percentile(cycle, 85),
        "lead_time_p50": percentile(lead, 50),
        "lead_time_p85": percentile(lead, 85),
        "wip": len(doing),
        "wip_by_person": dict(wip_by_person),
        "aging_wip": sorted(aging, key=lambda x: -x["age_days"]),
        "stale": sorted(stale, key=lambda x: -x["idle_days"]),
        "blocked": blocked,
        "scope_growth_pct": scope_growth,
        "added_last_7d": len(added_7d),
        "readiness_pct": readiness,
        "open_bugs": len(bugs_open),
        "forecast": forecast,
        "milestones": milestones,
        "checkin_compliance_pct": comp,
        "avg_confidence": summ["avg_confidence"],
        "open_checkin_blockers": len(summ["open_blockers"]),
    }


def sprint_velocity(jira, cfg: Config, last_n: int = 6) -> list[dict]:
    """Completed points per closed sprint (requires jira.board_id)."""
    try:
        sprints = [s for s in jira.sprints("closed") if s.get("end")][-last_n:]
    except Exception:
        return []
    out = []
    for s in sprints:
        end = parse_ts(s["end"])
        issues = jira.sprint_issues(s["id"])
        pts = sum(i["points"] or 0 for i in issues
                  if i["category"] == "done" and (r := parse_ts(i["resolved"])) and end and r <= end + timedelta(hours=12))
        committed = sum(i["points"] or 0 for i in issues)
        out.append({"sprint": s["name"], "completed_points": pts, "committed_points": committed,
                    "say_do_pct": round(100 * pts / committed, 1) if committed else None})
    return out


KPI_LABELS = [
    ("pct_complete", "% complete", "{:.1f}%"),
    ("schedule_variance_pct", "Schedule variance (complete − elapsed)", "{:+.1f} pp"),
    ("throughput_avg", "Throughput (items/week)", "{:.2f}"),
    ("cycle_time_p50", "Cycle time P50 (days)", "{:.1f}"),
    ("cycle_time_p85", "Cycle time P85 (days)", "{:.1f}"),
    ("lead_time_p50", "Lead time P50 (days)", "{:.1f}"),
    ("wip", "Work in progress", "{}"),
    ("scope_growth_pct", "Scope growth vs baseline", "{:+.1f}%"),
    ("added_last_7d", "Items added last 7 days", "{}"),
    ("readiness_pct", "Backlog readiness (AC + estimate + epic)", "{:.1f}%"),
    ("open_bugs", "Open bugs", "{}"),
    ("checkin_compliance_pct", "Check-in compliance", "{:.1f}%"),
    ("avg_confidence", "Team confidence (1-5)", "{:.2f}"),
    ("open_checkin_blockers", "Blockers raised in check-ins", "{}"),
]

# For deltas: is a higher value good (+1) or bad (-1)?
KPI_DIRECTION = {"pct_complete": 1, "schedule_variance_pct": 1, "throughput_avg": 1, "cycle_time_p50": -1,
                 "cycle_time_p85": -1, "lead_time_p50": -1, "wip": 0, "scope_growth_pct": -1, "added_last_7d": 0,
                 "readiness_pct": 1, "open_bugs": -1, "checkin_compliance_pct": 1, "avg_confidence": 1,
                 "open_checkin_blockers": -1}


def fmt(v, pattern: str) -> str:
    if v is None:
        return "—"
    try:
        return pattern.format(v)
    except (ValueError, TypeError):
        return str(v)


def kpi_table(m: dict, prev: dict | None = None) -> str:
    rows = ["| KPI | Value | Δ vs last snapshot | Trend |", "|---|---|---|---|"]
    for key, label, pat in KPI_LABELS:
        v = m.get(key)
        delta, trend = "—", ""
        if prev and isinstance(v, (int, float)) and isinstance(prev.get(key), (int, float)):
            d = v - prev[key]
            delta = f"{d:+.1f}" if isinstance(d, float) else f"{d:+d}"
            direction = KPI_DIRECTION.get(key, 0)
            trend = "▲ better" if d * direction > 0 else "▼ worse" if d * direction < 0 else "■ flat"
        rows.append(f"| {label} | {fmt(v, pat)} | {delta} | {trend} |")
    return "\n".join(rows)


def sparkline(vals: list[float]) -> str:
    bars = "▁▂▃▄▅▆▇█"
    if not vals:
        return ""
    hi = max(vals) or 1
    return "".join(bars[min(7, int(v / hi * 7))] for v in vals)
