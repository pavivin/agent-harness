#!/usr/bin/env python3
"""Push a skill (a .zip or a folder) to your team's skills repository on a new branch, for review.

Usage: skill_publish.py new [options]              add a new skill
       skill_publish.py update [SKILL] [options]   replace an existing skill
       skill_publish.py diff [SKILL] [options]     show what an update would change; changes nothing
       skill_publish.py list [options]             list the skills you can update

Where the skill comes from (pick one; default: the newest .zip in ~/Downloads):
  --zip FILE            a skill .zip downloaded from claude.ai
  --dir FOLDER          a folder with SKILL.md
  --from-synced NAME    the copy Claude Code keeps under ~/.claude/skills/synced/

Options:
  --repo PATH     your clone of the skills repository (or env SKILLS_REPO; required)
  --dest FOLDER   folder in the repository that holds skill folders. new: where to add
                  (or env SKILLS_DIR; default "skills"). update and diff: pick one of
                  several skills with the same name
  --base BRANCH   branch to start from (default: origin's default branch, else main)
  --yes           do not ask before pushing
  --verbose       show git output
  -h, --help      show this help

Work happens in a temporary git worktree, so your own checkout is not changed. If the skill is
inside a Claude Code plugin that has a version, the patch number is raised.
"""
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path, PurePosixPath

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
JUNK = {".DS_Store", "__MACOSX", ".git", "Thumbs.db", "__pycache__"}
VERSION_RE = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')
AUTH_RE = re.compile(r"authentication failed|could not read username|permission denied|publickey|access denied"
                     r"|not authorized|returned error: 40[13]|HTTP Basic", re.IGNORECASE)
AUTH_HINT = "the git server did not accept your login. Check your git credentials for origin, then try again."
MARKETPLACE = ".claude-plugin/marketplace.json"


class Fail(Exception):
    pass


class Usage(Exception):
    pass


def frontmatter_name(path):
    text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    m = re.match(r"---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(\r?\n|$)", text, re.DOTALL)
    if not m:
        raise Fail("SKILL.md has no frontmatter (a --- block at the top with name and description).")
    block = m.group(1)
    name = re.search(r"^name:[ \t]*(.*?)[ \t]*$", block, re.MULTILINE)
    if not name or not re.search(r"^description:", block, re.MULTILINE):
        raise Fail("SKILL.md needs both name: and description: at the top.")
    name = name.group(1).strip("'\"")
    if not NAME_RE.match(name):
        raise Fail(f"Skill name '{name}' must use only lowercase letters, digits and dashes.")
    return name


def check_file_name(label, rel):
    if any(part.startswith(".") for part in PurePosixPath(rel).parts):
        raise Fail(f"{label} has a hidden file inside ({rel}). Remove it: hidden files such as .env may hold secrets.")
    if rel.lower().endswith(".zip"):
        raise Fail(f"{label} has a zip file inside ({rel}). Unpack it; the repository keeps plain files only.")


def extract_zip(src, dest):
    try:
        z = zipfile.ZipFile(src)
    except (OSError, ValueError, NotImplementedError, zipfile.BadZipFile):
        raise Fail(f"{src.name} is not a valid zip file. Download the skill again.")
    with z:
        for info in z.infolist():
            raw = info.filename
            name = raw.replace("\\", "/")
            parts = PurePosixPath(name).parts
            if name.startswith("/") or ".." in parts or any(":" in p for p in parts):
                raise Fail(f"{src.name} has an unsafe path inside ({raw}). Nothing was published.")
            if stat.S_ISLNK(info.external_attr >> 16):
                raise Fail(f"{src.name} has a link inside ({raw}). Nothing was published.")
            if not parts or JUNK.intersection(parts):
                continue
            check_file_name(src.name, name.rstrip("/"))
            if name.endswith("/"):
                continue
            out = dest.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            if info.flag_bits & 0x1:
                raise Fail(f"{src.name} is password-protected. Zip it again without a password.")
            try:
                data = z.read(info)
            except NotImplementedError:
                raise Fail(f"{src.name} uses a compression method that is not supported ({raw}). Zip it again "
                           "with standard compression.")
            except Exception:  # bad CRC or header, or a decompressor error
                raise Fail(f"{src.name} is damaged ({raw} cannot be read). Download the skill again.")
            out.write_bytes(data)
            if (info.external_attr >> 16) & 0o111:
                out.chmod(0o755)


