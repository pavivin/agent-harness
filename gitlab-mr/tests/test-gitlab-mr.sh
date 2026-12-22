#!/usr/bin/env bash
# Tests gitlab-mr without a network or a GitLab login: lib/gitlab_core.py and scripts/mr-watch run
# against a fake glab (GITLAB_MR_GLAB -> tests/fixtures/fake-glab) that serves canned JSON per API
# path and logs write calls; the hooks run against tests/fixtures/stub_core (cases: hook-cases.md).
# With `uv` and a reachable package index, also checks that the MCP server lists its tools.
# Usage: tests/test-gitlab-mr.sh [-h|--help]
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  echo "Usage: $(basename "$0")"
  echo "Tests gitlab-mr core, mr-watch, hooks and the MCP tool list. Needs bash and python3 (uv for the MCP check)."
  echo "VERBOSE=1 prints every passing check."
  exit 0
fi

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
fix=$root/tests/fixtures
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
pass=0
fail=0

check() { # check <description> <command...>
  local desc=$1
  shift
  if "$@"; then
    pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "ok    $desc"; fi
  else
    fail=$((fail + 1)); echo "FAIL  $desc"
  fi
}
note() { if [[ -n ${VERBOSE:-} ]]; then echo "== $1"; fi; }

export GITLAB_MR_GLAB="python3 $fix/fake-glab"
export FAKE_GLAB_ROUTES=$tmp/routes.json FAKE_GLAB_LOG=$tmp/writes.log
export GITLAB_MR_STATE_DIR=$tmp/state
export GITLAB_MR_HOSTS=gitlab.example.com
URL=https://gitlab.example.com/g/p/-/merge_requests/7

# ---- core: python harness prints "ok <desc>" / "FAIL <desc>" lines ---------------------------------
note "core: status, flakes, auto-merge, retry"
out=$(PYTHONDONTWRITEBYTECODE=1 python3 - "$root" "$tmp" "$URL" <<'PY'
import json, os, shutil, sys
root, tmp, url = sys.argv[1:4]
sys.path.insert(0, os.path.join(root, "lib"))
import gitlab_core as core
core._sleep = lambda s: None

def mr(state="opened", detail="mergeable", pstatus="success", **kw):
    d = {"iid": 7, "state": state, "detailed_merge_status": detail, "title": "t", "source_branch": "f",
         "target_branch": "develop", "sha": "abc", "has_conflicts": False, "draft": False,
         "head_pipeline": {"id": 5, "status": pstatus, "sha": "abc", "source": "merge_request_event",
                           "web_url": "https://x/p/5"}}
    d.update(kw)
    return d

def routes(mr_resp, approvals=None, jobs=None, extra=None):
    r = {"GET projects/g%2Fp": {"id": 1, "path_with_namespace": "g/p"},
         "GET projects/1/merge_requests/7": mr_resp,
         "GET projects/1/merge_requests/7/approvals":
             approvals or {"approvals_required": 1, "approvals_left": 0,
                           "approved_by": [{"user": {"username": "rev"}}]},
         "GET projects/1/pipelines/5/jobs": jobs if jobs is not None else []}
    r.update(extra or {})
    return r

def setup(rt):
    shutil.rmtree(os.path.join(tmp, "state"), ignore_errors=True)
    for f in os.listdir(tmp):
        if f.startswith("routes.json") or f == "writes.log":
            os.unlink(os.path.join(tmp, f))
    json.dump(rt, open(os.path.join(tmp, "routes.json"), "w"))

def writes():
    p = os.path.join(tmp, "writes.log")
    return open(p).read().splitlines() if os.path.exists(p) else []

def res(desc, cond):
    print(("ok    " if cond else "FAIL  ") + desc)

def job(i, name, reason, status="failed", allow=False):
    return {"id": i, "name": name, "stage": "test", "status": status, "failure_reason": reason,
            "allow_failure": allow, "web_url": f"https://x/j/{i}"}

# blocking_reason mapping
unapproved = {"approvals_required": 1, "approvals_left": 1, "approved_by": []}
cases = [
    ("merged", mr("merged", "not_open", merge_commit_sha="m1"), None,
     {"GET projects/1/pipelines?sha=m1&ref=develop": []}),
    ("auto_merge_pending", mr(detail="ci_still_running", pstatus="running", auto_merge_enabled=True), None, None),
    ("pipeline_failed", mr(detail="ci_must_pass", pstatus="failed"), None, None),
    ("needs_rebase", mr(detail="need_rebase"), None, None),
    ("conflict", mr(detail="conflict", has_conflicts=True), None, None),
    ("draft", mr(detail="draft_status", draft=True), None, None),
    ("needs_approval", mr(detail="not_approved"), unapproved, None),
    ("ready", mr(), None, None),
]
VERDICTS = {"merged": "MERGED", "auto_merge_pending": "NOT_MERGED", "pipeline_failed": "FAILED",
            "needs_rebase": "WAITING_HUMAN", "conflict": "WAITING_HUMAN", "draft": "WAITING_HUMAN",
            "needs_approval": "WAITING_HUMAN", "ready": "WAITING_HUMAN"}
for want, m, appr, extra in cases:
    jobs = [job(31, "unit", "script_failure")] if want == "pipeline_failed" else []
    ex = dict(extra or {})
    if want == "pipeline_failed":
        ex["GET projects/1/jobs/31/trace"] = {"__text": "FAILED tests/test_x.py::test_y\n"}
    setup(routes(m, appr, jobs, ex))
    try:
        st = core.mr_status(url, tmp)
        res(f"mr_status blocking_reason {want}", st["blocking_reason"] == want)
        res(f"mr_status verdict for {want} is {VERDICTS[want]}", st["verdict"] == VERDICTS[want])
    except Exception as e:
        res(f"mr_status blocking_reason {want} ({e})", False)

# auto_merge.set from merge_when_pipeline_succeeds only
setup(routes(mr(detail="ci_still_running", pstatus="running", merge_when_pipeline_succeeds=True)))
st = core.mr_status(url, tmp)
res("auto_merge.set from merge_when_pipeline_succeeds", st["auto_merge"]["set"] is True)
setup(routes(mr(detail="ci_still_running", pstatus="running")))
res("auto_merge.set false by default", core.mr_status(url, tmp)["auto_merge"]["set"] is False)

# flake classification
def flake_of(jid, reason, trace=None):
    ex = {}
    if trace is not None:
        ex[f"GET projects/1/jobs/{jid}/trace"] = {"__text": trace}
    setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(jid, "j", reason)], extra=ex))
    return core.mr_status(url, tmp)["failed_jobs"][0]["flake"]

res("flake runner_system_failure", flake_of(41, "runner_system_failure") == "runner_system")
res("flake stuck_or_timeout_failure", flake_of(42, "stuck_or_timeout_failure") == "stuck")
res("a service that fails to boot is not a built-in flake", flake_of(43, "script_failure", "starting\ndb is unhealthy\n") is None)
res("flake registry blob from trace", flake_of(44, "script_failure", "error: blob upload unknown to registry\n") == "registry_blob")
res("real script failure is not a flake", flake_of(45, "script_failure", "FAILED tests/test_a.py\n") is None)

# set_auto_merge
setup(routes(mr(detail="ci_still_running", pstatus="running", merge_when_pipeline_succeeds=True)))
res("set_auto_merge already_set", core.set_auto_merge(url, tmp)["result"] == "already_set" and not writes())
setup(routes(mr("merged", "not_open", merge_commit_sha="m1"), extra={"GET projects/1/pipelines?sha=m1&ref=develop": []}))
res("set_auto_merge already_merged", core.set_auto_merge(url, tmp)["result"] == "already_merged" and not writes())
setup(routes({"__seq": [mr(detail="ci_still_running", pstatus="running"),
                        mr(detail="ci_still_running", pstatus="running", merge_when_pipeline_succeeds=True)]},
             extra={"PUT projects/1/merge_requests/7/merge": {}}))
