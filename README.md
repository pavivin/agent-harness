# agent-harness

The [Claude Code](https://claude.com/claude-code) setup I use for backend and LLM inference work:
subagents, skills, guard hooks and working rules. Take the parts you like.

## What is inside

| Path | What it does |
|---|---|
| `agents/locator.md` | Haiku. Read-only lookups that return `file:line`, not file dumps |
| `agents/implementer.md` | Sonnet. One bounded edit with a clear "done" check |
| `agents/verifier.md` | Sonnet. Runs the repo's real checks and never reports a skipped check as passed |
| `agents/reviewer.md` | Opus. Reviews the diff without the context of your conversation |
| `agents/codex-reviewer.md` | Runs `codex review`, then checks each finding against the code |
| `skills/critical-review` | Review for services where a bug costs money: intent, stability, contracts |
| `skills/investigate` | Evidence-first incident investigation that ends with a write-up |
| `skills/mr-ready` | Checklist to run before a pull or merge request |
| `skills/inference-optimisation` | Method and scripts for tuning LLM serving: ceilings first, one change per experiment, control/candidate/control |
| `skills/english-lesson` | Weekly English lesson built from the mistakes in your own prompts |
| `hooks/lefthook-guard.sh` | Blocks `--no-verify` and `LEFTHOOK=0`, warns when hooks are not installed |
| `hooks/block-slack-dm.sh` | Stops Claude from sending Slack direct messages |
| `bin/prune-worktrees` | Removes git worktrees that are idle, clean and pushed |
| `examples/` | My `CLAUDE.md` rules and the `settings.json` that connects the hooks |

## Install

There is no installer. Copy what you need:

```bash
git clone https://github.com/pavivin/agent-harness
cd agent-harness
mkdir -p ~/.claude/{agents,skills,hooks}
cp -rn agents skills hooks ~/.claude/     # -n keeps files you already have
```

Then merge the parts you want from `examples/settings.json` into `~/.claude/settings.json`, and from
`examples/CLAUDE.md` into `~/.claude/CLAUDE.md`. Do not overwrite your own files.

The hooks need `jq`. Without it they let every command through.

### Guards are guard rails, not a sandbox

`lefthook-guard.sh` matches the text of a command. It stops the usual shortcuts, not someone who
tries to get around it. The same goes for `Bash(...)` deny rules.

`block-slack-dm.sh`, as wired in `examples/settings.json`, covers only the send and schedule tools of
the claude.ai Slack connector. Other Slack tools and other Slack servers are not checked.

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
- claude.ai connectors: Slack, Google Calendar and Miro. Figma and Pitch are added but not signed in

CLI tools:

- [codex](https://github.com/openai/codex): OpenAI's coding agent for the terminal
- [herdr](https://github.com/herdrdev/herdr): runs several coding agents in one terminal and shows which one is waiting
- [glab](https://gitlab.com/gitlab-org/cli): GitLab from the command line

## License

MIT
