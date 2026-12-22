#!/usr/bin/env python3
"""Cost guard for a BigQuery MCP server whose `execute_sql` tool takes `sql` and `dry_run`
(MCP Toolbox for Databases, BigQuery prebuilt). On-demand queries bill per byte scanned.

After a dry run (`dry_run: true`) it records the estimated bytes for that SQL in a
per-session state file. Before a real run it:
  - denies the call when this session has no estimate for the same SQL (or it is older
    than 60 min): the agent must dry-run first;
  - asks the person when the estimate is above BQ_GUARD_ASK_GB (default 50, GB = 1e9 bytes);
  - allows it otherwise.
It also asks, whatever the size, when the dry run says its estimate is not PRECISE. A dry run
job without a byte count means 0 bytes. Malformed input or state fails closed for real runs.
An estimate belongs to one MCP server and one SQL text; only outer whitespace and trailing
semicolons are ignored.

Env:
  BQ_GUARD_SERVER         regex searched in the MCP server name, any case (default: bigquery|bq).
                          A server with another name (e.g. toolbox) is not guarded without it.
  BQ_GUARD_ASK_GB         ask above this estimate (default 50).
  BQ_GUARD_PRICE_PER_TIB  price used in the message (default 6.25, the on-demand list price in
                          USD; see https://cloud.google.com/bigquery/pricing). The monthly free
                          tier, minimum billed bytes and capacity pricing are not modelled.

For Claude Code (PreToolUse/PostToolUse): answers with hookSpecificOutput JSON.
State: ${XDG_STATE_HOME:-~/.local/state}/agent-harness/bq-guard/<session>.json (dir 700, file 600).
"""

import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
import time

TOOL_RE = re.compile(r"^mcp__(.+)__execute_sql$")
DEFAULT_SERVER = r"bigquery|bq"
TTL = 3600
KEEP = 86400
DEFAULT_PRICE_PER_TIB = "6.25"
DRY_RUN_HINT = (
    "Call execute_sql with dry_run: true on the same SQL first, then run it unchanged; "
    "the cost guard needs the byte estimate."
)


def is_guarded_server(name):
    pattern = os.environ.get("BQ_GUARD_SERVER", "").strip() or DEFAULT_SERVER
    try:
        return re.search(pattern, name, re.I) is not None
    except re.error:
        return True  # a broken pattern guards every execute_sql rather than none


def env_number(name, default):
    """A finite number >= 0 from the environment; raises ValueError."""
    value = float(os.environ.get(name, "").strip() or default)
    if not 0 <= value < float("inf"):
        raise ValueError(name)
    return value


def normalize(sql):
    # Inner whitespace stays: a newline ends a `--` comment and can sit inside a string literal.
    return re.sub(r"[\s;]+\Z", "", sql.strip())


def sql_key(server, sql):
    return hashlib.sha256(f"{server}\0{normalize(sql)}".encode()).hexdigest()


def is_true(v):
    return v is True or (isinstance(v, str) and v.strip().lower() == "true")


def state_path(session):
    if not isinstance(session, str) or not session:
        raise ValueError("no session id in the hook input")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", session) or session.startswith("."):
        session = hashlib.sha256(session.encode()).hexdigest()
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    d = os.path.join(base, "agent-harness", "bq-guard")
    os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(d, 0o700)
    return os.path.join(d, session + ".json")


