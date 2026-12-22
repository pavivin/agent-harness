---
name: release
description: Release a service or library from a GitLab repo - a release MR with a version bump, or a hotfix MR plus back-merge - then watch the deploy read-only. A person merges; Claude never does. Use when the person says release, ship to prod, cut a version, hotfix, or asks how a release is going.
---

# Release

Only create MRs. Never push to `main`/`master`/`develop`, never `glab mr merge`, never set
auto-merge. A merge to the production branch is the person's decision: show them the MR, ask them
to review and merge it, and wait.

`<gitlab host>` is the host of the `origin` remote. glab is the first choice. If
`command -v glab` finds nothing or `glab auth status --hostname <gitlab host>` fails, use
"Without glab" below and tell the person once: `! glab auth login --hostname <gitlab host> --web`.
Never run auth commands yourself. A host that cannot run a command gets it printed for the person
instead.

## 0. Branches and defaults
Read the project's CLAUDE.md / AGENTS.md and CI config first: they say which branches the repo
uses, how it versions and how it deploys. Where they say nothing:

| Value | Default |
|---|---|
| `<prod>`: the production branch | the default branch |
| `<source>`: where unreleased work sits | `develop` if `origin/develop` exists and is not `<prod>`, else `<prod>` |
| MR assignee | `@me` |
| Back-merge (only when `<source>` is not `<prod>`) | open the MR after a person merged the release |
| Watch window after the deploy | 30 minutes |

If the branch model is unclear, ask. A default never replaces a confirmation.

## 1. Facts
- `git fetch origin --tags`.
- Current version: `uv version --short` in a uv repo; otherwise the file or tag the repo uses.
- Changes: `git log --first-parent --format='%h %s%n%b' <base>..origin/<source>`. `<base>` is
  `origin/<prod>`, or the last release tag when `<source>` is `<prod>`. Leave out back-merges of
  `<prod>`. A merge commit body holds the MR title and `See merge request ...!<iid>`.
- Suggested level: major for a breaking change (`type!:` or `BREAKING CHANGE`), else minor for any
  `feat`, else patch.
- No changes: say "nothing to release" and stop.

## 2. Level
Show the changes and the suggested level. The person picks patch, minor or major. Never pick for
them. Ask this and every missing value in one message.

## 3. Release MR (normal)
1. `git switch -c release/<next> origin/<source>`
2. Bump the version. uv: `uv version --bump <level>`, then `uv lock` (they change only
   `pyproject.toml` and `uv.lock`). Other stacks: the repo's own command; ask if unknown.
3. Commit `chore(release): <next>`.
4. `git push -u origin HEAD`
5. `glab mr create --source-branch release/<next> --target-branch <prod> --title "Release <next>" --description "<changelog>" --assignee <assignee> --yes`
6. Print the MR URL and ask the person to review and merge it.
7. Only when `<source>` is not `<prod>`, after the person merged it:
   `glab mr create --source-branch <prod> --target-branch <source> --title "Back-merge release <next> into <source>" --assignee <assignee> --yes`.
   If that MR has conflicts, tell the person. Do not resolve them on `<source>`.

Without glab, step 4 opens the MR on the push:
`git push -u origin HEAD -o merge_request.create -o merge_request.target=<prod> -o merge_request.title="Release <next>" -o merge_request.description="<one-line summary>" -o merge_request.assign=<username>`
(drop `assign` if the username is unknown; push options hold no newlines, so print the changelog
for the person to paste). Read the MR URL from the "View merge request" line. If that fails, print
`https://<gitlab host>/<project path>/-/merge_requests/new?merge_request[source_branch]=release/<next>&merge_request[target_branch]=<prod>&merge_request[title]=<urlencoded>`
and ask the person to open it. The back-merge never uses push options (they would push `<prod>`):
print the same kind of link with source `<prod>`, target `<source>`.

Changelog = the change list grouped by level, each with `!iid` when there is one. Do not add a
changelog file unless the repo already has one.

## 4. Hotfix
1. `git switch -c hotfix/<slug> origin/<prod>`; make the fix and commit it.
2. Patch bump as in step 3.2; commit `chore(release): <next>`.
3. `git push -u origin HEAD` (the `hotfix/<slug>` branch only).
4. `glab mr create --source-branch hotfix/<slug> --target-branch <prod> --title "Hotfix <next>: <summary>" --description "<what and why>" --assignee <assignee> --yes`
5. Ask the person to review and merge it. Then back-merge as in step 3.7, titled
   "Back-merge hotfix <next> into <source>".

Without glab, step 3's push itself carries the push options (`-o merge_request.create`,
`merge_request.target=<prod>`, title `Hotfix <next>: <summary>`, as in the release flow) and step 4
is skipped; a later push opens no MR. The back-merge is link-only. If the branch was already
pushed, print the prefilled link.

## 5. Watch (read-only)
After the person merged, report each of these you can, as OK, FAIL, BLOCKED or WAITING with
evidence:
- Pipeline: `glab ci status --branch <prod>` / `glab ci view`. Without glab: print
  `<project url>/-/pipelines?ref=<prod>`. A manual deploy job is started by a person.
- Deploy, if the repo's docs name it and you have read access. Argo CD:
  `kubectl --context <ctx> -n <ns> get application <app>`. Argo Rollouts:
  `kubectl argo rollouts get rollout <rollout> -n <ns> --context <ctx>`.
- Metrics, if there is a metrics tool (for example Grafana MCP): error rate and latency of the
  service over the watch window.
- Links: MR, pipeline, deploy tool, dashboards.

Any step without access: one line `BLOCKER: <what> - ask the person who owns the deploy`, then go
on.

## 6. Rollback advice only
On a failed deploy, advise a fix forward or a revert MR. Never run `promote`, `abort`, `retry`,
`undo` or any other command that changes production.

## 7. Libraries (nothing to deploy)
Stop after the MR is merged and the pipeline that publishes the release is green.
