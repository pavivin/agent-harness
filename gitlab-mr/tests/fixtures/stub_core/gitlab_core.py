"""Test stub for gitlab_core. Use with GITLAB_MR_LIB=<this dir>.

GITLAB_MR_STUB_SCENARIO: path to JSON {"raise": "msg" (optional), "resolve": {...}, "status": {...},
"protected": bool (branch_protected answer; "error" raises), "sleep": seconds (mr_status hangs)}.
State functions use real files in GITLAB_MR_STATE_DIR/mrs/<host>-<project_id>-<iid>.json.
"""

import json
import os
import re
import time

NEED_REF = "pass the MR URL or an absolute cwd"


class GitlabError(Exception):
    pass


def set_deadline(seconds):
    pass


def is_mr_url(ref):
    return bool(re.match(r"^https?://[^/]+/.+?/-/merge_requests/\d+", (ref or "").strip()))


def action_cwd(ref, cwd):
    if cwd and os.path.isabs(cwd):
        return cwd
    return "" if is_mr_url(ref) else None


def _scenario() -> dict:
    with open(os.environ["GITLAB_MR_STUB_SCENARIO"]) as f:
        return json.load(f)


def scrub_url(text):
    return re.sub(r"(://)[^/\s\"'<>]*@", r"\1", text)


def state_dir() -> str:
    return os.environ["GITLAB_MR_STATE_DIR"]


def branch_protected(host, project_id, branch, cwd=""):
    sc = _scenario()
    if sc.get("protected") == "error":
        raise GitlabError("HTTP 404 branch")
    return bool(sc.get("protected"))


def resolve_mr(ref, cwd):
    sc = _scenario()
    if sc.get("raise"):
        raise GitlabError(sc["raise"])
    return sc["resolve"]


def mr_status(ref, cwd, track=True, light=False):
    sc = _scenario()
    if sc.get("raise"):
        raise GitlabError(sc["raise"])
    if sc.get("sleep"):
        time.sleep(sc["sleep"])
    return sc["status"]


def _path(host, project_id, iid) -> str:
    return os.path.join(state_dir(), "mrs", f"{host}-{project_id}-{iid}.json")


def read_state(host, project_id, iid):
    with open(_path(host, project_id, iid)) as f:
        return json.load(f)


def write_state(host, project_id, iid, **fields):
    try:
        cur = read_state(host, project_id, iid)
    except FileNotFoundError:
        cur = {}
    cur.update(fields)
    os.makedirs(os.path.dirname(_path(host, project_id, iid)), exist_ok=True)
    with open(_path(host, project_id, iid), "w") as f:
        json.dump(cur, f)


def list_states():
    d = os.path.join(state_dir(), "mrs")
    out = []
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if n.endswith(".json"):
            host, pid, iid = n[:-5].rsplit("-", 2)
            with open(os.path.join(d, n)) as f:
                out.append({**json.load(f), "host": host, "project_id": int(pid), "iid": int(iid)})
    return out