def load(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError("state file is not a JSON object")
    return data


def read_job(obj, job):
    """Collects the byte counts, a non-PRECISE accuracy and signs of a successful job."""
    if isinstance(obj, dict):
        stats, status = obj.get("statistics"), obj.get("status")
        if isinstance(stats, dict) and isinstance(stats.get("query"), dict):
            job["ran"] = True
        if isinstance(status, dict) and (status.get("errorResult") or status.get("errors")):
            job["failed"] = True
        for k, v in obj.items():
            if k == "totalBytesProcessed":
                try:
                    job["bytes"].append(int(v))
                except (TypeError, ValueError):
                    job["failed"] = True
            elif k == "totalBytesProcessedAccuracy":
                if v != "PRECISE":
                    job["accuracy"] = str(v)
            else:
                read_job(v, job)
    elif isinstance(obj, list):
        for v in obj:
            read_job(v, job)
    elif isinstance(obj, str):
        s = obj.strip()
        if s[:1] in '{["':
            try:
                read_job(json.loads(s), job)
                return
            except ValueError:
                pass
        job["bytes"].extend(int(m) for m in re.findall(r'\\*"totalBytesProcessed\\*"\s*:\s*\\*"?(\d+)', s))
        for m in re.findall(r'\\*"totalBytesProcessedAccuracy\\*"\s*:\s*\\*"([A-Z_]+)', s):
            if m != "PRECISE":
                job["accuracy"] = m


def record(session, server, sql, response):
    job = {"bytes": [], "accuracy": None, "ran": False, "failed": False}
    read_job(response, job)
    if job["bytes"]:
        estimate = max(job["bytes"])
    elif job["ran"] and not job["failed"]:
        estimate = 0  # the API leaves out a zero byte count
    else:
        return
    path = state_path(session)
    with open(path + ".lock", "a") as lock:
        os.chmod(path + ".lock", 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            data = load(path)
        except ValueError:
            data = {}
        now = time.time()
        data = {k: v for k, v in data.items() if isinstance(v, dict) and now - v.get("ts", 0) < KEEP}
        data[sql_key(server, sql)] = {"bytes": estimate, "accuracy": job["accuracy"], "ts": now}
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".bq-guard-")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def decide(session, server, args):
    """Returns (decision, reason) for a call; decision is allow, ask or deny."""
    if not isinstance(args, dict):
        return "deny", "BigQuery cost guard: cannot read the tool arguments. " + DRY_RUN_HINT
    if is_true(args.get("dry_run")):
        return "allow", ""
    sql = args.get("sql")
    if not isinstance(sql, str) or not sql.strip():
        return "deny", "BigQuery cost guard: no `sql` argument found, so the call is blocked."
    try:
        limit_gb = env_number("BQ_GUARD_ASK_GB", "50")
        price = env_number("BQ_GUARD_PRICE_PER_TIB", DEFAULT_PRICE_PER_TIB)
    except ValueError:
        return "deny", ("BigQuery cost guard: BQ_GUARD_ASK_GB or BQ_GUARD_PRICE_PER_TIB is not a number "
                        ">= 0; ask the person to fix it.")
    entry = load(state_path(session)).get(sql_key(server, sql))
    age = time.time() - entry["ts"] if isinstance(entry, dict) and isinstance(entry.get("ts"), (int, float)) else None
    if age is None or not 0 <= age <= TTL or not isinstance(entry.get("bytes"), int):
        return "deny", "BigQuery cost guard: no dry-run estimate for this exact SQL in the last 60 min. " + DRY_RUN_HINT
    b = entry["bytes"]
    accuracy = entry.get("accuracy")
    if b <= limit_gb * 1e9 and not accuracy:
        return "allow", ""
    cost = b / 2**40 * price
    note = f" The estimate is not exact (accuracy {accuracy}), so the real scan may differ." if accuracy else ""
    return "ask", (
        f"BigQuery: this query will scan {b / 1e9:.2f} GB (≈ ${cost:.2f} at ${price:g}/TiB "
        f"on-demand).{note} Approve to run."
    )


def emit_claude(decision, reason):
    if decision == "allow":
        return
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}}))


def main():
    raw = sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        d = json.loads(raw)
        if not isinstance(d, dict):
            raise ValueError
    except ValueError:
        d = None
    event = d.get("hook_event_name") if d else None
    pre = event in (None, "PreToolUse")
    try:
        if d is None:
            raise ValueError("hook input is not a JSON object")
        m = TOOL_RE.match(str(d.get("tool_name") or ""))
        ours = bool(m) and is_guarded_server(m.group(1))
        args, session, response = d.get("tool_input"), d.get("session_id"), d.get("tool_response")
        if not ours:
            return
        if pre:
            emit_claude(*decide(session, m.group(1), args))
        elif isinstance(args, dict) and is_true(args.get("dry_run")) and isinstance(args.get("sql"), str):
            record(session, m.group(1), args["sql"], response)
    except Exception as e:  # noqa: BLE001 - never crash: a failed hook lets the call through
        if pre:
            emit_claude("deny", f"BigQuery cost guard failed ({type(e).__name__}: {e}), so the call is blocked. " + DRY_RUN_HINT)


if __name__ == "__main__":
    main()
