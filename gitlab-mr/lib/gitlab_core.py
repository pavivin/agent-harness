"""Shared GitLab MR logic for gitlab-mr (stdlib only).

All GitLab access goes through `glab api`, so each user's own glab login is used.
Set GITLAB_MR_GLAB to substitute the glab binary (tests); GITLAB_MR_STATE_DIR moves the state dir;
GITLAB_MR_FLAKE_PATTERNS adds flaky-job patterns.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_HOST = "gitlab.com"
RUNNING = {"running", "pending", "created", "waiting_for_resource", "preparing", "scheduled"}
FAILED_PIPELINE = {"failed", "canceled", "canceling"}
TRANSIENT_MERGE_STATUS = {"unchecked", "checking", "preparing", "approvals_syncing"}
TRACE_LINES = 200
REBASE_COOLDOWN_S = 600

# (name, regex) matched against the last TRACE_LINES lines of a script_failure job trace.
FLAKE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("registry_blob", re.compile(r"blob upload unknown", re.I)),
]
FLAKE_BY_REASON = {"runner_system_failure": "runner_system", "stuck_or_timeout_failure": "stuck"}


URL_CREDS_RE = re.compile(r"""(\b[a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s"'<>]*@""")


def scrub_url(text: str) -> str:
    """Drop `user:password@` from every URL in text."""
    return URL_CREDS_RE.sub(r"\1", text)


class GitlabError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(scrub_url(message))
        self.status = status


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


_sleep = time.sleep
_DEADLINE: float | None = None


def set_deadline(seconds: float | None) -> None:
    """Cap every later glab/git call so all of them finish within `seconds` from now (None: no cap)."""
    global _DEADLINE
    _DEADLINE = None if seconds is None else time.monotonic() + seconds


def _budget(timeout: float) -> float:
    if _DEADLINE is None:
        return timeout
    left = _DEADLINE - time.monotonic()
    if left <= 0:
        raise GitlabError("deadline exceeded")
    return min(timeout, left)


def glab_cmd() -> list[str]:
    return shlex.split(os.environ.get("GITLAB_MR_GLAB") or "glab")


def glab_api(host: str, path: str, *, method: str = "GET", fields: dict[str, Any] | None = None,
             cwd: str | None = None, timeout: int = 30, text: bool = False) -> Any:
    """The single place that runs glab. Returns parsed JSON (or raw text), raises GitlabError."""
    cmd = glab_cmd() + ["api", "--hostname", host]
    if method != "GET":
        cmd += ["-X", method]
    for key, value in (fields or {}).items():
        cmd += ["-F", f"{key}={str(value).lower() if isinstance(value, bool) else value}"]
    cmd.append(path)
    timeout = _budget(timeout)
    _need_dir(cwd)
    try:
        r = subprocess.run(cmd, cwd=cwd or None, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise GitlabError(f"glab not found: install glab, then run `glab auth login --hostname {host}`")
    except subprocess.TimeoutExpired:
        raise GitlabError(f"glab api timed out after {timeout:g}s: {method} {path}")
    if r.returncode != 0:
        m = re.search(r"HTTP (\d+)", r.stderr)
        status = int(m.group(1)) if m else None
        detail = ""
        try:
            body = json.loads(r.stdout)
            detail = str(body.get("message") or body.get("error") or "") if isinstance(body, dict) else ""
        except ValueError:
            pass
        detail = redact_secrets(detail or r.stderr.strip() or r.stdout.strip()[:200] or f"exit {r.returncode}")
        if status == 401:
            raise GitlabError(f"glab is not authenticated for {host} (HTTP 401): run "
                              f"`glab auth login --hostname {host}`", 401)
        raise GitlabError(f"{method} {path}: {detail}" + (f" (HTTP {status})" if status else ""), status)
    if text:
        return r.stdout
    if not r.stdout.strip():
        return {}
    try:
        return json.loads(r.stdout)
    except ValueError as e:
        raise GitlabError(f"{method} {path}: response is not JSON ({e}): {r.stdout.strip()[:200]}")


def _need_dir(cwd: str) -> None:
    if cwd and not os.path.isdir(cwd):
        raise GitlabError(f"cwd does not exist: {cwd}")


def _git(cwd: str, *args: str) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=cwd or None, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=_budget(10), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def git_root(cwd: str) -> str:
    """The git top-level of cwd, or "" when cwd is not inside a git repo."""
    return _git(cwd, "rev-parse", "--show-toplevel")


def repo_root(cwd: str) -> str:
    return git_root(cwd) or os.path.abspath(cwd or os.getcwd())


def is_mr_url(ref: str) -> bool:
    # Scrubbed like resolve_mr does, so that both agree on what is a URL and takes its project from it.
    return bool(re.match(r"^https?://[^/]+/.+?/-/merge_requests/\d+", scrub_url((ref or "").strip())))


def parse_remote(url: str) -> tuple[str, str] | None:
    """(host, project path) from an https/ssh/scp-style git remote; credentials are dropped."""
    url = url.strip()
    if "://" in url:
        m = re.match(r"^(?:https?|ssh|git)://(?:[^/]*@)?([^/:@]+)(?::\d+)?/(.+?)(?:\.git)?/?$", url)
    else:
        m = re.match(r"^(?:[^/]*@)?([^/:@]+):(.+?)(?:\.git)?/?$", url)
    # An "@" left in the path means a malformed URL with part of a password in it: refuse it.
    return (m.group(1), m.group(2)) if m and "@" not in m.group(2) else None


def origin_project(cwd: str) -> tuple[str, str]:
    remote = parse_remote(_git(cwd, "remote", "get-url", "origin"))
    if not remote:
        raise GitlabError(f"no GitLab origin remote in {cwd or os.getcwd()}: pass the full MR URL instead")
    return remote


def default_host(cwd: str) -> str:
    """Host for `group/proj!N`: the origin remote's, else glab's configured host, else gitlab.com."""
    remote = parse_remote(_git(cwd, "remote", "get-url", "origin"))
    return remote[0] if remote else glab_host(cwd)


def glab_host(cwd: str) -> str:
    """glab's configured host, else gitlab.com."""
    try:
        r = subprocess.run(glab_cmd() + ["config", "get", "host"], cwd=cwd or None, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=_budget(10), stdin=subprocess.DEVNULL,
                           env={**os.environ, "GLAB_CHECK_UPDATE": "false"})
        value = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        value = ""
    host = scrub_url(value).split("://", 1)[-1].split("/", 1)[0].rsplit("@", 1)[-1]
    return host or DEFAULT_HOST


def _host_name(host: str) -> str:
    return re.sub(r":\d+$", "", host.strip().split("://", 1)[-1].split("/", 1)[0]).lower()


def check_host(host: str, cwd: str) -> None:
    """Refuse a host from an MR URL that the user never configured: depending on its version, glab may send
    GITLAB_TOKEN to any --hostname, and MR URLs can come from untrusted text."""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*(:\d+)?", host):
        name = _host_name(host)
        if name in [_host_name(h) for h in os.environ.get("GITLAB_MR_HOSTS", "").split(",")]:
            return
        remote = parse_remote(_git(cwd, "remote", "get-url", "origin")) if os.path.isabs(cwd) else None
        if (remote and _host_name(remote[0]) == name) or _host_name(glab_host(cwd)) == name:
            return
    raise GitlabError(f"host {host} is not configured: add it to GITLAB_MR_HOSTS, or pass the absolute cwd of "
                      "a repo whose origin is on it")


def _web_url(web_url: Any, host: str) -> str:
    """The MR's web_url (it has the real scheme), only when it is an MR URL on the same host; else ""."""
    url = scrub_url(str(web_url or ""))
    return url if is_mr_url(url) and _host_name(url) == _host_name(host) else ""


def branch_protected(host: str, project_id: int, branch: str, cwd: str = "") -> bool:
    """GitLab's `protected` flag of a branch; raises GitlabError when it cannot be read."""
    b = glab_api(host, f"projects/{project_id}/repository/branches/" + urllib.parse.quote(branch, safe=""),
                 cwd=cwd)
    if not isinstance(b, dict) or "protected" not in b:
        raise GitlabError(f"branch {branch}: no protected flag in the API answer")
    return bool(b["protected"])


_PROJECTS: dict[tuple[str, str], tuple[int, str]] = {}


def _project(host: str, path: str, cwd: str) -> tuple[int, str]:
    key = (host, path)
    if key not in _PROJECTS:
        try:
            p = glab_api(host, "projects/" + urllib.parse.quote(path, safe=""), cwd=cwd)
        except GitlabError as e:
            if e.status == 404:
                raise GitlabError(f"project not found: {path}", 404)
            raise
        _PROJECTS[key] = (int(p["id"]), p.get("path_with_namespace") or path)
    return _PROJECTS[key]


def resolve_mr(ref: str, cwd: str = "") -> dict[str, Any]:
    """Resolve an MR reference to project_id, project_path, iid, url, host.

    ref: full MR URL, `!N` or `N` (project from cwd origin), `group/proj!N`, a branch name, or empty
    (current branch of cwd).
    """
    ref = scrub_url((ref or "").strip())
    cwd = cwd or os.getcwd()
    _need_dir(cwd)
    scheme = "https"
    m = re.match(r"^(https?)://([^/]+)/(.+?)/-/merge_requests/(\d+)", ref)
    if m:
        scheme, host, path, iid = m.group(1), m.group(2), m.group(3), int(m.group(4))
        check_host(host, cwd)
    elif re.fullmatch(r"!?\d+", ref):
        host, path = origin_project(cwd)
        iid = int(ref.lstrip("!"))
    elif re.fullmatch(r".+/.+!\d+", ref):
        path, iid_s = ref.rsplit("!", 1)
        host, iid = default_host(cwd), int(iid_s)
    else:
        host, path = origin_project(cwd)
        branch = ref or _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
        if not branch or branch == "HEAD":
            raise GitlabError("no MR reference given and the current directory is not on a branch")
        pid, path = _project(host, path, cwd)
        found = glab_api(host, f"projects/{pid}/merge_requests?state=opened&source_branch="
                         + urllib.parse.quote(branch, safe="") + "&per_page=100", cwd=cwd)
        if not isinstance(found, list) or not found:
            raise GitlabError(f"no open MR for branch {branch}")
        own = [x for x in found if x.get("source_project_id") == pid]
        listed = ", ".join(str(x.get("web_url") or f"!{x.get('iid')}") for x in own or found)
        if not own:
            raise GitlabError(f"no open MR for branch {branch} of {path}: the only matches are from forks, "
                              f"pass the MR URL: {listed}")
        if len(own) > 1:
            raise GitlabError(f"several open MRs for branch {branch}, pass the MR URL: {listed}")
        mr = own[0]
        return {"project_id": pid, "project_path": path, "iid": int(mr["iid"]), "host": host,
                "url": _web_url(mr.get("web_url"), host) or f"https://{host}/{path}/-/merge_requests/{mr['iid']}"}
    pid, path = _project(host, path, cwd)
    return {"project_id": pid, "project_path": path, "iid": iid, "host": host,
            "url": f"{scheme}://{host}/{path}/-/merge_requests/{iid}"}


# ---- state files -------------------------------------------------------------------------------
# One JSON file per MR: <state_dir>/mrs/<host>-<project_id>-<iid>.json, written by mr_status (track=True) and mr-watch.
#   host, project_id, iid, ref, url, cwd, cwd_is_repo, tracked_at
#   blocking_reason  str   latest reason (core.VERDICT_BY_REASON keys)
#   verdict          str   MERGED | FAILED | NOT_MERGED | WAITING_HUMAN | TIMEOUT | ERROR (watcher may set the last two)
#   final            bool  nothing more will happen on this MR; sticky until the reason changes
#   report           str   ready-to-relay REPORT block (URL + title, Merged yes/no, failure, next action + owner)
#   updated_at       str   ISO time the status key (reason, verdict, pipeline, failed jobs) last changed
#   notified_at      str|None  set by the Stop hook once the agent was told
#   watcher_pid      int|None  pid of a running mr-watch, None otherwise
#   auto_retried_job_ids  list[int], last_rebase_at  str   (retry / rebase bookkeeping)

def state_dir() -> Path:
    override = os.environ.get("GITLAB_MR_STATE_DIR")
    if override:
        return Path(override)
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "gitlab-mr"


def _state_path(host: str, project_id: int, iid: int) -> Path:
    safe = re.sub(r"[^a-z0-9.-]", "_", host.lower())
    return state_dir() / "mrs" / f"{safe}-{project_id}-{iid}.json"


def read_state(host: str, project_id: int, iid: int) -> dict[str, Any] | None:
    try:
        data = json.loads(_state_path(host, project_id, iid).read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_state(host: str, project_id: int, iid: int, **fields: Any) -> dict[str, Any]:
    """Merge fields into the MR's state file (atomic tmp + os.replace). Returns the merged state."""
    path = _state_path(host, project_id, iid)
    path.parent.mkdir(parents=True, exist_ok=True)
    state = read_state(host, project_id, iid) or {}
    state.update(fields)
    state["host"], state["project_id"], state["iid"] = host, project_id, iid
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return state


def list_states() -> list[dict[str, Any]]:
    """All state files; every dict has host, project_id and iid (taken from the file name if missing)."""
    out = []
    for p in sorted((state_dir() / "mrs").glob("*.json")):
        m = re.fullmatch(r"(.+)-(\d+)-(\d+)\.json", p.name)
        if not m:
            continue
        try:
            data = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            data["host"] = data.get("host") or m.group(1)
            data["project_id"], data["iid"] = int(m.group(2)), int(m.group(3))
            out.append(data)
    return out


# ---- status ------------------------------------------------------------------------------------

def _get_mr(info: dict[str, Any], cwd: str) -> dict[str, Any]:
    return glab_api(info["host"], f"projects/{info['project_id']}/merge_requests/{info['iid']}", cwd=cwd)


def _pipeline_brief(p: dict[str, Any], mr_sha: str | None = None) -> dict[str, Any]:
    return {"id": p.get("id"), "status": p.get("status"), "source": p.get("source"),
            "web_url": p.get("web_url"), "sha_matches_head": (p.get("sha") == mr_sha) if mr_sha else None}


def _jobs(info: dict[str, Any], pipeline_id: int, cwd: str, query: str = "include_retried=true") -> list[dict]:
    jobs: list[dict] = []
    for page in range(1, 6):
        chunk = glab_api(info["host"], f"projects/{info['project_id']}/pipelines/{pipeline_id}/jobs"
                         f"?{query}&per_page=100&page={page}", cwd=cwd)
        jobs += chunk if isinstance(chunk, list) else []
        if not isinstance(chunk, list) or len(chunk) < 100:
            break
    return jobs


ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


SECRET_RES = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE[ ]KEY-----.*?(-----END [A-Z ]*PRIVATE[ ]KEY-----|\Z)", re.S), "[REDACTED]"),
    (re.compile(r"(?i)\b(authorization)\s*[=:]\s*[^\r\n]+"), r"\1: [REDACTED]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [REDACTED]"),
    (re.compile(r"""(?i)("[\w.-]*(?:token|secret|password|api[_-]?key)"\s*:\s*)"(?:\\.|[^"\\\r\n])*\"?"""),
     r'\1"[REDACTED]"'),
    (re.compile(r"(?i)\b([\w.-]*(?:token|secret|password|api[_-]?key))\s*[=:]\s*\S+"), r"\1=[REDACTED]"),
    (re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,})"), "[REDACTED]"),
    (re.compile(r"\bgl[a-z]{1,4}-[A-Za-z0-9_-]{16,}"), "[REDACTED]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED]"),
    (URL_CREDS_RE, r"\1[REDACTED]@"),
]


def redact_secrets(text: str) -> str:
    for rx, sub in SECRET_RES:
        text = rx.sub(sub, text)
    return text


def job_trace_tail(info: dict[str, Any], job_id: int, lines: int = TRACE_LINES, cwd: str = "") -> str:
    """Last `lines` lines of a job trace, ANSI escapes and carriage-return redraws removed."""
    text = glab_api(info["host"], f"projects/{info['project_id']}/jobs/{job_id}/trace", cwd=cwd, text=True)
    clean = [ANSI_RE.sub("", ln.rsplit("\r", 1)[-1]).rstrip() for ln in text.splitlines()]
    while clean and not clean[-1]:
        clean.pop()
    return redact_secrets("\n".join(clean[-lines:]))


def _attach_tails(info: dict[str, Any], jobs: list[dict[str, Any]], lines: int, cwd: str) -> None:
    for j in jobs:
        if j["allow_failure"]:
            continue
        try:
            j["log_tail"] = job_trace_tail(info, j["id"], lines, cwd)
        except GitlabError as e:
            j["log_tail"], j["log_tail_error"] = None, str(e)


def flake_patterns() -> list[tuple[str, re.Pattern[str]]]:
    """Built-in patterns plus GITLAB_MR_FLAKE_PATTERNS, a JSON object {"name": "regex"} (case-insensitive)."""
    raw = os.environ.get("GITLAB_MR_FLAKE_PATTERNS", "").strip()
    if not raw:
        return FLAKE_PATTERNS
    try:
        extra = [(str(name), re.compile(rx, re.I)) for name, rx in json.loads(raw).items()]
    except (ValueError, TypeError, AttributeError, re.error) as e:
        raise GitlabError(f'GITLAB_MR_FLAKE_PATTERNS must be a JSON object {{"name": "regex"}}: {e}')
    return FLAKE_PATTERNS + extra


_FLAKES: dict[tuple[int, int], str | None] = {}


def classify_flake(info: dict[str, Any], job: dict[str, Any], cwd: str = "") -> str | None:
    reason = job.get("failure_reason")
    if reason in FLAKE_BY_REASON:
        return FLAKE_BY_REASON[reason]
    if reason != "script_failure":
        return None
    key = (info["project_id"], job["id"])
    if key not in _FLAKES:
        try:
            tail = job_trace_tail(info, job["id"], cwd=cwd)
        except GitlabError:
            return None
        _FLAKES[key] = next((name for name, rx in flake_patterns() if rx.search(tail)), None)
    return _FLAKES[key]


def failed_jobs(info: dict[str, Any], pipeline_id: int, cwd: str = "", light: bool = False) -> list[dict[str, Any]]:
    """Failed jobs of the pipeline's latest attempts (a retried job's old failure is not listed)."""
    jobs = _jobs(info, pipeline_id, cwd)
    attempts: dict[str, list[int]] = {}
    for j in jobs:
        attempts.setdefault(j["name"], []).append(j["id"])
    out = []
    for j in jobs:
        if j.get("status") != "failed" or j["id"] != max(attempts[j["name"]]):
            continue
        allow = bool(j.get("allow_failure"))
        out.append({"id": j["id"], "name": j["name"], "stage": j.get("stage"),
                    "failure_reason": j.get("failure_reason"), "allow_failure": allow,
                    "retries": len(attempts[j["name"]]) - 1,
                    "flake": None if allow or light else classify_flake(info, j, cwd),
                    "web_url": j.get("web_url")})
    return out


def _post_merge(info: dict[str, Any], mr: dict[str, Any], cwd: str) -> dict[str, Any] | None:
    sha = mr.get("merge_commit_sha") or mr.get("squash_commit_sha") or mr.get("sha")
    if not sha:
        return None
    pipelines = glab_api(info["host"], f"projects/{info['project_id']}/pipelines?sha={sha}&ref="
                         + urllib.parse.quote(mr.get("target_branch") or "", safe=""), cwd=cwd)
    pipelines = [p for p in pipelines if isinstance(p, dict)] if isinstance(pipelines, list) else []
    pick = next((p for p in pipelines if p.get("source") != "schedule"), pipelines[0] if pipelines else None)
    manual: list[str] = []
    fails: list[dict[str, Any]] = []
    if pick:
        manual = [j["name"] for j in _jobs(info, pick["id"], cwd, "scope[]=manual")]
        if pick.get("status") == "failed":
            fails = failed_jobs(info, pick["id"], cwd, light=True)
    return {"merge_commit_sha": sha, "pipeline": _pipeline_brief(pick) if pick else None,
            "manual_jobs": manual, "failed_jobs": fails}


def _discussions(info: dict[str, Any], cwd: str) -> dict[str, Any]:
    """Unresolved resolvable threads of the MR: {"count", "threads": [{"by", "text"}]} or count None + error."""
    count, threads = 0, []
    try:
        for page in range(1, 6):
            chunk = glab_api(info["host"], f"projects/{info['project_id']}/merge_requests/{info['iid']}"
                             f"/discussions?per_page=100&page={page}", cwd=cwd)
            if not isinstance(chunk, list):
                break
            for d in chunk:
                notes = [n for n in d.get("notes") or [] if n.get("resolvable")]
                if notes and not all(n.get("resolved") for n in notes):
                    count += 1
                    if len(threads) < 3:
                        first = notes[0]
                        threads.append({"by": (first.get("author") or {}).get("username"),
                                        "text": (first.get("body") or "").strip().replace("\n", " ")[:100]})
            if len(chunk) < 100:
                break
    except GitlabError as e:
        return {"count": None, "threads": [], "error": str(e)}
    return {"count": count, "threads": threads}


def _approvals(info: dict[str, Any], cwd: str) -> dict[str, Any]:
    try:
        a = glab_api(info["host"], f"projects/{info['project_id']}/merge_requests/{info['iid']}/approvals",
                     cwd=cwd)
    except GitlabError as e:
        return {"required": 0, "given": 0, "left": 0, "approved_by": [], "error": str(e)}
    names = [(x.get("user") or {}).get("username") for x in a.get("approved_by") or []]
    names = [n for n in names if n]
    return {"required": a.get("approvals_required") or 0, "given": len(names),
            "left": a.get("approvals_left") or 0, "approved_by": names}


def _blocking(mr: dict[str, Any], pipeline: dict | None, fails: list[dict], auto: dict,
              approvals: dict, stale: bool = False, pipeline_error: str = "") -> str:
    state, detail = mr.get("state"), mr.get("detailed_merge_status") or ""
    pstatus = "pending" if stale else (pipeline or {}).get("status")
    if state == "merged":
        return "merged"
    if state == "closed":
        return "closed"
    if mr.get("has_conflicts") or detail == "conflict":
        return "conflict"
    if mr.get("draft") or detail == "draft_status":
        return "draft"
    if any(not j["allow_failure"] for j in fails) or pstatus in FAILED_PIPELINE:
        return "pipeline_failed"
    if pipeline_error:
        return "unchecked"
    if detail == "need_rebase":
        return "needs_rebase"
    running = (pstatus in RUNNING or (pipeline is None and detail == "ci_must_pass")
               or detail == "ci_still_running")
    if auto["set"] and running:
        return "auto_merge_pending"
    if running:
        return "pipeline_running"
    if detail == "discussions_not_resolved":
        return "discussions"
    if approvals.get("error"):
        return "unchecked"
    if detail in ("not_approved", "requested_changes") or approvals["left"] > 0:
        return "needs_approval"
    if detail in TRANSIENT_MERGE_STATUS or not detail:
        return "unchecked"
    if auto["set"]:
        return "auto_merge_pending"
    if detail == "mergeable":
        return "ready"
    return "blocked"


def _next_action(reason: str, mr: dict, fails: list[dict], post: dict | None, approvals: dict | None = None,
                 stale: bool = False, disc: dict | None = None, pipeline_error: str = "") -> str:
    if reason == "unchecked" and pipeline_error:
        return (f"The pipeline could not be checked ({pipeline_error}): call mr_status again; "
                "do not treat the MR as ready.")
    if reason == "unchecked" and (approvals or {}).get("error"):
        return (f"Approvals could not be read ({approvals['error']}): call mr_status again; "
                "do not treat the MR as ready.")
    if reason in ("pipeline_running", "auto_merge_pending") and stale:
        return ("The last pipeline is for an older commit; a pipeline for the MR head is pending. "
                "Run the watcher (watch_command) and wait.")
    detail = mr.get("detailed_merge_status")
    real = [j for j in fails if not j["allow_failure"]]
    flakes = sorted({j["flake"] for j in real if j["flake"]})
    merged = "Nothing to do."
    if post:
        pipe = post["pipeline"]
        merged = (f"Post-merge pipeline {pipe['status'] if pipe else 'not found'}"
                  + (" (canceled, not failed: say so, check if a re-run is needed)"
                     if pipe and pipe["status"] in ("canceled", "canceling") else "") + "; manual jobs: "
                  + (", ".join(post["manual_jobs"]) or "none") + ".")
    failed = ("Agent: read the failed job logs and fix the cause. Do not retry a non-flaky failure blindly."
              if not flakes else f"Known flake ({', '.join(flakes)}): retry_failed, but read the log first if it repeats.")
    count = (disc or {}).get("count")
    threads = "unresolved discussions" if count is None else f"{count} unresolved discussion(s)"
    return {
        "merged": "Merged. " + merged,
        "post_merge_failed": ("Merged, but the post-merge pipeline failed. Agent: read the failed job logs, tell "
                              "the user the deploy FAILED and propose a fix or revert MR; do not roll back yourself."),
        "closed": "User: MR is closed (NOT merged). Do not wait on it.",
        "conflict": "Agent: resolve merge conflicts (rebase or merge the target branch) and push.",
        "draft": "User: MR is a draft; mark it ready before it can merge.",
        "pipeline_failed": failed,
        "needs_rebase": "Agent: branch is behind the target, call rebase.",
        "auto_merge_pending": "Auto-merge is set. Run the watcher (watch_command) and wait; do not call merge again.",
        "pipeline_running": "Pipeline is running. Set auto-merge if policy allows, then run the watcher.",
        "needs_approval": "User: waiting for reviewer approval; tell the user which MR needs it.",
        "discussions": f"User/reviewer: {threads} block the merge; resolve them, then run the watcher again.",
        "unchecked": "GitLab has not computed mergeability yet: call mr_status again shortly.",
        "ready": "Agent: nothing blocks the merge. Call set_auto_merge (merges now if the pipeline passed); "
                 "a merge to a protected branch is the user's call.",
        "blocked": f"User: blocked by GitLab: detailed_merge_status={detail}. Check the MR page.",
    }[reason]


VERDICT_BY_REASON = {
    "merged": "MERGED", "post_merge_failed": "FAILED", "pipeline_failed": "FAILED", "closed": "NOT_MERGED",
    "pipeline_running": "NOT_MERGED", "auto_merge_pending": "NOT_MERGED", "unchecked": "NOT_MERGED",
    "conflict": "WAITING_HUMAN", "draft": "WAITING_HUMAN", "needs_rebase": "WAITING_HUMAN",
    "needs_approval": "WAITING_HUMAN", "discussions": "WAITING_HUMAN", "ready": "WAITING_HUMAN",
    "blocked": "WAITING_HUMAN",
}
OWNER_BY_REASON = {
    "merged": None, "post_merge_failed": "agent", "pipeline_failed": "agent", "closed": "user",
    "pipeline_running": "agent", "auto_merge_pending": "agent", "unchecked": "agent", "conflict": "agent",
    "draft": "user", "needs_rebase": "agent", "needs_approval": "user", "discussions": "user", "ready": "agent",
    "blocked": "user",
}


def verdict_line(verdict: str, iid: int | str, url: str, reason: str = "", merged: bool = False) -> str:
    """`VERDICT <V> !<iid> <url>`; every verdict except a clean MERGED says plainly that the MR is NOT merged."""
    head = f"VERDICT {verdict} !{iid} {url}"
    if verdict == "MERGED":
        return head
    if merged and reason != "post_merge_failed":
        return head + f" - merged: {reason or verdict.lower()}"
    if reason == "post_merge_failed":
        return head + " - merged, but the post-merge pipeline FAILED (NOT merged cleanly)"
    return head + f" - NOT merged: {reason or verdict.lower()}"


def real_failed_jobs(status: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(where, job) for every non-allow_failure failed job of the MR pipeline and the post-merge pipeline."""
    out = [("MR pipeline", j) for j in status.get("failed_jobs") or []]
    out += [("post-merge pipeline", j) for j in (status.get("post_merge") or {}).get("failed_jobs") or []]
    return [(w, j) for w, j in out if not j["allow_failure"]]


def detail_lines(status: dict[str, Any], max_lines: int = 120, tail_lines: int = 20) -> list[str]:
    """Human detail for a final verdict: merge facts on MERGED, every failed job with its log tail on FAILED."""
    out: list[str] = []
    pm = status.get("post_merge") or {}
    if status.get("merged_at") or status["state"] == "merged":
        out.append(f"merged_at {status.get('merged_at')} by {status.get('merged_by')} "
                   f"commit {status.get('merge_commit_sha')}")
        pipe = pm.get("pipeline")
        out.append(f"post-merge pipeline {pipe['id']} {pipe['status']} {pipe['web_url']}" if pipe
                   else "post-merge pipeline: none found")
    disc = status.get("discussions")
    if status["blocking_reason"] == "discussions" and disc:
        out.append("unresolved discussions: " + ("unknown (" + disc.get("error", "") + ")"
                                                 if disc["count"] is None else str(disc["count"])))
        out += [f"  {t['by']}: {t['text']}" for t in disc["threads"]]
    jobs = real_failed_jobs(status)
    if not jobs and status["verdict"] == "FAILED" and status["pipeline"]:
        out.append(f"pipeline {status['pipeline']['id']} {status['pipeline']['status']} "
                   f"{status['pipeline']['web_url']}")
    with_tail = max(1, max_lines // (tail_lines + 3)) if len(jobs) * (tail_lines + 3) > max_lines else len(jobs)
    per_job = min(tail_lines, max(3, max_lines // max(len(jobs), 1) - 3))
    for n, (where, j) in enumerate(jobs):
        flake = f" flake={j['flake']}" if j.get("flake") else ""
        out.append(f"failed job {j['name']} ({j['stage']}, {where}) reason={j['failure_reason']} "
                   f"retries={j['retries']}{flake} {j['web_url']}")
        if n >= with_tail:
            continue
        if j.get("log_tail") is not None:
            out.append(f"--- last {per_job} lines of {j['name']} ---")
            out += j["log_tail"].splitlines()[-per_job:]
            out.append("---")
        else:
            out.append(f"(could not fetch trace: {j.get('log_tail_error', 'not fetched')})")
    if len(jobs) > with_tail:
        out.append(f"(+{len(jobs) - with_tail} more failed jobs: no log tail, see the job URLs)")
    return out


def build_report(status: dict[str, Any], verdict: str | None = None, why: str = "") -> str:
    """Ready-to-relay REPORT block: URL + title, merged yes/no, failure, next action + owner."""
    verdict = verdict or status["verdict"]
    lines = ["REPORT:", f"{status['url']} {status.get('title') or ''}".rstrip()]
    if status["state"] == "merged":
        lines.append(f"Merged: yes ({status.get('merged_at')} by {status.get('merged_by')}, "
                     f"commit {status.get('merge_commit_sha')})")
    else:
        lines.append(f"Merged: no ({why or status['blocking_reason']})")
    jobs = real_failed_jobs(status)
    if jobs:
        shown = "; ".join(f"{j['name']} ({j['stage']}): {j['failure_reason']}" for _, j in jobs[:3])
        lines.append(f"Failed: {shown}" + (f" (+{len(jobs) - 3} more)" if len(jobs) > 3 else ""))
    elif status["blocking_reason"] == "post_merge_failed":
        pipe = (status.get("post_merge") or {}).get("pipeline") or {}
        lines.append(f"Failed: post-merge pipeline {pipe.get('id')} {pipe.get('status')} {pipe.get('web_url')}")
    pm_pipe = (status.get("post_merge") or {}).get("pipeline") or {}
    if status["state"] == "merged" and pm_pipe.get("status") in ("canceled", "canceling"):
        lines.append(f"Post-merge pipeline canceled: {pm_pipe.get('id')} {pm_pipe.get('web_url')}")
    owner = OWNER_BY_REASON.get(status["blocking_reason"])
    nxt = re.sub(r"^(Agent|User/reviewer|User): ", "", status["next_action"])
    lines.append(f"Next ({owner or 'none'}): {nxt}")
    return "\n".join(lines)


def result_row(status: dict[str, Any]) -> dict[str, Any]:
    return {"ref": status["ref"], "iid": status["iid"], "project": status["project_path"], "url": status["url"],
            "verdict": status["verdict"], "merged": status["state"] == "merged",
            "blocking_reason": status["blocking_reason"], "final": status.get("final", False),
            "next_action": status["next_action"]}


def error_row(ref: str, message: str) -> dict[str, Any]:
    ref = scrub_url(ref)
    return {"ref": ref, "iid": None, "project": "?", "url": ref, "verdict": "ERROR", "merged": False,
            "blocking_reason": "error", "final": False, "next_action": message}


def table_lines(rows: list[dict[str, Any]]) -> list[str]:
    return [f"!{r['iid'] if r['iid'] is not None else '?'} {r['project']} {r['verdict']} {r['next_action']}"
            for r in rows]


def summary_line(rows: list[dict[str, Any]]) -> str:
    done = sum(1 for r in rows if r.get("merged"))
    clean = sum(1 for r in rows if r.get("merged") and r.get("verdict") == "MERGED")
    if clean == len(rows):
        return "ALL MERGED"
    failed = sum(1 for r in rows if r.get("verdict") == "FAILED")
    tail = f", {failed} FAILED" if failed else ""
    if done == len(rows):
        return f"MERGED WITH PROBLEMS: {done}/{len(rows)} merged{tail}; post-merge pipeline failed or still running"
    return f"NOT ALL MERGED: {done}/{len(rows)} merged{tail}"


def _stale(info: dict[str, Any], p: dict[str, Any] | None, sha: str | None, cwd: str) -> tuple[bool, str]:
    """(stale, error): stale when the pipeline is not known to be for the MR head commit.

    Merged-results/train pipelines run on a merge commit, so their sha differs by design. Without a source_sha
    they are current only when that commit has the MR head as a parent; error says why this could not be read.
    """
    if not p or not sha or not p.get("sha") or p.get("sha") == sha:
        return False, ""
    if p.get("source_sha"):
        return p["source_sha"] != sha, ""
    if not re.search(r"^refs/merge-requests/\d+/(merge|train)$", p.get("ref") or ""):
        return True, ""
    try:
        commit = glab_api(info["host"], f"projects/{info['project_id']}/repository/commits/{p['sha']}", cwd=cwd)
        parents = commit.get("parent_ids") if isinstance(commit, dict) else None
        if not parents:
            raise GitlabError("no parent_ids in the commit")
    except GitlabError as e:
        return True, f"cannot tell whether pipeline {p.get('id')} is for the MR head: {e}"
    return sha not in parents, ""


def mr_status(ref: str = "", cwd: str = "", track: bool = True, light: bool = False,
              log_lines: int = 15) -> dict[str, Any]:
    """Status dict (see README). light=True (hooks): no trace fetches, no refetch of transient merge status,
    no post-merge lookup. verdict FAILED adds a `log_tail` (log_lines lines) to each real failed job."""
    cwd = cwd or os.getcwd()
    info = resolve_mr(ref, cwd)
    mr = _get_mr(info, cwd)
    info["url"] = _web_url(mr.get("web_url"), info["host"]) or info["url"]
    for _ in range(0 if light else 3):
        if mr.get("state") != "opened" or mr.get("detailed_merge_status") not in TRANSIENT_MERGE_STATUS:
            break
        _sleep(2)
        mr = _get_mr(info, cwd)
    opened = mr.get("state") == "opened"
    sha = mr.get("sha")
    p = mr.get("head_pipeline")
    pipeline_error = ""
    if not p:
        try:
            pl = glab_api(info["host"], f"projects/{info['project_id']}/merge_requests/{info['iid']}/pipelines",
                          cwd=cwd)
        except GitlabError as e:
            pl, pipeline_error = [], f"pipeline lookup failed: {e}"
        p = pl[0] if isinstance(pl, list) and pl else None
    pipeline = _pipeline_brief(p, sha) if p else None
    stale = False
    if opened:
        stale, stale_error = _stale(info, p, sha, cwd)
        pipeline_error = pipeline_error or stale_error
    else:
        pipeline_error = ""
    fails = (failed_jobs(info, p["id"], cwd, light)
             if p and opened and not stale and p.get("status") in RUNNING | FAILED_PIPELINE else [])
    auto_set = bool(opened and (mr.get("auto_merge_enabled") or mr.get("merge_when_pipeline_succeeds")))
    auto = {"set": auto_set, "by": ((mr.get("merge_user") or {}).get("username") if auto_set else None),
            "strategy": (mr.get("auto_merge_strategy") or "merge_when_pipeline_succeeds") if auto_set else None}
    approvals = _approvals(info, cwd) if opened else {"required": 0, "given": 0, "left": 0, "approved_by": []}
    post = _post_merge(info, mr, cwd) if mr.get("state") == "merged" and not light else None
    reason = _blocking(mr, pipeline, fails, auto, approvals, stale, pipeline_error)
    if reason == "merged" and ((post or {}).get("pipeline") or {}).get("status") == "failed":
        reason = "post_merge_failed"
    disc = _discussions(info, cwd) if reason == "discussions" else None
    status = {
        "ref": f"{info['project_path']}!{info['iid']}", "url": info["url"], "host": info["host"],
        "project_id": info["project_id"], "project_path": info["project_path"], "iid": info["iid"],
        "title": mr.get("title"), "state": mr.get("state"), "draft": bool(mr.get("draft")),
        "source_branch": mr.get("source_branch"), "target_branch": mr.get("target_branch"), "sha": sha,
        "has_conflicts": bool(mr.get("has_conflicts")),
        "detailed_merge_status": mr.get("detailed_merge_status"), "auto_merge": auto, "approvals": approvals,
        "pipeline": pipeline, "failed_jobs": fails, "post_merge": post, "blocking_reason": reason,
        "next_action": _next_action(reason, mr, fails, post, approvals, stale, disc, pipeline_error),
        "pipeline_error": pipeline_error or None,
        "verdict": VERDICT_BY_REASON[reason], "owner": OWNER_BY_REASON[reason], "discussions": disc,
    }
    if mr.get("state") == "merged":
        status["merged_at"] = mr.get("merged_at")
        status["merged_by"] = (mr.get("merged_by") or {}).get("username")
        sha_full = mr.get("merge_commit_sha") or mr.get("squash_commit_sha") or ""
        status["merge_commit_sha"] = sha_full[:8] or None
    if status["verdict"] == "FAILED" and not light:
        _attach_tails(info, [j for j in fails if not j["allow_failure"]], log_lines, cwd)
        _attach_tails(info, [j for j in (post or {}).get("failed_jobs") or []], log_lines, cwd)
    status["final"] = _is_final(status)
    status["report"] = build_report(status)
    if stale:
        status["stale_pipeline"] = {"id": p.get("id"), "status": p.get("status"), "sha": p.get("sha"),
                                    "note": "pipeline is for an older commit; its jobs are not reported"}
    if track:
        _track(status, cwd)
    return status


def _is_final(status: dict[str, Any]) -> bool:
    reason, post = status["blocking_reason"], status["post_merge"]
    if reason in ("closed", "post_merge_failed"):
        return True
    if reason == "merged":
        pipe = (post or {}).get("pipeline")
        return not pipe or pipe.get("status") not in RUNNING
    return False


def _track(status: dict[str, Any], cwd: str) -> None:
    pid, iid = status["project_id"], status["iid"]
    old = read_state(status["host"], pid, iid) or {}
    pl = status["pipeline"] or {}
    key = json.dumps([status["blocking_reason"], status["verdict"], pl.get("id"), pl.get("status"),
                      sorted(j["id"] for j in status["failed_jobs"])])
    same = old.get("blocking_reason") == status["blocking_reason"]
    root = git_root(cwd)
    fields: dict[str, Any] = {
        "ref": status["ref"], "url": status["url"], "cwd": root or os.path.abspath(cwd),
        "cwd_is_repo": bool(root),
        "blocking_reason": status["blocking_reason"], "status_key": key, "verdict": status["verdict"],
        "report": status["report"], "final": status["final"] or bool(old.get("final") and same),
    }
    if key != old.get("status_key") or "updated_at" not in old or fields["final"] != bool(old.get("final")):
        fields["updated_at"] = now_iso()
    for name, default in (("tracked_at", now_iso()), ("watcher_pid", None), ("notified_at", None),
                          ("auto_retried_job_ids", [])):
        if name not in old:
            fields[name] = default
    write_state(status["host"], pid, iid, **fields)


def mr_status_many(refs: list[str], cwd: str = "", track: bool = True) -> dict[str, Any]:
    """Status of several MRs: per-MR rows (a failing lookup is a row with verdict ERROR, not an exception)."""
    rows, statuses = [], []
    for ref in refs:
        try:
            st = mr_status(ref, cwd, track=track)
        except GitlabError as e:
            rows.append(error_row(ref, str(e)))
            continue
        rows.append(result_row(st))
        statuses.append(st)
    return {"rows": rows, "table": table_lines(rows), "summary": summary_line(rows),
            "all_merged": all(r["merged"] and r["verdict"] == "MERGED" for r in rows), "statuses": statuses}


# ---- actions -----------------------------------------------------------------------------------

def _mr_path(status: dict[str, Any], tail: str = "") -> str:
    return f"projects/{status['project_id']}/merge_requests/{status['iid']}{tail}"


NEED_REF = "pass the MR URL or an absolute cwd"


def action_cwd(ref: str, cwd: str) -> str | None:
    """The cwd a state-changing action may use, None to refuse; the PreToolUse gate uses the same rule.

    A relative path (or `~`) names another directory in another process: without a full MR URL it is refused,
    with one it is dropped. The server's launch directory never picks the MR.
    """
    if cwd and os.path.isabs(cwd):
        return cwd
    return "" if is_mr_url(ref) else None


def _refused() -> dict[str, Any]:
    return {"result": "refused", "detail": f"{NEED_REF}: no MR URL and no absolute cwd given"}


def set_auto_merge(ref: str = "", cwd: str = "", unset: bool = False, squash: bool | None = None,
                   remove_source_branch: bool | None = None) -> dict[str, Any]:
    cwd = action_cwd(ref, cwd)
    if cwd is None:
        return _refused()
    st = mr_status(ref, cwd)
    if st["state"] == "merged":
        return {"result": "already_merged", "status": st}
    if st["state"] == "closed":
        return {"result": "refused", "blocking_reason": "closed", "detail": "MR is closed", "status": st}
    if unset:
        if not st["auto_merge"]["set"]:
            return {"result": "not_set", "status": st}
        try:
            glab_api(st["host"], _mr_path(st, "/cancel_merge_when_pipeline_succeeds"), method="POST", cwd=cwd)
        except GitlabError as e:
            if e.status != 404:
                raise
            glab_api(st["host"], _mr_path(st, "/cancel_auto_merge"), method="POST", cwd=cwd)
        return {"result": "unset", "status": mr_status(st["url"], cwd)}
    if st["auto_merge"]["set"]:
        return {"result": "already_set", "status": st}
    if st["pipeline_error"]:
        return {"result": "refused", "blocking_reason": st["blocking_reason"], "detail": st["pipeline_error"],
                "status": st}
    fields: dict[str, Any] = {"merge_when_pipeline_succeeds": True, "auto_merge": True, "sha": st["sha"]}
    if squash is not None:
        fields["squash"] = squash
    if remove_source_branch is not None:
        fields["should_remove_source_branch"] = remove_source_branch
    try:
        res = glab_api(st["host"], _mr_path(st, "/merge"), method="PUT", fields=fields, cwd=cwd)
    except GitlabError as e:
        if e.status in (405, 406, 409, 422):
            fresh = mr_status(st["url"], cwd)
            return {"result": "refused", "blocking_reason": fresh["blocking_reason"], "detail": str(e),
                    "status": fresh}
        raise
    fresh = mr_status(st["url"], cwd)
    if (isinstance(res, dict) and res.get("state") == "merged") or fresh["state"] == "merged":
        return {"result": "merged", "status": fresh}
    if fresh["auto_merge"]["set"]:
        return {"result": "set", "status": fresh}
    return {"result": "refused", "blocking_reason": fresh["blocking_reason"],
            "detail": "GitLab accepted the request but auto-merge is not set", "status": fresh}


def rebase(ref: str = "", cwd: str = "", timeout: int = 60) -> dict[str, Any]:
    cwd = action_cwd(ref, cwd)
    if cwd is None:
        return _refused()
    st = mr_status(ref, cwd, track=False)
    if st["state"] != "opened":
        return {"result": "refused", "detail": f"MR is {st['state']}", "status": st}
    last = _parse_iso((read_state(st["host"], st["project_id"], st["iid"]) or {}).get("last_rebase_at"))
    if last and (datetime.now(timezone.utc) - last).total_seconds() < REBASE_COOLDOWN_S:
        return {"result": "refused", "status": st,
                "detail": f"this MR was rebased at {last.isoformat()}; wait {REBASE_COOLDOWN_S // 60} min "
                          "between rebases (a new pipeline is running: run the watcher instead)"}
    glab_api(st["host"], _mr_path(st, "/rebase"), method="PUT", cwd=cwd)
    write_state(st["host"], st["project_id"], st["iid"], last_rebase_at=now_iso())
    deadline = time.monotonic() + timeout
    mr: dict[str, Any] = {}
    while time.monotonic() < deadline:
        _sleep(2)
        mr = glab_api(st["host"], _mr_path(st, "?include_rebase_in_progress=true"), cwd=cwd)
        if not mr.get("rebase_in_progress"):
            break
    else:
        return {"result": "in_progress", "detail": f"still rebasing after {timeout}s",
                "status": mr_status(st["url"], cwd, track=False)}
    if mr.get("merge_error"):
        return {"result": "failed", "detail": mr["merge_error"], "status": mr_status(st["url"], cwd, track=False)}
    return {"result": "rebased", "status": mr_status(st["url"], cwd, track=False)}


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _mr_pipeline_ids(st: dict[str, Any], cwd: str) -> set[int]:
    ids: set[int] = set()
    for page in range(1, 6):
        chunk = glab_api(st["host"], _mr_path(st, f"/pipelines?per_page=100&page={page}"), cwd=cwd)
        if not isinstance(chunk, list):
            break
        ids |= {int(p["id"]) for p in chunk if isinstance(p, dict) and "id" in p}
        if len(chunk) < 100:
            break
    return ids


def retry_failed(ref: str = "", cwd: str = "", pipeline_id: int | None = None, only_flaky: bool = False,
                 auto: bool = False) -> dict[str, Any]:
    """Retry failed non-allow_failure jobs.

    Manual mode refuses a job already retried >= 2 times. auto mode (watcher) retries each job id once,
    only flaky ones, only when the failure is the original one (retries == 0).
    """
    cwd = action_cwd(ref, cwd)
    if cwd is None:
        return _refused()
    st = mr_status(ref, cwd)
    if st["state"] != "opened":
        return {"result": "refused", "retried": [], "skipped": [], "ref": st["ref"], "url": st["url"],
                "detail": f"MR is {st['state']}: post-merge pipelines (deploys) are out of scope"}
    if pipeline_id and pipeline_id != (st["pipeline"] or {}).get("id"):
        if pipeline_id not in _mr_pipeline_ids(st, cwd):
            return {"result": "refused", "retried": [], "skipped": [], "ref": st["ref"], "url": st["url"],
                    "detail": f"pipeline {pipeline_id} does not belong to {st['ref']}"}
        jobs = failed_jobs(st, pipeline_id, cwd)
    else:
        jobs = st["failed_jobs"]
    state = read_state(st["host"], st["project_id"], st["iid"]) or {}
    done = list(state.get("auto_retried_job_ids") or [])
    retried, skipped = [], []
    for j in jobs:
        if j["allow_failure"]:
            continue
        why = None
        if only_flaky or auto:
            why = None if j["flake"] else "not a known flake"
        if not why and auto and (j["retries"] >= 1 or j["id"] in done):
            why = "already retried once"
        if not why and j["retries"] >= 2:
            why = f"already retried {j['retries']} times"
        if why:
            skipped.append({"name": j["name"], "job_id": j["id"], "reason": why, "flake": j["flake"]})
            continue
        try:
            new = glab_api(st["host"], f"projects/{st['project_id']}/jobs/{j['id']}/retry", method="POST",
                           cwd=cwd)
        except GitlabError as e:
            skipped.append({"name": j["name"], "job_id": j["id"], "reason": f"retry failed: {e}",
                            "flake": j["flake"], "error": True})
            continue
        done.append(j["id"])
        retried.append({"name": j["name"], "old_job_id": j["id"], "new_job_id": new.get("id"),
                        "flake": j["flake"], "retries_before": j["retries"]})
    if retried:
        write_state(st["host"], st["project_id"], st["iid"], auto_retried_job_ids=done, final=False)
    return {"retried": retried, "skipped": skipped, "ref": st["ref"], "url": st["url"]}
