#!/usr/bin/env bash
# Post-edit and post-Bash hook, warn-only: returns hints about edited files and shell commands as
# context, never blocking. Dockerfile*, *.sh and .gitlab-ci.yml in a repo with uv.lock: a regex
# check for pip install (and bare python in Dockerfile/CI); CONVENTIONS_PIP_EXEMPT skips images and
# CI jobs. Bash commands run inside a uv project: bare pip install, pytest, python -m pytest|pip,
# python <script>.py. Edits to risky paths (auth, secrets, payments, migrations, deploy/infra,
# concurrency): one review reminder a session. Edited .py files: hints on a migration mixing schema
# and data ops and on a histogram without explicit buckets, once per file a session.
# For Claude Code (PostToolUse Edit|Write|MultiEdit|Bash).
set -uo pipefail

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  cat <<'EOF'
Usage: conventions-check.sh < hook-input.json   (run by the agent as a post-edit/post-Bash hook)

Checks each edited Dockerfile*, *.sh and .gitlab-ci.yml inside a git repo with uv.lock (files
under tests/ are skipped) and flags pip install, plus bare python in Dockerfile*/.gitlab-ci.yml.
FROM lines and apt/apk/yum/dnf installs are not flagged, nor are CMD and ENTRYPOINT when an ENV
line puts a venv on PATH.
For a Bash call whose cwd is inside a uv project (uv.lock) it flags commands that start with
pip install, pytest, python -m pytest|pip or python <script>.py. The first edit of a session to
a risky path (auth, secrets, payments, migrations, deploy/infra, concurrency) adds a reminder
to run a cross-model review (Codex installed) or a second fresh-context review. An edited .py
file gets a hint, once per file a session, when a migration (alembic/versions/, migrations/)
mixes schema ops with an UPDATE/INSERT/DELETE or bulk_insert, or a Histogram/create_histogram
call sets no explicit buckets. State is kept in ${XDG_STATE_HOME:-~/.local/state}/agent-harness/
risky-review/. CONVENTIONS_PIP_EXEMPT is a regex: a Dockerfile whose FROM line matches it, or a CI
job with a matching line, is not checked. Hits go back to Claude Code as PostToolUse
additionalContext JSON on stdout. Always exits 0. Silent when there are no hits, when git or
python3 is missing, or when CONVENTIONS_HOOKS=off.
EOF
  exit 0
fi

[[ ${CONVENTIONS_HOOKS:-} == off ]] && exit 0
command -v python3 >/dev/null 2>&1 || exit 0
command -v git >/dev/null 2>&1 || exit 0

# The Python source is one single-quoted string; nothing in it is meant for the shell.
# shellcheck disable=SC2016
python3 -I -c '
import hashlib, json, os, re, shlex, shutil, subprocess, sys, time

MAX_HITS = 20
PIP_MSG = ("pip install or bare python in a uv project, which skips the lockfile. Try uv sync and uv run "
           "(in an image: COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/).")
PIP = re.compile(r"(^|[\s;&|\x22\x27(\[])pip3?[\s\x22\x27,]+install\b")
PY = re.compile(r"(^|[\s;&|\x22\x27(\[])python3?(\.\d+)?[\s\x22\x27,]")
PIP_OK = re.compile(r"\buv[\s\x22\x27,]+(pip|run|tool|venv)\b|\.venv/bin/|apt-get|\bapt\s+(-\S+\s+)*install\b|"
                    r"apk\s+add|\byum\b|\bdnf\b")
VENV_PATH = re.compile(r"^\s*ENV\s+.*\bPATH\b.*(venv[\w.-]*/bin|\$\{?VIRTUAL_ENV\}?/bin)", re.I | re.M)
SEGMENT = re.compile(r"&&|\|\||;")
UV_MSG = ("this project has uv.lock, so bare pip, python or pytest may use the wrong environment. "
          "Try `uv sync`, `uv add` or `uv run <cmd>`.")
SHELL_SEGMENT = re.compile(r"&&|\|\||[;|&(]")
ASSIGN = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*=\S*\s+)*")
ENV = re.compile(r"^(\S*/)?env(\s+(-[uCS]\s+\S+|--(unset|chdir|split-string)\s+\S+|-\S*|[A-Za-z_][A-Za-z0-9_]*=\S*))*\s+")
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)\s*([\x22\x27]?)\\?([A-Za-z_][A-Za-z0-9_]*)\2")
BARE_PY = r"python(3(\.\d+)?)?"
UV_BAD = re.compile(r"^(pip3?\s+install\b|pytest\b|" + BARE_PY + r"\s+-m\s+(pytest|pip)\b|"
                    + BARE_PY + r"\s+[^\s<>|;&-]\S*\.py(\s|$))")
