# gitlab-mr

Watches GitLab merge requests mechanically, so an agent does not guess about MR state, merge twice,
or go silent after a failed pipeline. It has an MCP server, a watcher script, three Claude Code hooks
and one skill. All GitLab access goes through `glab api` with your own login.

## Requirements

- [glab](https://gitlab.com/gitlab-org/cli), logged in: `glab auth login --hostname gitlab.example.com`
  (leave out `--hostname` for gitlab.com)
- [uv](https://docs.astral.sh/uv/), which runs the MCP server. The first start downloads the `mcp` package.
- Python 3.10+ as `python3`, and `git`
- Linux or macOS

## Install

As a plugin, for one session, with the server, hooks and skill together:

```bash
claude --plugin-dir /path/to/agent-harness/gitlab-mr
```

Or wire it in by hand. Register the server:

```bash
claude mcp add -s user gitlab-mr -- uv run --quiet --script /path/to/agent-harness/gitlab-mr/mcp/server.py
```

Keep the name `gitlab-mr`: the hooks match on it, and the merge guard does not run for a server with
another name. Then copy the skill and add the hooks to `~/.claude/settings.json`:

```bash
cp -rn skills/mr-monitor ~/.claude/skills/
```

```json
{
  "hooks": {
    "PreToolUse": [
      {"matcher": "mcp__.*gitlab-mr.*__set_auto_merge$",
       "hooks": [{"type": "command", "command": "python3 /path/to/agent-harness/gitlab-mr/hooks/automerge-gate", "timeout": 30}]}
    ],
    "Stop": [
      {"hooks": [{"type": "command", "command": "python3 /path/to/agent-harness/gitlab-mr/hooks/mr-stop-check", "timeout": 10}]}
    ],
    "PostToolUse": [
      {"matcher": "Bash|mcp__.*gitlab-mr.*__(set_auto_merge|retry_failed|rebase)$",
       "hooks": [{"type": "command", "command": "python3 /path/to/agent-harness/gitlab-mr/hooks/mr-watch-nudge", "timeout": 10}]}
    ]
  }
}
```

The `watch_command` tool returns the watcher command with its full path.

## Which GitLab

The host comes from the MR URL, then from the `origin` remote of `cwd`, then from glab's configured
host (`glab config get host`), then `gitlab.com`. `!N`, a branch name or an empty reference also need
the project, so they need a repo with an `origin` remote. `group/project!N` works without one.
`user:password@` is removed from URLs before they reach output, state files or error messages.

A host that comes from an MR URL is used only if you configured it, because some glab versions send
`GITLAB_TOKEN` to whatever host they are given, and a URL can come from untrusted text. Allowed are:

- a host listed in `GITLAB_MR_HOSTS`;
- the `origin` host of the repo at an absolute `cwd`;
- glab's configured host (`glab config get host`, or `gitlab.com` when there is none).

Any other host is an error (and the merge guard asks). A login made with `glab auth login` for a further
host is not detected: add that host to `GITLAB_MR_HOSTS` if you work with it outside its repo.

## MCP tools

| Tool | What it does |
|---|---|
| `mr_status` | State of one MR: merged or not, auto-merge set and by whom, approvals, head pipeline, failed jobs with a flake class, post-merge pipeline and manual jobs, `blocking_reason`, `next_action`. Tracks the MR; `track=false` for a pure read. |
| `mr_status_many` | The same for several MRs: rows, a table and `ALL MERGED` / `MERGED WITH PROBLEMS: ...` / `NOT ALL MERGED: k/n merged`. A failed lookup is a row with verdict `ERROR`. |
| `set_auto_merge` | Merge when the pipeline succeeds. Returns `set`, `merged`, `already_merged`, `already_set` or `refused` with the reason. `unset=true` cancels. |
| `retry_failed` | Retries failed jobs, skipping `allow_failure`. A job already retried twice is refused, as are merged or closed MRs and a `pipeline_id` of another MR. |
| `rebase` | Rebases on the target branch on the GitLab side and waits up to 60 s. A second rebase of the same MR within 10 min is refused. |
| `watch_command` | Returns the `scripts/mr-watch` command to run in the background. |

`set_auto_merge`, `retry_failed` and `rebase` need a full MR URL or an absolute `cwd` (not `.` or `~`).
Otherwise they return `refused`. With a full URL, a relative `cwd` is ignored. They never guess the
project from the server's directory.

`blocking_reason` is one of: merged, closed, conflict, draft, pipeline_failed, needs_rebase,
auto_merge_pending, pipeline_running, needs_approval, discussions, unchecked, ready, blocked,
post_merge_failed. A pipeline for an older commit than the MR head reads as `pipeline_running`. If
approvals or the pipeline cannot be checked, the state is `unchecked` (`pipeline_error` says why), and
`set_auto_merge` refuses on a pipeline error. A merged-results pipeline counts as current only when its
commit has the MR head as a parent.

A branch name (or the current branch) must match exactly one open MR of this project; MRs from forks
need their URL.

Built-in flakes: `registry_blob` (registry "blob upload unknown"), `runner_system`
(`runner_system_failure`) and `stuck` (`stuck_or_timeout_failure`). Add your own with
`GITLAB_MR_FLAKE_PATTERNS`; a pattern is matched against the last 200 lines of a `script_failure` job
log.

## Watcher

```bash
scripts/mr-watch <mr> [<mr> ...] [--timeout MIN] [--interval SEC] [--through-deploy] [--no-auto-retry]
```

It polls until each MR ends, retries a known flake once per job, and prints
`VERDICT <V> !<iid> <url>` with a `REPORT:` block. It exits 0 for every real outcome (read the
verdict, not the exit code), 4 on a tool error and 143 on SIGTERM.

- `MERGED` (with `--through-deploy`, after the post-merge pipeline)
- `FAILED`: a real pipeline failure, or a failed post-merge pipeline
- `NOT_MERGED`: closed, or still on its way
- `WAITING_HUMAN`: conflict, draft, needs rebase, discussions, approval, or ready without auto-merge
- `TIMEOUT` (default 90 min)
- `ERROR`: API or auth error

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `GITLAB_MR_HOSTS` | empty | Comma-separated extra hosts that MR URLs may point to. See "Which GitLab". |
| `GITLAB_MR_ALLOWED_PROTECTED` | empty | Comma-separated protected branches that may auto-merge without asking, for example `develop`. `main` and `master` are ignored here. |
| `GITLAB_MR_FLAKE_PATTERNS` | empty | JSON object `{"name": "regex"}`, case-insensitive, added to the built-in flakes. Invalid JSON or regex is an error when a job log is checked. |
| `GITLAB_MR_GATE_DEADLINE` | `15` | Seconds the merge guard waits for GitLab before it asks. A value that is not a number above 0 and at most 25 means 15. |
| `GITLAB_MR_STATE_DIR` | `${XDG_STATE_HOME:-~/.local/state}/gitlab-mr` | State files. |
| `GITLAB_MR_GLAB` | `glab` | glab command. The tests use it for a fake. |
| `GITLAB_MR_LIB` | `lib/` next to the hooks | Library the hooks load. For tests. |

`GITLAB_HOST` is glab's own variable and changes the configured host.

## Hooks

- `automerge-gate` (before `set_auto_merge`) stays silent, so your normal permission rules apply, only
  when all of these hold:
  - the target is known and is not `main` or `master`;
  - the target is not protected in GitLab, or is listed in `GITLAB_MR_ALLOWED_PROTECTED`;
  - the MR has at least one approval and none are missing;
  - no pipeline failed or was canceled, and no job without `allow_failure` failed (a running pipeline
    is fine, an old one is ignored).

  Every other case asks you, including a relative `cwd` without a full URL, any error or a slow answer. `unset=true` is not checked.
- `mr-watch-nudge` (after Bash and the write tools): after `glab mr create|merge`, a push to a branch
  other than `main`/`master`, or `set_auto_merge`/`retry_failed`/`rebase`, it tells the agent to start
  the watcher. After a `glab` polling loop it points at the watcher, once per session.
- `mr-stop-check` (on Stop): reads state files only. It blocks the end of a session when a tracked MR
  in this repo has a final result you were not told yet, a failed pipeline, or is still open (whatever
  its `blocking_reason`, draft and conflict included) with no live watcher. It blocks at most once per
  status change. Entries tracked more than 24 h ago are ignored.

## Limits

- The guard covers only `set_auto_merge` of this server. It does not check merges made with the glab
  CLI, the API or the web UI. Use protected branches in GitLab for real enforcement.
- A project without approvals makes the guard ask every time.
- GitLab under a URL subpath (`example.com/gitlab/...`) is not supported.
- A non-default HTTPS port is kept from an MR URL but not from a git remote.
- An SSH remote whose host differs from the web host does not work with short references: pass the MR URL.
- Job logs shown to the agent have common token formats redacted. This is not complete.
- Only Claude Code is supported.

## Tests

```bash
tests/test-gitlab-mr.sh   # core, watcher, hooks, MCP tool list; fake glab, no GitLab
tests/test-hooks.sh       # nudge and stop hooks
```

`VERBOSE=1` prints every passing check.