def skill_root(label, tree):
    if (tree / "SKILL.md").is_file():
        return tree
    top = [p for p in tree.iterdir() if p.name not in JUNK]
    for p in top:
        check_file_name(label, p.name)
    if len(top) == 1 and top[0].is_dir() and not top[0].is_symlink() and (top[0] / "SKILL.md").is_file():
        return top[0]
    raise Fail(f"{label} must have SKILL.md at the top or inside exactly one folder.")


def copy_plain(label, root, dest):
    dest.mkdir(parents=True)
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in JUNK)
        for n in dirs + sorted(files):
            p = Path(d, n)
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                raise Fail(f"{label} has a link inside ({rel}). Nothing was published.")
            if n in JUNK:
                continue
            check_file_name(label, rel)
            if p.is_dir():
                (dest / rel).mkdir()
            elif p.is_file():
                shutil.copy2(p, dest / rel)
            else:
                raise Fail(f"{label} has a special file inside ({rel}). Nothing was published.")


def unpack(src, dest):
    """Check a skill .zip or folder, copy its plain files into dest, return the skill name."""
    if src.is_symlink() and src.is_dir():
        raise Fail(f"{src} is a link, not a folder.")
    if src.is_dir():
        copy_plain(src.name, skill_root(src.name, src), dest)
    else:
        with tempfile.TemporaryDirectory() as t:
            extract_zip(src, Path(t))
            copy_plain(src.name, skill_root(src.name, Path(t)), dest)
    return frontmatter_name(dest / "SKILL.md")


def newest_zip(d):
    zips = [p for p in d.glob("*") if p.is_file() and p.suffix.lower() == ".zip"] if d.is_dir() else []
    if not zips:
        raise Fail(f"No .zip file in {d}. Download the skill from claude.ai first, or pass the file.")
    return max(zips, key=lambda p: p.stat().st_mtime)


def synced_copy(name):
    if not NAME_RE.match(name):
        raise Fail(f"'{name}' is not a skill name.")
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills" / "synced"
    found = [d for d in [base / name, *sorted(base.glob(f"*/{name}"))] if (d / "SKILL.md").is_file()]
    if not found:
        raise Fail(f"no synced copy of '{name}' under {base}. Turn the skill on in claude.ai, open Claude Code "
                   "once, or download the .zip instead.")
    if len(found) > 1:
        raise Fail(f"'{name}' is synced more than once: {', '.join(map(str, found))}. Use --dir with one of them.")
    return found[0]


def redact(text):
    return re.sub(r"//[^@/\s]*@", "//", text)


class Git:
    def __init__(self, verbose):
        self.verbose = verbose
        self.out = ""

    def __call__(self, where, *args):
        p = subprocess.run(["git", "-C", str(where), *args], capture_output=True, encoding="utf-8",
                           errors="replace")
        self.out = redact((p.stdout + p.stderr).strip())
        if self.verbose and self.out:
            print(self.out, file=sys.stderr)
        return p.returncode == 0

    def read(self, where, *args):
        p = subprocess.run(["git", "-C", str(where), *args], capture_output=True, encoding="utf-8",
                           errors="replace")
        if p.returncode:
            raise Fail(f"git {args[0]} failed: {redact(p.stderr.strip())}")
        return p.stdout


def inside(root, rel):
    """root/rel, refused if it leaves root (by '..', an absolute path or a link) or touches .git."""
    parts = PurePosixPath(rel).parts
    path = root.joinpath(*parts)
    real, top = os.path.realpath(path), os.path.realpath(root)
    if (not parts or PurePosixPath(rel).is_absolute() or ".." in parts or ".git" in parts
            or real != os.path.join(top, *parts)):
        raise Fail(f"'{rel}' is not a plain folder inside the repository.")
    return path


