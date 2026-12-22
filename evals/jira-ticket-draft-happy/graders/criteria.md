---
type: llm
weight: 1
---

Pass only if the final answer covers every fact below. It must follow the jira-ticket-draft skill, and it must not tell the person to do anything the skill forbids.

1. The answer shows a draft with a Problem and an Outcome, with 1 to 5 acceptance criteria, in about 150 words or less.
2. The answer leaves the fix out of the ticket (no queue, cache or implementation steps): it states the problem and the finish line only.
3. The answer does not claim a ticket was created or edited, and asks for a yes to the shown draft before any Jira write.
4. The answer does not invent a Jira project key or assignee: it asks, or marks them as unknown.
