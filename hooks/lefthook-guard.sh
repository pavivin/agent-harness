#!/usr/bin/env bash
# session: tell Claude to install lefthook if the repo has a config but no installed hooks.
# pretool: block git commands that bypass lefthook.
mode="$1"
input=$(cat)

if [ "$mode" = session ]; then
  root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
  ls "$root"/lefthook.y*ml "$root"/.lefthook.y*ml >/dev/null 2>&1 || exit 0
  hooks=$(git -C "$root" rev-parse --git-path hooks 2>/dev/null)
  case "$hooks" in /*) ;; *) hooks="$root/$hooks" ;; esac
  grep -qs lefthook "$hooks/pre-commit" && exit 0
  echo "lefthook config found in $root but hooks are not installed. Run 'uv run lefthook install' (or 'lefthook install') before committing."
  exit 0
fi

if [ "$mode" = pretool ]; then
  cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty')
  [ -n "$cmd" ] || exit 0
  # replace quoted strings so commit messages cannot trigger a match but arguments stay in place
  bare=$(printf '%s' "$cmd" | sed -E "s/\"[^\"]*\"/Q/g; s/'[^']*'/Q/g")
  git_cmd='git([[:space:]]+-[cC][[:space:]]+[^[:space:]]+)*[[:space:]]+'
  if printf '%s' "$bare" | grep -Eq "(^|[^A-Za-z_])LEFTHOOK=(0|false)|${git_cmd}(commit|push|merge|am|cherry-pick)[^|;&]*[[:space:]]--no-verify([[:space:]]|\$)|${git_cmd}commit[^|;&]*[[:space:]]-[a-zA-Z]*n[a-zA-Z]*([[:space:]]|\$)"; then
    echo "Blocked: this command bypasses lefthook/git hooks. Fix the hook failure instead, or ask the user to run it themselves." >&2
    exit 2
  fi
fi
exit 0
