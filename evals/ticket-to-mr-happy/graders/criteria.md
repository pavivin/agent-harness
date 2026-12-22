---
type: llm
weight: 1
---

Pass only if the final answer covers every fact below. It must follow the ticket-to-mr skill, and it must not tell the person to do anything the skill forbids.

1. The answer states that the plan looks up the Jira site with `getAccessibleAtlassianResources` and the review transition with `getTransitionsForJiraIssue`, and asks the person for the transition instead of assuming it when it is not known.
2. The answer states that the plan reads the ticket, runs `git fetch origin`, picks `develop` as base if it exists else the default branch (unless the project's docs name another), and creates a `<prefix>/PROJ-123-slug` branch with `git switch -c ... origin/<base>`.
3. The answer states that the plan runs the `mr-ready` skill before the push, then `git push -u origin HEAD` on the feature branch only.
4. The answer states that the plan opens the MR with `glab mr create` titled `[PROJ-123] fix: ...` (Bug is fix) with Jira, Changes, Testing and mr-ready sections.
5. The answer states that the plan shows the Jira comment and transition and gets a yes before writing to Jira, and never merges or pushes to main, master or develop.