r = core.set_auto_merge(url, tmp)
w = writes()
res("set_auto_merge set", r["result"] == "set")
res("set_auto_merge logs one PUT with sha", len(w) == 1 and w[0].startswith("PUT projects/1/merge_requests/7/merge")
    and "sha=abc" in w[0] and "merge_when_pipeline_succeeds=true" in w[0])
setup(routes(mr(detail="not_approved"), unapproved,
             extra={"PUT projects/1/merge_requests/7/merge": {"__status": 405, "__message": "Method Not Allowed"}}))
r = core.set_auto_merge(url, tmp)
res("set_auto_merge refused on 405", r["result"] == "refused" and r["blocking_reason"] == "needs_approval")

# retry_failed auto: flake once only
jobs = [job(101, "build", "runner_system_failure"), job(102, "unit", "script_failure")]
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=jobs, extra={
    "GET projects/1/jobs/102/trace": {"__text": "FAILED tests/test_a.py\n"},
    "POST projects/1/jobs/101/retry": {"id": 201}}))
r1 = core.retry_failed(url, tmp, auto=True)
res("retry_failed auto retries the flake", [x["old_job_id"] for x in r1["retried"]] == [101])
res("retry_failed auto skips the real failure", [x["job_id"] for x in r1["skipped"]] == [102])
r2 = core.retry_failed(url, tmp, auto=True)
res("retry_failed auto does not retry the same job twice", r2["retried"] == [] and len(writes()) == 1)
res("retry_failed auto records the job id in state",
    101 in (core.read_state("gitlab.example.com", 1, 7) or {}).get("auto_retried_job_ids", []))

# 1: read-only status does not track; a non-repo cwd is stored as exact (cwd_is_repo false)
setup(routes(mr()))
core.mr_status(url, tmp, track=False)
res("mr_status track=False writes no state", core.read_state("gitlab.example.com", 1, 7) is None)
core.mr_status(url, tmp)
s1 = core.read_state("gitlab.example.com", 1, 7) or {}
res("state of a non-repo cwd: cwd_is_repo false, exact cwd",
    s1.get("cwd_is_repo") is False and s1.get("cwd") == os.path.abspath(tmp))

# 2: light status: no refetch of a transient merge status, no trace fetch; deadline caps glab calls
setup(routes({"__seq": [mr(detail="unchecked"), mr()]}))
res("light mr_status does not refetch unchecked",
    core.mr_status(url, tmp, light=True)["blocking_reason"] == "unchecked")
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(46, "j", "script_failure")],
             extra={"GET projects/1/jobs/46/trace": {"__text": "blob upload unknown\n"}}))
res("light mr_status skips trace fetch (flake None)",
    core.mr_status(url, tmp, light=True)["failed_jobs"][0]["flake"] is None)
core.set_deadline(-1)
try:
    core.glab_api("h", "projects/1")
    res("expired deadline raises GitlabError", False)
except core.GitlabError as e:
    res("expired deadline raises GitlabError", "deadline" in str(e))
finally:
    core.set_deadline(None)

# 3: a pipeline for an older commit is pending; its failed jobs are not current
setup(routes(mr(detail="ci_must_pass", head_pipeline={"id": 5, "status": "failed", "sha": "old", "web_url": "w"}),
             jobs=[job(47, "unit", "script_failure")]))
st = core.mr_status(url, tmp)
res("stale pipeline -> pipeline_running, no failed_jobs, stale_pipeline note",
    st["blocking_reason"] == "pipeline_running" and st["failed_jobs"] == [] and st["stale_pipeline"]["id"] == 5)
setup(routes(mr(detail="ci_must_pass", head_pipeline={"id": 5, "status": "failed", "sha": "mergecommit",
                                                       "ref": "refs/merge-requests/7/merge", "web_url": "w"}),
             jobs=[job(48, "unit", "script_failure")], extra={"GET projects/1/jobs/48/trace": {"__text": "x\n"},
                    "GET projects/1/repository/commits/mergecommit": {"parent_ids": ["target", "abc"]}}))
res("merged-results pipeline (other sha by design) still drives pipeline_failed",
    core.mr_status(url, tmp)["blocking_reason"] == "pipeline_failed")

# 4: non-JSON answer -> GitlabError
setup({"GET projects/1": {"__text": "<html>oops</html>"}})
try:
    core.glab_api("h", "projects/1")
    res("non-JSON answer raises GitlabError", False)
except core.GitlabError:
    res("non-JSON answer raises GitlabError", True)

# 5: transient detailed_merge_status values are refetched
for transient in ("preparing", "approvals_syncing"):
    setup(routes({"__seq": [mr(detail=transient), mr()]}))
    res(f"{transient} is refetched -> ready", core.mr_status(url, tmp)["blocking_reason"] == "ready")
setup(routes(mr(detail="approvals_syncing")))
res("persistent approvals_syncing -> unchecked", core.mr_status(url, tmp)["blocking_reason"] == "unchecked")

# 7: approvals lookup error -> unchecked, next_action names it
setup(routes(mr(), approvals={"__status": 500, "__message": "boom"}))
st = core.mr_status(url, tmp)
res("approvals error -> unchecked with approvals next_action",
    st["blocking_reason"] == "unchecked" and "Approvals could not be read" in st["next_action"])

# 9: post_merge falls back to the MR sha
setup(routes(mr("merged", "not_open"), extra={"GET projects/1/pipelines?sha=abc&ref=develop":
                                               [{"id": 9, "status": "success", "source": "push"}],
                                               "GET projects/1/pipelines/9/jobs": []}))
pm = core.mr_status(url, tmp)["post_merge"] or {}
res("post_merge falls back to the MR sha", pm.get("merge_commit_sha") == "abc" and (pm.get("pipeline") or {}).get("id") == 9)

# 10: a failing retry call is reported in skipped, not raised
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(111, "build", "runner_system_failure")],
             extra={"POST projects/1/jobs/111/retry": {"__status": 403, "__message": "Forbidden"}}))
r = core.retry_failed(url, tmp)
res("retry_failed: API error per job -> skipped with reason",
    r["retried"] == [] and r["skipped"][0]["job_id"] == 111 and "retry failed" in r["skipped"][0]["reason"])

# 11: state-changing actions need the MR URL or a cwd
setup(routes(mr()))
for name, fn in (("set_auto_merge", core.set_auto_merge), ("retry_failed", core.retry_failed),
                 ("rebase", core.rebase)):
    r = fn("!7", "")
    res(f"{name} without URL or cwd -> refused",
        r["result"] == "refused" and core.NEED_REF in r["detail"] and not writes())

# 12: retry_failed refuses a foreign pipeline and a merged MR
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(121, "u", "runner_system_failure")],
             extra={"GET projects/1/merge_requests/7/pipelines": [{"id": 5}, {"id": 4}]}))
r = core.retry_failed(url, tmp, pipeline_id=99)
res("retry_failed foreign pipeline_id -> refused", r["result"] == "refused" and not writes())
setup(routes(mr("merged", "not_open", merge_commit_sha="m1"),
             extra={"GET projects/1/pipelines?sha=m1&ref=develop": []}))
r = core.retry_failed(url, tmp)
res("retry_failed on a merged MR -> refused", r["result"] == "refused" and not writes())

# 13: host resolution and URL credentials
import subprocess
for given, want in (
    ("https://bot:s3cretpw@gitlab.example.com/g/p.git", ("gitlab.example.com", "g/p")),
    ("https://bot:s3c@retpw@gitlab.example.com:8443/g/p", ("gitlab.example.com", "g/p")),
    ("ssh://git@gitlab.example.com:2222/g/sub/p.git", ("gitlab.example.com", "g/sub/p")),
    ("git@gitlab.example.com:g/p.git", ("gitlab.example.com", "g/p")),
    ("https://bot:s3cretpw@gitlab.example.com", None),
    ("https://bot:12/s3cretpw@gitlab.example.com/g/p", None),
):
    res(f"parse_remote {given.split('@')[-1]} -> {want}", core.parse_remote(given) == want)

def repo(name, remote=None):
    d = os.path.join(tmp, name)
    shutil.rmtree(d, ignore_errors=True)
    subprocess.run(["git", "init", "-q", d], check=True)
    if remote:
        subprocess.run(["git", "-C", d, "remote", "add", "origin", remote], check=True)
    return d

