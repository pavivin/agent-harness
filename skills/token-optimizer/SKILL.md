---
name: token-optimizer
description: Cut Claude Code token use from the person's own local usage data. Use when the person wants to reduce, optimize or save tokens, says Claude Code is too expensive, asks about cache hit rate, says the context fills up too fast, or asks for a usage report.
---

# token-optimizer

Reads the person's local usage, shows where tokens go, and applies only the changes they pick.
Keys, defaults, drawbacks and sources: `references/levers.md`.

## Rules

- The report is read-only, local, and sends nothing.
- Every change: show the exact edit, wait for an explicit yes, back up, apply, print the undo.
- Never print secret values from settings or the env block.
- Never edit project files or other people's config.
- Edit JSON with jq or python json, never sed.

## Steps

1. Run `python3 "${CLAUDE_SKILL_DIR}/scripts/token-report.py"` (options `--days N`, `--json`,
   `--root PATH`). Show the key numbers: tokens per model (main vs subagents), cache hit rate,
   transcripts with Opus subagent use, biggest tool results, MCP servers by calls (including
   0-call ones), largest sessions, messages above 200K context, token settings.
2. Ask with AskUserQuestion (multiSelect) which items to look at. For each item cite the
   person's own number from the report and the drawback. The items are in
   `references/levers.md`: A usage report, B context size, C effort, D model routing,
   E CLAUDE.md cleanup, F MCP and plugin pruning, G output caps, H cache habits,
   I compact queries, J habit card, K status line. A question takes only a few options, so
   group the items into several questions.
3. For each picked item:
   - Show the exact change (a diff for files, key and value for settings).
   - Wait for an explicit yes to that change.
   - Back up the target with `cp -p <file> <file>.bak-YYYYMMDD-HHMMSS` (`-p` keeps the file
     mode; settings.json can hold tokens). Never overwrite an existing backup. One backup per
     file per session, before its first change. A file that did not exist before has no backup.
   - Apply. Settings go to `${CLAUDE_CONFIG_DIR:-~/.claude}/settings.json`; environment
     variables go in its `env` object.
   - Print the undo command: `cp -p <backup> <file>`; for a file that did not exist before
     (for example a new `agents/locator.md`) the undo is `rm <file>`.
4. End with: start a new session so the changes take effect. Switching the model mid-session
   breaks the prompt cache, so do it at session start.

## Item notes

- B: never recommend turning auto-compact off. Say it is not advised if asked.
- C: on the newest models thinking cannot be turned off, so lower the effort instead.
- D: templates are in `templates/` (locator, implementer, verifier). Copy them to
  `${CLAUDE_CONFIG_DIR:-~/.claude}/agents/`; back up any existing file first. The routing rule
  for the person's CLAUDE.md is in `references/levers.md`.
- E: the person's own `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md` only. Propose cuts as a diff.
- K: show any existing `statusLine` first; the change replaces it.
- A and J change nothing: show, do not edit.
