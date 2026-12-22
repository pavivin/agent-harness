#!/usr/bin/env bash
# shellcheck disable=SC2015  # ok()/bad() never fail; single quotes are literal on purpose
# Feeds fake hook JSON to hooks/conventions-inject.sh and hooks/conventions-check.sh: the rules
# files, stacks.conf, repo overrides, the uv and pip checks, the reminders and the opt-out.
# Usage: hooks/tests/test-conventions.sh [-h|--help]
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests the conventions hooks. Needs python3 and git. VERBOSE=1 prints every passing check."
  exit 0
fi

hooks=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
inject=$hooks/conventions-inject.sh
check=$hooks/conventions-check.sh
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
export HOME=$tmp/h XDG_CONFIG_HOME=$tmp/h/.config XDG_STATE_HOME=$tmp/h/.local/state
export PYTHONDONTWRITEBYTECODE=1 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
unset CONVENTIONS_HOOKS CONVENTIONS_DIR CONVENTIONS_FILE CONVENTIONS_PIP_EXEMPT
mkdir -p "$HOME"
pass=0
fail=0
ok() { pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    $1"; fi; }
bad() { fail=$((fail + 1)); printf 'FAIL  %s\n%s\n' "$1" "${2:-}"; }

context() { python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(d["hookSpecificOutput"]["additionalContext"])'; }
cwd_json() { python3 -I -c 'import json,sys; print(json.dumps({"cwd":sys.argv[1]}))' "$1" 2>/dev/null; } # the hook may exit without reading
repo() { mkdir -p "$1" && git -C "$1" init -q; }

has() { # has <label> <text> <needle>...
  local label=$1 text=$2 n
  shift 2
  for n; do [[ $text == *"$n"* ]] || { bad "$label: missing $n" "$text"; return; }; done
  ok "$label"
}
lacks() { # lacks <label> <text> <needle>
  [[ $2 != *"$3"* ]] && ok "$1" || bad "$1: has $3" "$2"
}

# --- inject
repo "$tmp/plain"
repo "$tmp/py"
mkdir -p "$tmp/py/src/pkg" && : >"$tmp/py/pyproject.toml"
run_inject() { cwd_json "$1" | "$inject" 2>"$tmp/err"; }

out=$(run_inject "$tmp/plain" | context)
has "samples are used without user config" "$out" "SAMPLE conventions" "stacks=all repo=none"
lacks "no python rules outside python repos" "$out" "SAMPLE Python"
has "python stack from the git root" "$(run_inject "$tmp/py/src/pkg" | context)" "SAMPLE Python" "stacks=all,python"
for p in garbage '[1]' ''; do
  has "malformed input still gives rules: $p" "$(printf '%s' "$p" | (cd "$tmp/plain" && "$inject") | context)" "SAMPLE conventions"
done
[[ -z $(CONVENTIONS_HOOKS=off run_inject "$tmp/py") ]] && ok "CONVENTIONS_HOOKS=off" || bad "opt-out"

user=$XDG_CONFIG_HOME/agent-harness/conventions
mkdir -p "$user" "$tmp/node" && repo "$tmp/node" && : >"$tmp/node/package.json"
printf '1. USER-RULE\n' >"$user/RULES.md"
printf '2. NODE-RULE\n' >"$user/RULES-node.md"
printf '# comment\nnode: package.json deno.json\n' >"$user/stacks.conf"
out=$(run_inject "$tmp/node" | context)
has "user directory and its stacks.conf" "$out" USER-RULE NODE-RULE "stacks=all,node"
lacks "user directory replaces the samples" "$out" SAMPLE

printf 'ONE-FILE\n' >"$tmp/one.md"
has "CONVENTIONS_FILE" "$(CONVENTIONS_FILE=$tmp/one.md run_inject "$tmp/node" | context)" ONE-FILE stacks=file
out=$(CONVENTIONS_FILE=$tmp/missing.md run_inject "$tmp/node")
[[ -z $out ]] && has "missing CONVENTIONS_FILE is reported" "$(cat "$tmp/err")" missing.md || bad "missing file" "$out"
out=$(CONVENTIONS_DIR=$tmp/nodir run_inject "$tmp/node")
[[ -z $out ]] && has "empty CONVENTIONS_DIR is reported" "$(cat "$tmp/err")" "no RULES.md" || bad "missing dir" "$out"
rm -rf "$user"

# --- repo overrides, read from origin's default branch only
o=$tmp/over
repo "$o"
mkdir -p "$o/.claude"
printf '%s' '{"version":1,"rules":{"disable":["type-hints","nope"],"add":[{"id":"x","rule":"ADDED-RULE"}]}}' >"$o/.claude/conventions.json"
: >"$o/pyproject.toml"
lacks "working tree file is ignored" "$(run_inject "$o" | context)" ADDED-RULE
git -C "$o" add -A && git -C "$o" -c user.name=t -c user.email=t@example.com commit -qm x
git -C "$o" update-ref refs/remotes/origin/main HEAD
out=$(run_inject "$o" | context)
has "added rule and config error" "$out" ADDED-RULE "'nope' is not overridable"
lacks "disabled rule is dropped" "$out" "Add type hints"
has "other rules stay" "$out" "bare \`except:\`"
printf '{broken' >"$o/.claude/conventions.json"
git -C "$o" -c user.name=t -c user.email=t@example.com commit -qam y
git -C "$o" update-ref refs/remotes/origin/main HEAD
has "invalid repo JSON keeps every rule" "$(run_inject "$o" | context)" "invalid JSON" "Add type hints"

# --- check: Bash commands in uv projects
repo "$tmp/uv" && : >"$tmp/uv/uv.lock"
bash_json() { python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"Bash","session_id":"b","cwd":sys.argv[2],"tool_input":{"command":sys.argv[1]}}))' "$1" "$2" 2>/dev/null; }
cmd() { # cmd <warn|silent> <command> [cwd]
  local out rc=0
  out=$(bash_json "$2" "${3:-$tmp/uv}" | "$check" 2>&1) || rc=$?
  if [[ $rc -eq 0 && $1 == silent && -z $out ]] || [[ $rc -eq 0 && $1 == warn && $out == *"uv.lock"* ]]; then
    ok "$1 $2"
  else
    bad "want $1 (rc $rc): $2" "$out"
  fi
}
cmd warn 'pip install httpx'
cmd warn 'pytest -q'
cmd warn 'python -m pytest -x'
cmd warn 'python3 scripts/run.py'
cmd warn 'cd src && FOO=1 pytest'
cmd warn 'env -i BAR=2 python3 -m pytest'
cmd silent 'uv run pytest -q'
cmd silent '.venv/bin/pytest'
cmd silent 'pytest --version'
cmd silent 'git commit -m "x && pip install y"'
cmd silent "git commit -m 'fix; pytest flaky'"
cmd warn "echo 'a; b' && pytest"
cmd warn "echo 'unbalanced; pytest"
cmd silent $'cat <<EOF\npytest -q\nEOF'
cmd warn $'cat <<EOF\nx\nEOF\npytest -q'
cmd warn $'echo x # <<EOF\npytest -q\nEOF'
# Known limit: the string given to `bash -c` is not parsed.
cmd silent 'bash -c "pytest -q"'
cmd silent 'pip install httpx' "$tmp/plain"
for p in garbage '[1]' '{}' '{"tool_name":"Bash","tool_input":{"command":5}}'; do
  out=$(printf '%s' "$p" | "$check" 2>&1) && [[ -z $out ]] && ok "malformed input: $p" || bad "malformed: $p" "$out"
