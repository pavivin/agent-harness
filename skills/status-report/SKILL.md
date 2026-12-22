---
name: status-report
description: >-
  Write a short weekly or sprint status report from Jira (a project, an assignee, an epic or a
  sprint) plus, optionally, a Slack channel: what shipped, what is in progress, what is blocked
  and what comes next. Returns a draft in chat and posts nowhere unless the person confirms. Use
  when someone asks for a "status update", "weekly report", "sprint summary", "what did we ship",
  or "what is the team working on".
---

# status-report

Read only, draft only. Never post to Slack, comment in Jira or change an issue unless the person
has seen the final text and said yes in this chat.

## Tools

- **Atlassian** (connector or MCP): JQL search and issue reads. If it is missing, say so and ask
  the person to connect it or to paste the issue list.
- **Slack connector**, optional: read the channel the person names for decisions and blockers.

## Steps

1. **Pin the scope.** Ask only for what is missing: project, assignee, epic or sprint, and the
   period (default: the last 7 days). Find the project key in the list of Jira projects the
   person can see; never guess it.
2. **Query Jira.** Start from these and adjust to the scope and the period:

   ```
   project = PROJ AND statusCategory = Done AND resolved >= -7d
   project = PROJ AND statusCategory = "In Progress"
   project = PROJ AND (status = Blocked OR labels = blocked) AND statusCategory != Done
   project = PROJ AND sprint in openSprints()
   ```

   Replace `project = PROJ` with `assignee = "<name>"`, `parent = PROJ-123` or `sprint = <id>` as
   needed. If a field or status does not exist in that project, drop that clause and say so.
3. **Read Slack if asked.** Take decisions, blockers and dates from the channel for the same
   period. Skip bot alerts, joins and chatter.
4. **Write the draft**, under 250 words:

   ```
   <Team or project> status, <date range>
   Shipped: <PROJ-1 summary>, ...
   In progress: <PROJ-2 summary> (owner), ...
   Blocked or at risk: <PROJ-3 summary>: <reason from the ticket or thread>
   Next: <planned items, if the sprint or tickets say so>
   Numbers: <done> done, <in progress> in progress, <blocked> blocked
   ```

   Link every issue key. Use only what Jira and Slack say; mark gaps as unknown. Name people
   only as assignees, never with judgments about them.
5. **Offer delivery.** Ask whether to post it, where, and in what form. Post only the confirmed
   text to the confirmed channel or page.

## Never put in a report

- Personal data about end users. Do not open logs, error events, user databases or per-user
  analytics to write a report. Aggregates are fine.
- Credentials, tokens, webhook URLs, payment details or promo codes.
- HR, salary, health or performance topics about named people, including "X was slow" style
  remarks.