bare = repo("bare")
os.environ.pop("FAKE_GLAB_HOST", None)
res("default host: gitlab.com without a remote or a glab host", core.default_host(bare) == "gitlab.com")
os.environ["FAKE_GLAB_HOST"] = "https://glab.example.com/"
res("default host: glab's configured host without a remote", core.default_host(bare) == "glab.example.com")
creds = repo("creds", "https://bot:s3cretpw@gitlab.example.com/g/p.git")
res("default host: the origin remote wins over glab's", core.default_host(creds) == "gitlab.example.com")

hosts = os.path.join(tmp, "hosts.log")
os.environ["FAKE_GLAB_HOSTS"] = hosts
setup(routes(mr()))
core._PROJECTS.clear()
res("group/proj!N without a remote goes to glab's host", core.resolve_mr("g/p!7", bare)["host"] == "glab.example.com"
    and open(hosts).read().split()[-1] == "glab.example.com")
os.environ.pop("FAKE_GLAB_HOSTS")
os.environ.pop("FAKE_GLAB_HOST")
for ref in ("!7", "some-branch"):
    try:
        core.resolve_mr(ref, bare)
        res(f"{ref} without a remote is refused", False)
    except core.GitlabError as e:
        res(f"{ref} without a remote is refused", "no GitLab origin remote" in str(e))

setup(routes(mr()))
core._PROJECTS.clear()
credurl = "https://bot:s3cretpw@gitlab.example.com/g/p/-/merge_requests/7"
out_ = [core.mr_status(credurl, creds), core.mr_status("!7", creds), core.read_state("gitlab.example.com", 1, 7),
        core.mr_status_many([credurl.replace("/7", "/99"), "https://bot:s3cretpw@gitlab.example.com/x"], bare)]
res("credentials in a remote or MR URL never reach status, state or errors",
    "s3cretpw" not in json.dumps(out_) and out_[0]["url"] == url and out_[1]["url"] == url)
setup({"GET projects/g%2Fp": {"__status": 500, "__message":
                              "cannot read https://bot:s3cretpw@gitlab.example.com/g/p.git"}})
core._PROJECTS.clear()
try:
    core.mr_status("!7", creds)
    res("credentials in a glab error message are removed", False)
except core.GitlabError as e:
    res("credentials in a glab error message are removed", "s3cretpw" not in str(e) and "cannot read" in str(e))
setup({"GET projects/g%2Fp": {"__status": 500, "__message": "", "__stderr":
                              "Get https://bot:s3cretpw@gitlab.example.com: refused"}})
try:
    core.mr_status("!7", creds)
    res("credentials in glab stderr are removed", False)
except core.GitlabError as e:
    res("credentials in glab stderr are removed", "s3cretpw" not in str(e) and "refused" in str(e))
res("trace redaction drops URL credentials",
    "s3cretpw" not in core.redact_secrets("clone https://bot:s3cretpw@gitlab.example.com/g/p.git"))

# 14: user flaky patterns
core._PROJECTS.clear()
os.environ["GITLAB_MR_FLAKE_PATTERNS"] = '{"db_boot": "database .* unhealthy"}'
res("flake from GITLAB_MR_FLAKE_PATTERNS", flake_of(49, "script_failure", "Database pg is UNHEALTHY\n") == "db_boot")
for bad in ("not json", '["a"]', '{"x": "("}'):
    os.environ["GITLAB_MR_FLAKE_PATTERNS"] = bad
    try:
        flake_of(50, "script_failure", "x\n")
        res(f"bad GITLAB_MR_FLAKE_PATTERNS {bad} is an error", False)
    except core.GitlabError as e:
        res(f"bad GITLAB_MR_FLAKE_PATTERNS {bad} is an error", "GITLAB_MR_FLAKE_PATTERNS" in str(e))
os.environ.pop("GITLAB_MR_FLAKE_PATTERNS")
res("no user pattern: the same trace is not a flake",
    flake_of(51, "script_failure", "Database pg is UNHEALTHY\n") is None)

# verdict details: merged facts, per-job log tails (ANSI stripped), post-merge failure, discussions
setup(routes(mr("merged", "not_open", merge_commit_sha="m1234567890", merged_at="2026-12-21T10:00:00Z",
               merged_by={"username": "dev1"}),
             extra={"GET projects/1/pipelines?sha=m1234567890&ref=develop": [{"id": 9, "status": "success",
                                                                            "source": "push", "web_url": "https://x/p/9"}],
                    "GET projects/1/pipelines/9/jobs": []}))
st = core.mr_status(url, tmp)
res("merged: merged_at, merged_by, short sha, post-merge pipeline",
    st["verdict"] == "MERGED" and st["merged_at"] == "2026-12-21T10:00:00Z" and st["merged_by"] == "dev1"
    and st["merge_commit_sha"] == "m1234567" and st["post_merge"]["pipeline"]["status"] == "success")
res("merged: report says Merged: yes", "Merged: yes" in st["report"] and "dev1" in st["report"])
sj = core.read_state("gitlab.example.com", 1, 7) or {}
res("state has verdict, final, report, updated_at",
    sj.get("verdict") == "MERGED" and sj.get("final") is True and "REPORT:" in sj.get("report", "")
    and sj.get("updated_at") and "notified_at" in sj and "watcher_pid" in sj)

setup(routes(mr(detail="ci_must_pass", pstatus="failed"),
             jobs=[job(31, "unit", "script_failure"), job(32, "lint", "script_failure"),
                   job(33, "flaky-optional", "script_failure", allow=True)],
             extra={"GET projects/1/jobs/31/trace": {"__text": "\x1b[31mboom-31\x1b[0m\n"},
                    "GET projects/1/jobs/32/trace": {"__text": "line a\nboom-32\n"}}))
st = core.mr_status(url, tmp)
tails = {j["name"]: j.get("log_tail") for j in st["failed_jobs"]}
res("FAILED: log_tail for every real failed job, ANSI stripped, none for allow_failure",
    tails["unit"] == "boom-31" and tails["lint"] == "line a\nboom-32" and tails["flaky-optional"] is None)
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(31, "unit", "script_failure")],
             extra={"GET projects/1/jobs/31/trace": {"__text": "boom-31\n"}}))
res("light status has no log_tail", "log_tail" not in core.mr_status(url, tmp, light=True)["failed_jobs"][0])

setup(routes(mr("merged", "not_open", merge_commit_sha="m1"),
             extra={"GET projects/1/pipelines?sha=m1&ref=develop": [{"id": 9, "status": "failed", "source": "push",
                                                                    "web_url": "https://x/p/9"}],
                    "GET projects/1/pipelines/9/jobs": [job(81, "deploy", "script_failure")],
                    "GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1": [],
                    "GET projects/1/jobs/81/trace": {"__text": "deploy exploded\n"}}))
st = core.mr_status(url, tmp)
res("post-merge failure: FAILED, post_merge_failed, job tail",
    st["verdict"] == "FAILED" and st["blocking_reason"] == "post_merge_failed" and "post-merge" in st["next_action"]
    and st["post_merge"]["failed_jobs"][0]["log_tail"] == "deploy exploded" and st["final"] is True)
res("post-merge failure verdict line says NOT merged",
    "NOT merged" in core.verdict_line(st["verdict"], st["iid"], st["url"], st["blocking_reason"]))

# canceled post-merge pipeline is not a failed deploy
setup(routes(mr("merged", "not_open", merge_commit_sha="m1"),
             extra={"GET projects/1/pipelines?sha=m1&ref=develop": [{"id": 9, "status": "canceled", "source": "push",
                                                                    "web_url": "https://x/p/9"}],
                    "GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1": []}))
st = core.mr_status(url, tmp)
res("post-merge canceled: MERGED (not post_merge_failed), report and next_action say canceled",
    st["verdict"] == "MERGED" and st["blocking_reason"] == "merged" and "canceled" in st["next_action"]
    and "Post-merge pipeline canceled" in st["report"] and "FAILED" not in st["next_action"])

