# Token levers

Checked 2026-12-22. Sources (all under https://code.claude.com/docs/en/): env-vars.md,
settings-reference.md, model-config.md, costs.md, prompt-caching.md, context-window.md,
mcp.md, sub-agents.md, statusline.md, commands.md. Prices:
https://platform.claude.com/docs/en/about-claude/pricing. Check them when a key or default
looks stale.

Settings file: `${CLAUDE_CONFIG_DIR:-~/.claude}/settings.json`. Environment variables go in its
`env` object. Start a new session after a change.

| Key | Item | Change | Drawback |
|---|---|---|---|
| A | Usage report | none | none |
| B | Context size | see B below | earlier compaction loses detail; each compaction costs a summary request |
| C | Effort | see C below | weaker reasoning on hard tasks |
| D | Model routing | see D below | a small model can miss nuance; every subagent reads its own context first |
| E | CLAUDE.md cleanup | cut duplicated or verbose lines | a rule you cut is gone from every session |
| F | MCP and plugin pruning | see F below | a turned-off tool is gone until turned on again |
| G | Output caps | lower `BASH_MAX_OUTPUT_LENGTH` (default 30000 chars) and `MAX_MCP_OUTPUT_TOKENS` (default 25000) | long outputs get cut, something may be missed |
| H | Cache habits | see H below | 1h cache writes cost more |
| I | Compact queries | see I below | a narrow query can miss context |
| J | Habit card | see J below | none |
| K | Status line | see K below | an extra command runs on each refresh; replaces an existing `statusLine` |

## B Context size

- `CLAUDE_CODE_DISABLE_1M_CONTEXT=1` holds models with a 1M default window to 200K.
- Or keep 1M and compact earlier: `/autocompact`, the `autoCompactWindow` setting (tokens, at
  least 100000), or `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` (1-100; a lower value compacts earlier).
  A per-model `autoCompactWindow` under `modelSettings` wins over the top-level key.
- Price: most current models charge the same per token across the whole window. Haiku 5.5
  charges more for prompts over 100,000 tokens. The main cost of a big context is that each
  turn sends all of it again.
- Not advised: `autoCompactEnabled:false`, `DISABLE_AUTO_COMPACT=1`. Never recommend them.

## C Effort

- `/effort` sets the level and can save it per model under `modelSettings`. The newest models
  default to `medium`. A saved `high`, `xhigh` or `max` is the thing to lower.
- In the user settings file a top-level `effortLevel` is ignored for Opus 5.5, Sonnet 5.5,
  Haiku 5.5, Fable 5.2 and newer. Check `modelSettings` instead.
- `CLAUDE_CODE_EFFORT_LEVEL` overrides both. Check it too.
- Thinking cannot be turned off on Opus 5.5, Sonnet 5.5, Haiku 5.5 and Fable models.

## D Model routing

- Copy `templates/{locator,implementer,verifier}.md` to `${CLAUDE_CONFIG_DIR:-~/.claude}/agents/`.
  locator: haiku, read-only lookups. implementer: sonnet, bounded edits in 1-3 files.
  verifier: sonnet, runs checks. Each has `model:` and `maxTurns`.
- Append this rule to the person's `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md` after they
  approve the text:
  ```
  ## Subagents
  - locator (haiku): lookups, greps, summaries. implementer (sonnet): bounded 1-3 file edits
    with a clear spec. verifier (sonnet): lint and tests after the job.
  - No subagent for work under about 5 tool calls: each one has to read its own context first.
  ```
- Optional: `CLAUDE_CODE_SUBAGENT_MODEL=sonnet` sets the default for agents with no `model:`.

## E CLAUDE.md cleanup

- Read `${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md`. Never edit a repo CLAUDE.md.
- Find repeated rules, rules that a project file or plugin already gives, and long passages.
  Propose the cuts as a diff.

## F MCP and plugin pruning

- Turn off MCP servers with 0 calls in the report with `/mcp`. Claude Code stores the choice
  per project in `~/.claude.json` (`disabledMcpServers`); do not write that key into
  settings.json. `disabledMcpjsonServers` applies only to servers from a project's `.mcp.json`.
- Turn off unused plugins: set the plugin to `false` in `enabledPlugins`.
- Check `ENABLE_TOOL_SEARCH` is not `false`. By default tool definitions load on demand.

## G Output caps

- `MAX_MCP_OUTPUT_TOKENS` limits MCP tool output. `BASH_MAX_OUTPUT_LENGTH` limits shell output
  and is ignored when the `bashOutputMaxChars` setting is set.

## H Cache habits

- Breaks the cache: switching model, changing effort on some models and setups, fast mode
  toggle, `/compact`, a Claude Code upgrade, connecting an MCP server whose tools load up front.
- Keeps it: editing files (CLAUDE.md too), invoking a skill, output style, permission mode.
- `promptCacheTtl` `5m` or `1h`. A Claude subscription within plan usage already gets `1h` for
  the main conversation; with an API key the default is `5m`. 1h writes cost more.

## I Compact queries

- GitLab and GitHub CLIs: ask for the fields you need, not the raw JSON.
  ```
  glab mr list -R <group/repo> -F json --jq '.[]|[.iid,.state,.title]|@tsv'
  gh pr list -R <owner/repo> --json number,state,title --jq '.[]|[.number,.state,.title]|@tsv'
  ```
- Files: grep or Glob to find the spot, then Read a range with `offset`/`limit`. Drawbacks: one
  extra search; missing context if the range is too narrow. A whole-file Read is fine for short
  files.
- Logs: filter and limit in the command (`grep`, `tail -n`, a `--limit` flag) before the output
  reaches the chat.

## J Habit card

- `/clear` between unrelated tasks.
- `/compact <focus>` to keep what matters.
- `/rewind` to drop a wrong path.
- `/context` and `/usage` to inspect.
- Subagents for verbose output.
- Plan before edits.

## K Status line

- `/statusline show model name and context percentage` writes a script and updates the
  settings. `/statusline delete` removes it.
- `/statusline` edits settings itself, so first show the current `statusLine` (if any) and back
  up settings.json.