def parse_json(text, label):
    try:
        return json.loads(text.lstrip("\ufeff"))
    except ValueError:
        raise Fail(f"{label} is not valid JSON.")


def semver(obj):
    v = obj.get("version") if isinstance(obj, dict) else None
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", v) if isinstance(v, str) else None
    return tuple(map(int, m.groups())) if m else None


def set_version(text, label, find, new):
    """Change only the version of the object find(parsed JSON) returns; all other text stays as it is."""
    for m in VERSION_RE.finditer(text):
        edited = text[:m.start()] + m.group(1) + new + m.group(5) + text[m.end():]
        if find(parse_json(edited, label)).get("version") == new:
            return edited
    raise Fail(f"could not update the version of this plugin in {label}. Raise it by hand.")


def bump(wt, dest):
    """Raise the patch version of the closest plugin that holds dest. Returns (files changed, note)."""
    for folder in list(PurePosixPath(dest).parents):
        manifests = sorted(wt.joinpath(folder).glob(".*-plugin/plugin.json"))
        if manifests:
            break
    else:
        return [], ""
    rel = "" if folder == PurePosixPath(".") else folder.as_posix()
    targets = []  # (file, its name in the repository, text, function that picks the object with the version)
    for f in manifests:
        label = f.relative_to(wt).as_posix()
        targets.append((inside(wt, label), label, lambda data: data))
    market = inside(wt, MARKETPLACE)
    if market.is_file():
        text = market.read_bytes().decode("utf-8")
        data = parse_json(text, MARKETPLACE)
        listed = data.get("plugins") if isinstance(data, dict) else None
        for i, p in enumerate(listed if isinstance(listed, list) else []):
            source = p.get("source") if isinstance(p, dict) else None
            if isinstance(source, str) and source.removeprefix("./").rstrip("/") in ({rel} if rel else {"", "."}):
                targets.append((market, MARKETPLACE, lambda data, i=i: data["plugins"][i]))
                break
    found = []
    for f, label, find in targets:
        text = f.read_bytes().decode("utf-8")  # bytes keep the line endings
        version = semver(find(parse_json(text, label)))
        if version:
            found.append((version, f, label, text, find))
    if not found:
        return [], ""
    major, minor, patch = max(x[0] for x in found)
    new = f"{major}.{minor}.{patch + 1}"
    for _, f, label, text, find in found:
        f.write_bytes(set_version(text, label, find, new).encode("utf-8"))
    return [x[2] for x in found], new


def parse(argv):
    o = {"mode": "", "skill": "", "repo": "", "dest": "", "base": "", "src": "", "kind": "",
         "yes": False, "verbose": False}
    args = list(argv)
    if args[:1] and args[0] in ("-h", "--help"):
        o["mode"] = "help"
        return o
    if not args or args[0] not in ("new", "update", "diff", "list"):
        raise Usage
    o["mode"] = args.pop(0)
    while args:
        a = args.pop(0)
        if a in ("-h", "--help"):
            o["mode"] = "help"
        elif a in ("--yes", "--verbose"):
            o[a[2:]] = True
        elif a in ("--zip", "--dir", "--from-synced", "--repo", "--dest", "--base"):
            if not args or not args[0]:
                raise Usage
            value = args.pop(0)
            if a in ("--repo", "--dest", "--base"):
                o[a[2:]] = value
            else:
                o["src"], o["kind"] = value, a[2:]
        elif a.startswith("-") or o["skill"] or o["mode"] not in ("update", "diff"):
            raise Usage
        else:
            o["skill"] = a
    return o


def ask(prompt):
    print(prompt, end="", file=sys.stderr, flush=True)
    return sys.stdin.readline().strip()


