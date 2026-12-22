#!/usr/bin/env bash
# Tests hooks/mr-watch-nudge and the verdict logic of hooks/mr-stop-check against the real
# core with temp state dirs (GITLAB_MR_STATE_DIR). No network. Cases: tests/fixtures/hook-cases.md.
# Usage: tests/test-hooks.sh [-h|--help]
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests the gitlab-mr nudge and stop hooks. Needs bash and python3. VERBOSE=1 prints passing checks."
  exit 0
fi

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
pass=0
fail=0
export GITLAB_MR_STATE_DIR=$tmp/state
export CLAUDE_PLUGIN_ROOT=$root
export GITLAB_MR_GLAB=false PYTHONDONTWRITEBYTECODE=1 # these hooks must not call glab

check() {
  local desc=$1
  shift
  if "$@"; then
    pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    $desc"; fi
  else
    fail=$((fail + 1)); echo "FAIL  $desc"
  fi
}
has() { grep -q -- "$1" <<<"$2"; }
empty() { [[ -z $1 ]]; }

nudge() { printf '%s' "$1" | python3 "$root/hooks/mr-watch-nudge"; }
bash_in() { # bash_in <command> <stdout> [session]
  python3 -c 'import json,sys; print(json.dumps({"tool_name":"Bash","session_id":sys.argv[3],"tool_input":{"command":sys.argv[1]},"tool_response":{"stdout":sys.argv[2]}}))' "$1" "$2" "${3:-s1}"
}
url=https://gitlab.example.com/g/p/-/merge_requests/7

out=$(nudge "$(bash_in 'glab mr create --fill' "Creating merge request
$url")")
check "nudge: glab mr create names the MR url and mr-watch" bash -c 'grep -q "mr-watch" <<<"$1" && grep -q "merge_requests/7" <<<"$1" && grep -q additionalContext <<<"$1"' _ "$out"
out=$(nudge "$(bash_in 'git push origin feature/x' "remote: View merge request for feature/x:
remote:   $url")")
check "nudge: git push to feature branch with MR url" has mr-watch "$out"
out=$(nudge "$(bash_in 'git push origin main' "remote: $url")")
check "nudge: git push to main -> silent" empty "$out"
out=$(nudge "$(bash_in 'while true; do glab ci status; sleep 30; done' "")")
check "nudge: polling loop -> pointer to mr-watch" has mr-watch "$out"
out=$(nudge "$(bash_in 'while true; do glab ci status; sleep 30; done' "")")
check "nudge: polling pointer once per session" empty "$out"
out=$(nudge "$(bash_in 'glab mr view 7' "")")
check "nudge: single glab mr view -> silent" empty "$out"
out=$(nudge "$(bash_in 'ls -la' "")")
check "nudge: unrelated Bash -> silent" empty "$out"
out=$(nudge "$(bash_in "$root/scripts/mr-watch $url" "")")
check "nudge: command already mr-watch -> silent" empty "$out"
out=$(nudge '{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!7"},"tool_response":"ok"}')
check "nudge: set_auto_merge -> mr-watch" has mr-watch "$out"
out=$(nudge '{"tool_name":"mcp__gitlab-mr__rebase","tool_input":{"mr":"https://bot:s3cretpw@gitlab.example.com/g/p/-/merge_requests/7"},"tool_response":"ok"}')
check "nudge: URL credentials are not repeated" bash -c 'grep -q "gitlab.example.com/g/p" <<<"$1" && ! grep -q s3cretpw <<<"$1"' _ "$out"
out=$(nudge 'not json'); rc=$?
check "nudge: bad stdin -> exit 0 silent" bash -c '[[ -z $1 && $2 -eq 0 ]]' _ "$out" "$rc"

