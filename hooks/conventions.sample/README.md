# Conventions for `conventions-inject.sh`

These files are samples. Put your own in `~/.config/agent-harness/conventions/`:

```bash
mkdir -p ~/.config/agent-harness/conventions
cp -n ~/.claude/hooks/conventions.sample/{RULES*.md,stacks.conf,overridable.json} ~/.config/agent-harness/conventions/
```

Then edit them. Until a `RULES.md` is there, the hook adds these samples to each session.

Keep the total under 10,000 characters, repo overrides included: above that Claude Code gives the
session only a preview and a file path. The hook warns on stderr.

| Variable | Meaning |
|---|---|
| `CONVENTIONS_DIR` | Use this directory instead of `${XDG_CONFIG_HOME:-~/.config}/agent-harness/conventions` |
| `CONVENTIONS_FILE` | Add only this file; no stack files |
| `CONVENTIONS_HOOKS=off` | Turn off `conventions-inject.sh` and `conventions-check.sh` |
| `CONVENTIONS_PIP_EXEMPT` | Regex. `conventions-check.sh` skips a Dockerfile whose `FROM` line matches, and a `.gitlab-ci.yml` job with a matching line |

## Files

- `RULES.md`: added to every session. Plain markdown, one rule per line.
- `RULES-<stack>.md`: added when the repo has a marker file of that stack.
- `stacks.conf`: one `<stack>: <marker> [<marker>...]` per line. Markers are relative paths without
  spaces. Without this file in your directory, the sample `stacks.conf` is used.
- `overridable.json`: `{"<id>": "<exact rule text>"}`. Only these rules can be turned off by a repo.
  The text must equal the rule line without its `1. ` number.

## Per-repo overrides

A repo may hold `.claude/conventions.json`. It is read only from `origin`'s default branch, never from
the working tree, so a local edit changes nothing until it is merged.

```json
{
  "version": 1,
  "rules": {
    "disable": ["type-hints"],
    "add": [{"id": "no-print", "rule": "Use logging, not print.", "why": "logs are collected"}]
  }
}
```

`python3 ~/.claude/hooks/repo_conventions.py <repo>` prints what the hook reads.
