"""Per-repo convention overrides for the conventions hooks. Python 3 stdlib only.

A repo may hold `.claude/conventions.json`. It is read ONLY from the remote default branch
(`git show origin/<default>:.claude/conventions.json`), never from the working tree, so an agent's
local edit changes nothing until it is merged. Hooks call `load(cwd)` and `render_block(cfg)`.

Schema v1: {"version": 1, "rules": {"disable": [ids], "add": [{"id", "rule", "why"?}]}}
`disable` accepts only ids listed in overridable.json of the conventions directory; `add` keeps at
most 10 entries. Invalid input never raises: the invalid part falls back to the default (no
override) and `errors` records why.
"""
import json
import os
import subprocess

FILE = ".claude/conventions.json"
MAX_BYTES = 64 * 1024
MAX_ADD = 10
MAX_TEXT = 200
MAX_ITEMS = 50
HERE = os.path.dirname(os.path.abspath(__file__))


def conventions_dir():
    """CONVENTIONS_DIR, else the user's config directory when it has RULES.md, else the samples."""
    if os.environ.get("CONVENTIONS_DIR"):
        return os.environ["CONVENTIONS_DIR"]
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    user = os.path.join(base, "agent-harness", "conventions")
    if os.path.isfile(os.path.join(user, "RULES.md")):
        return user
    return os.path.join(HERE, "conventions.sample")


def _git(cwd, *args, timeout=10):
    """Stripped stdout of a git command in cwd, or None. Never raises."""
    try:
        r = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True,
                           text=True, timeout=timeout, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def default_ref(root):
    """origin's default branch as `origin/<name>` (origin/HEAD, else origin/main, origin/master), or None."""
    ref = _git(root, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    if ref and ref.startswith("refs/remotes/origin/") and ref != "refs/remotes/origin/HEAD":
        return ref[len("refs/remotes/"):]
    for cand in ("origin/main", "origin/master"):
        if _git(root, "rev-parse", "--verify", "--quiet", "refs/remotes/" + cand):
            return cand
    return None


def _read_remote(cwd):
    """(ref, bytes) for the file on the remote default branch; unknown parts are None."""
    root = _git(cwd, "rev-parse", "--show-toplevel")
    if not root:
        return None, None
    ref = default_ref(root)
    if not ref:
        return None, None
    try:
        r = subprocess.run(["git", "-C", root, "show", "refs/remotes/%s:%s" % (ref, FILE)],
                           capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ref, None
    return ref, (r.stdout if r.returncode == 0 else None)


def _overridable(conv_dir):
    try:
        with open(os.path.join(conv_dir, "overridable.json"), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}  # {id: rule text}
    except (OSError, ValueError):
        return {}


def _str_list(v, what, errors):
    if not isinstance(v, list) or len(v) > MAX_ITEMS or not all(
            isinstance(x, str) and x.strip() and len(x) <= MAX_TEXT for x in v):
        errors.append("%s: must be a list of up to %d non-empty strings" % (what, MAX_ITEMS))
        return None
    return list(v)


def _unknown(d, allowed, what, errors):
    for k in d:
        if k not in allowed:
            errors.append("%s.%s: unknown key, ignored" % (what, k) if what else "%s: unknown key, ignored" % k)


def _merge(cfg, raw, conv_dir, errors):
    _unknown(raw, {"version", "rules"}, "", errors)
    if raw.get("version") != 1:
        errors.append("version: must be 1; repo file ignored")
        return False
    r = raw.get("rules")
    if r is None:
        return True
    if not isinstance(r, dict):
        errors.append("rules: must be an object")
        return True
    _unknown(r, {"disable", "add"}, "rules", errors)
    if "disable" in r:
        v = _str_list(r["disable"], "rules.disable", errors)
        if v is not None:
            allowed = _overridable(conv_dir)
            for rid in v:
                if rid in allowed:
                    if rid not in cfg["rules"]["disable"]:
                        cfg["rules"]["disable"].append(rid)
                else:
                    errors.append("rules.disable: %r is not overridable, ignored" % rid)
    if "add" in r:
        _merge_add(cfg, r["add"], errors)
    return True


def _merge_add(cfg, add, errors):
    if not isinstance(add, list):
        errors.append("rules.add: must be a list")
        return
    if len(add) > MAX_ADD:
        errors.append("rules.add: %d entries, only the first %d kept" % (len(add), MAX_ADD))
    for i, e in enumerate(add[:MAX_ADD]):
        ok = (isinstance(e, dict) and set(e) <= {"id", "rule", "why"} and {"id", "rule"} <= set(e)
              and all(isinstance(e[k], str) and e[k].strip() and len(e[k]) <= MAX_TEXT for k in e))
        if ok:
            cfg["rules"]["add"].append({k: e[k] for k in e})
        else:
            errors.append("rules.add[%d]: needs string id and rule (optional why), each 1-%d chars; "
                          "dropped" % (i, MAX_TEXT))


def load(cwd, conv_dir=None):
    """{"rules": {"disable", "add"}, "source", "errors"} for the repo at cwd."""
    errors = []
    cfg = {"rules": {"disable": [], "add": []}, "source": "defaults", "errors": errors}
    try:
        ref, data = _read_remote(cwd or ".")
        if data is None:
            return cfg
        source = "%s:%s" % (ref, FILE)
        if len(data) > MAX_BYTES:
            errors.append("%s: file larger than %d bytes, ignored" % (source, MAX_BYTES))
            return cfg
        try:
            raw = json.loads(data.decode("utf-8"))
        except ValueError as e:
            errors.append("%s: invalid JSON (%s), defaults used" % (source, e))
            return cfg
        if not isinstance(raw, dict):
            errors.append("%s: top level must be an object, defaults used" % source)
            return cfg
        if _merge(cfg, raw, conv_dir or conventions_dir(), errors):
            cfg["source"] = source
    except Exception as e:  # a hook must never crash on a bad config
        errors.append("unexpected error: %s" % e)
    return cfg


def render_block(cfg):
    """The "Repo overrides (<source>):" block for the session context; "" without overrides or errors."""
    lines = []
    if cfg["rules"]["disable"]:
        lines.append("Rules disabled for this repo: " + ", ".join(cfg["rules"]["disable"]) + ".")
    for r in cfg["rules"]["add"]:
        lines.append("%s (repo rule %s%s)" % (r["rule"].strip(), r["id"],
                                              "; " + r["why"].strip() if r.get("why") else ""))
    if cfg["errors"]:
        lines.append("Config errors (ignored): " + " | ".join(e.replace("\n", " ") for e in cfg["errors"]) + ".")
    if not lines:
        return ""
    src = cfg["source"]
    return ("Repo overrides (%s):\n" % (src if src != "defaults" else "errors only")
            + "\n".join("- " + x for x in lines))


if __name__ == "__main__":
    import sys
    print(json.dumps(load(sys.argv[1] if len(sys.argv) > 1 else os.getcwd()), indent=2))
