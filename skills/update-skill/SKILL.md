---
name: update-skill
description: Update a skill that already exists in a shared skills repository with a new version made in claude.ai, shown as a diff first and then pushed for review. Use when the person wants to update, change, replace or republish a skill that is already in the team's repository.
---

# Update a skill

Needs the `skill-publish` skill installed next to this one: it holds the script. It works from the
latest default branch in a temporary git worktree; the person's own checkout is not changed. The
repository is `SKILLS_REPO` or `--repo` (setup: see `skill-publish`). For a skill that does not exist
yet, use `skill-publish`.

1. Ask, in plain words, unless already said:
   - Which skill: run `python3 "${CLAUDE_SKILL_DIR}/../skill-publish/scripts/skill_publish.py" list`
     and let the person pick.
   - Where the new version is: a `.zip` they downloaded (default: the newest in `~/Downloads`), a
     folder, or the synced copy Claude Code keeps of a claude.ai skill
     (`~/.claude/skills/synced/`; use `--from-synced <name>`).
2. Show what changes. This changes nothing and pushes nothing:
   ```bash
   python3 "${CLAUDE_SKILL_DIR}/../skill-publish/scripts/skill_publish.py" diff <skill> \
     [--repo <clone>] [--zip <file> | --dir <folder> | --from-synced <name>]
   ```
   Summarize the diff in plain words: which files are new, removed or changed, and what the
   changed instructions now say. On `No changes:`, say so and stop.
3. Get a yes. Say that the update goes to a new branch for review and replaces the skill's folder:
   files missing from the new version are deleted.
4. Run, with the same options as in step 2:
   ```bash
   python3 "${CLAUDE_SKILL_DIR}/../skill-publish/scripts/skill_publish.py" update <skill> \
     [--repo <clone>] [--zip <file> | --dir <folder> | --from-synced <name>] --yes
   ```
5. Pass the result line on as is, or the `Not published:` reason. Add `--verbose` only when the
   person asks for details.

Never edit the skill files, push or create the request yourself; the command does it.
