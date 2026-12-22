#!/usr/bin/env bash
# Post-edit hook: lint edited .py files with ruff when they belong to a project with a
# pyproject.toml. For Claude Code (PostToolUse Edit|Write|MultiEdit, tool_input.file_path):
# exit 2 with the errors on stderr on failure. Exit 0 silently in every other case,
# including when ruff is not installed.
set -euo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  cat <<'EOF'
Usage: ruff-check.sh < hook-input.json   (run by the agent as a post-edit hook)

Reads the hook JSON on stdin and takes the edited file from tool_input.file_path. For a
.py file inside a project with a pyproject.toml, runs `ruff check --force-exclude` on it
with the ruff on PATH. Only without one, and only when the project already has a .venv,
it runs the project's own ruff through `uv run --no-sync` (that executes a program from
the repo); it never creates a .venv. When ruff reports problems it prints them on stderr
and exits 2. Exits 0 silently when the file is not Python, there is no pyproject.toml, or
there is no ruff to use, so it never blocks edits on a machine without ruff.
EOF
  exit 0
fi

# No ruff anywhere: nothing to do.
command -v uv >/dev/null 2>&1 || command -v ruff >/dev/null 2>&1 || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

input=$(cat)
edited=$(printf '%s' "$input" | python3 -I -c '
import json, sys
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
tool_input = data.get("tool_input")
tool_input = tool_input if isinstance(tool_input, dict) else {}
f = tool_input.get("file_path")
if isinstance(f, str) and "\n" not in f:
    print(f)
' 2>/dev/null || true)

[[ -n $edited ]] || exit 0

check_file() { # check_file <path>; returns 1 when ruff reports problems
  local file=$1 dir project ruff_cmd output
  [[ -n $file && $file == *.py && -f $file ]] || return 0

  # Find the nearest pyproject.toml above the file.
  dir=$(cd "$(dirname "$file")" 2>/dev/null && pwd) || return 0
  project=""
  while :; do
    if [[ -f $dir/pyproject.toml ]]; then
      project=$dir
      break
    fi
    [[ $dir == / ]] && break
    dir=$(dirname "$dir")
  done
  [[ -n $project ]] || return 0

  cd "$project" 2>/dev/null || return 0
  if command -v ruff >/dev/null 2>&1; then
    ruff_cmd=(ruff)
  elif [[ -f .venv/pyvenv.cfg ]] && command -v uv >/dev/null 2>&1 &&
    uv run --no-sync --quiet ruff --version >/dev/null 2>&1; then
    ruff_cmd=(uv run --no-sync --quiet ruff)
  else
    return 0 # no ruff on PATH and none in an existing project .venv
  fi

  if ! output=$("${ruff_cmd[@]}" check --no-fix --quiet --force-exclude "$file" 2>&1); then
    {
      echo "ruff check failed for $file (project $project):"
      printf '%s\n' "$output"
    } >&2
    return 1
  fi
  return 0
}

check_file "$edited" || exit 2
exit 0
