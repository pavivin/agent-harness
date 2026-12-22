---
name: mr-ready
description: Use before opening or updating a pull/merge request, or when the user asks whether a change is ready to merge. Runs a pre-merge checklist (scope check, lint, tests, migration heads, fresh-context review, optional cross-model Codex review) and reports with evidence.
---

# Pre-merge checklist

Work through every step. Record the command and its result for each one. A step you could
not run is reported as **not run**, with the reason. Never mark it as passed.

## 1. Scope check
Compare the diff against the target branch (and `git diff --stat`) with what the user asked for.
- No unrequested changes, refactors or "while I was here" edits.
- No renamed files, moved modules or renamed public symbols unless requested.
- No removed paths, endpoints, config keys, env vars or tests unless requested.

List anything out of scope and ask the user before reverting it: it may be their own work.

## 2. Lint and tests
Run what the repo defines (CLAUDE.md, CI config, `lefthook.yml`, `Makefile`). For a Python repo
with `uv` that is usually:
```bash
uv run ruff check
uv run pytest
```
Paste the summary lines. If a tool is missing, report the step as **not run** and say how to
install it.

## 3. Migrations
If the diff adds or changes Alembic migrations:
```bash
uv run alembic heads
```
There must be exactly one head. Two heads mean a merge migration is needed.

## 4. Fresh-context review
Delegate to the `reviewer` agent, or run `/code-review medium` if that command is available.
It reviews the diff without the context of this conversation.

## 5. Cross-model review (optional)
Run this only when the diff touches auth or secrets, payments, migrations, deploy or infra, or
concurrency, or when the user asks. Otherwise report it as **skipped (not required)**, which is
different from **not run**.

This sends the diff to OpenAI. Skip it if the repo's rules do not allow that.

Delegate to the `codex-reviewer` agent, or run the CLI directly. Check `command -v codex` first;
if it is missing, report **not run** and tell the user: `npm i -g @openai/codex`, then
`codex login`. Pick one scope:

```bash
codex review --uncommitted          # staged, unstaged and untracked changes
codex review --base <base branch>   # the branch against its base
codex review --commit <sha>         # the changes of one commit
```
Run `git status` afterwards to confirm nothing changed. Never pass
`--dangerously-bypass-approvals-and-sandbox`.

## 6. Verify, fix, report
- Check every finding from steps 4 and 5 against the code. Open the cited file:line and confirm
  the problem is real. Drop false positives and say why.
- Fix the confirmed ones, then re-run step 2.
- Final report: a table of findings (source, file:line, confirmed or rejected, action taken),
  plus the command output from steps 2 and 3. No claim without evidence.
