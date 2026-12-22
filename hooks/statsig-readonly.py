#!/usr/bin/env python3
"""Pre-tool hook that keeps the Statsig MCP read only: a Statsig tool runs only if it is on the
READ_ONLY allowlist; every other Statsig tool (create, update, api_read, api_write,
api_destructive, log_read and any tool Statsig adds later) is denied. Non-Statsig tools pass at once.

A tool is a Statsig tool when its MCP server name (mcp__<server>__<tool>) contains "statsig" in any case.
STATSIG_MCP_SERVERS (comma separated, any case) names more servers, for one whose name does not
contain "statsig". Each must equal the whole server name, and the hook matcher must cover it.
For Claude Code (PreToolUse): a denied call gets hookSpecificOutput permissionDecision "deny" with the
reason, also printed on stderr; exit 0.
Input that is not a JSON object allows the call: it cannot be told apart from a non-Statsig call.
There is no opt-out.
"""
import json
import os
import sys

READ_ONLY = frozenset({
    "get_context", "search", "fetch", "discover_tools",
    "gate_read", "experiment_read", "dynamic_config_read", "metric_read",
})
REASON = ("Statsig is read only here. Claude can look at experiments, gates and metrics, but it "
          "cannot create, change, stop or delete anything, or read raw event logs. To change "
          "something, use the Statsig console or ask the owner of the experiment or gate.")


def extra_servers():
    return {s.strip().lower() for s in os.environ.get("STATSIG_MCP_SERVERS", "").split(",") if s.strip()}


def statsig_tool(data):
    """Bare Statsig tool name, or None when the call is not a Statsig call."""
    name = data.get("tool_name")
    if not isinstance(name, str):
        return None
    parts = name.split("__")
    if len(parts) < 3 or parts[0] != "mcp":
        return None
    server = "__".join(parts[1:-1]).lower()
    return parts[-1] if "statsig" in server or server in extra_servers() else None


def decide(data):
    tool = statsig_tool(data)
    return REASON if tool is not None and tool not in READ_ONLY else None


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print((__doc__ or "").strip())
        print("\nUsage: statsig-readonly.py < hook-input.json  (run by the agent as a pre-tool hook)")
        return 0
    try:
        data = json.loads(sys.stdin.read())
    except ValueError:
        data = None
    reason = decide(data) if isinstance(data, dict) else None
    if reason:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": reason}}))
        print(reason, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
