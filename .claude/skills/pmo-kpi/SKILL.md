---
name: pmo-kpi
description: Measure and interpret project KPIs from Jira and check-ins - % complete, throughput, velocity and say/do, cycle and lead time, WIP, blocked and stale work, scope growth, backlog readiness, check-in compliance, confidence, and a Monte Carlo completion forecast with RAG status. Use when the user asks about progress, metrics, KPIs, velocity, forecast, "are we on track", or trends.
---

# KPIs

```bash
bin/pmo kpi                # table + RAG + forecast (Δ vs the previous snapshot)
bin/pmo kpi --snapshot     # also store today's snapshot (review/cycle do this automatically)
bin/pmo kpi --json         # everything, including lists of blocked/stale/aging items
bin/pmo kpi trend          # snapshots over time
bin/pmo kpi baseline --note "why"   # reset the scope baseline (also logged as a RAID decision)
```

## Definitions

| KPI | Definition | Healthy signal |
|---|---|---|
| % complete | done points / total points (falls back to item counts if <70% of items are estimated) | rises every week |
| Schedule variance | % complete − % of timeline elapsed (start→target) | ≥ 0 |
| Throughput | items resolved per week, last `throughput_weeks` | stable or rising |
| Sprint velocity, say/do | completed vs committed points per closed sprint (needs `board_id`) | say/do ≥ 80% |
| Cycle time P50/P85 | first move to an in-progress status → resolved | low, with a tight P85 |
| Lead time | created → resolved | |
| WIP | items in progress (also per person vs `wip_limit_per_person`) | ≤ team size × limit |
| Aging WIP | in progress ≥ `aging_wip_days` | none |
| Stale | no status change for ≥ `stale_days` | none |
| Blocked | blocked status, blocked label, or flagged | 0 for longer than `blocked_days` |
| Scope growth | total points (or items) vs baseline | ≤ 10% |
| Backlog readiness | open items with acceptance criteria + estimate + epic | ≥ 80% |
| Check-in compliance | check-ins received / expected (team × cadence) | ≥ 80% |
| Team confidence | average of the latest 1-5 confidence per person | ≥ 3 |
| Forecast P50/P85 | Monte Carlo over weekly throughput for the remaining items | P85 ≤ target |

RAG dimensions: **schedule** (P85 slip vs target), **scope** (growth), **readiness**, **team**
(compliance + confidence), **flow** (blocked/stale). The overall status is the worst of these. Thresholds are in `[kpi.thresholds]`.

## Interpreting (what to tell the user)

Lead with the answer: "On track / at risk / off track, because …". Then:
- **Forecast vs target** at P85: the honest date. P50 is a coin flip; never promise it.
- **Trend beats level**: compare with the previous snapshot. One bad week is noise; three is a trend.
- Diagnose by linking metrics: falling throughput + rising WIP = too much in parallel (stop starting, start finishing).
  Rising cycle-time P85 = large or blocked items (split, swarm). Scope growth with a flat forecast = the date
  is slipping silently. Low readiness = next sprint will stall.
- Always give 1-3 concrete levers: cut scope (name Could/Should items), reduce WIP, unblock X, add capacity, or move the date.

Caveats to state when they apply: fewer than 3 weeks of throughput history; many unestimated items; scope JQL
that misses items; check-ins not yet adopted (compliance near 0 means the team signal is unknown, not bad).