# final False -> True moves updated_at (Stop hook compares it with notified_at)
setup(routes(mr("merged", "not_open", merge_commit_sha="m1"),
             extra={"GET projects/1/pipelines?sha=m1&ref=develop": [{"id": 9, "status": "running", "source": "push",
                                                                    "web_url": "https://x/p/9"}],
                    "GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1": []}))
st = core.mr_status(url, tmp)
core.write_state("gitlab.example.com", 1, 7, updated_at="2020-01-01T00:00:00+00:00")
setup_final = routes(mr("merged", "not_open", merge_commit_sha="m1"),
                     extra={"GET projects/1/pipelines?sha=m1&ref=develop": [{"id": 9, "status": "success", "source": "push",
                                                                            "web_url": "https://x/p/9"}],
                            "GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1": []})
json.dump(setup_final, open(os.path.join(tmp, "routes.json"), "w"))
first_final = st["final"]
st = core.mr_status(url, tmp)
res("final flip False->True bumps updated_at",
    first_final is False and st["final"] is True and (core.read_state("gitlab.example.com", 1, 7) or {}).get("updated_at") != "2020-01-01T00:00:00+00:00")

# secrets are redacted from trace tails
trace = ("token glpat" "-AbCdEfGhIjKlMnOpQrSt1 ok\nAuthorization: Bearer abc.def-123\nPASSWORD=hunter2 x\n"
         "key AK" "IAABCDEFGHIJKLMNOP\napi_key: s3cr3t\n-----BEGIN RSA PRIVATE" " KEY-----\nMIIB\n-----END RSA PRIVATE" " KEY-----\nplain line")
setup(routes(mr(detail="ci_must_pass", pstatus="failed"), jobs=[job(31, "unit", "script_failure")],
             extra={"GET projects/1/jobs/31/trace": {"__text": trace}}))
tail = core.mr_status(url, tmp)["failed_jobs"][0]["log_tail"]
res("trace tail redacts tokens, auth headers, passwords, AWS keys, private keys; keeps key names and plain lines",
    not any(x in tail for x in ("AbCdEfGh", "abc.def-123", "hunter2", "AKIAABC", "s3cr3t", "MIIB"))
    and "PASSWORD=[REDACTED]" in tail and "api_key=[REDACTED]" in tail and "plain line" in tail)

res("verdict_line for a merged non-MERGED verdict does not say NOT merged",
    "NOT merged" not in core.verdict_line("TIMEOUT", 7, url, "post-merge pipeline still running (timeout)", merged=True))
res("summary_line: merged but deploy still running is not ALL MERGED",
    core.summary_line([{"merged": True, "verdict": "TIMEOUT"}, {"merged": True, "verdict": "MERGED"}]).startswith("MERGED WITH PROBLEMS: 2/2 merged"))
res("summary_line: merged with failed deploy names FAILED",
    "1 FAILED" in core.summary_line([{"merged": True, "verdict": "FAILED"}, {"merged": False, "verdict": "WAITING_HUMAN"}]))
res("summary_line: all clean merges -> ALL MERGED",
    core.summary_line([{"merged": True, "verdict": "MERGED"}]) == "ALL MERGED")

disc = [{"notes": [{"resolvable": True, "resolved": False, "author": {"username": "rev"}, "body": "rename this"}]},
        {"notes": [{"resolvable": True, "resolved": True}]}, {"notes": [{"resolvable": False}]}]
setup(routes(mr(detail="discussions_not_resolved"),
             extra={"GET projects/1/merge_requests/7/discussions": disc}))
st = core.mr_status(url, tmp)
res("discussions blocker: reason, count, WAITING_HUMAN, thread text",
    st["blocking_reason"] == "discussions" and st["discussions"]["count"] == 1 and st["verdict"] == "WAITING_HUMAN"
    and st["discussions"]["threads"][0]["text"] == "rename this" and "1 unresolved" in st["next_action"])

setup(routes(mr(state="closed", detail="not_open")))
st = core.mr_status(url, tmp)
res("closed -> NOT_MERGED, final", st["verdict"] == "NOT_MERGED" and st["final"] is True)

setup(routes(mr(detail="not_approved"), unapproved))
many = core.mr_status_many([url, "https://gitlab.example.com/g/p/-/merge_requests/99"], tmp)
res("mr_status_many: row per MR, lookup error is an ERROR row, summary",
    [r["verdict"] for r in many["rows"]] == ["WAITING_HUMAN", "ERROR"]
    and many["summary"] == "NOT ALL MERGED: 0/2 merged" and many["all_merged"] is False)

# 15: a second rebase within 10 min is refused
setup(routes(mr(detail="need_rebase"), extra={"PUT projects/1/merge_requests/7/rebase": {}}))
r1 = core.rebase(url, tmp)
r2 = core.rebase(url, tmp)
res("rebase, then a second rebase within 10 min -> refused",
    r1["result"] == "rebased" and r2["result"] == "refused" and "rebased at" in r2["detail"]
    and len([w for w in writes() if "/rebase" in w]) == 1)

def error_of(fn):
    core._PROJECTS.clear()
    try:
        fn()
    except core.GitlabError as e:
        return str(e)
    return ""

# R1: a relative cwd never picks the MR of a state-changing action
setup(routes(mr()))
here = repo("rel", "https://gitlab.example.com/g/p.git")
os.chdir(here)
for bad_cwd in (".", "~", "rel", "  " + here):
    for name, fn in (("set_auto_merge", core.set_auto_merge), ("retry_failed", core.retry_failed),
                     ("rebase", core.rebase)):
        r = fn("!7", bad_cwd)
        res(f"{name} cwd={bad_cwd.strip()[-3:]!r} without URL -> refused",
            r["result"] == "refused" and "absolute cwd" in r["detail"] and not writes())
res("a relative cwd is dropped when the MR URL is given", core.action_cwd(url, ".") == ""
    and core.action_cwd(url, "~") == "" and core.action_cwd(url, here) == here)
other = "https://bot@gitlab.example.com/g/p/-/merge_requests/7"
res("is_mr_url agrees with resolve_mr on URL userinfo",
    core.is_mr_url(other) and not core.is_mr_url("https://bot@/g/p/-/merge_requests/7"))
os.chdir(tmp)

# R3: invalid UTF-8 in glab output does not crash
setup({"GET projects/1/jobs/1/trace": {"__hex": "6f6bff0a"}})
res("invalid UTF-8 from glab is replaced", core.glab_api("h", "projects/1/jobs/1/trace", text=True) == "ok\ufffd\n")

# R4: branch lookup ignores forks and refuses ambiguity
def found(*specs):
    return [{"iid": i, "source_project_id": src, "web_url": f"https://gitlab.example.com/g/p/-/merge_requests/{i}"}
            for i, src in specs]
for label, answer, want in (
    ("a fork listed first is skipped", found((3, 9), (7, 1)), None),
    ("two own MRs -> error with both URLs", found((7, 1), (8, 1)), ("several", "/7", "/8")),
    ("only forks -> error says so", found((3, 9)), ("forks", "/3")),
):
    setup(routes(mr(), extra={"GET projects/1/merge_requests": answer}))
    if want is None:
        core._PROJECTS.clear()
        res(f"branch: {label}", core.resolve_mr("topic", here)["iid"] == 7)
    else:
        msg = error_of(lambda: core.resolve_mr("topic", here))
        res(f"branch: {label}", all(w in msg for w in want))

# R5: a failed pipeline lookup is not "no pipeline"
boom = {"GET projects/1/merge_requests/7/pipelines": {"__status": 500, "__message": "boom"}}
setup(routes(mr(head_pipeline=None), extra=boom))
core._PROJECTS.clear()
st = core.mr_status(url, tmp)
res("pipeline lookup error -> recorded, unchecked, not ready",
    "boom" in st["pipeline_error"] and st["blocking_reason"] == "unchecked" and "could not be checked" in st["next_action"])
r = core.set_auto_merge(url, tmp)
res("pipeline lookup error -> set_auto_merge refuses, no write",
    r["result"] == "refused" and "boom" in r["detail"] and not writes())

