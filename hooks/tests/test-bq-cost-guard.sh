#!/usr/bin/env bash
# shellcheck disable=SC2015,SC2016  # ok()/bad() never fail; single quotes are literal on purpose
# Feeds fake hook JSON to hooks/bq-cost-guard.py with a temp XDG_STATE_HOME and checks the decisions.
# A fake `bq` comes first on PATH and fails the run if anything calls it.
# Usage: hooks/tests/test-bq-cost-guard.sh [-h|--help]
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests hooks/bq-cost-guard.py. Needs python3."
  echo "VERBOSE=1 prints every passing check."
  exit 0
fi

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
guard=$root/bq-cost-guard.py
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
export XDG_STATE_HOME=$tmp/state
unset BQ_GUARD_ASK_GB BQ_GUARD_SERVER BQ_GUARD_PRICE_PER_TIB
mkdir -p "$tmp/bin"
printf '#!/bin/sh\necho called >"%s/bq-called"\nexit 1\n' "$tmp" >"$tmp/bin/bq"
chmod +x "$tmp/bin/bq"
export PATH=$tmp/bin:$PATH
pass=0
fail=0
TOOL=mcp__bigquery__execute_sql

hook_json() { # hook_json <event> <session> <sql> <dry_run> [bytes] [shape]
  python3 - "$TOOL" "$@" <<'PY'
import json, sys
tool, event, session, sql, dry = sys.argv[1:6]
bytes_ = sys.argv[6] if len(sys.argv) > 6 else ""
shape = sys.argv[7] if len(sys.argv) > 7 else "text"
d = {"session_id": session, "hook_event_name": event, "tool_name": tool,
     "tool_input": {"sql": sql, "dry_run": dry == "true"}}
if event == "PostToolUse":
    job = {"kind": "bigquery#job", "configuration": {"dryRun": True},
           "statistics": {"query": {"totalBytesProcessed": bytes_, "cacheHit": False},
                          "totalBytesProcessed": bytes_}}
    if shape == "text":
        d["tool_response"] = [{"type": "text", "text": json.dumps(job, indent=2)}]
    elif shape == "quoted":  # what Claude Code passes for MCP Toolbox: a JSON string literal
        d["tool_response"] = [{"type": "text", "text": json.dumps(json.dumps(job, indent=2))}]
    else:
        d["tool_response"] = job
print(json.dumps(d))
PY
}

decision() { # prints allow|ask|deny for the hook output on stdin
  python3 -c '
import json, sys
s = sys.stdin.read().strip()
if not s:
    print("allow"); sys.exit()
d = json.loads(s)
print(d["hookSpecificOutput"]["permissionDecision"])'
}

check() { # check <want> <desc> <hook output> <rc>
  local want=$1 desc=$2 out=$3 rc=$4 got
  got=$(printf '%s' "$out" | decision 2>/dev/null) || got="bad-json"
  if [[ $rc -eq 0 && $got == "$want" ]]; then
    pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then printf 'ok    %-5s  %s\n' "$want" "$desc"; fi
  else
    fail=$((fail + 1)); printf 'FAIL  want %-5s got %-5s (rc %s)  %s  %s\n' "$want" "$got" "$rc" "$desc" "$out"
  fi
}

pre() { # pre <want> <desc> <session> <sql> <dry_run>
  local want=$1 desc=$2 s=$3 sql=$4 dry=$5 out rc=0
  out=$(hook_json PreToolUse "$s" "$sql" "$dry" | "$guard" 2>&1) || rc=$?
  check "$want" "$desc" "$out" "$rc"
}

post() { # post <session> <sql> <bytes> [shape]
  local out rc=0
  out=$(hook_json PostToolUse "$1" "$2" true "$3" "${4:-text}" | "$guard" 2>&1) || rc=$?
  [[ $rc -eq 0 && -z $out ]] || { fail=$((fail + 1)); echo "FAIL  post-hook rc $rc output: $out"; }
}

contains() { # contains <desc> <haystack> <needle>
  if [[ $2 == *"$3"* ]]; then
    pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    $1"; fi
  else
    fail=$((fail + 1)); echo "FAIL  $1: '$3' not in: $2"
  fi
}

SMALL='SELECT 1 FROM demo_dataset.small_table'
BIG='SELECT * FROM demo_dataset.big_table'

