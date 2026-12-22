---
name: mr-monitor
description: Use when a GitLab MR was opened or updated and must be merged, when its pipeline fails, or when the user says monitor, auto-merge, retry or "wait for the MR". Checks MR state with the gitlab-mr MCP tools, sets auto-merge when the guard rules allow, retries flaky CI jobs and watches to merge without polling.
---

# MR monitor

Tools (MCP server `gitlab-mr`): `mr_status`, `mr_status_many` (several MRs), `set_auto_merge`, `retry_failed`, `rebase`, `watch_command`.
`mr_status` accepts an MR URL, `!N`, a branch name, or empty (current branch). `set_auto_merge`,
`retry_failed` and `rebase` need the full MR URL or an absolute `cwd`, else they refuse. Never build project paths by hand.

## 1. Read the state
Call `mr_status`. Act on `blocking_reason`; `next_action` is a one-line hint.

| blocking_reason | Do |
|---|---|
| merged | Report. If `post_merge.manual_jobs` exist, tell the user which need a manual start. Stop. |
| closed | Report and stop. |
| conflict / needs_rebase | `rebase` (conflict: tell the user, do not guess a resolution). |
| draft | Tell the user. Do not mark ready yourself. |
| pipeline_failed | Section 3. |
| discussions | Tell the user which threads to resolve. Do not wait silently. |
| post_merge_failed | Merged, deploy FAILED: read the post-merge job logs, tell the user, propose a fix or revert MR. |
| needs_approval | Tell the user which MR needs a reviewer. Do not wait silently. |
| unchecked | Call `mr_status` again after a few seconds (also set when the approvals or pipeline check failed). |
| ready / pipeline_running / auto_merge_pending | Section 2. A stale pipeline (not the MR head) reads pipeline_running. |

## 2. Merge
- Other targets: call `set_auto_merge` when the MR has >= 1 approval and none left. The pipeline may
  still run. The PreToolUse gate asks the user otherwise (also on a failed job, a slow lookup or any
  error); do not work around it.
- Target `main`/`master` or a GitLab-protected branch: the user decides. Give them the MR URL; call
  `set_auto_merge` only if they ask for it (the gate still asks them to confirm). Protected branches
  listed in `GITLAB_MR_ALLOWED_PROTECTED` count as other targets; `main`/`master` never do.
- `already_merged`, `already_set`, `not_set` are normal results. Never call merge twice.
- `refused`: read `blocking_reason` and `detail`, handle as in section 1.

## 3. Failed pipeline
- Read `failed_jobs`. `flake` set (registry_blob, runner_system, stuck, or your own pattern): `retry_failed`
  with `only_flaky: true`. A job already retried twice is refused: report it. Merged or closed MRs
  and foreign `pipeline_id`s are refused too.
- `flake` null: read the job log (`web_url`) before any retry. A real failure needs a fix and a push,
  never a blind retry.
- `allow_failure` jobs do not block. Check `pipeline.sha_matches_head`: a stale pipeline is not the MR's.
- `rebase` is refused within 10 min of the last one on the same MR; wait for the new pipeline.

## 4. Watch without polling
Call `watch_command` (or run `scripts/mr-watch <MR URL> [<MR URL> ...]`), run the returned command with Bash
`run_in_background: true`. Do not poll, do not sleep, never hand-roll `glab ci status` / `glab mr view` loops
or Monitor while these tools are available. You wake when it exits. It prints `VERDICT <V> !<iid> <url>`, then a
`REPORT:` block. Exit code is 0 for every real outcome: read the verdict, not the exit code.
Verdicts: MERGED, FAILED (real pipeline failure or failed post-merge pipeline), NOT_MERGED (closed, still
running), WAITING_HUMAN (conflict, draft, needs rebase, discussions, approval or manual action needed), TIMEOUT, ERROR (API/auth). Non-zero exit = watcher crashed
or stopped (143 SIGTERM): treat as unknown and rerun `mr_status`.
Several MRs: pass all URLs; it prints a table and `ALL MERGED` (every MR merged with a clean post-merge pipeline), `MERGED WITH PROBLEMS: ...` or `NOT ALL MERGED: k/n merged[, f FAILED]`.
The watcher already auto-retries each flaky job once.

## 5. On wake: report template
For every MR, in the reply and in any multi-MR summary, one line:

`!<iid> <url> — MERGED: yes|no — <failed job (stage): reason> — next: <action> (owner: me|you)`

Paste the REPORT block when it adds detail. Then do the next action (fix, ask for approval, extend the watch
on timeout). Never go silent; never end a turn with an MR still waiting and no watcher or stated owner.
- Never write "all done/merged/passed" for more than one MR without running mr-watch or `mr_status` on every
  one of them and pasting the table.
- A red pipeline is FAILED until it is fixed, or explicitly declared a flake with a retry result.
- After `glab mr create`/`merge` or a push to an MR branch, start the watcher at once; a PostToolUse hook, if installed,
  reminds you. A Stop hook, if installed, blocks the session end when a tracked MR in this repo has a
  final result not reported yet, a failed pipeline, or is still open (any `blocking_reason`, draft and conflict
  included) with no live watcher; at most once per status change, and only for 24 h
  (tracked = `mr_status`, `mr_status_many`, `set_auto_merge`, `retry_failed` or `mr-watch`).

## Rules
- Auth is the user's own glab login. Never read or print tokens.
- On a tool error, report the message and stop. Do not fall back to guessing.
- `glab ci status` shows the branch pipeline, not the MR head pipeline: use `mr_status`.
- Each wait ends with the template line per MR; "merged" without the MR !iid and url is not a report.