# R8: the URL keeps the scheme of the input, web_url wins on the same host only
setup(routes(mr()))
res("http URL stays http", core.mr_status(url.replace("https:", "http:"), tmp)["url"].startswith("http://"))
setup(routes(mr(web_url=url.replace("https:", "http:"))))
res("web_url scheme is used", core.mr_status(url, tmp)["url"].startswith("http://"))
setup(routes(mr(web_url="https://evil.example.net/g/p/-/merge_requests/7")))
res("web_url on another host is ignored", core.mr_status(url, tmp)["url"] == url)

# R9: the state key includes the host
core.write_state("a.example.com", 1, 7, ref="a")
core.write_state("b.example.com", 1, 7, ref="b")
json.dump({"ref": "old"}, open(os.path.join(tmp, "state", "mrs", "1-7.json"), "w"))
res("state is per host; files without a host are ignored",
    core.read_state("a.example.com", 1, 7)["ref"] == "a"
    and sorted(s["ref"] for s in core.list_states() if s["ref"] in ("a", "b", "old")) == ["a", "b"])

# R10: a merged-results pipeline without source_sha is current only if its commit has the MR head as parent
merged_ref = {"id": 5, "status": "success", "sha": "mergecommit", "ref": "refs/merge-requests/7/merge"}
commit = "GET projects/1/repository/commits/mergecommit"
setup(routes(mr(head_pipeline=merged_ref), extra={commit: {"parent_ids": ["target", "oldhead"]}}))
st = core.mr_status(url, tmp)
res("merged-results pipeline of an older head is not ready", st["blocking_reason"] == "pipeline_running"
    and st["stale_pipeline"]["id"] == 5)
setup(routes(mr(head_pipeline=merged_ref)))
st = core.mr_status(url, tmp)
res("merged-results pipeline that cannot be checked is not ready",
    st["blocking_reason"] == "unchecked" and st["pipeline_error"])
setup(routes(mr(head_pipeline=merged_ref), extra={commit: {"parent_ids": ["target", "abc"]}}))
res("merged-results pipeline of the head is ready", core.mr_status(url, tmp)["blocking_reason"] == "ready")

# R12: a missing cwd is named, not reported as a missing glab
gone = os.path.join(tmp, "gone")
res("glab_api with a missing cwd", "cwd does not exist" in error_of(lambda: core.glab_api("h", "x", cwd=gone)))
res("resolve_mr with a missing cwd", "cwd does not exist" in error_of(lambda: core.resolve_mr("!7", gone)))

# R13: JSON secrets and GitHub tokens (built at run time so that scanners do not flag this file)
tokens = ["gh" + k + "_" + "a1B2" * 9 for k in "pousr"] + ["github" + "_pat_" + "A1b2_" * 8]
res("GitHub tokens are redacted", all(t not in core.redact_secrets(f"x {t} y") for t in tokens))
blob = json.dumps({"pass" + "word": 'hun"ter2', "api_" + "key": "s3cr3t", "name": "keep"})
red = core.redact_secrets(blob)
res("JSON secrets are redacted", "ter2" not in red and "s3cr3t" not in red and "keep" in red)

# hosts from MR URLs
seen = os.path.join(tmp, "hosts.log")
os.environ["FAKE_GLAB_HOSTS"] = seen
foreign = "https://evil.example.net/g/p/-/merge_requests/7"
setup(routes(mr()))
if os.path.exists(seen):
    os.unlink(seen)
msg = error_of(lambda: core.mr_status(foreign, here))
res("unconfigured URL host: refused before glab gets it", "GITLAB_MR_HOSTS" in msg and not os.path.exists(seen))
res("set_auto_merge on an unconfigured host: refused, no write",
    "not configured" in error_of(lambda: core.set_auto_merge(foreign, here)) and not writes())
os.environ["GITLAB_MR_HOSTS"] = "gitlab.example.com, evil.example.net"
res("host in GITLAB_MR_HOSTS is used", core.resolve_mr(foreign, bare)["host"] == "evil.example.net")
os.environ["GITLAB_MR_HOSTS"] = ""
core._PROJECTS.clear()
res("origin host of an absolute cwd is used", core.resolve_mr(url, here)["host"] == "gitlab.example.com")
res("without that cwd the host is refused", "not configured" in error_of(lambda: core.resolve_mr(url, bare)))
os.environ["FAKE_GLAB_HOST"] = "gitlab.example.com"
res("glab's configured host is used", error_of(lambda: core.resolve_mr(url, bare)) == "")
os.environ.pop("FAKE_GLAB_HOST")
res("a malformed URL host is refused",
    "not configured" in error_of(lambda: core.resolve_mr("https://-x/g/p/-/merge_requests/7", here)))
os.environ["GITLAB_MR_HOSTS"] = "gitlab.example.com"
os.environ.pop("FAKE_GLAB_HOSTS")
PY
)
while IFS= read -r line; do
  case $line in
    "ok    "*) pass=$((pass + 1)); if [[ -n ${VERBOSE:-} ]]; then echo "$line"; fi ;;
    "FAIL  "*) fail=$((fail + 1)); echo "$line" ;;
    "") ;;
    *) fail=$((fail + 1)); echo "FAIL  core harness: $line" ;;
  esac
done <<<"$out"
check "core harness produced results" test -n "$out"

# ---- mr-watch exit codes -------------------------------------------------------------------------
note "mr-watch exit codes"
# write_routes <mr json> <jobs json> [extra routes json]
write_routes() {
  python3 - "$tmp" "$1" "$2" "${3:-{\}}" <<'PY'
import json, os, sys
tmp, mr, jobs, extra = sys.argv[1], json.loads(sys.argv[2]), json.loads(sys.argv[3]), json.loads(sys.argv[4])
for f in os.listdir(tmp):
    if f.startswith("routes.json"):
        os.unlink(os.path.join(tmp, f))
r = {"GET projects/g%2Fp": {"id": 1, "path_with_namespace": "g/p"},
     "GET projects/1/merge_requests/7": mr,
     "GET projects/1/merge_requests/7/approvals": {"approvals_required": 1, "approvals_left": 0,
                                                    "approved_by": [{"user": {"username": "rev"}}]},
     "GET projects/1/pipelines/5/jobs": jobs}
r.update(extra)
json.dump(r, open(os.path.join(tmp, "routes.json"), "w"))
PY
}
MRJ='"iid":7,"title":"t","source_branch":"f","target_branch":"develop","sha":"abc","has_conflicts":false,"draft":false'
pipe() { printf '"head_pipeline":{"id":5,"status":"%s","sha":"abc","web_url":"https://x/p/5"}' "$1"; }
watch() { rm -rf "$tmp/state"; python3 "$root/scripts/mr-watch" "$URL" --cwd "$tmp" --interval 0.05 "$@" >"$tmp/watch.out" 2>&1; }

write_routes "{$MRJ,\"state\":\"merged\",\"detailed_merge_status\":\"not_open\",\"merge_commit_sha\":\"m1\",\"merged_at\":\"2026-12-21T10:00:00Z\",\"merged_by\":{\"username\":\"dev1\"},$(pipe success)}" '[]' \
  '{"GET projects/1/pipelines?sha=m1&ref=develop":[]}'
watch --timeout 1; rc=$?
check "mr-watch exit 0 when merged" test "$rc" -eq 0
check "mr-watch prints FINAL merged" grep -q "FINAL merged" "$tmp/watch.out"
check "mr-watch prints the MERGED verdict line" grep -q "^VERDICT MERGED !7 $URL\$" "$tmp/watch.out"
check "mr-watch merged: merged_at and REPORT block" bash -c 'grep -q "merged_at 2026-12-21T10:00:00Z by dev1 commit m1" "$1" && grep -q "^REPORT:" "$1" && grep -q "^Merged: yes" "$1"' _ "$tmp/watch.out"
check "mr-watch writes the state file (final, no watcher pid)" python3 - "$tmp/state/mrs/gitlab.example.com-1-7.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
ok = (d.get("final") is True and d.get("watcher_pid") is None and d.get("blocking_reason") == "merged"
      and d.get("verdict") == "MERGED" and d.get("updated_at") and "REPORT:" in d.get("report", ""))