# Text that is not a strict MR reference never reaches the suggested shell command.
mcp_in() { # mcp_in <mr> <tool output>
  python3 -c 'import json,sys; print(json.dumps({"tool_name":"mcp__gitlab-mr__rebase","tool_input":{"mr":sys.argv[1]},"tool_response":sys.argv[2]}))' "$1" "$2"
}
placeholder() { grep -qF '\"<MR URL>\" --cwd' <<<"$1" && ! grep -q PWNED <<<"$1"; }
# shellcheck disable=SC2016 # literal payloads
for bad in '$(PWNED)' '`PWNED`' '"PWNED"' "'PWNED'" $'\nPWNED'; do
  label=$(printf '%q' "$bad")
  for mr in "$bad" "!7$bad" "$url$bad" "https://gitlab.example.com/g/$bad/-/merge_requests/7"; do
    out=$(nudge "$(mcp_in "$mr" ok)")
    check "nudge: mr input $label (${mr:0:8}) -> placeholder" placeholder "$out"
  done
  badurl="https://gitlab.example.com/g/$bad/-/merge_requests/7"
  out=$(nudge "$(mcp_in "" "$badurl")")
  check "nudge: MCP output URL with $label -> placeholder" placeholder "$out"
  out=$(nudge "$(bash_in 'glab mr create --fill' "$badurl")")
  check "nudge: Bash output URL with $label -> placeholder" placeholder "$out"
done
out=$(nudge "$(mcp_in -x ok)"); check "nudge: option-like mr -> placeholder" placeholder "$out"
for good in '!7' 'group/proj!7' 'feature/x-1.2' "$url"; do
  out=$(nudge "$(mcp_in "$good" ok)")
  check "nudge: valid ref $good is kept" bash -c 'grep -qF -- "$2" <<<"$1" && ! grep -qF "<MR URL>" <<<"$1"' _ "$out" "$good"
done

mkdir -p "$tmp/repo" "$tmp/other"
sleep 0 & deadpid=$!; wait "$deadpid"
state_file() { # state_file <json fields, no braces>
  rm -rf "$tmp/state"; mkdir -p "$tmp/state/mrs"
  python3 - "$tmp/state/mrs/gitlab.example.com-1-7.json" "$tmp/repo" "$1" <<'PY'
import json, sys
from datetime import datetime, timezone
p, cwd, extra = sys.argv[1:4]
now = datetime.now(timezone.utc).isoformat()
d = {"url": "https://x/-/merge_requests/7", "cwd": cwd, "tracked_at": now, "updated_at": now,
     "notified_at": None, "final": False, "watcher_pid": None}
d.update(json.loads("{" + extra + "}"))
json.dump(d, open(p, "w"))
PY
}
stop() { printf '{"cwd":"%s"%s}' "$tmp/repo" "${1:-}" | python3 "$root/hooks/mr-stop-check"; }
blocks() { grep -q '"decision": "block"' <<<"$1"; }
failed='"final": true, "verdict": "FAILED", "blocking_reason": "pipeline_failed", "report": "build:image (build): unauthorized"'