def run(o, git, work):
    repo = o["repo"] or os.environ.get("SKILLS_REPO", "")
    if not repo:
        raise Fail("no skills repository set. Pass --repo PATH or set SKILLS_REPO to your clone.")
    repo = Path(repo).expanduser()
    if not repo.is_dir() or not git(repo, "rev-parse", "--show-toplevel"):
        raise Fail(f"{repo} is not a git clone.")
    repo = Path(git.read(repo, "rev-parse", "--show-toplevel").strip())

    base = o["base"]
    if not base:
        head = git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
        base = git.out.removeprefix("origin/") if head else "main"
    if base.startswith("-") or not git(repo, "check-ref-format", "--branch", base):
        raise Fail(f"'{base}' is not a branch name.")
    if not git(repo, "fetch", "--quiet", "origin", f"refs/heads/{base}"):
        raise Fail(AUTH_HINT if AUTH_RE.search(git.out)
                   else f"could not fetch '{base}' from origin. Check the branch name and your connection.")
    wt = work / "repo"
    try:
        if not git(repo, "worktree", "add", "--quiet", "--detach", str(wt), "FETCH_HEAD"):
            raise Fail("could not prepare a working copy (git worktree add failed). Run with --verbose.")
        publish(o, git, work, wt, base)
    finally:
        # wt is always under work, so this cannot remove a worktree of the user.
        # "remove" also drops the record when the folder is already gone. No "prune": it would drop
        # the records of the user's worktrees whose folders are missing for a while.
        git(repo, "worktree", "remove", "--force", str(wt))
        shutil.rmtree(work, ignore_errors=True)