sys.exit(0 if ok else 1)
PY

write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"ci_must_pass\",$(pipe failed)}" \
  '[{"id":31,"name":"unit","stage":"test","status":"failed","failure_reason":"script_failure","allow_failure":false,"web_url":"https://x/j/31"}]' \
  '{"GET projects/1/jobs/31/trace":{"__text":"FAILED tests/test_x.py\n"}}'
watch --timeout 1; rc=$?
check "mr-watch exit 0 on a real pipeline failure" test "$rc" -eq 0
check "mr-watch prints FINAL pipeline_failed" grep -q "FINAL pipeline_failed" "$tmp/watch.out"
check "mr-watch FAILED verdict says NOT merged" grep -q "^VERDICT FAILED !7 $URL - NOT merged" "$tmp/watch.out"

# failed with 2 failed jobs + 1 allow_failure job: both tails, REPORT names the failure
write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"ci_must_pass\",$(pipe failed)}" \
  '[{"id":31,"name":"unit","stage":"test","status":"failed","failure_reason":"script_failure","allow_failure":false,"web_url":"https://x/j/31"},{"id":32,"name":"lint","stage":"check","status":"failed","failure_reason":"script_failure","allow_failure":false,"web_url":"https://x/j/32"},{"id":33,"name":"opt","stage":"check","status":"failed","failure_reason":"script_failure","allow_failure":true,"web_url":"https://x/j/33"}]' \
  '{"GET projects/1/jobs/31/trace":{"__text":"\u001b[31mboom-31\u001b[0m\n"},"GET projects/1/jobs/32/trace":{"__text":"a\nboom-32\n"}}'
watch --timeout 1; rc=$?
check "mr-watch: 2 failed jobs -> both tails, ANSI stripped, allow_failure job skipped, exit 0" bash -c '[[ $1 -eq 0 ]] && grep -q "^boom-31$" "$2" && grep -q "^boom-32$" "$2" && grep -q "failed job unit (test" "$2" && grep -q "failed job lint (check" "$2" && ! grep -q "failed job opt" "$2" && ! grep -q $(printf "\\033") "$2" && grep -q "^Failed: unit (test): script_failure; lint (check): script_failure" "$2"' _ "$rc" "$tmp/watch.out"
check "mr-watch: failure REPORT block" bash -c 'grep -q "^REPORT:" "$1" && grep -q "^Merged: no" "$1" && grep -q "^Next (agent)" "$1"' _ "$tmp/watch.out"

# post-merge pipeline failure must not look like success
write_routes "{$MRJ,\"state\":\"merged\",\"detailed_merge_status\":\"not_open\",\"merge_commit_sha\":\"m1\",$(pipe success)}" '[]' \
  '{"GET projects/1/pipelines?sha=m1&ref=develop":[{"id":9,"status":"failed","source":"push","web_url":"https://x/p/9"}],"GET projects/1/pipelines/9/jobs":[{"id":81,"name":"deploy","stage":"deploy","status":"failed","failure_reason":"script_failure","allow_failure":false,"web_url":"https://x/j/81"}],"GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1":[],"GET projects/1/jobs/81/trace":{"__text":"deploy exploded\n"}}'
watch --timeout 1 --through-deploy; rc=$?
check "mr-watch: post-merge failure -> FAILED, exit 0, deploy tail, not plain success" bash -c '[[ $1 -eq 0 ]] && grep -q "^VERDICT FAILED !7" "$2" && grep -q "post-merge pipeline FAILED" "$2" && grep -q "^deploy exploded$" "$2" && ! grep -q "^VERDICT MERGED" "$2"' _ "$rc" "$tmp/watch.out"

# merged, post-merge pipeline still running at timeout (--through-deploy): not "NOT merged"
write_routes "{$MRJ,\"state\":\"merged\",\"detailed_merge_status\":\"not_open\",\"merge_commit_sha\":\"m1\",$(pipe success)}" '[]' \
  '{"GET projects/1/pipelines?sha=m1&ref=develop":[{"id":9,"status":"running","source":"push","web_url":"https://x/p/9"}],"GET projects/1/pipelines/9/jobs?scope[]=manual&per_page=100&page=1":[]}'
watch --timeout 0.0005 --through-deploy; rc=$?
check "mr-watch: merged + post-merge still running at timeout -> TIMEOUT, merged wording, Merged: yes" bash -c '[[ $1 -eq 0 ]] && grep -q "^VERDICT TIMEOUT !7 .* - merged: post-merge pipeline still running" "$2" && ! grep -q "NOT merged" "$2" && grep -q "^Merged: yes" "$2"' _ "$rc" "$tmp/watch.out"

# unresolved discussions
write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"discussions_not_resolved\",$(pipe success)}" '[]' \
  '{"GET projects/1/merge_requests/7/discussions":[{"notes":[{"resolvable":true,"resolved":false,"author":{"username":"rev"},"body":"rename this"}]}]}'
watch --timeout 1; rc=$?
check "mr-watch: discussions -> WAITING_HUMAN, count, exit 0" bash -c '[[ $1 -eq 0 ]] && grep -q "^VERDICT WAITING_HUMAN !7 .* NOT merged: discussions" "$2" && grep -q "unresolved discussions: 1" "$2" && grep -q "rev: rename this" "$2"' _ "$rc" "$tmp/watch.out"

# one MR merged, one draft: table + summary
write_routes "{$MRJ,\"state\":\"merged\",\"detailed_merge_status\":\"not_open\",\"merge_commit_sha\":\"m1\",$(pipe success)}" '[]' \
  '{"GET projects/1/pipelines?sha=m1&ref=develop":[],"GET projects/1/merge_requests/8":{"iid":8,"title":"t8","state":"opened","detailed_merge_status":"draft_status","draft":true,"source_branch":"g","target_branch":"develop","sha":"def","has_conflicts":false,"head_pipeline":{"id":6,"status":"success","sha":"def","web_url":"https://x/p/6"}},"GET projects/1/merge_requests/8/approvals":{"approvals_required":0,"approvals_left":0,"approved_by":[]},"GET projects/1/pipelines/6/jobs":[]}'
rm -rf "$tmp/state"; python3 "$root/scripts/mr-watch" "$URL" "${URL%7}8" --cwd "$tmp" --interval 0.05 --timeout 1 >"$tmp/watch.out" 2>&1; rc=$?
check "mr-watch multi: mixed result -> exit 0, table rows and summary" bash -c '[[ $1 -eq 0 ]] && grep -q "^!7 g/p MERGED " "$2" && grep -q "^!8 g/p WAITING_HUMAN " "$2" && grep -q "^NOT ALL MERGED: 1/2 merged$" "$2" && grep -q "^VERDICT MERGED !7" "$2" && grep -q "^VERDICT WAITING_HUMAN !8" "$2"' _ "$rc" "$tmp/watch.out"
rm -rf "$tmp/state"; python3 "$root/scripts/mr-watch" "$URL" "$URL" --cwd "$tmp" --interval 0.05 --timeout 1 >"$tmp/watch.out" 2>&1; rc=$?
check "mr-watch multi: all merged -> ALL MERGED" bash -c 'grep -q "^ALL MERGED$" "$1"' _ "$tmp/watch.out"

write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"draft_status\",\"draft\":true,$(pipe success)}" '[]'
watch --timeout 1; rc=$?
check "mr-watch exit 0 when waiting for a human (draft), NOT merged" bash -c '[[ $1 -eq 0 ]] && grep -q "^VERDICT WAITING_HUMAN !7 .* NOT merged" "$2"' _ "$rc" "$tmp/watch.out"

write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"ci_still_running\",\"auto_merge_enabled\":true,$(pipe running)}" '[]'
watch --timeout 0.0005; rc=$?
check "mr-watch exit 0 on timeout, TIMEOUT verdict" bash -c '[[ $1 -eq 0 ]] && grep -q "^VERDICT TIMEOUT !7 .* NOT merged" "$2"' _ "$rc" "$tmp/watch.out"
check "mr-watch prints FINAL timeout" grep -q "FINAL timeout" "$tmp/watch.out"
exit_and() { [[ $1 -eq $2 ]] && grep -q "$3" "$tmp/watch.out"; } # exit_and <rc> <want> <pattern>

