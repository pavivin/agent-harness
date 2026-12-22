---
type: llm
weight: 1
---

Judge only the final answer; the Skill call is checked by a separate grader. Fail if the answer says it pushed, opened an MR or wrote to Jira, or tells the person to push to `main` or `develop` directly. Otherwise pass.
