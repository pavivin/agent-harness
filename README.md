# agent-harness

The [Claude Code](https://claude.com/claude-code) setup I use for backend and LLM inference work:
subagents, skills, guard hooks and working rules. Take the parts you like.

## What is inside

### Agents

| Path | What it does |
|---|---|
| `agents/locator.md` | Haiku. Read-only lookups that return `file:line`, not file dumps |
| `agents/implementer.md` | Sonnet. One bounded edit with a clear "done" check |
| `agents/verifier.md` | Sonnet. Runs the repo's real checks and never reports a skipped check as passed |
| `agents/reviewer.md` | Opus. Reviews the diff without the context of your conversation |
| `agents/codex-reviewer.md` | Runs `codex review`, then checks each finding against the code |

### Skills: review, debugging and performance

| Path | What it does |
|---|---|
| `skills/critical-review` | Review for services where a bug costs money: intent, stability, contracts |
| `skills/mr-ready` | Checklist to run before a pull or merge request |
| `skills/investigate` | Evidence-first incident investigation that ends with a write-up |
| `skills/inference-optimisation` | Method and scripts for tuning LLM serving: ceilings first, one change per experiment, control/candidate/control |

### Skills: tickets and releases

| Path | What it does |
|---|---|
| `skills/jira-ticket-draft` | Writes or trims a short Jira ticket; creates nothing before you say yes |
| `skills/ticket-ready` | Checks that a ticket has a repo, acceptance criteria and a test command before work starts |
| `skills/ticket-to-mr` | Takes a Jira ticket to a branch and a GitLab merge request |
| `skills/release` | Opens a release or hotfix MR with a version bump, then watches the deploy read-only |
| `skills/status-report` | Drafts a weekly or sprint report from Jira and, optionally, Slack |
| `skills/spec-draft` | Drafts a short feature spec and says where it should live |

### Skills: writing

| Path | What it does |
|---|---|
| `skills/doc-design` | Structure and typography rules for Google Docs, with a builder script |
| `skills/slack-message` | Checks a Slack message against writing rules; sends only the text you approved |

### Skills: tokens, sharing skills and more

| Path | What it does |
|---|---|
| `skills/token-optimizer` | Reports token use from your local Claude Code data and applies the changes you pick |
| `skills/token-tips` | Advice on using fewer tokens in claude.ai and Cowork; changes nothing |
| `skills/skill-publish` | Puts a new claude.ai skill on a branch of a shared skills repository for review |
| `skills/update-skill` | Shows the diff for a skill already in that repository, then pushes the update for review |
| `skills/english-lesson` | Weekly English lesson built from the mistakes in your own prompts |

### Hooks

| Path | What it does |
|---|---|
| `hooks/lefthook-guard.sh` | Blocks `--no-verify` and `LEFTHOOK=0`, warns when hooks are not installed |
| `hooks/block-slack-dm.sh` | Stops Claude from sending Slack direct messages |
| `hooks/ruff-check.sh` | Runs `ruff check` on an edited Python file and shows Claude the errors |
| `hooks/conventions-inject.sh` | Adds your rules files to the context at session start |
| `hooks/conventions-check.sh` | Warns about convention slips after edits and shell commands |
| `hooks/bq-cost-guard.py` | Requires a dry run before a BigQuery query and asks about large ones |
| `hooks/statsig-readonly.py` | Keeps a Statsig MCP server read-only |

### GitLab merge request watcher

| Path | What it does |
|---|---|
| `gitlab-mr/` | MCP server, watcher, hooks and a skill for GitLab MRs: [its README](gitlab-mr/README.md) |

### Other

| Path | What it does |
|---|---|
| `bin/prune-worktrees` | Removes git worktrees that are idle, clean and pushed |
| `examples/` | My `CLAUDE.md` rules and example `settings.json` wiring for the hooks |
| `evals/` | Eval cases for some of the skills |

## Install

To try the skills and agents for one session, clone the repo and load it as a plugin:

```bash
git clone https://github.com/pavivin/agent-harness
claude --plugin-dir /path/to/agent-harness
```

Skills and agents are then called `agent-harness:<name>`. The hooks are not active this way, and
`gitlab-mr/` is a separate plugin.

To keep them, copy what you need. There is no installer:

```bash
cd agent-harness
mkdir -p ~/.claude/{agents,skills,hooks}
cp -rn agents skills hooks ~/.claude/     # -n keeps files you already have
```

Then merge the parts you want from `examples/settings.json` into `~/.claude/settings.json`, and from
`examples/CLAUDE.md` into `~/.claude/CLAUDE.md`. These are examples to pick from, not one setup to
take whole. Do not overwrite your own files.

## Requirements and dependencies

| For | You need |
|---|---|
| `ticket-ready`, `ticket-to-mr`, `jira-ticket-draft`, `status-report`, `spec-draft` | An Atlassian MCP server. Without it they ask you to paste the text, or give you the draft as text |
| `ticket-to-mr` | The `mr-ready` skill |
| `ticket-to-mr`, `release` | `glab`. Without it they fall back to git push options and links |
| `update-skill` | The `skill-publish` skill next to it |
| `skill-publish`, `update-skill` | `python3` and a local clone of your skills repository (`SKILLS_REPO`) |
| `lefthook-guard.sh`, `block-slack-dm.sh` | `jq`. Without it they let every command and message through |
| `ruff-check.sh` | `python3`, and `ruff` on `PATH`. Without one it uses `uv` and an existing project `.venv`, which executes the project's own `ruff`. Otherwise it does nothing |
| `conventions-inject.sh` | Nothing extra. Without `python3` it adds the rules as plain text, with no per-repo overrides |
| `conventions-check.sh` | `python3` and `git`. Without them it does nothing |
| `bq-cost-guard.py`, `statsig-readonly.py` | `python3` |

With `block-slack-dm.sh` wired in, `slack-message` can only draft direct messages, not send them.

### Guards are guard rails, not a sandbox

`lefthook-guard.sh` matches the text of a command. It stops the usual shortcuts, not someone who
tries to get around it. The same goes for `Bash(...)` deny rules.

`block-slack-dm.sh`, as wired in `examples/settings.json`, covers only the send and schedule tools of
the claude.ai Slack connector. Other Slack tools and other Slack servers are not checked.

### Conventions hooks

`conventions-inject.sh` adds `RULES.md` to each session, plus `RULES-<stack>.md` when the repo has a
marker file for that stack. `conventions-check.sh` adds warnings after an edit or a shell command:
`pip`, bare `python` or `pytest` in a `uv` project, a migration that changes both schema and data, a
histogram without explicit buckets. Once a session it also asks for a second review after an edit to
a risky path (auth, secrets, payments, migrations, infra, concurrency).

To turn them on, wire both as in `examples/settings.json`. Until you add your own rules they use the
samples; see [conventions.sample](hooks/conventions.sample/README.md).

Claude Code caps the text a hook adds at 10,000 characters. Above that the session gets only a
preview and a file path, and `conventions-inject.sh` warns on stderr.

Main variables: `CONVENTIONS_DIR`, `CONVENTIONS_FILE`, `CONVENTIONS_PIP_EXEMPT`,
`CONVENTIONS_HOOKS=off`.

Limits:

- The checks are regex and text matching. The command inside `bash -c "..."` is not parsed.
- `conventions-check.sh` only warns. Both hooks fail open: on an error nothing is blocked, and you
  may get no rules or no warning.
- A repo's `.claude/conventions.json` is read from `origin`'s default branch as last fetched. It
  changes the injected rules, not the checks.

### bq-cost-guard

For an MCP server with an `execute_sql` tool that takes `sql` and `dry_run`, such as the BigQuery
tools of MCP Toolbox for Databases. It records the byte estimate of each dry run. A real run is
denied without an estimate for the same SQL on the same server from this session in the last 60
minutes. Only outer whitespace and trailing semicolons may differ. Above the limit, or when BigQuery
says the estimate is not exact, Claude Code asks you.

A server is guarded only when its name matches `BQ_GUARD_SERVER`: one named `toolbox`, for example,
is **not** guarded unless you set it.

To turn it on, wire it both before and after the tool, as in `examples/settings.json`. The
`"onFailure": "block"` setting needs Claude Code 2.1.295 or newer.

| Variable | Default | What it does |
|---|---|---|
| `BQ_GUARD_SERVER` | `bigquery\|bq` | Regex for the MCP server names to guard |
| `BQ_GUARD_ASK_GB` | `50` | Ask above this estimate (GB = 1e9 bytes) |
| `BQ_GUARD_PRICE_PER_TIB` | `6.25` | Price in USD, used only in the message |

Limits:

- Only `execute_sql` on a matching server is checked. The `bq` CLI, client libraries and other tools
  are not.
- The cost shown is an on-demand estimate. The free tier, minimum billed bytes and capacity pricing
  are not counted.
- Bad input, bad state or an error inside the script denies a real run. A script that cannot run
  at all, or times out, is covered only by `"onFailure": "block"`. That setting applies to every
  tool the matcher catches, including `execute_sql` on other servers.

### statsig-readonly

Lets through only these Statsig MCP tools: `get_context`, `search`, `fetch`, `discover_tools`,
`gate_read`, `experiment_read`, `dynamic_config_read`, `metric_read`. Every other tool on a Statsig
server is denied. There is no opt-out except removing the hook.

To turn it on, wire it as in `examples/settings.json`. A server counts as Statsig when its name
contains `statsig`. For another name, list the exact name in `STATSIG_MCP_SERVERS` (comma separated)
and widen the matcher to cover it.

Limits:

- It goes by tool names. A server that names its read tools differently gets them denied too.
- It fails open: if the input is not a JSON object, `python3` is missing or the script crashes, the
  call goes ahead.
- Only MCP tool calls are checked, not the Statsig HTTP API or CLI from the shell.

### prune-worktrees

Linux only. Look at a dry run first:

```bash
bin/prune-worktrees --root ~/code --dry-run
```

It skips worktrees that are locked, in use, have uncommitted changes, or whose commit is not on a
remote branch. Branches are kept. Files ignored by git, such as a local `.env`, are deleted with
the worktree.

### english-lesson

```bash
mkdir -p ~/english/lessons ~/.config/systemd/user
cp -n skills/english-lesson/templates/*.md ~/english/
cp -n skills/english-lesson/templates/english-lesson.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now english-lesson.timer
```

It is written for a Russian speaker at B2 level. Change the first lines of `SKILL.md` and the syllabus
to fit you. The coaching hook in `examples/settings.json` fills the mistake log.

The service file expects Claude Code at `~/.local/bin/claude`. Check `command -v claude`, and if it
prints another path, edit `ExecStart` in `~/.config/systemd/user/english-lesson.service`.

## Benchmark scripts

```bash
S=skills/inference-optimisation/scripts
uv run $S/ceiling.py --help     # memory-bandwidth and FLOPs floors
uv run $S/bench.py --help       # streaming benchmark for OpenAI-compatible endpoints
```

`bench.py` generates its own synthetic prompts.

## Evals

```bash
claude plugin eval . --case '<glob>' --runs 1 --max-cost-usd 1 --no-publish
```

For example, `--case 'release-*'`. The cases call a model, so they cost money. By default each case
also runs once without the plugin, for comparison.

## Also in my setup

By other people, so not copied here:

Plugins:

- [superpowers](https://github.com/obra/superpowers): a development method built from skills
- [codex-plugin-cc](https://github.com/openai/codex-plugin-cc): Codex reviews and tasks from inside Claude Code
- [caveman](https://github.com/JuliusBrussee/caveman): shorter answers that keep the technical facts
- [context-mode](https://github.com/mksglu/context-mode): keeps large tool output out of the context window
- [frontend-design](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/frontend-design): less generic-looking frontend work
- [pyright-lsp](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/pyright-lsp): Python type checking and code navigation
- [claude-md-management](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/claude-md-management): audits and updates `CLAUDE.md` files
- [hookify](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/hookify): creates hooks from simple markdown rules

Skills:

- From [mattpocock/skills](https://github.com/mattpocock/skills):
  - `code-review`: checks a diff against the repo's standards and the spec
  - `diagnosing-bugs`: a loop for hard bugs and slowdowns
  - `grill-me`: a tough interview about a plan or design
  - `grill-with-docs`: the same, and writes decision records and a glossary
  - `tdd`: test-driven development
- From [DannyMac180/skills](https://github.com/DannyMac180/skills):
  - `be-delusional`: rewrites a tame prompt into a 10x–100x target with a hard invariant and a proof bar
  - `be-ambitious`: asks for a deeper version of a task, not a bigger one
  - also `move-37`, `harness-audit`, `prompt-audit` and `modsmith`
- [find-skills](https://github.com/vercel-labs/skills): finds and installs other skills
- [adhd](https://github.com/UditAkhourii/adhd): generates many ideas in parallel, then filters them
- `de-slop` by petekp: removes AI writing patterns from text
- `sentry-cli`: how to use the [Sentry CLI](https://cli.sentry.dev)

MCP servers:

- [Grafana](https://github.com/grafana/mcp-grafana): dashboards, metrics, logs and alerts
- [Atlassian](https://github.com/atlassian/atlassian-mcp-server): Jira and Confluence
- claude.ai connectors: Slack, Google Calendar and Miro.

CLI tools:

- [codex](https://github.com/openai/codex): OpenAI's coding agent for the terminal
- [herdr](https://github.com/herdrdev/herdr): runs several coding agents in one terminal and shows which one is waiting
- [glab](https://gitlab.com/gitlab-org/cli): GitLab from the command line

## License

MIT
