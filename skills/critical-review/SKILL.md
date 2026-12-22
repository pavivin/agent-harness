---
name: critical-review
description: Use when reviewing a feature branch, diff, or merge request in a critical Python backend service (payments, billing, webhooks, queue consumers, LLM proxy, async APIs) before merge, or when asked to apply review findings with --fix. Default target branch is develop.
metadata:
  author: pavivin
  version: 1.0.0
---

# Critical Review

Review for services where a bug means lost money, a double refund, a hung worker, or a broken mobile client. There are three questions:
1. Does the code do what its description and its own code say it does?
2. Is it stable under failure?
3. Is it small and readable?

**Usage:** `/critical-review [base-branch | MR-URL] [--fix]`. The base defaults to `develop`, then `main`.

## Step 1: Collect (one pass)

**MR URL given** (`https://<host>/<group>/<repo>/-/merge_requests/<iid>`):

```bash
U=<MR-URL>; R=${U%%/-/*}; I=${U##*/}
glab mr view $I -R $R -F json --jq '{title,description,source_branch,target_branch,sha}'   # intent source #1
glab mr view $I -R $R -c        # existing discussion: don't repeat resolved points
glab mr diff $I -R $R --raw
```

- Read changed files at the MR head: `git fetch origin <source_branch>`, then `git show origin/<source_branch>:<path>`. Don't switch the user's branch.
- `glab` not authenticated → ask the user to run `! glab auth login`.
- `--fix` only if the current branch is `source_branch` and `HEAD` equals `sha`; otherwise report `--fix skipped (branch not checked out)`.
- Never post MR comments unless the user asks.

**Local branch:**

```bash
BASE=${BASE:-develop}; git rev-parse --verify -q $BASE >/dev/null || BASE=main
git log --format='%h %s%n%b' $BASE..HEAD      # intent source #1
git diff --stat $BASE...HEAD; git diff $BASE...HEAD
cat CLAUDE.md AGENTS.md 2>/dev/null; grep -A40 '\[tool.ruff' pyproject.toml
```

Then:
- Read every changed file in full.
- Grep for the helpers this diff should reuse: `timeout`, `retry`, `commit`, `duplicate|idempot`, `get_client|session|pool`, `settings`.
- If `references/repos.md` exists, read the section for this repo. It is yours to write: helpers to reuse, contracts, known weak spots. Keep it private.

The repo's CLAUDE.md, AGENTS.md and lint config override any generic style advice. For example, if the repo logs with f-strings `{var=}`, never suggest `%s`.

## Step 2: Build the intent list

Write down every promise from:
- commit messages and the MR description;
- docstrings, function and variable names, and comments in the changed code.

Mark each promise **MET**, **PARTIAL** or **NOT MET**, and cite `path:line`.
- **Explicit promise** (commit/MR text, docstring) NOT MET or PARTIAL → BLOCKER finding.
- **Inferred promise** (function/variable name, comment) → severity by impact, per the table below.
- **Can't be verified inside this repo** (router, caller or config missing) → Questions, not Findings.

## Step 3: Check

Walk `references/checklist.md` over the changed lines: intent, stability, contracts, security, performance, readability, tests.

## Step 4: Verify each finding before reporting

A finding survives only if you can:
- state a concrete failure scenario: input or state → wrong outcome;
- point at the exact line.

Anything that depends on an unknown external system ("the upstream probably needs X") goes under **Questions**, not Findings.

## Fix rule (no invented workarounds)

Each fix is the **smallest change that removes the root cause**:
1. **An existing repo helper or pattern is available:** cite it as `path:line` and use it.
2. **No helper exists:** use the stdlib or an already-installed dependency, done the standard way.
3. **The fix would need new infrastructure** (outbox, cache, lock, circuit breaker, new module, new layer, DI, feature flag): don't propose it as the fix. Put it under **Questions** so the author can decide.

Treat these patterns *in the code under review* as findings, because they hide the root cause:
- `sleep()` used to get past a race or before a fallback;
- matching on exception message strings;
- `except Exception: pass`;
- branching on a test-environment flag;
- a new hand-rolled retry loop;
- `# type: ignore` without an error code;
- `assert` used to validate external data.

## Scope

- Report only lines the diff adds or changes, plus existing code the diff now calls in a way that breaks it (anchor that finding on the call site).
- **Code the diff doesn't touch: omit it.**

## Severity

| Level | Meaning |
|---|---|
| BLOCKER | intent NOT MET, money or data loss, double side effect, contract break, secret or PII leak, possible hang (missing timeout), event loop blocked |
| MAJOR | breaks under realistic failure or load, missing tests for new behavior or failure paths, function doing several jobs |
| MINOR | readability, local perf, fluff comments, naming |

Skip formatting nits that ruff already catches.

## Output (exactly this shape)

```
## Verdict: APPROVE | REQUEST CHANGES — <one line why>

### Intent
| Promise (source) | Status | Evidence |

### Findings
N. [SEVERITY] path:line — <defect>.
   Scenario: <input/state → wrong outcome>.
   Fix: <minimal change; reuse `helper` at path:line>.

### Questions (max 5, the ones that most change the fix)
- <decisions for the author; new infrastructure ideas; unknown upstream contracts>

### Tests to add
- <one line per missing test>
```

Findings are ranked most severe first. There is no praise section and no restating of the diff.

## --fix mode

1. Apply the BLOCKER and MAJOR fixes exactly as the review lists them. Don't refactor or rename anything the review doesn't mention, and don't pick up anything from Questions.
2. Run the repo's own checks, e.g. `uv run ruff check`, `uv run mypy <files>`, `uv run pytest <related tests>`. Report failures with their output.
3. **Never commit.**
4. Re-report each finding as `fixed`, `skipped (why)` or `needs author`.

## Red flags: stop and rewrite the finding

| Thought | Reality |
|---|---|
| "Add an outbox/cache/lock to be safe" | That is new infrastructure. It goes under Questions. |
| "Also fix this old code nearby" | It is out of scope. Omit it. |
| "Upstream likely requires field X" | This is unverified. Ask it as a Question. |
| "Use `%s` logging, it's best practice" | Repo convention wins. Check AGENTS.md. |
| "Function is long but works" | If it does several jobs, it's MAJOR: name the functions to split it into. |
| "Comment is harmless" | A comment that restates the code is MINOR: delete it. |
