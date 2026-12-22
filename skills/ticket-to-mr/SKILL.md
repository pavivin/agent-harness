---
name: ticket-to-mr
description: Take a Jira ticket (for example PROJ-123) to a GitLab merge request. Use when the person gives a Jira key and wants a branch, or says to open an MR for their work. Creates the feature branch, then after the code and mr-ready, opens the MR with glab (or git push options when glab cannot log in) and links it back to Jira.
---

# Jira ticket to GitLab MR

Follow the steps in order. Never run auth commands (`glab auth login` and similar): if one is
needed, print `! <command>` for the person to run. Never merge, never push to `main`, `master`
or `develop`.

`<gitlab host>` below is the host of the `origin` remote. glab is the first choice. If
`command -v glab` finds nothing or `glab auth status --hostname <gitlab host>` fails, use the
"Without glab" paths in steps 2 and 6, and tell the person once:
`! glab auth login --hostname <gitlab host> --web`.

## 0. Defaults
Take these from the person's request or the project's CLAUDE.md / AGENTS.md. Use the value in the
table when neither says otherwise. Ask only when a value is still missing, and ask all such
questions in one message after step 1, before step 2.

| Value | Default |
|---|---|
| Jira site and cloud id | look them up with Atlassian MCP `getAccessibleAtlassianResources`; more than one site: ask |
| Review transition of the project | none (missing) |
| Branch prefix | `feature`; `fix` for a bug |
| MR type by issue type | `Bug`: `fix`, `Story`: `feat`, `Task`: `feat`; any other type: `chore` |
| Existing local branch that is not on origin | reuse it without a question |

No Atlassian MCP: ask for the site URL; the person moves the ticket (step 7).

## 1. Read the ticket
Atlassian MCP `getJiraIssue KEY`: summary, issue type, description. No Atlassian MCP: ask the
person for the summary and the type.
If the description has a code block labelled `mermaid`, keep it for the MR body.
Then `getTransitionsForJiraIssue` on the ticket (read only). If it does not list the review
transition, that value is missing: ask for it with the other questions.

## 2. Branch
```bash
git fetch origin
```
Base branch: the one the project's CLAUDE.md / AGENTS.md names. Otherwise `develop` if
`git ls-remote --heads origin develop` prints a line, otherwise the default branch:
```bash
glab repo view -F json | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["default_branch"])'
```
Without glab: `git symbolic-ref --short refs/remotes/origin/HEAD` (strip `origin/`), or
`git remote show origin`.

Branch name: `<prefix>/KEY-slug`. KEY is upper case. The slug is the summary as lower-case ASCII
words joined by `-`, at most 50 characters; the whole name is at most 70.
```bash
git switch -c <branch> origin/<base>
```
If a branch for KEY already exists (`git branch -a --list "*KEY*"`): reuse a local branch that is
not on origin with `git switch <branch>`. If the branch is on origin, stop and tell the person
(a previous MR may exist).

## 3. Work
Implement the ticket (outside this skill). Put the key in commit messages the way the repo does
it; if a hook already adds it, do not add it twice.

## 4. Before the MR
Run the `mr-ready` skill. Keep its result summary for the MR body.

## 5. Push
`git push -u origin HEAD`. Feature branch only.
Without glab, do not push plain here: git sends push options only when a ref changes, so a later
push opens no MR. Push once with the options from step 6 instead.

## 6. Merge request
Type: `fix` if the branch prefix is `fix` or `hotfix`, else from the issue type (step 0). Do not
ask; the person may change it. Title: `[KEY] type: summary`. Body:

```markdown
## Jira
<site URL>/browse/KEY

<mermaid block from the ticket, copied unchanged, if there is one>

## Changes
- <one line per meaningful change>

## Testing
- <commands run and results>

## mr-ready
<summary from mr-ready: each step with its result>
```

Keep the text plain: short sentences, active voice, one term per concept.

Create it, targeting the base branch from step 2:
```bash
glab mr create --source-branch "$(git branch --show-current)" --target-branch <base> \
  --title "<title>" --description "<body>" --assignee @me --remove-source-branch --yes
```
Print the MR URL.

Without glab, step 5's push itself opens the MR (no plain push first), with push options:
```bash
git push -u origin HEAD -o merge_request.create -o merge_request.target=<base> \
  -o merge_request.title="<title>" -o merge_request.description="<one-line summary>" \
  -o merge_request.remove_source_branch -o merge_request.assign=<username>
```
Drop `merge_request.assign` if the username is not known. A push option cannot hold newlines:
use a one-line summary, and print the full body for the person to paste into the MR. Read the
MR URL from the "View merge request" line of the push output. If the branch was already pushed
earlier, or the push options fail, print a prefilled link and ask the person to open it and
paste the body:
`https://<gitlab host>/<project path>/-/merge_requests/new?merge_request[source_branch]=<branch>&merge_request[target_branch]=<base>&merge_request[title]=<urlencoded title>`

## 7. Jira
Show the person the comment (the MR URL) and the review transition, and get a yes. This
confirmation stays even when every value came from the defaults. Then `addCommentToJiraIssue`
with the MR URL, and `getTransitionsForJiraIssue` again to take the id of that transition for
`transitionJiraIssue`. No MCP: print the MR URL and tell the person to move the ticket.

## 8. Stop
Never merge. A person merges.
