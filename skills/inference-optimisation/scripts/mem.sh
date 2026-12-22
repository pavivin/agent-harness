#!/usr/bin/env bash
# mem.sh - GPU memory snapshot.
#
# Local:  mem.sh                      (nvidia-smi on this machine)
# Remote: mem.sh --kubeconfig FILE --context CTX -n NAMESPACE POD [-c CONTAINER]
#         (kubectl exec into the pod; --kubeconfig and --context are required, never the current context)
# Options: --procs  also list compute processes and their memory
#          --json   one JSON line per GPU (ts, where, index, name, mem_used_mib, mem_total_mib, util_pct)
set -euo pipefail

KCFG=""; KCTX=""; NS=""; POD=""; CONTAINER=""; PROCS=0; JSON=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --kubeconfig) KCFG="$2"; shift 2 ;;
    --context) KCTX="$2"; shift 2 ;;
    -n|--namespace) NS="$2"; shift 2 ;;
    -c|--container) CONTAINER="$2"; shift 2 ;;
    --procs) PROCS=1; shift ;;
    --json) JSON=1; shift ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "mem: unknown option $1" >&2; exit 2 ;;
    *) POD="$1"; shift ;;
  esac
done

QUERY="index,name,memory.used,memory.total,utilization.gpu"
if [[ -n "$POD" ]]; then
  [[ -n "$KCFG" && -n "$KCTX" && -n "$NS" ]] || { echo "mem: remote needs --kubeconfig, --context and -n with POD" >&2; exit 2; }
  KARGS=(--kubeconfig "$KCFG" --context "$KCTX" -n "$NS" exec "$POD")
  [[ -n "$CONTAINER" ]] && KARGS+=(-c "$CONTAINER")
  run() { kubectl "${KARGS[@]}" -- nvidia-smi "$@"; }
  WHERE="$KCTX/$NS/$POD"
else
  [[ -z "$KCFG$KCTX$NS$CONTAINER" ]] || { echo "mem: kube options need a POD" >&2; exit 2; }
  command -v nvidia-smi >/dev/null || { echo "mem: nvidia-smi not found locally" >&2; exit 2; }
  run() { nvidia-smi "$@"; }
  WHERE="$(hostname -s)"
fi

TS="$(date -u +%FT%TZ)"
CSV="$(run --query-gpu="$QUERY" --format=csv,noheader,nounits)"
if [[ $JSON -eq 1 ]]; then
  while IFS=',' read -r idx name used total util; do
    printf '{"ts":"%s","where":"%s","index":%s,"name":"%s","mem_used_mib":%s,"mem_total_mib":%s,"util_pct":%s}\n' \
      "$TS" "$WHERE" "${idx// /}" "$(echo "$name" | sed 's/^ *//;s/"/\\"/g')" "${used// /}" "${total// /}" "${util// /}"
  done <<<"$CSV"
else
  echo "# $TS $WHERE"
  printf '%-4s %-28s %10s %10s %6s\n' GPU NAME USED_MiB TOTAL_MiB UTIL%
  while IFS=',' read -r idx name used total util; do
    printf '%-4s %-28s %10s %10s %6s\n' "${idx// /}" "$(echo "$name" | sed 's/^ *//')" "${used// /}" "${total// /}" "${util// /}"
  done <<<"$CSV"
fi
if [[ $PROCS -eq 1 ]]; then
  echo "# compute processes (pid, process, used MiB)"
  run --query-compute-apps=pid,process_name,used_memory --format=csv,noheader,nounits || true
fi