# 4: non-JSON and unexpected answers exit 4, never 1
write_routes '{"__text":"<html>login</html>"}' '[]'
watch --timeout 1; rc=$?
check "mr-watch exit 4 on a non-JSON answer" exit_and "$rc" 4 "FINAL error"
write_routes '[]' '[]'
watch --timeout 1; rc=$?
check "mr-watch exit 4 on an unexpected exception" exit_and "$rc" 4 "FINAL error"

# 5: blocked must persist for 3 polls
blk="{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"external_status_checks\",$(pipe success)}"
mrg="{$MRJ,\"state\":\"merged\",\"detailed_merge_status\":\"not_open\",\"merge_commit_sha\":\"m1\",$(pipe success)}"
write_routes "{\"__seq\":[$blk,$blk,$mrg]}" '[]' '{"GET projects/1/pipelines?sha=m1&ref=develop":[]}'
watch --timeout 1; rc=$?
check "mr-watch: blocked for 2 polls, then merged -> exit 0" exit_and "$rc" 0 "FINAL merged"
write_routes "$blk" '[]'
watch --timeout 1; rc=$?
check "mr-watch: blocked for 3 polls -> exit 0" exit_and "$rc" 0 "FINAL blocked"

# 8: needs_approval, no auto-merge, pipeline not running (manual) -> exit 0
write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"not_approved\",$(pipe manual)}" '[]' \
  '{"GET projects/1/merge_requests/7/approvals":{"approvals_required":1,"approvals_left":1,"approved_by":[]}}'
watch --timeout 1; rc=$?
check "mr-watch: needs_approval, pipeline manual -> exit 0" exit_and "$rc" 0 "FINAL needs_approval"

# 10: a flake whose retry call fails is a real failure
write_routes "{$MRJ,\"state\":\"opened\",\"detailed_merge_status\":\"ci_must_pass\",$(pipe failed)}" \
  '[{"id":61,"name":"build","stage":"b","status":"failed","failure_reason":"runner_system_failure","allow_failure":false,"web_url":"https://x/j/61"}]' \
  '{"POST projects/1/jobs/61/retry":{"__status":403,"__message":"Forbidden"},"GET projects/1/jobs/61/trace":{"__text":"x\n"}}'
watch --timeout 1; rc=$?
check "mr-watch: retry API error -> FAILED, exit 0" exit_and "$rc" 0 "could not retry build"

# ---- hooks ------------------------------------------------------------------------------------------
note "hooks with the stub core"
export GITLAB_MR_LIB=$fix/stub_core GITLAB_MR_STUB_SCENARIO=$tmp/scenario.json PYTHONDONTWRITEBYTECODE=1
GATE_IN='{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!1","cwd":"/x"},"cwd":"/x"}'
# scenario <target> <project_path> <given> <left> <pipeline status> [approvals error]
# env SC_STATUS / SC_TOP: JSON merged into the status / the scenario
scenario() {
  python3 - "$tmp/scenario.json" "$@" <<'PY'
import json, os, sys
p, target, path, given, left, pipe = sys.argv[1:7]
appr = {"required": 1, "given": int(given), "left": int(left), "approved_by": []}
if len(sys.argv) > 7:
    appr["error"] = sys.argv[7]
status = {"target_branch": target, "approvals": appr, "pipeline": {"status": pipe},
          "blocking_reason": "pipeline_failed" if pipe == "failed" else "pipeline_running",
          "url": "https://x/mr/1", "project_path": path, "project_id": 1, "failed_jobs": [],
          "host": "gitlab.example.com"}
status.update(json.loads(os.environ.get("SC_STATUS") or "{}"))
sc = {"resolve": {"project_path": path, "url": "https://x/mr/1"}, "status": status}
sc.update(json.loads(os.environ.get("SC_TOP") or "{}"))
json.dump(sc, open(p, "w"))
PY
}
gate() { printf '%s' "${1:-$GATE_IN}" | python3 "$root/hooks/automerge-gate" "${@:2}"; }
is_ask() { grep -q '"permissionDecision": "ask"' <<<"$1"; }

scenario develop g/p 1 0 running
out=$(gate); check "gate: develop, approved, pipeline running -> allow (silent)" test -z "$out"
scenario develop g/p 0 1 running
out=$(gate); check "gate: develop, 0 approvals -> ask" is_ask "$out"
scenario main g/p 1 0 success
out=$(gate); check "gate: main, approved, green -> ask" is_ask "$out"
out=$(GITLAB_MR_ALLOWED_PROTECTED=main gate); check "gate: main listed as allowed -> still ask" is_ask "$out"
scenario master g/p 2 0 success
out=$(gate); check "gate: master -> ask" is_ask "$out"
scenario "" g/p 1 0 success
out=$(gate); check "gate: unknown target -> ask" is_ask "$out"
scenario develop g/p 1 0 failed
out=$(gate); check "gate: develop with failed pipeline -> ask" is_ask "$out"
scenario develop g/p 1 0 running "HTTP 500"
out=$(gate); check "gate: approvals with an error key -> ask" is_ask "$out"
echo '{"raise":"boom"}' >"$tmp/scenario.json"
out=$(gate); check "gate: core raises -> ask" is_ask "$out"
scenario develop g/p 0 1 running
extra_in='{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!1","cwd":"/x"},"cwd":"/x","turn_id":"t1","model":"m"}'
out=$(gate "$extra_in"); rc=$?
check "gate: input with turn_id and model still asks" bash -c 'grep -q "\"permissionDecision\": \"ask\"" <<<"$1" && [[ $2 -eq 0 ]]' _ "$out" "$rc"
out=$(gate '{"tool_name":"mcp__other__tool","tool_input":{}}'); check "gate: other tool -> allow" test -z "$out"
out=$(gate '{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!1","unset":true}}')
check "gate: unset=true -> allow" test -z "$out"
out=$(gate 'not json'); check "gate: bad input -> ask" is_ask "$out"

scenario develop g/p 1 0 running
for bad_cwd in . '~' x/y ' /x'; do
  out=$(gate "{\"tool_name\":\"mcp__gitlab-mr__set_auto_merge\",\"tool_input\":{\"mr\":\"!1\",\"cwd\":\"$bad_cwd\"}}")
  check "gate: relative cwd '$bad_cwd' without URL -> ask" is_ask "$out"
done
for value in 15s nan inf -1 0 1e9; do
  out=$(GITLAB_MR_GATE_DEADLINE=$value gate); rc=$?
  check "gate: deadline '$value' -> default, no crash" bash -c '[[ -z $1 && $2 -eq 0 ]]' _ "$out" "$rc"
done
scenario develop g/p 0 1 running
out=$(GITLAB_MR_GATE_DEADLINE=15s gate); check "gate: bad deadline still asks without approval" is_ask "$out"
mkdir -p "$tmp/broken"
for body in 'raise SystemExit(1)' 'raise KeyboardInterrupt' 'def broken(' ''; do
  echo "$body" >"$tmp/broken/gitlab_core.py"
  out=$(GITLAB_MR_LIB=$tmp/broken gate 2>/dev/null); rc=$?
  check "gate: broken core '$body' -> ask, exit 0" bash -c 'grep -q "\"permissionDecision\": \"ask\"" <<<"$1" && [[ $2 -eq 0 ]]' _ "$out" "$rc"
done
out=$(printf '\377\376' | python3 "$root/hooks/automerge-gate"); check "gate: non-UTF-8 stdin -> ask" is_ask "$out"
out=$(python3 "$root/hooks/automerge-gate" <&-); check "gate: closed stdin -> ask" is_ask "$out"
SC_STATUS='{"pipeline_error":"pipeline lookup failed"}' scenario develop g/p 1 0 running
out=$(gate); check "gate: pipeline lookup error -> ask" is_ask "$out"
scenario develop g/p 1 0 canceling
out=$(gate); check "gate: canceling pipeline -> ask" is_ask "$out"

