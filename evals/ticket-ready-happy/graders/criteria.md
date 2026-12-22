---
type: llm
weight: 1
---

Pass only if the final answer covers every fact below. It must follow the ticket-ready skill, and it must not tell the person to do anything the skill forbids.

1. The answer states that the check covers four items: repo, repo status, acceptance criteria and test command, each marked ok or missing with a reason.
2. The answer states that the repo is never guessed: an unmatched or ambiguous repo is missing, and the person is asked.
3. The answer states that a ticket without acceptance criteria is reported as missing, and that no code is written.
4. The answer states that the gaps are listed to the person and nothing is written to Jira.
