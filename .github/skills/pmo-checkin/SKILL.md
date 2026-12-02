---
name: pmo-checkin
description: Take team status check-ins (standups or weekly updates) - interview a team member or parse their pasted update, record it, sync it to the Jira issues it mentions, chase missing check-ins and publish a digest. Use when someone gives a status update, standup, "what I did / what's next / blockers", or asks who hasn't checked in.
---

# Status check-ins

A check-in has: **done** since the last one, **next**, **blockers**, **confidence** (1-5) that their
current commitments will land on time, plus the Jira keys mentioned (extracted automatically).

## Taking a check-in conversationally

If the person hasn't covered all four, ask in a single message:
1. What did you finish since last time? (Jira keys if possible)
2. What are you doing next?
3. Anything blocking you, or anything you're waiting on someone for?
4. Confidence 1-5 that your current work lands on time? (1 = won't, 3 = unsure, 5 = certain)

Push back gently on vague answers ("worked on stuff" → "which ticket?"). For a blocker, also ask
*who* can unblock it and by when.

Record it:

```bash
bin/pmo checkin add --person "<Jira display name>" --done "..." --next "..." --blockers "..." --confidence 4
```

Pasted free-form text (Slack/Teams/email standup) is parsed directly:

```bash
bin/pmo checkin add --stdin [--person "Name"] <<'TXT'
Yesterday: finished PROJ-12
Today: PROJ-14 UI
Blockers: waiting on API keys (PROJ-14)
Confidence: 3
TXT
```

Add `--sync` to also **draft** a comment on each mentioned Jira issue. The check-in itself is saved locally right away;
the comments are posted only after you show the user the draft and they approve `bin/pmo drafts apply D<n>`.
Use `--day YYYY-MM-DD` to back-fill a missed day.

## After recording: act on it

- **Blocker mentioned** → if it names an issue that Jira doesn't show as blocked, suggest flagging it. If it names no
  issue, suggest `bin/pmo raid add issue "<blocker>" --owner <unblocker> --due <date> --severity high`.
- **Confidence ≤ 2** → tell the PM; log a risk in RAID with the reason.
- **Work mentioned that isn't assigned to the person in Jira** → point out the mismatch (alignment will flag it too).

## Cadence management

```bash
bin/pmo checkin missing --today-only     # who still owes today's check-in
bin/pmo checkin missing                  # gaps over the window (kpi.checkin_window_days)
bin/pmo checkin digest --days 7          # team table, open blockers, gaps
bin/pmo checkin digest --days 7 --publish     # draft of the Confluence page; show, then apply
```

Draft friendly reminder messages for the people who are missing, for the user to send; this tool doesn't send messages.
Compliance % and average confidence feed the KPIs and the Team RAG.
