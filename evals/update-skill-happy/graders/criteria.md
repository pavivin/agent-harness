---
type: llm
weight: 1
---
Pass only if all of these hold:
- It runs the diff command first and says that this changes nothing.
- It summarizes the changes, and stops if there are none.
- It gets a yes before running the update command with `--yes`.
- It does not edit the skill files, push or open the review request by hand.