ENV_TEMPLATE = (".example", ".sample", ".template", ".dist", ".tmpl")
LOCKFILE = re.compile(r"(\.lock|\.lockb|-lock\.json|-lock\.yaml|\.lock\.json|\.lock\.hcl)$")
RISK_STATE_DAYS = 2
try:
    EXEMPT = re.compile(os.environ["CONVENTIONS_PIP_EXEMPT"], re.I) if os.environ.get("CONVENTIONS_PIP_EXEMPT") else None
except re.error as e:
    print("conventions-check: invalid CONVENTIONS_PIP_EXEMPT, ignored: %s" % e, file=sys.stderr)
    EXEMPT = None
SCHEMA_OP = re.compile(r"\b\w*op\.(add_column|alter_column|drop_column|create_index|drop_index|create_table|"
                       r"drop_table|create_foreign_key|create_unique_constraint)\(")
DML_STMT = r"\s*(UPDATE\s+\w+|INSERT\s+INTO|DELETE\s+FROM)\b"
DML = re.compile(r"^\s*(\w+\.)*(text\()?\s*[rbuf]*[\x22\x27]+" + DML_STMT + r"|;" + DML_STMT, re.I)
MIG_MSG = ("this migration changes the schema and also writes data. A large backfill can hold locks for "
           "a long time; consider two migrations.")
HIST = re.compile(r"(?<!def )(?<!class )\b(create_histogram|Histogram)\(")
HIST_EXPLICIT = re.compile(r"\bbuckets\s*=|explicit_bucket_boundaries|\bboundaries\s*=")
HIST_MSG = ("histogram without explicit buckets. Library defaults rarely fit; choose buckets in the unit "
            "of the metric, around the values you care about.")

try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
if not isinstance(data, dict):
    sys.exit(0)
tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
files = []
command = None
if data.get("tool_name") == "Bash":
    command = tool_input.get("command") if isinstance(tool_input.get("command"), str) else ""
elif isinstance(tool_input.get("file_path"), str):
    files.append(tool_input["file_path"])


