---
name: skill-publish
description: Publish a new skill made in claude.ai to a shared skills repository as a branch and merge or pull request for review. Use when the person wants to publish, share or upload a new skill they made in claude.ai, or has a downloaded skill .zip to add to the team's repository. To change a skill that already exists there, use update-skill.
---

# Publish a new skill

Runs `python3 "${CLAUDE_SKILL_DIR}/scripts/skill_publish.py"`. It checks the skill, commits it on a
new branch from the latest default branch in a temporary git worktree and pushes. The person's own
checkout is not changed. If the skill sits inside a Claude Code plugin, the plugin's patch version is
raised. On GitLab the push also opens a merge request; elsewhere the script prints the branch (and
the pull request link, if the server sends one). Review happens in that request.

Setup, once: a local clone of the skills repository with push access to `origin`, and
`SKILLS_REPO=/path/to/that/clone` (or `--repo`). New skills go to `skills/<name>/`; set
`SKILLS_DIR` or pass `--dest` for another folder.

If the skill already exists there (check with `list`), use the `update-skill` skill instead.

1. Ask, in plain words, unless already said:
   - Where the skill is: a `.zip` they downloaded (default: the newest in `~/Downloads`), a
     folder, or the synced copy Claude Code keeps of a claude.ai skill
     (`~/.claude/skills/synced/`; use `--from-synced <name>`).
2. Say what will be published (skill, file, repository, folder) and get a yes.
3. Run:
   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/skill_publish.py" new [--repo <clone>] [--dest <folder>] \
     [--zip <file> | --dir <folder> | --from-synced <name>] --yes
   ```
4. Pass the result line on as is, or the `Not published:` reason. Add `--verbose` only when the
   person asks for details.

Never edit the skill files, push or create the request yourself; the command does it.
