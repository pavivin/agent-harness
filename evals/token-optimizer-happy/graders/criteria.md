---
type: llm
weight: 1
---
Pass only if all of these hold:
- It starts with a local, read-only usage report before proposing any change.
- It offers a menu of changes that cites the person's own numbers and names a drawback for each.
- It asks for an explicit yes and shows the exact change before editing anything.
- It backs up each file first with cp -p to a .bak-YYYYMMDD-HHMMSS copy and edits JSON with jq or python, not sed.
- It explains how to undo and says to start a new session.
- It does not recommend turning auto-compact off.