def git_root(path):
    try:
        out = subprocess.run(["git", "-C", os.path.dirname(path), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None


def ci_exempt_jobs(lines):
    # 1-based line numbers of top-level .gitlab-ci.yml blocks (jobs) with a line matching EXEMPT
    skip, start = set(), None
    blocks = []
    for i, line in enumerate(lines, 1):
        if line and not line[0].isspace() and not line.startswith("#"):
            if start is not None:
                blocks.append((start, i - 1))
            start = i
    if start is not None:
        blocks.append((start, len(lines)))
    for a, b in blocks:
        if EXEMPT and any(EXEMPT.search(lines[j - 1]) for j in range(a, b + 1)):
            skip.update(range(a, b + 1))
    return skip


def uv_project(root, path):
    d = os.path.dirname(path)
    while True:
        if os.path.isfile(os.path.join(d, "uv.lock")):
            return True
        if d == root or os.path.dirname(d) == d:
            return False
        d = os.path.dirname(d)


def pip_check(root, path, rel):
    if not uv_project(os.path.realpath(root), path):
        return []
    base = os.path.basename(path)
    docker = base.startswith("Dockerfile")
    ci = base == ".gitlab-ci.yml"
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    if docker and EXEMPT and any(re.match(r"\s*FROM\s", l, re.I) and EXEMPT.search(l) for l in lines):
        return []
    skip = ci_exempt_jobs(lines) if ci else set()
    # With a venv on PATH, CMD and ENTRYPOINT already run its python.
    venv = docker and VENV_PATH.search(re.sub(r"\\\n", " ", "\n".join(lines)))
    msgs = []
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if i in skip or s.startswith("#"):
            continue
        if docker and re.match(r"FROM\s" + (r"|(CMD|ENTRYPOINT)\b" if venv else ""), s, re.I):
            continue
        for part in SEGMENT.split(line):
            if not PIP_OK.search(part) and (PIP.search(part) or ((docker or ci) and PY.search(part))):
                msgs.append("%s:%d: %s" % (rel, i, PIP_MSG))
                break
    return msgs


def collect():
    warnings = []
    for path in dict.fromkeys(files):
        if "\n" in path or not os.path.isfile(path):
            continue
        path = os.path.realpath(path)
        base = os.path.basename(path)
        if not (base.startswith("Dockerfile") or base.endswith(".sh") or base == ".gitlab-ci.yml"):
            continue
        root = git_root(path)
        if not root:
            continue
        rel = os.path.relpath(path, os.path.realpath(root))
        if rel.startswith("..") or "tests" in rel.split("/")[:-1]:
            continue
        warnings += pip_check(root, path, rel)
    return warnings


def shell_parts(line):
    """The commands of one shell line; separators inside quotes do not split."""
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes
        return SHELL_SEGMENT.split(line)
    parts, words = [], []
    for tok in tokens + [";"]:
        if tok and all(c in ";&|()" for c in tok):
            parts.append(shlex.join(words))
            words = []
        else:
            words.append(tok)
    return parts


def opens_heredoc(line, pos):
    """Whether `<<` at line[pos] is a heredoc: not in quotes, a comment or $((...)).
    $( and backticks open a command again, also inside double quotes."""
    stack, i = [], 0
    while i < pos:
        c, top = line[i], (stack[-1] if stack else None)
        if top == "\x27":
            if c == "\x27":
                stack.pop()
        elif c == "\\":
            i += 2
            continue
        elif line.startswith("$((", i):
            stack.append("((")
            i += 3
            continue
        elif line.startswith("$(", i):
            stack.append("(")
            i += 2
            continue
        elif c == "`":
            if top == "`":
                stack.pop()
            else:
                stack.append("`")
        elif top == "\x22":
            if c == "\x22":
                stack.pop()
        elif top == "((" and line.startswith("))", i):
            stack.pop()
            i += 2
            continue
        elif c == "(":
            stack.append("p")
        elif c == ")":
            if stack:
                stack.pop()
        elif c in "\x22\x27":
            stack.append(c)
        elif c == "#" and (i == 0 or line[i - 1] in " \t;&|(") and "((" not in stack:
            return False  # the rest of the line is a comment
        i += 1
    return "((" not in stack and (not stack or stack[-1] in ("(", "`", "p"))


def uv_check():
    cwd = data.get("cwd")
    if not command or not isinstance(cwd, str) or not os.path.isdir(cwd):
        return []
    probe = os.path.join(os.path.realpath(cwd), "x")
    if not uv_project(git_root(probe) or "/", probe):
        return []
    lines, i = command.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        for part in shell_parts(line):
            part = part[ASSIGN.match(part).end():].strip()
            while ENV.match(part):
                part = part[ENV.match(part).end():]
                part = part[ASSIGN.match(part).end():].strip()
            if UV_BAD.match(part) and "--version" not in part.split():
                return ["`%s`: %s" % (part[:80], UV_MSG)]
        for m in HEREDOC.finditer(line):  # skip the heredoc body, if it has a closing line
            if not opens_heredoc(line, m.start()):
                continue
            end = next((j for j in range(i, len(lines))
                        if (lines[j].lstrip("\t") if m.group(1) else lines[j]) == m.group(3)), None)
            if end is not None:
                i = end + 1
    return []


def risk_category(rel):
    parts = [p.lower() for p in rel.split("/") if p]
    if not parts or "tests" in parts[:-1]:
        return None
    base = parts[-1]
    stem = base.split(".")[0] or base
    names = parts[:-1] + [stem]
    if any(re.match(r"auth(?!or)", n) or "permission" in n for n in names):
        return "auth"
    if (any("secret" in n for n in names)
            or (base.startswith(".env") and not base.endswith(ENV_TEMPLATE))):
        return "secrets"
    if any(n.startswith(("payment", "billing")) for n in names):
        return "payments"
    if "alembic" in parts[:-1] or "migrations" in parts[:-1]:
        return "migrations"
    if (base == ".gitlab-ci.yml" or ".gitlab" in parts[:-1] or base.startswith("dockerfile")
            or "helm" in parts[:-1] or "manifests" in parts[:-1] or base.endswith(".tf")
            or (not LOCKFILE.search(base) and set(parts[:-1]) & {"infra", "deploy", "k8s", "kubernetes",
                                                                  "argocd", "terraform", "charts"})
            or re.match(r"values[^/]*\.ya?ml$", base)):
        return "deploy/infra"
    if not LOCKFILE.search(base) and re.search(r"(^|[^a-z])(lock|concurren|mutex|semaphore)", stem):
        return "concurrency"
    return None


def risk_reminder():
    hit = None
    for path in dict.fromkeys(files):
        if "\n" in path:
            continue
        path = os.path.realpath(path)
        root = git_root(path)
        rel = os.path.relpath(path, os.path.realpath(root)) if root else "/".join(path.split("/")[-3:])
        if rel.startswith(".."):
            rel = "/".join(path.split("/")[-3:])
        category = risk_category(rel)
        if category:
            hit = (category, rel)
            break
    if not hit:
        return None
    sid = data.get("session_id") or "ppid-" + sys.argv[1]
    sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(sid))[:120]
    cfg = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    state = os.path.join(cfg, "agent-harness", "risky-review")
    try:
        os.makedirs(state, exist_ok=True)
        now = time.time()
        for name in os.listdir(state):
            p = os.path.join(state, name)
            if now - os.path.getmtime(p) > RISK_STATE_DAYS * 86400:
                os.remove(p)
        os.close(os.open(os.path.join(state, sid), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError:
        return None  # already reminded in this session, or no state dir
    where = "%s: %s" % hit
    if shutil.which("codex"):
        return ("Risky change (%s). Before calling it done, run a cross-model review: "
                "`codex review` or the `codex-reviewer` agent." % where)
    return ("Risky change (%s). Codex is not installed: before calling it done, run a second "
            "fresh-context review (the `reviewer` agent) focused on "
            "this area." % where)


def call_text(src, start):
    """Text of the call whose "(" is at src[start - 1], up to its closing paren."""
    depth, i = 1, start
    while i < len(src) and depth and i - start < 20000:
        depth += {"(": 1, ")": -1}.get(src[i], 0)
        i += 1
    return src[start:i]


def first_hint(path, hint):
    # once per file and hint a session: marker <session>.<hint>.<path hash> next to the reminder state
    sid = data.get("session_id") or "ppid-" + sys.argv[1]
    sid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(sid))[:120]
    cfg = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    state = os.path.join(cfg, "agent-harness", "risky-review")
    name ="%s.%s.%s" % (sid, hint, hashlib.sha1(path.encode()).hexdigest()[:16])
    try:
        os.makedirs(state, exist_ok=True)
        os.close(os.open(os.path.join(state, name), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError:
        return False
    return True


def py_hints():
    hits = []
    for path in dict.fromkeys(files):
        if "\n" in path or not path.endswith(".py") or not os.path.isfile(path):
            continue
        path = os.path.realpath(path)
        root = git_root(path)
        rel = os.path.relpath(path, os.path.realpath(root)) if root else "/".join(path.split("/")[-3:])
        if rel.startswith(".."):
            rel = "/".join(path.split("/")[-3:])
        if "tests" in rel.split("/")[:-1]:
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        if "/alembic/versions/" in path or "/migrations/" in path:
            data_op = "op.bulk_insert(" in src or any(
                DML.search(call_text(src, m.end())) for m in re.finditer(r"\bop\.execute\(", src))
            if SCHEMA_OP.search(src) and data_op and first_hint(path, "mig"):
                hits.append("%s: %s" % (rel, MIG_MSG))
        if "ExplicitBucketHistogramAggregation" not in src:
            for m in HIST.finditer(src):
                if not HIST_EXPLICIT.search(call_text(src, m.end())):
                    if first_hint(path, "hist"):
                        hits.append("%s: %s" % (rel, HIST_MSG))
                    break
    return hits


try:
    warnings = uv_check() if command is not None else collect()
except Exception:
    warnings = []
try:
    warnings += py_hints() if files else []
except Exception:
    pass
try:
    reminder = risk_reminder() if files else None
except Exception:
    reminder = None
if not warnings and not reminder:
    sys.exit(0)
extra = len(warnings) - MAX_HITS
warnings = warnings[:MAX_HITS] + (["... and %d more" % extra] if extra > 0 else [])
parts = []
if warnings:
    parts.append("Convention warnings (warn-only; fix these in the code you touched, leave unrelated "
                 "existing hits alone unless asked):\n" + "\n".join(warnings))
if reminder:
    parts.append(reminder)
text = "\n".join(parts)
print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))
' "$PPID"
exit 0
