---
name: ticket-ready
description: Check that a Jira ticket (for example PROJ-123) is ready for an agent to work on before any code starts. Use when the person asks if a ticket is ready for the agent, or before ticket-to-mr. Checks the repo, its status, acceptance criteria and the test command, then reports the gaps.
---

# Ticket ready check

Run this before work on a ticket starts. It reads the ticket and writes no code.

## 1. Read the ticket
Atlassian MCP `getJiraIssue KEY`: summary, description, labels, components. No Atlassian MCP:
ask the person for the summary and the description.

Look for merge requests that already exist for the key (open, merged and closed). `glab` uses the
host of the repo you are in:
- Title or description, all repos: `glab api "merge_requests?scope=all&state=all&search=KEY&in=title,description"`.
  In one known repo: `glab mr list --all --search KEY -R <repo>`.
- Key only in the branch name (search misses these; `source_branch=` is an exact match): in the known repo,
  `glab api --paginate "projects/<url-encoded path>/merge_requests?state=all&order_by=updated_at&per_page=100" | jq '.[] | select(.source_branch | test("KEY"; "i")) | {iid, state, source_branch, web_url}'`.

Without glab (`command -v glab` finds nothing or `glab auth status` fails for the repo's host):
print `https://<gitlab host>/dashboard/merge_requests?scope=all&state=all&search=KEY` for the person
to open, and tell them once: `! glab auth login --hostname <gitlab host> --web`.

## 2. Check
Record each item as **ok** or **missing**, with the reason.

1. **Repo.** If `AGENT_REPOS` is set, it is the path of a YAML repo map (format below).
   Match the ticket (component, labels, summary, description) against each `jira_hints`.
   Exactly one entry must match. No match or more than one match is **missing**.
   If `AGENT_REPOS` is not set, ask the person for the repo and ask them to confirm it.
   Never guess the repo.
2. **Repo status.** The map entry has `status: ready`. Any other value is **missing**.
   With no map: skip this item; the person's confirmation in item 1 replaces it.
3. **Acceptance criteria.** The description has acceptance criteria: a section with that name,
   or a list of checkable results. A vague goal ("make it better") is **missing**.
4. **Test command.** The map entry has a `test_cmd`, or the repo has a known test command
   (its CLAUDE.md, CI config or `Makefile`; `uv run pytest` in a uv repo). If none is known, it
   is **missing**.

Repo map format:

```yaml
- name: api
  path: ~/code/api
  status: ready            # any other value blocks the ticket
  test_cmd: uv run pytest
  jira_hints: [api, backend]
  base: develop            # optional
```

## 3. Report
All items **ok**: say that the ticket is ready, with the repo name, path and test command.

Otherwise list the **missing** items to the person, each as one question they can answer, and stop.
Example: "Which repo does this change go to?"

Write nothing to Jira: no comments, labels, fields or transitions.
