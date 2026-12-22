#!/usr/bin/env bash
# Feeds fake hook JSON to hooks/ruff-check.sh and checks the exit codes. A fake `ruff` on PATH
# reports every file that contains "bad", so no real ruff is needed.
# Usage: hooks/tests/test-ruff-check.sh [-h|--help]
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests hooks/ruff-check.sh. Needs python3."
  exit 0
fi

hook=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/ruff-check.sh
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
pass=0
fail=0

mkdir -p "$tmp/bin" "$tmp/nobin" "$tmp/proj/pkg" "$tmp/noproj" "$tmp/proj/sp ace"
: >"$tmp/proj/pyproject.toml"
for f in proj/pkg/bad.py "proj/sp ace/bad.py" noproj/bad.py proj/notes.md; do echo bad >"$tmp/$f"; done
echo good >"$tmp/proj/pkg/good.py"
# shellcheck disable=SC2016
printf '#!/bin/sh\nfor f; do :; done\ncase "$*" in *--force-exclude*) case "$f" in */excluded/*) exit 0;; esac;; esac\ngrep -q bad "$f" && { echo "F401 fake finding"; exit 1; }\nexit 0\n' >"$tmp/bin/ruff"
# A fake uv that logs each call; `uv run ... check` reports a finding.
printf '#!/bin/sh\necho "$*" >>"%s/uv.log"\ncase "$*" in *--version*) exit 0;; esac\necho "F401 from uv"; exit 1\n' "$tmp" >"$tmp/uvbin-uv"
cp "$tmp/uvbin-uv" "$tmp/bin/uv"
chmod +x "$tmp/bin/ruff" "$tmp/bin/uv"
for b in bash cat dirname python3; do ln -s "$(command -v "$b")" "$tmp/nobin/$b"; done
# uv but no ruff on PATH
cp -a "$tmp/nobin" "$tmp/uvonly" && cp "$tmp/bin/uv" "$tmp/uvonly/uv"
mkdir -p "$tmp/proj/excluded" "$tmp/venv/.venv"
echo bad >"$tmp/proj/excluded/bad.py"
echo bad >"$tmp/venv/bad.py"
: >"$tmp/venv/pyproject.toml"
: >"$tmp/venv/.venv/pyvenv.cfg"

edit() { python3 -c 'import json,sys; print(json.dumps({"tool_name":"Edit","tool_input":{"file_path":sys.argv[1]}}))' "$1"; }

run() { # run <want rc> <label> <input> [PATH]
  local out rc=0
  out=$(printf '%s' "$3" | PATH=${4:-$tmp/bin:$PATH} "$(command -v bash)" "$hook" 2>&1) || rc=$?
  if [[ $rc -eq $1 ]]; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL  want rc $1 got $rc: $2: $out"; fi
}

run 2 "findings block" "$(edit "$tmp/proj/pkg/bad.py")"
run 2 "path with a space" "$(edit "$tmp/proj/sp ace/bad.py")"
run 0 "clean file passes" "$(edit "$tmp/proj/pkg/good.py")"
run 0 "no pyproject.toml" "$(edit "$tmp/noproj/bad.py")"
run 0 "not a .py file" "$(edit "$tmp/proj/notes.md")"
run 0 "missing file" "$(edit "$tmp/proj/pkg/none.py")"
for p in 'garbage' '[1]' '{}' '' '{"tool_input": "x"}'; do run 0 "malformed input: $p" "$p"; done
run 0 "no ruff or uv on PATH" "$(edit "$tmp/proj/pkg/bad.py")" "$tmp/nobin"
run 0 "excluded files are not reported" "$(edit "$tmp/proj/excluded/bad.py")"

uv_calls() { # uv_calls <yes|no> <label>
  local got=no
  [[ -s $tmp/uv.log ]] && got=yes
  if [[ $got == "$1" ]]; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL  uv called=$got: $2"; fi
}
rm -f "$tmp/uv.log"
run 2 "ruff on PATH wins over a project .venv" "$(edit "$tmp/venv/bad.py")"
uv_calls no "ruff on PATH"
run 0 "no ruff on PATH and no .venv" "$(edit "$tmp/proj/pkg/bad.py")" "$tmp/uvonly"
uv_calls no "no .venv, so none is created"
run 2 "no ruff on PATH: the project .venv through uv" "$(edit "$tmp/venv/bad.py")" "$tmp/uvonly"
uv_calls yes "existing .venv"

echo
echo "passed: $pass  failed: $fail"
[[ $fail -eq 0 ]]