def publish(o, git, work, wt, base):
    mode, skill = o["mode"], o["skill"]
    tty = sys.stdin.isatty()
    tracked = git.read(wt, "ls-files", "-z").split("\0")
    skills = sorted(str(PurePosixPath(f).parent) for f in tracked
                    if PurePosixPath(f).name == "SKILL.md" and len(PurePosixPath(f).parts) > 1)
    if mode == "list":
        for s in skills:
            print(s)
        return

    dest = ""
    if mode in ("update", "diff"):
        if not skill:
            if not tty:
                raise Fail("say which skill to update. Run 'skill_publish.py list' to see them.")
            print("Which skill do you want to update?", file=sys.stderr)
            for i, s in enumerate(skills, 1):
                print(f"  {i}. {s}", file=sys.stderr)
            reply = ask("Number: ")
            if not reply.isdigit() or not 1 <= int(reply) <= len(skills):
                raise Fail("no valid number chosen.")
            dest = skills[int(reply) - 1]
            skill = PurePosixPath(dest).name
        else:
            matches = [s for s in skills if PurePosixPath(s).name == skill
                       and (not o["dest"] or str(PurePosixPath(s).parent) == o["dest"].rstrip("/"))]
            if not matches:
                raise Fail(f"there is no skill '{skill}'. To add it, run 'skill_publish.py new'.")
            if len(matches) > 1:
                raise Fail(f"'{skill}' is in several folders ({', '.join(matches)}). Add --dest FOLDER.")
            dest = matches[0]

    kind, src = o["kind"], o["src"]
    if not kind:
        src, kind = newest_zip(Path.home() / "Downloads"), "zip"
    elif kind == "from-synced":
        src, kind = synced_copy(src), "dir"
    src = Path(src).expanduser()
    if not src.exists():
        raise Fail(f"{src} does not exist.")
    if kind == "dir" and not src.is_dir():
        raise Fail(f"{src} is not a folder.")
    if kind == "zip" and src.is_dir():
        raise Fail(f"{src} is a folder. Use --dir.")

    stage = work / "stage"
    name = unpack(src, stage)
    if mode == "new":
        for s in skills:
            if PurePosixPath(s).name == name:
                raise Fail(f"a skill named '{name}' already exists ({s}). To change it, run "
                           f"'skill_publish.py update {name}'.")
        dest = str(PurePosixPath(o["dest"] or os.environ.get("SKILLS_DIR") or "skills", name))
    elif name != skill:
        raise Fail(f"this file is the skill '{name}', not '{skill}'. Pick the matching file or skill.")

    target = inside(wt, dest)
    if mode == "new" and target.exists():
        raise Fail(f"{dest} already exists in the repository.")
    if target.exists():
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(stage, target)
    ignored = git.read(wt, "ls-files", "--others", "--ignored", "--exclude-standard", "--", dest).split()
    if ignored:
        raise Fail(f"git ignores some of the skill's files ({', '.join(ignored)}). Rename them or fix .gitignore.")
    if not git(wt, "add", "-A", "--", dest):
        raise Fail("git add failed. Run with --verbose.")
    diff = git.read(wt, "diff", "--cached", "--no-color", "--no-ext-diff", "--", dest)
    no_changes = f"No changes: {name} is already the same in {base}."
    if mode == "diff":
        print(diff if diff else no_changes, end="" if diff else "\n")
        return

    if not diff:
        print(no_changes)
        return

    print(f"Skill:  {name} ({'new' if mode == 'new' else 'update'}, {dest})")
    print(f"From:   {src}")
    print(f"Onto:   a new branch from {base}", flush=True)
    if not o["yes"]:
        if not tty:
            raise Fail("add --yes to publish without a question.")
        if not ask("Publish it for review? [y/N] ").lower().startswith("y"):
            raise Fail("cancelled.")
    manifests, version = bump(wt, dest)
    status = git.read(wt, "status", "--porcelain", "-z", "--untracked-files=all", "--no-renames")
    for path in (e[3:] for e in status.split("\0") if e):
        if path.lower().endswith(".zip"):
            raise Fail(f"a zip file would be committed ({path}).")
        if not path.startswith(dest + "/") and path not in manifests:
            raise Fail(f"unexpected change outside the skill ({path}).")

    verb = "add" if mode == "new" else "update"
    branch = f"skill-publish/{name}-{time.strftime('%Y%m%d-%H%M%S')}"
    title = f"Publish skill {name}" + (f" ({version})" if version else "")
    if not git(wt, "add", "-A", "--", dest, *manifests):
        raise Fail("git add failed. Run with --verbose.")
    message = ["-m", f"skill({name}): {verb}"] + (["-m", f"Plugin version: {version}"] if version else [])
    if not git(wt, "commit", "--quiet", *message):
        if re.search(r"tell me who you are|user\.email|user\.name", git.out, re.IGNORECASE):
            raise Fail("git does not know your name. Set git config user.name and user.email.")
        raise Fail("git commit failed. Run with --verbose.")

    ref = f"HEAD:refs/heads/{branch}"
    options = ["merge_request.create", f"merge_request.target={base}", f"merge_request.title={title}",
               "merge_request.remove_source_branch"]
    pushed = git(wt, "push", *[x for opt in options for x in ("-o", opt)], "origin", ref)
    if not pushed and "does not support push options" in git.out:
        pushed = git(wt, "push", "origin", ref)
    if not pushed:
        if AUTH_RE.search(git.out):
            raise Fail(AUTH_HINT)
        if re.search(r"rejected|non-fast-forward|already exists|fetch first", git.out, re.IGNORECASE):
            raise Fail("the server refused the branch. Run with --verbose to see why.")
        raise Fail("the push failed. Check your connection and run the command again (--verbose shows details).")

    mr = re.search(r"https?://\S+/-/merge_requests/\d+", git.out)
    new_pr = re.search(r"https?://\S+/pull/new/\S+", git.out)
    if mr:
        print(f"Pushed {name}: review request {mr.group(0)}")
    elif new_pr:
        print(f"Pushed {name} on branch {branch}. Open a pull request: {new_pr.group(0)}")
    else:
        print(f"Pushed {name} on branch {branch}. No request link came back: open a merge or pull request "
              f"from that branch to {base}.")


def main(argv):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    try:
        o = parse(argv)
    except Usage:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if o["mode"] == "help":
        print(__doc__.strip())
        return 0
    if not shutil.which("git"):
        print("Not published: git is not installed.", file=sys.stderr)
        return 1
    work = Path(tempfile.mkdtemp()).resolve()
    try:
        run(o, Git(o["verbose"]), work)
    except Fail as e:
        print(f"Not published: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Not published: {e.strerror or e}: {e.filename or ''}".rstrip(": "), file=sys.stderr)
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
