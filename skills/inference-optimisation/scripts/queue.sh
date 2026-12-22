#!/usr/bin/env bash
# queue.sh - run one GPU job at a time: serialize commands with an exclusive flock.
#
# Usage: queue.sh [-l LOCKFILE] [-w SECONDS] -- CMD [ARGS...]
#   -l  lock file (default: $GPU_LOCK or /tmp/gpu-<hostname>.lock). Use one lock per GPU box.
#   -w  give up after SECONDS waiting (default: wait forever). Exit 75 on timeout.
# The command's exit code is passed through. Wait/start/end lines go to stderr.
set -euo pipefail

LOCK="${GPU_LOCK:-/tmp/gpu-$(hostname -s).lock}"
WAIT=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -l) LOCK="$2"; shift 2 ;;
    -w) WAIT="$2"; shift 2 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    --) shift; break ;;
    *) break ;;
  esac
done
[[ $# -gt 0 ]] || { echo "queue: no command (usage: queue.sh [-l LOCK] [-w SEC] -- CMD...)" >&2; exit 2; }
command -v flock >/dev/null || { echo "queue: flock not found (util-linux)" >&2; exit 2; }
[[ -z "$WAIT" || "$WAIT" =~ ^[0-9]+$ ]] || { echo "queue: -w needs whole seconds" >&2; exit 2; }

exec 9>>"$LOCK"
if ! flock -n 9; then
  echo "queue: $(date -u +%FT%TZ) waiting for $LOCK (held by another job)" >&2
  if [[ -n "$WAIT" ]]; then
    flock -w "$WAIT" 9 || { echo "queue: timed out after ${WAIT}s" >&2; exit 75; }
  else
    flock 9
  fi
fi
start=$(date +%s)
echo "queue: $(date -u +%FT%TZ) start: $*" >&2
set +e
"$@" 9>&-
rc=$?
set -e
echo "queue: $(date -u +%FT%TZ) end rc=$rc after $(( $(date +%s) - start ))s" >&2
exit "$rc"