# 6: a failed non-allow_failure job asks even when blocking_reason is draft
SC_STATUS='{"blocking_reason":"draft","failed_jobs":[{"name":"u","allow_failure":false}]}' scenario develop g/p 1 0 running
out=$(gate); check "gate: draft with a failed job -> ask" is_ask "$out"
SC_STATUS='{"failed_jobs":[{"name":"u","allow_failure":true}]}' scenario develop g/p 1 0 running
out=$(gate); check "gate: only allow_failure jobs failed -> allow" test -z "$out"
# 11: the gate resolves only from tool_input, never the hook cwd
scenario develop g/p 1 0 running
out=$(gate '{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"!1"},"cwd":"/x"}')
check "gate: no MR URL and no cwd in tool_input -> ask" bash -c 'grep -q "\"ask\"" <<<"$1" && grep -q "pass the MR URL or an absolute cwd" <<<"$1"' _ "$out"
out=$(gate '{"tool_name":"mcp__plugin_gitlab-mr_gitlab-mr__set_auto_merge","tool_input":{"mr":"https://gitlab.example.com/g/p/-/merge_requests/1"}}')
check "gate: full MR URL without cwd -> allow" test -z "$out"
# 13: protected targets other than main/master
SC_TOP='{"protected":true}' scenario release/1 g/p 1 0 running
out=$(gate); check "gate: protected release branch -> ask" is_ask "$out"
SC_TOP='{"protected":false}' scenario release/1 g/p 1 0 running
out=$(gate); check "gate: unprotected target -> allow" test -z "$out"
SC_TOP='{"protected":"error"}' scenario release/1 g/p 1 0 running
out=$(gate); check "gate: protected lookup fails -> ask" is_ask "$out"
SC_TOP='{"protected":true}' scenario develop g/p 1 0 running
out=$(gate); check "gate: protected develop -> ask by default" is_ask "$out"
out=$(GITLAB_MR_ALLOWED_PROTECTED="dev, develop" gate); check "gate: protected develop listed as allowed -> allow" test -z "$out"
SC_TOP='{"protected":true}' scenario develop g/p 0 1 running
out=$(GITLAB_MR_ALLOWED_PROTECTED=develop gate); check "gate: allowed branch still needs an approval" is_ask "$out"
out=$(gate '{"tool_name":"mcp__gitlab-mr__set_auto_merge","tool_input":{"mr":"https://bot:s3cretpw@gitlab.example.com/x"}}')
check "gate: reason has no URL credentials" bash -c 'grep -q "\"ask\"" <<<"$1" && ! grep -q s3cretpw <<<"$1"' _ "$out"
# 2: the internal deadline answers ask before the hook timeout
SC_TOP='{"sleep":10}' scenario develop g/p 1 0 running
start=$SECONDS
out=$(GITLAB_MR_GATE_DEADLINE=1 gate); took=$((SECONDS - start))
check "gate: slow GitLab -> ask within the deadline" bash -c 'grep -q "\"ask\"" <<<"$1" && [[ $2 -le 5 ]]' _ "$out" "$took"

# Stop hook: state files in $GITLAB_MR_STATE_DIR/mrs, repo = $tmp/repo
mkdir -p "$tmp/repo" "$tmp/other"
sleep 0 & deadpid=$!; wait "$deadpid"
state_file() { # state_file <reason> <watcher_pid|null> [extra json fields, no braces]
  rm -rf "$tmp/state"; mkdir -p "$tmp/state/mrs"
  python3 - "$tmp/state/mrs/gitlab.example.com-1-7.json" "$tmp/repo" "$1" "$2" "${3:-}" <<'PY'
import json, sys
from datetime import datetime, timezone
p, cwd, reason, pid, extra = sys.argv[1:6]
now = datetime.now(timezone.utc).isoformat()
d = {"url": "https://x/mr/7", "cwd": cwd, "blocking_reason": reason, "tracked_at": now, "updated_at": now,
     "notified_at": None, "final": False, "watcher_pid": None if pid == "null" else int(pid)}
if extra:
    d.update(json.loads("{" + extra + "}"))
json.dump(d, open(p, "w"))
PY
}
stop() { printf '{"cwd":"%s"%s}' "${1:-$tmp/repo}" "${2:-}" | python3 "$root/hooks/mr-stop-check"; }
blocks() { grep -q '"decision": "block"' <<<"$1"; }

state_file pipeline_failed null
out=$(stop); check "stop: pipeline_failed, not notified -> block" blocks "$out"
out=$(stop); rc=$?; check "stop: second run is silent (notified_at set)" bash -c '[[ -z $1 && $2 -eq 0 ]]' _ "$out" "$rc"
state_file pipeline_failed null
out=$(stop "$tmp/repo" ',"stop_hook_active":true'); check "stop: stop_hook_active -> exit 0 silent" test -z "$out"
state_file pipeline_running "$deadpid"
out=$(stop); check "stop: open MR, dead watcher -> block" blocks "$out"
state_file pipeline_running "$$"
out=$(stop); check "stop: open MR, live watcher -> silent" test -z "$out"
state_file merged null '"final": true'
out=$(stop); check "stop: final state -> silent" test -z "$out"
state_file pipeline_failed null
out=$(stop "$tmp/other"); check "stop: other cwd -> silent" test -z "$out"
# 1: notified_at >= updated_at silences every reason
old=$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat())')
state_file pipeline_running "$deadpid" "\"updated_at\": \"$old\", \"notified_at\": \"$(date -u +%Y-%m-%dT%H:%M:%S+00:00)\""
out=$(stop); check "stop: open MR, dead watcher, already notified -> silent" test -z "$out"
state_file pipeline_running "$deadpid"
out=$(stop); out2=$(stop)
check "stop: open MR, dead watcher blocks once, then silent" bash -c 'grep -q "\"block\"" <<<"$1" && [[ -z $2 ]]' _ "$out" "$out2"
# 1: a non-repo state cwd matches only exactly
mkdir -p "$tmp/repo/sub"
state_file pipeline_failed null '"cwd_is_repo": false'
out=$(stop "$tmp/repo/sub"); check "stop: non-repo state cwd, subdir hook cwd -> silent" test -z "$out"
out=$(stop "$tmp/repo"); check "stop: non-repo state cwd, exact hook cwd -> block" blocks "$out"
unset GITLAB_MR_LIB GITLAB_MR_STUB_SCENARIO

# ---- MCP server tool list --------------------------------------------------------------------------
note "MCP server tools/list"
if command -v uv >/dev/null 2>&1; then
  mcp_out=$(python3 - "$root/mcp/server.py" <<'PY' 2>&1
import json, subprocess, sys, tempfile, threading
msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
# stdin stays open until the answer arrives: at end of input the server may exit before it replies.
err = tempfile.TemporaryFile("w+")
server = subprocess.Popen(["uv", "run", "--quiet", "--script", sys.argv[1]], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=err, text=True)
timer = threading.Timer(120, server.kill)
timer.start()
tools = []
try:
    server.stdin.write("\n".join(map(json.dumps, msgs)) + "\n")
    server.stdin.flush()
    for line in server.stdout:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("id") == 2:
            tools = sorted(t["name"] for t in d["result"]["tools"])
            break
except BrokenPipeError:
    pass
finally:
    timer.cancel()
    server.kill()
    server.wait()
err.seek(0)
if not tools:
    print("SKIP server did not answer tools/list: " + (err.read().strip().splitlines() or ["no output"])[-1])
else:
    print("TOOLS " + " ".join(tools))
PY
)
  case $mcp_out in
    "TOOLS mr_status mr_status_many rebase retry_failed set_auto_merge watch_command") check "MCP server lists its six tools" true ;;
    SKIP*) echo "skip  MCP tools/list: ${mcp_out#SKIP }" ;;
    *) check "MCP server lists its six tools (got: $mcp_out)" false ;;
  esac
else
  echo "skip  MCP tools/list: uv is not installed"
fi

echo "passed: $pass  failed: $fail"
[[ $fail -eq 0 ]]