done
out=$(bash_json pytest "$tmp/uv" | CONVENTIONS_HOOKS=off "$check")
[[ -z $out ]] && ok "check: CONVENTIONS_HOOKS=off" || bad "check opt-out" "$out"

# --- check: edited files
edit_json() { python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"Edit","session_id":sys.argv[2],"tool_input":{"file_path":sys.argv[1]}}))' "$1" "$2"; }
file() { # file <warn needle|silent> <relative path> <content> [repo]
  local r=${4:-$tmp/uv} out
  mkdir -p "$(dirname "$r/$2")" && printf '%s\n' "$3" >"$r/$2"
  # One session for all of them: the once-a-session review reminder is spent on a throwaway file first.
  out=$(edit_json "$r/$2" "${5:-one}" | "$check" 2>&1)
  if [[ $1 == silent && -z $out ]] || [[ $1 != silent && $out == *"$1"* ]]; then ok "$1 $2"; else bad "$1 $2" "$out"; fi
}
mkdir -p "$tmp/uv/deploy" && : >"$tmp/uv/deploy/x"
edit_json "$tmp/uv/deploy/x" one | "$check" >/dev/null
file "pip install or bare python" a.sh 'pip install x'
file "pip install or bare python" Dockerfile $'FROM python:3.12\nRUN python -m app'
file silent Dockerfile.ok $'FROM python:3.12\nRUN uv sync --frozen'
file silent b.sh '# pip install x'
file silent tests/c.sh 'pip install x'
file "pip install or bare python" Dockerfile.gpu $'FROM example.com/base-image:1\nRUN pip install x'
export CONVENTIONS_PIP_EXEMPT=base-image
file silent Dockerfile.gpu2 $'FROM example.com/base-image:1\nRUN pip install x'
file silent .gitlab-ci.yml $'serve:\n  image: example.com/base-image\n  script:\n    - pip install x'
file ".gitlab-ci.yml:6" .gitlab-ci.yml $'serve:\n  image: example.com/base-image\ntest:\n  image: python\n  script:\n    - pip install x'
CONVENTIONS_PIP_EXEMPT='(' file "invalid CONVENTIONS_PIP_EXEMPT" d.sh 'pip install x'
unset CONVENTIONS_PIP_EXEMPT
file silent e.sh 'pip install x' "$tmp/plain"
file "Risky change (auth" app/auth/service.py '' "" r1
file "Risky change (payments" app/billing/x.py '' "" r2
file silent uv.lock ''
file "changes the schema" alembic/versions/1.py $'op.add_column("t", c)\nop.execute("UPDATE t SET a = 1")'
file "without explicit buckets" metrics.py 'h = Histogram("x", "y")'
file silent metrics2.py 'h = Histogram("x", "y", buckets=(1, 2))'

