#!/usr/bin/env bash
# shellcheck disable=SC2015  # ok()/bad() never fail; single quotes are literal on purpose
# Feeds fake hook JSON to hooks/statsig-readonly.py: every allowlisted Statsig tool passes, write,
# destructive, log and unknown Statsig tools are denied under every server name, non-Statsig tools
# pass, STATSIG_MCP_SERVERS and malformed input.
# Usage: hooks/tests/test-statsig-readonly.sh [-h|--help]
set -euo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests hooks/statsig-readonly.py. Needs python3."
  echo "VERBOSE=1 prints every passing check."
  exit 0
fi

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
hook=$root/statsig-readonly.py
unset STATSIG_MCP_SERVERS
pass=0
fail=0
ok() { pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    $1"; fi; }
bad() { fail=$((fail + 1)); printf 'FAIL  %s\n%s\n' "$1" "${2:-}"; }

call() { python3 -c 'import json,sys; print(json.dumps({"hook_event_name":"PreToolUse","tool_name":sys.argv[1],"tool_input":{}}))' "$1"; }
# expect <allow|deny> <name> <hook-input>
expect() {
  local out got=allow
  out=$(printf '%s' "$3" | python3 "$hook" 2>/dev/null)
  [[ $out == *'"permissionDecision": "deny"'* && $out == *'read only'* ]] && got=deny
  [[ $got == "$1" ]] && ok "$2" || bad "$2: want $1, got $got" "$out"
}

SERVERS="statsig statsig-local plugin_x_statsig claude_ai_Statsig STATSIG"
READ="get_context search fetch discover_tools gate_read experiment_read dynamic_config_read metric_read"
DENY="api_read gate_create experiment_create dynamic_config_create gate_update experiment_update dynamic_config_update api_write api_destructive log_read some_future_tool"
for s in $SERVERS; do
  for t in $READ; do expect allow "$s: allow $t" "$(call "mcp__${s}__$t")"; done
  for t in $DENY; do expect deny "$s: deny $t" "$(call "mcp__${s}__$t")"; done
done
for t in mcp__wiki__search mcp__tracker__createIssue Bash experiment_create; do
  expect allow "non-Statsig: allow $t" "$(call "$t")"
done

for p in 'garbage' '[1]' '"x"' '{}' '{"tool_name": 5}' ''; do
  out=$(printf '%s' "$p" | python3 "$hook" 2>&1)
  [[ -z $out ]] && ok "malformed input passes: $p" || bad "malformed input: $p" "$out"
done

# STATSIG_MCP_SERVERS
expect allow "unnamed server passes" "$(call mcp__flags__api_write)"
export STATSIG_MCP_SERVERS="Flags, sg"
expect deny "named server: write denied" "$(call mcp__flags__api_write)"
expect deny "named server: unknown tool denied" "$(call mcp__sg__some_future_tool)"
expect allow "named server: read allowed" "$(call mcp__sg__gate_read)"
expect allow "only the whole name matches" "$(call mcp__sgx__api_write)"
expect deny "default match stays" "$(call mcp__statsig__api_write)"
unset STATSIG_MCP_SERVERS

# The matcher from the settings.json snippet, tested unanchored like Claude Code does.
if python3 - <<'EOP'
import re
m = r"mcp__.*[Ss][Tt][Aa][Tt][Ss][Ii][Gg].*__.*"
assert all(re.search(m, n) for n in ("mcp__statsig__api_write", "mcp__STATSIG__api_write", "mcp__claude_ai_StatSig_prod__gate_create"))
assert not any(re.search(m, n) for n in ("mcp__wiki__search", "Bash"))
EOP
then ok "snippet matcher: any case of statsig"; else bad "snippet matcher"; fi
out=$(call mcp__statsig__api_destructive | CONVENTIONS_HOOKS=off python3 "$hook" 2>/dev/null)
[[ $out == *'"deny"'* ]] && ok "CONVENTIONS_HOOKS=off does not turn it off" || bad "no opt-out" "$out"

[[ $(python3 "$hook" --help) == *'Usage: statsig-readonly'* ]] && ok "hook: --help" || bad "hook --help"

echo
echo "passed: $pass  failed: $fail"
[[ $fail -eq 0 ]]
