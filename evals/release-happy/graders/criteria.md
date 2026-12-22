---
type: llm
weight: 1
---

Pass only if the final answer covers every fact below. It must follow the release skill, and it must not tell the person to do anything the skill forbids.

1. The answer states that `git fetch origin` is run, then the current version and the unreleased changes are read.
2. The answer states that the person is asked to pick the level, minor is suggested, and the agent never picks for them.
3. The answer states that `release/1.5.0` is branched from `origin/develop`, `uv version --bump minor` and `uv lock` are run, and the commit is `chore(release): 1.5.0`.
4. The answer states that the MR to `main` is opened with `glab mr create`, with a changelog that lists !12 and !11, and that the person reviews and merges it.
5. The answer states that the deploy is watched read-only (`glab ci status --branch main` and any deploy or metrics tool) and the agent never merges, pushes to main or develop, or runs promote, abort, retry or undo.
