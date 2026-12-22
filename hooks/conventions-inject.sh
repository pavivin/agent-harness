#!/usr/bin/env bash
# conventions-inject: SessionStart hook (startup, resume, compact, clear, fork). Adds your conventions file
# RULES.md to the session context, plus RULES-<stack>.md for each stack in stacks.conf whose marker
# file is in the session's directory (input JSON `cwd`, else $PWD) or its git root.
# Files and format: conventions.sample/README.md. Claude Code gets hookSpecificOutput JSON.
# Without python3 it prints the files as plain text, which Claude Code also adds as context.
# With python3 it also loads the repo's overrides (repo_conventions.py: .claude/conventions.json
# on origin's default branch): lines of disabled rules are dropped (ids and exact texts in
# overridable.json) and a "Repo overrides (<source>)" block is appended with the repo-added rules
# and config errors. Without python3 there are no repo overrides.
# Warns on stderr above 10,000 characters, where Claude Code stops adding the text in full.
# Silent exit 0 when CONVENTIONS_HOOKS=off; a missing CONVENTIONS_DIR or CONVENTIONS_FILE is
# reported on stderr. The last line is a marker: `conventions: <first 8 hex of sha256 of the
# injected files> stacks=<all,<stack>|file> repo=<first 8 hex of sha256 of the overrides|none>`.
# Usage: conventions-inject.sh < hook-input.json   (CONVENTIONS_FILE: one file, no stacks)

if [[ ${1:-} == -h || ${1:-} == --help ]]; then
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

[[ ${CONVENTIONS_HOOKS:-} == off ]] && exit 0
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# Same order as repo_conventions.conventions_dir().
user=${XDG_CONFIG_HOME:-$HOME/.config}/agent-harness/conventions
if [[ -n ${CONVENTIONS_DIR:-} ]]; then conv=$CONVENTIONS_DIR
elif [[ -f $user/RULES.md ]]; then conv=$user
else conv=$here/conventions.sample
fi
files=()
dir=
if [[ -n ${CONVENTIONS_FILE:-} ]]; then
  if [[ -s $CONVENTIONS_FILE ]]; then
    files=("$CONVENTIONS_FILE")
  else
    echo "conventions-inject: CONVENTIONS_FILE=$CONVENTIONS_FILE is missing or empty" >&2
  fi
else
  if [[ -s $conv/RULES.md ]]; then
    files=("$conv/RULES.md")
  else
    echo "conventions-inject: no RULES.md in $conv" >&2
  fi
  input=
  [[ -t 0 ]] || IFS= read -r -d '' -t 1 input
  if [[ -z $input ]]; then
    :
  elif command -v python3 >/dev/null 2>&1; then
    dir=$(python3 -I -c '
import json, sys
c = json.load(sys.stdin).get("cwd")
if isinstance(c, str):
    print(c)
' <<<"$input" 2>/dev/null)
    dir=${dir%$'\r'} # Windows Python prints CRLF
  elif [[ $input =~ \"cwd\"[[:space:]]*:[[:space:]]*\"([^\"]*)\" ]]; then
    dir=${BASH_REMATCH[1]}
  fi
  [[ -n $dir && -d $dir ]] || dir=$PWD
  dirs=("$dir")
  top=$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null) && [[ $top != "$dir" ]] && dirs+=("$top")
  stacks_conf=$conv/stacks.conf
  [[ -f $stacks_conf ]] || stacks_conf=$here/conventions.sample/stacks.conf
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    [[ $line =~ ^([A-Za-z0-9_-]+):(.*)$ ]] || continue
    stack=${BASH_REMATCH[1]}
    read -r -a markers <<<"${BASH_REMATCH[2]}"
    found=0
    for d in "${dirs[@]}"; do
      for m in "${markers[@]}"; do
        [[ -f $d/$m ]] && found=1
      done
    done
    [[ $found == 1 && -s $conv/RULES-$stack.md ]] && files+=("$conv/RULES-$stack.md")
  done 2>/dev/null <"$stacks_conf"
fi
[[ ${#files[@]} -gt 0 ]] || exit 0

# Repo overrides: "<repo marker>\t<json: drop, block>"; empty when unavailable or no python3.
ov="" repo=none
if [[ -n ${dir:-} ]] && command -v python3 >/dev/null 2>&1; then
  tmo=()
  command -v timeout >/dev/null 2>&1 && tmo=(timeout 4)
  ov=$("${tmo[@]}" python3 -I -c '
import hashlib, json, os, sys
sys.path.insert(0, sys.argv[1])
import repo_conventions as rc
cfg = rc.load(sys.argv[2], sys.argv[3])
block = rc.render_block(cfg)
src = cfg["source"]
dis = cfg["rules"]["disable"]
drop = []
if dis:
    try:
        m = json.load(open(os.path.join(sys.argv[3], "overridable.json"), encoding="utf-8"))
        drop = [m[i] for i in dis if isinstance(m, dict) and i in m]
    except (OSError, ValueError):
        pass
repo = "none"
if src != "defaults":
    repo = hashlib.sha256(json.dumps(cfg["rules"], sort_keys=True).encode()).hexdigest()[:8]
print(repo + chr(9) + json.dumps({"drop": drop, "block": block}))
' "$here" "$dir" "$conv" 2>/dev/null) || ov=
  if [[ $ov == *$'\t'* ]]; then repo=${ov%%$'\t'*} ov=${ov#*$'\t'}; else ov=; fi
fi

# Marker: which rules version and stacks a session got.
stacks=
for f in "${files[@]}"; do
  case ${f##*/} in
    RULES.md) s=all ;;
    RULES-*.md) s=${f##*/RULES-} s=${s%.md} ;;
    *) s='file' ;;
  esac
  [[ -n ${CONVENTIONS_FILE:-} ]] && s='file'
  stacks+=${stacks:+,}$s
done
if command -v sha256sum >/dev/null 2>&1; then
  sum=$(cat "${files[@]}" | sha256sum)
elif command -v shasum >/dev/null 2>&1; then
  sum=$(cat "${files[@]}" | shasum -a 256)
elif command -v python3 >/dev/null 2>&1; then
  sum=$(cat "${files[@]}" | python3 -I -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')
fi
marker="conventions: ${sum:0:8} stacks=$stacks repo=$repo"

if ! command -v python3 >/dev/null 2>&1; then
  for i in "${!files[@]}"; do
    [[ $i -gt 0 ]] && echo
    cat "${files[$i]}"
  done
  echo "$marker"
  size=$(cat "${files[@]}" | wc -m)
  [[ $size -le 10000 ]] || echo "conventions-inject: ${size// /} characters, over Claude Code's 10000 limit" >&2
  exit 0
fi
python3 -I -c '
import json, re, sys
ov = json.loads(sys.argv[2]) if sys.argv[2] else {}
drop = set(ov.get("drop") or [])
def read(f):
    t = open(f, encoding="utf-8", errors="replace").read()
    if drop:
        t = "".join(l for l in t.splitlines(True) if re.sub(r"^\d+\.\s+", "", l.rstrip("\r\n")) not in drop)
    return t
text = "\n".join(read(f) for f in sys.argv[3:])
text = text + ("" if text.endswith("\n") else "\n")
if ov.get("block"):
    text += "\n" + ov["block"] + "\n"
text += sys.argv[1]
if len(text) > 10000:
    print("conventions-inject: %d characters, over Claude Code\x27s 10000 limit, so the session gets only a "
          "preview; shorten the rules files" % len(text), file=sys.stderr)
print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
' "$marker" "$ov" "${files[@]}"
exit 0
