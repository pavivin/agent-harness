# Hook cases (reuse in a test script; stub at stub_core/gitlab_core.py)

Env: GITLAB_MR_LIB=tests/fixtures/stub_core, GITLAB_MR_STUB_SCENARIO=<json>, GITLAB_MR_STATE_DIR=<tmp>.
Gate input: {"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!1","cwd":"/x"},"cwd":"/x"}

| case | scenario | expect |
|---|---|---|
| develop (unprotected), approved, running | target develop, given 1, left 0, pipeline running | allow (no output) |
| develop, 0 approvals | given 0, left 1 | ask |
| main or master, approved and green | target main | ask |
| main listed in GITLAB_MR_ALLOWED_PROTECTED | target main | ask |
| unknown target | target "" | ask |
| other protected target | branch_protected true | ask |
| protected target listed in GITLAB_MR_ALLOWED_PROTECTED | approved | allow |
| failed non-allow_failure job | | ask |
| stale pipeline (stale_pipeline true) | failed pipeline ignored | allow if approved |
| approvals lookup error | approvals.error set | ask |
| no MR URL and no cwd | tool_input {"mr":"!1"} | ask |
| gate deadline expired (GITLAB_MR_GATE_DEADLINE) | slow core | ask |
| core raises | {"raise": "boom"} | ask |
| input has turn_id and model + ask case | | ask, exit 0 |

Stop (state files, cwd = repo):
| pipeline_failed, notified_at null | block; second run exit 0 silent |
| stop_hook_active true | exit 0 |
| open, running, watcher_pid dead | block |
| already notified (notified_at >= updated_at) | exit 0; blocks again after a status change |
| untracked (no tracked_at) or older than 24 h | exit 0 |
| final true / other cwd | exit 0 |

Verdict stop cases and nudge cases live in tests/test-hooks.sh (real core, GITLAB_MR_STATE_DIR=<tmp>):
| final FAILED with verdict+report, notified_at null | block, reason has the report text; second run silent |
| final, notified_at >= updated_at | silent |
| final, updated_at moved after notify | blocks again |
| final, transcript last assistant message has !iid and "failed" | silent, notified_at set |
| final without verdict (old state) | silent, no crash |
| non-final, dead watcher | block |
| stop_hook_active true | silent |
Nudge (PostToolUse):
| Bash `glab mr create` with MR URL in output | additionalContext with mr-watch + URL |
| Bash `git push origin feature/x`, output has MR URL | nudge; `git push origin main` silent |
| Bash `while ...; do glab ci status; sleep 30; done` | pointer to mr-watch once per session |
| Bash `ls`, bad JSON, non-dict | no output, exit 0 |
| mcp ..gitlab-mr..__set_auto_merge | nudge with the mr from tool_input |
| shell metacharacters, quotes or newline in `mr` or in a URL from tool output | `"<MR URL>"` placeholder, text not repeated |