pre allow "dry run is allowed without an estimate" s1 "$BIG" true
pre deny "real run without an estimate is denied" s1 "$BIG" false
out=$(hook_json PreToolUse s1 "$BIG" false | "$guard")
contains "deny reason asks for a dry run first" "$out" "dry_run: true"
post s1 "$SMALL" 988
pre allow "small estimate is allowed" s1 "$SMALL" false
post s1 "$BIG" 60000000000
pre ask "big estimate asks the person" s1 "$BIG" false
out=$(hook_json PreToolUse s1 "$BIG" false | "$guard")
contains "ask reason shows GB" "$out" "60.00 GB"
contains "ask reason shows the cost" "$out" '$0.34 at $6.25/TiB'
pre deny "different SQL is denied" s1 "$BIG WHERE 1=1" false
pre allow "outer whitespace and trailing semicolons still match" s1 "
  $SMALL ;; ;
" false
pre deny "different inner whitespace is denied" s1 "SELECT  1 FROM demo_dataset.small_table" false
post s1 $'SELECT a -- note\n, b FROM t' 988
pre deny "a comment newline is part of the query" s1 'SELECT a -- note , b FROM t' false
post s1 "SELECT ';' AS x" 988
pre deny "a semicolon inside the last literal is kept" s1 "SELECT '' AS x" false
TOOL=mcp__bq-other__execute_sql pre deny "an estimate from another server does not count" s1 "$SMALL" false

reply() { # reply <session> <sql> <tool response JSON>: PostToolUse of a dry run with that response
  python3 -c 'import json,sys; print(json.dumps({"session_id":sys.argv[1],"hook_event_name":"PostToolUse","tool_name":sys.argv[2],"tool_input":{"sql":sys.argv[3],"dry_run":True},"tool_response":[{"type":"text","text":sys.argv[4]}]}))' "$1" "$TOOL" "$2" "$3" | "$guard"
}
reply z "SELECT 0" '{"kind":"bigquery#job","statistics":{"query":{"statementType":"SELECT"}}}'
pre allow "a dry run job without a byte count is 0 bytes" z "SELECT 0" false
reply z "SELECT e" 'Error: query validation failed'
pre deny "error text records nothing" z "SELECT e" false
reply z "SELECT u" '{"result":"ok"}'
pre deny "an unknown shape records nothing" z "SELECT u" false
reply z "SELECT f" '{"status":{"errorResult":{"reason":"invalid"}},"statistics":{"query":{}}}'
pre deny "a failed job records nothing" z "SELECT f" false
reply z "SELECT p" '{"statistics":{"query":{"totalBytesProcessed":"5","totalBytesProcessedAccuracy":"PRECISE"}}}'
pre allow "a PRECISE estimate is allowed" z "SELECT p" false
reply z "SELECT l" '{"statistics":{"query":{"totalBytesProcessedAccuracy":"LOWER_BOUND"}}}'
pre ask "a LOWER_BOUND estimate asks even at 0 bytes" z "SELECT l" false
out=$(hook_json PreToolUse z "SELECT l" false | "$guard")
contains "the ask reason names the accuracy" "$out" "accuracy LOWER_BOUND"
reply z "SELECT t" 'job: {"totalBytesProcessed":"5","totalBytesProcessedAccuracy":"UPPER_BOUND"}'
pre ask "accuracy in non-JSON text is read" z "SELECT t" false
pre deny "estimate from another session does not count" s2 "$SMALL" false

python3 - "$XDG_STATE_HOME/agent-harness/bq-guard/s1.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p))
for v in d.values():
    v["ts"] -= 3601
json.dump(d, open(p, "w"))
PY
pre deny "estimate older than 60 min is denied" s1 "$SMALL" false

post s3 "$BIG" 60000000000 object
BQ_GUARD_ASK_GB=100 pre allow "BQ_GUARD_ASK_GB=100 allows 60 GB" s3 "$BIG" false
BQ_GUARD_ASK_GB=0.5 pre ask "BQ_GUARD_ASK_GB=0.5 asks for 60 GB" s3 "$BIG" false
BQ_GUARD_ASK_GB=lots pre deny "invalid BQ_GUARD_ASK_GB is denied" s3 "$BIG" false
pre ask "tool_response as a plain object is parsed" s3 "$BIG" false