state_file "$failed"
out=$(stop); check "stop: unreported final FAILED -> block with report" bash -c 'grep -q "\"block\"" <<<"$1" && grep -q "build:image" <<<"$1" && grep -q "Tell the user" <<<"$1"' _ "$out"
out=$(stop); check "stop: blocks once, second run silent" empty "$out"
state_file "$failed"
out=$(stop ',"stop_hook_active":true'); check "stop: stop_hook_active -> silent" empty "$out"
state_file "$failed, \"notified_at\": \"$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat())')\""
out=$(stop); check "stop: final already notified -> silent" empty "$out"
state_file "$failed"
stop >/dev/null
python3 - "$tmp/state/mrs/gitlab.example.com-1-7.json" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone
p = sys.argv[1]
d = json.load(open(p))
d["updated_at"] = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
d["verdict"] = "MERGED"
json.dump(d, open(p, "w"))
PY
out=$(stop); check "stop: blocks again after the verdict changes" blocks "$out"
state_file '"final": true, "blocking_reason": "merged"'
out=$(stop); check "stop: old final state without verdict -> silent, no crash" empty "$out"
state_file '"blocking_reason": "pipeline_running", "watcher_pid": '"$deadpid"
out=$(stop); check "stop: non-final, dead watcher -> block" blocks "$out"
state_file '"blocking_reason": "pipeline_running", "verdict": "TIMEOUT", "report": "still running after 90 min", "watcher_pid": '"$deadpid"
out=$(stop); check "stop: TIMEOUT, dead watcher -> block with report" bash -c 'grep -q "\"block\"" <<<"$1" && grep -q "after 90 min" <<<"$1"' _ "$out"
state_file '"blocking_reason": "discussions", "verdict": "WAITING_HUMAN", "watcher_pid": '"$deadpid"
out=$(stop); check "stop: discussions, dead watcher -> block" blocks "$out"
out=$(state_file '"blocking_reason": "discussions", "verdict": "WAITING_HUMAN", "watcher_pid": '"$deadpid"; stop)
check "stop: discussions message tells the user to resolve threads, no watcher advice" bash -c 'grep -q "tell the user which threads to resolve" <<<"$1" && ! grep -q "start one" <<<"$1"' _ "$out"
state_file '"blocking_reason": "pipeline_running", "watcher_pid": '"$$"
out=$(stop); check "stop: non-final, live watcher -> silent" empty "$out"
state_file '"blocking_reason": "pipeline_running", "watcher_pid": '"$deadpid"', "tracked_at": "2020-01-01T00:00:00+00:00"'
out=$(stop); check "stop: state older than 24 h -> silent" empty "$out"

state_file "$failed"
printf '%s\n' '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"!7 https://x/-/merge_requests/7 — MERGED: no — build:image (build): unauthorized. It failed. next: fix (owner: me)"}]}}' >"$tmp/tr.jsonl"
out=$(stop ",\"transcript_path\":\"$tmp/tr.jsonl\""); rc=$?
check "stop: transcript already reports !7 failed -> silent" bash -c '[[ -z $1 && $2 -eq 0 ]]' _ "$out" "$rc"
check "stop: ...and notified_at was set" grep -q notified_at "$tmp/state/mrs/gitlab.example.com-1-7.json"
state_file "$failed"
printf '%s\n' '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"all done"}]}}' >"$tmp/tr.jsonl"
out=$(stop ",\"transcript_path\":\"$tmp/tr.jsonl\""); check "stop: transcript says 'all done' only -> block" blocks "$out"

state_file "$failed"
printf '%s\n' '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"!70 failed earlier, nothing on the other one"}]}}' >"$tmp/tr.jsonl"
out=$(stop ",\"transcript_path\":\"$tmp/tr.jsonl\""); check "stop: !70 in the transcript does not count as reporting !7" blocks "$out"

said() { # said <assistant text>
  state_file '"final": true, "verdict": "MERGED", "blocking_reason": "merged", "report": "r"'
  python3 -c 'import json,sys; print(json.dumps({"message":{"role":"assistant","content":sys.argv[1]}}))' "$1" >"$tmp/tr.jsonl"
  stop ",\"transcript_path\":\"$tmp/tr.jsonl\""
}
for text in '!7 is not merged yet' "!7 isn't merged" '!7 not yet merged' "!7 hasn't been merged" '!7 Merged: no' \
  '!7 **Merged:** no' $'!7 report\nMerged: no' '!7 NOT_MERGED'; do
  check "stop: '$text' does not count as reporting MERGED" blocks "$(said "$text")"
done
for text in '!7 — MERGED: yes' $'!7 was merged\n!8 is not merged yet'; do
  check "stop: '$text' counts as reporting MERGED" empty "$(said "$text")"
done

for reason in draft conflict needs_rebase blocked; do
  state_file "\"blocking_reason\": \"$reason\", \"verdict\": \"WAITING_HUMAN\""
  out=$(stop); check "stop: open $reason without watcher -> block" blocks "$out"
  out=$(stop); check "stop: $reason blocks only once" empty "$out"
done

echo "gitlab-mr hooks: $pass passed, $fail failed"
[[ $fail -eq 0 ]]
