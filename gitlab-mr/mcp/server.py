#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["mcp>=1.2,<2"]
# ///
"""gitlab-mr MCP server: MR status and verdicts, auto-merge, flaky-job retry, rebase, background watcher."""
import os
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

import gitlab_core as core  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("gitlab-mr")


@mcp.tool()
def mr_status(mr: str = "", cwd: str = "", track: bool = True) -> dict:
    """Authoritative state of a GitLab merge request: use this BEFORE waiting on, merging or retrying an MR.

    Starts with `verdict` (MERGED | FAILED | NOT_MERGED | WAITING_HUMAN) and `report`: say the verdict to the
    user plainly (merged yes/no, which job failed and why, who acts next). Also reports whether auto-merge is
    set (and by whom), approvals, unresolved discussions, the MR's head pipeline (not the branch pipeline),
    failed jobs (with `log_tail` when FAILED) and a flake classification, merged_at/merged_by, the post-merge
    pipeline and manual jobs, plus `blocking_reason` and a one-sentence `next_action`.

    mr: full MR URL, `!N`, `N`, `group/proj!N`, a branch name, or empty for the current branch of cwd.
    cwd: repo directory used to find the project (default: server process cwd).
    track: register the MR so the session cannot end silently while it is unfinished (default true);
    pass false for a pure read.
    """
    return core.mr_status(mr, cwd, track=track)


@mcp.tool()
def mr_status_many(mrs: list[str], cwd: str = "", track: bool = True) -> dict:
    """Verdict of several MRs at once: use it before claiming "all MRs are merged".

    Returns `rows` (one per MR: ref, project, verdict, merged, blocking_reason, next_action), a `table`, a
    `summary` (`ALL MERGED`, `MERGED WITH PROBLEMS: ...` or `NOT ALL MERGED: k/n merged[, f FAILED]`), `all_merged` and the full `statuses`. A lookup
    error is a row with verdict ERROR. Same refs and `track` as mr_status.
    """
    return core.mr_status_many(mrs, cwd, track)


@mcp.tool()
def set_auto_merge(mr: str = "", cwd: str = "", unset: bool = False, squash: bool | None = None,
                   remove_source_branch: bool | None = None) -> dict:
    """Turn on (or off with unset=true) GitLab auto-merge: merge when the pipeline succeeds.

    Use this instead of `glab mr merge` once an MR is open. Idempotent: returns `already_merged`,
    `already_set` or `not_set` instead of erroring, `merged` if the MR could be merged immediately, and
    `refused` with the blocking reason when GitLab says no (never call it twice hoping for a different
    answer). Merges to main/master or a protected branch need user confirmation
    (the automerge-gate hook asks). The fresh status is in `status`.
    Pass `mr` as the full MR URL or pass `cwd` (absolute repo directory); otherwise the call is refused.
    """
    return core.set_auto_merge(mr, cwd, unset, squash, remove_source_branch)


@mcp.tool()
def retry_failed(mr: str = "", cwd: str = "", pipeline_id: int | None = None,
                 only_flaky: bool = False) -> dict:
    """Retry the failed jobs of an MR's pipeline (allow_failure jobs are skipped).

    Use only after reading why the job failed: retry known flakes (registry blob upload unknown,
    runner_system_failure, stuck/timeout, GITLAB_MR_FLAKE_PATTERNS) freely; for a real failure fix the code instead. A job
    already retried twice is refused. only_flaky=true retries just the jobs classified as flakes.
    Returns what was retried (old and new job ids) and what was skipped and why. pipeline_id must belong to
    the MR; merged or closed MRs are refused. Pass `mr` as the full MR URL or an absolute `cwd`.
    """
    return core.retry_failed(mr, cwd, pipeline_id, only_flaky)


@mcp.tool()
def rebase(mr: str = "", cwd: str = "") -> dict:
    """Rebase the MR's source branch on its target branch on the GitLab side and wait up to 60 s.

    Use when mr_status says `needs_rebase`. Starts a new pipeline: run the watcher again afterwards.
    Returns `rebased`, `failed` (with the GitLab error), `in_progress` or `refused`, plus fresh status.
    A second rebase of the same MR within 10 min is refused. Pass `mr` as the full MR URL or an absolute `cwd`.
    """
    return core.rebase(mr, cwd)


@mcp.tool()
def watch_command(mr: str | list[str] = "", cwd: str = "", timeout_min: int = 90,
                  through_deploy: bool = True) -> dict:
    """Get the shell command that watches one MR (or a list of MRs) until each is merged, fails or needs a human.

    Run the returned command with Bash run_in_background=true: you are woken when it exits. It exits 0 for
    every real outcome; read its `VERDICT <MERGED|FAILED|NOT_MERGED|WAITING_HUMAN|TIMEOUT|ERROR> !<iid> <url>`
    lines and the `REPORT:` block, and relay them to the user. Non-zero only for a tool error (4). With
    several MRs it also prints a table and `ALL MERGED` / `MERGED WITH PROBLEMS: ...` / `NOT ALL MERGED: k/n merged`.
    Auto-retries known flakes once. Use this instead of polling or Monitor. through_deploy=true also waits
    for the post-merge pipeline and lists manual jobs. Registers the MRs so the session cannot end
    silently while one is unfinished.
    """
    cwd = cwd or os.getcwd()
    refs = [mr] if isinstance(mr, str) else list(mr)
    if not refs:
        refs = [""]
    sts = [core.mr_status(r, cwd) for r in refs]
    script = HERE.parent / "scripts" / "mr-watch"
    parts = [str(script), *[st["url"] for st in sts], "--cwd", core.repo_root(cwd), "--timeout", str(timeout_min)]
    if through_deploy:
        parts.append("--through-deploy")
    res = {"command": " ".join(shlex.quote(p) for p in parts),
           "how": "Run with Bash run_in_background=true; you are woken when it exits. Do not poll. "
                  "Relay the VERDICT line and REPORT block to the user.",
           "blocking_reason": sts[0]["blocking_reason"], "next_action": sts[0]["next_action"]}
    if len(sts) > 1:
        res["rows"] = [core.result_row(st) for st in sts]
    return res


if __name__ == "__main__":
    mcp.run()