post s4 "$SMALL" 988
pre allow "tool_response as JSON text inside MCP content is parsed" s4 "$SMALL" false
post s5 "$BIG" 60000000000 quoted
pre ask "tool_response as a quoted JSON string (real Claude Code shape) is parsed" s5 "$BIG" false

rc=0; out=$(printf 'not json' | "$guard" 2>&1) || rc=$?
check deny "malformed JSON input is denied" "$out" "$rc"
rc=0; out=$(printf '\xff\xfe{' | "$guard" 2>&1) || rc=$?
check deny "non-UTF-8 input is denied" "$out" "$rc"
rc=0; out=$(echo '{"hook_event_name":"PreToolUse","tool_name":"'$TOOL'","tool_input":{"sql":"SELECT 1"}}' | "$guard" 2>&1) || rc=$?
check deny "missing session id is denied" "$out" "$rc"
rc=0; out=$(echo '{"session_id":"s1","hook_event_name":"PreToolUse","tool_name":"'$TOOL'","tool_input":{"dry_run":false}}' | "$guard" 2>&1) || rc=$?
check deny "missing sql is denied" "$out" "$rc"
printf '{not json' >"$XDG_STATE_HOME/agent-harness/bq-guard/s5.json"
pre deny "corrupt state file is denied" s5 "$SMALL" false
rc=0; out=$(echo '{"session_id":"s1","hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"ls"}}' | "$guard" 2>&1) || rc=$?
check allow "other tools are ignored" "$out" "$rc"
TOOL=mcp__plugin_data_BigQuery__execute_sql pre deny "plugin-scoped tool name is guarded" s9 "$BIG" false
TOOL=mcp__my-bq__execute_sql pre deny "a server name with bq is guarded" s9 "$BIG" false
TOOL=mcp__postgres__execute_sql pre allow "another server's execute_sql is ignored" s9 "$BIG" false
TOOL=mcp__warehouse__execute_sql BQ_GUARD_SERVER=warehouse pre deny "BQ_GUARD_SERVER names the server" s9 "$BIG" false
TOOL=mcp__bigquery__execute_sql BQ_GUARD_SERVER=warehouse pre allow "BQ_GUARD_SERVER replaces the default" s9 "$BIG" false
TOOL=mcp__postgres__execute_sql BQ_GUARD_SERVER='(' pre deny "broken BQ_GUARD_SERVER guards every execute_sql" s9 "$BIG" false
out=$(hook_json PreToolUse s3 "$BIG" false | BQ_GUARD_PRICE_PER_TIB=10 "$guard")
contains "BQ_GUARD_PRICE_PER_TIB changes the cost" "$out" '$0.55 at $10/TiB'
BQ_GUARD_PRICE_PER_TIB=cheap pre deny "invalid BQ_GUARD_PRICE_PER_TIB is denied" s3 "$BIG" false
BQ_GUARD_ASK_GB=nan pre deny "BQ_GUARD_ASK_GB=nan is denied" s3 "$BIG" false
rc=0; out=$(echo '[1]' | "$guard" 2>&1) || rc=$?
check deny "input that is not an object is denied" "$out" "$rc"
post s6 'SELECT "a && b; bash -c" AS x' 60000000000
pre ask "SQL with quotes and shell characters is matched as text" s6 'SELECT "a && b; bash -c" AS x' false

mode=$(stat -c %a "$XDG_STATE_HOME/agent-harness/bq-guard" 2>/dev/null || stat -f %Lp "$XDG_STATE_HOME/agent-harness/bq-guard")
[[ $mode == 700 ]] && { pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    state dir is 700"; fi; } || { fail=$((fail + 1)); echo "FAIL  state dir mode $mode"; }
mode=$(stat -c %a "$XDG_STATE_HOME/agent-harness/bq-guard/s3.json" 2>/dev/null || stat -f %Lp "$XDG_STATE_HOME/agent-harness/bq-guard/s3.json")
[[ $mode == 600 ]] && { pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    state file is 600"; fi; } || { fail=$((fail + 1)); echo "FAIL  state file mode $mode"; }

[[ ! -e $tmp/bq-called ]] && pass=$((pass + 1)) || { fail=$((fail + 1)); echo "FAIL  the hook called bq"; }

echo
echo "passed: $pass  failed: $fail"
[[ $fail -eq 0 ]]