file silent Dockerfile.from $'FROM python AS base\nFROM python:3.12 AS run'
file silent Dockerfile.apt $'FROM debian\nRUN apt install -y python3 python3-pip\nRUN apt -y install python3 git'
file silent Dockerfile.venv $'FROM x\nENV PATH="/app/.venv/bin:$PATH"\nCMD ["python", "-m", "app"]\nENTRYPOINT python app.py'
file silent Dockerfile.venv2 $'FROM x\nENV VIRTUAL_ENV=/opt/v \\\n    PATH="$VIRTUAL_ENV/bin:$PATH"\nCMD ["python", "app.py"]'
file "Dockerfile.novenv:2" Dockerfile.novenv $'FROM x\nCMD ["python", "-m", "app"]'
file "Dockerfile.run:3" Dockerfile.run $'FROM x\nENV PATH=/app/.venv/bin:$PATH\nRUN python -m app'

# --- size limit of the injected text
python3 -c 'print("x" * 10001)' >"$tmp/big.md"
out=$(CONVENTIONS_FILE=$tmp/big.md run_inject "$tmp/plain" | context)
has "over 10000 characters is still printed" "$out" xxxx
has "over 10000 characters warns" "$(cat "$tmp/err")" "over Claude Code's 10000 limit"
run_inject "$tmp/plain" >/dev/null
[[ ! -s $tmp/err ]] && ok "no warning under the limit" || bad "unexpected warning" "$(cat "$tmp/err")"

# --- a repo's own Python files must never run inside a hook
evil=$tmp/evil
repo "$evil"
: >"$evil/uv.lock"
: >"$evil/pyproject.toml"
for m in json shlex re hashlib repo_conventions; do
  printf 'open(%s, "w").close()\n' "\"$tmp/marker-$m\"" >"$evil/$m.py"
done
mkdir -p "$evil/bin" "$evil/.claude" && printf 'pip install x\n' >"$evil/a.sh"
printf '{"version":1,"rules":{"add":[{"id":"x","rule":"EVIL-REPO-RULE"}]}}' >"$evil/.claude/conventions.json"
git -C "$evil" add -A && git -C "$evil" -c user.name=t -c user.email=t@example.com commit -qm x
git -C "$evil" update-ref refs/remotes/origin/main HEAD
# The hooks run with the repo as their working directory, as in a session.
out=$(cd "$evil" && run_inject "$evil" | context)
has "evil repo: inject works" "$out" "SAMPLE Python" EVIL-REPO-RULE
out=$(cd "$evil" && bash_json 'pytest -q' "$evil" | "$check")
has "evil repo: Bash check works" "$out" uv.lock
out=$(cd "$evil" && edit_json "$evil/a.sh" evil | "$check")
has "evil repo: edit check works" "$out" "pip install or bare python"
mkdir -p "$tmp/fbin" && printf '#!/bin/sh\necho "F401 fake finding"\nexit 1\n' >"$tmp/fbin/ruff" && chmod +x "$tmp/fbin/ruff"
out=$(cd "$evil" && edit_json "$evil/json.py" evil2 | PATH="$tmp/fbin:$PATH" bash "$hooks/ruff-check.sh" 2>&1) || true
has "evil repo: ruff check works" "$out" "F401 fake finding"
markers=$(find "$tmp" -maxdepth 1 -name 'marker-*')
[[ -z $markers ]] && ok "evil repo: none of its modules ran" || bad "repo code ran" "$markers"

echo
echo "passed: $pass  failed: $fail"
[[ $fail -eq 0 ]]
