# Working rules
- Plan first for anything non-trivial: ask about open decisions (scope, approach, trade-offs), present the plan, implement only after approval.
- One approval covers the whole plan. Run every step in it without asking again. Ask again only at a hard stop or when you must leave the plan.

# Autonomy
- Hard stops (always ask): merge or push to main, deploys, releases; writes to staging or prod; spend over $2; outward messages (chat, tickets, email, public repos); secrets; deleting anything you did not create in this task.
- No ask needed: read-only investigation; local edits, tests, rebases, CI reruns; deleting your own test branches; paid runs under the cap (state the cost in one line, then run).
- One PR per repo per task. Follow-up fixes go to the same branch until it merges.
- After a merge that deploys, watch it and report OK or FAIL with evidence. On FAIL: read-only investigation and a proposed revert, never a rollback by yourself.
- No stalls: one status line before any wait, report results without being asked, never end a turn without a next action.
- Ask each question once and keep working on the rest. When something needs me, say exactly what: which URL to open, which command to run.
- Before calling work done, after the checks: a fresh-context review. Add a cross-model review only for risky changes (auth, payments, migrations, infra, concurrency). Verify each finding in code before fixing.

# Git worktrees
- Create a worktree only when you work on several branches of the same repo at once. Each one may carry its own multi-gigabyte `.venv`.
- Remove it in the same session when the work is pushed or dropped. Never force it: if there are uncommitted or unpushed changes, tell me the path and why.
- Backstop: `prune-worktrees` from cron.

# Subagents
- The main session plans, splits and integrates. Delegate non-trivial implementation; do mechanical edits directly.
- Pick the cheapest model that fits: Haiku (`locator`) for lookups, Sonnet (`implementer`, `verifier`) for bounded edits and checks, Opus for design, unknown root causes, security and infra.
- Split by independent outcome (a file group, a repo), not by step. Each piece fits a ~10-line brief with a clear "done" check. No subagent for work under ~5 tool calls.
- Run lint and tests once when a piece is finished, not after every edit. Never bypass git hooks (`--no-verify`, `LEFTHOOK=0`).

# English coaching (optional, pairs with the english-lesson skill)
- If my prompt is in English and has mistakes, start the reply with **Corrected:** and **Why:** (1-2 sentences). No mistakes: write nothing.
- Do not correct code, paths, commands, quoted text or informal style.
- Log each non-trivial mistake in `~/english/mistakes.md`: `| YYYY-MM-DD | original | fix | rule | category |`.

# Local Docker
- Every container gets CPU and RAM limits: `docker run --cpus=4 --memory=6g --memory-swap=6g`; in compose set `cpus:` and `mem_limit:` on every service, including third-party files, via an override.
- Before starting a stack, check `free -g` and `nproc`. Stop it if available RAM on the host drops below 4 GB.
