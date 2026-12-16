#!/usr/bin/env bash
# Run Forge's model servers as local processes, with the exact vLLM args production renders
# from catalogue.yaml, on 127.0.0.1 and port + 10000. For smoke tests and benchmarks before k3s.
#
#   deploy/cortex/run-local.sh start [server ...]   # default: every server except candidates
#   deploy/cortex/run-local.sh stop [server ...]     # default: all; waits until each has exited
#   deploy/cortex/run-local.sh status
#   eval "$(deploy/cortex/run-local.sh env)"         # export UTINIX_CORTEX_URL_* for the client
#   make forge-up / make forge-down / make forge-smoke
#
# Needs: a vLLM venv (VLLM_VENV, default ~/llm-prod/serving/.venv) and the pinned weights in
# HF_HOME. Never runs on a box that would drop below the memory floor: it checks first.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
CATALOGUE="$ROOT/deploy/cortex/catalogue.yaml"
VLLM_VENV="${VLLM_VENV:-$HOME/llm-prod/serving/.venv}"
# Pid and log files. Never a shared /tmp path: another user could plant a pid file.
STATE="${XDG_RUNTIME_DIR:-$HOME/.local/state}/utinix-forge"
OFFSET=10000
FLOOR_GIB=30
READY_TIMEOUT_S=1200   # weights load + CUDA graphs; MTP or a cold page cache can take minutes
STOP_TIMEOUT_S=120     # vLLM drains in-flight requests for --shutdown-timeout (60 s) first

render() { uv --directory "$ROOT/backend" run --quiet python -m utinix.cortex.manifests "$CATALOGUE" "$@"; }
servers() { uv --directory "$ROOT/backend" run --quiet python -c \
  "import sys;from utinix.cortex.catalogue import load_catalogue as l;c=l(sys.argv[1]);[print(n,s.port,s.memory_limit_gib,int(s.candidate)) for n,s in c.servers.items()]" "$CATALOGUE"; }

avail_gib() { awk '/MemAvailable/ {printf "%d", $2/1048576}' /proc/meminfo; }

# The pid in a pid file is ours only if that process is still a vLLM server; pids are reused.
running() {
  local f="$STATE/$1.pid" pid
  [[ -f "$f" ]] || return 1
  pid="$(cat "$f")"
  # grep reads the file itself: a `tr | grep -q` pipe fails under pipefail when grep exits early.
  [[ "$pid" =~ ^[0-9]+$ ]] && grep -qa 'vllm' "/proc/$pid/cmdline" 2>/dev/null
}

# Wait until a server answers /health; fail if it dies or overstays READY_TIMEOUT_S.
wait_healthy() {
  local name="$1" url="http://127.0.0.1:$2/health" deadline=$((SECONDS + READY_TIMEOUT_S))
  until curl -sf -m 5 "$url" >/dev/null; do
    if ! running "$name"; then
      echo "$name exited; last log lines:" >&2; tail -20 "$STATE/$name.log" >&2; exit 1
    fi
    if ((SECONDS > deadline)); then
      echo "$name not healthy after ${READY_TIMEOUT_S}s; stopping it" >&2
      stop_one "$name"; exit 1
    fi
    sleep 5
  done
  echo "$name ready"
}

env_name() { local n="${1^^}"; echo "${n//-/_}"; }

start() {
  mkdir -p "$STATE" && chmod 700 "$STATE"
  local want=("$@") name port limit candidate list
  list="$(servers)"   # fails loudly on a bad catalogue (a <(...) substitution would hide it)
  while read -r name port limit candidate; do
    if ((${#want[@]})) && [[ ! " ${want[*]} " =~ " $name " ]]; then continue; fi
    # Candidates (evaluation only) start only when named: run-local.sh start gemma-e2b
    if ((! ${#want[@]})) && [[ "$candidate" == 1 ]]; then continue; fi
    if running "$name"; then
      # Still wait: loading the next server while this one profiles memory would race.
      echo "$name already running"; wait_healthy "$name" "$((port + OFFSET))"; continue
    fi
    local need=$(( ${limit%.*} + 1 + FLOOR_GIB ))
    if (( $(avail_gib) < need )); then
      echo "refusing to start $name: $(avail_gib) GiB available, needs ${limit} + floor ${FLOOR_GIB}" >&2
      exit 1
    fi
    local args; args="$(render --args "$name")"
    echo "starting $name on 127.0.0.1:$((port + OFFSET))"
    # shellcheck disable=SC2086 # args is a shlex-quoted line from the renderer
    eval "set -- $args"
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 VLLM_NO_USAGE_STATS=1 DO_NOT_TRACK=1 \
    VLLM_USE_FLASHINFER_SAMPLER=0 \
      setsid nohup "$VLLM_VENV/bin/vllm" "$@" --host 127.0.0.1 --port "$((port + OFFSET))" \
      >"$STATE/$name.log" 2>&1 &
    local child=$!
    echo "$child" >"$STATE/$name.pid"
    # Until setsid/nohup exec vLLM, the child's command line is still this script's, so
    # `running` would wrongly report an exit. Wait for the exec (or for the child to die).
    for _ in $(seq 1 20); do
      running "$name" && break
      kill -0 "$child" 2>/dev/null || break
      sleep 0.5
    done
    # Start one at a time: vLLM profiles free memory at load, and two loads at once race.
    wait_healthy "$name" "$((port + OFFSET))"
  done <<<"$list"
}

# SIGTERM the server's process group (vLLM's engine runs in a child), wait for it to exit so its
# memory is really free, and SIGKILL the group only if it overstays STOP_TIMEOUT_S.
stop_one() {
  local name="$1" pid
  if ! running "$name"; then rm -f "$STATE/$name.pid"; return 0; fi
  pid="$(cat "$STATE/$name.pid")"
  kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid"
  local deadline=$((SECONDS + STOP_TIMEOUT_S))
  while kill -0 "$pid" 2>/dev/null && ((SECONDS < deadline)); do sleep 1; done
  if kill -0 "$pid" 2>/dev/null; then
    echo "$name did not exit in ${STOP_TIMEOUT_S}s; killing it" >&2
    kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid"
  fi
  rm -f "$STATE/$name.pid"
  echo "stopped $name"
}

stop() {
  local f name
  if (($#)); then
    for name in "$@"; do stop_one "$name"; done
    return
  fi
  for f in "$STATE"/*.pid; do
    [[ -e "$f" ]] || continue
    stop_one "$(basename "$f" .pid)"
  done
}

status() {
  local name port limit candidate list
  list="$(servers)"
  while read -r name port limit candidate; do
    if running "$name"; then
      local h; h="$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$((port + OFFSET))/health" || true)"
      echo "$name  pid $(cat "$STATE/$name.pid")  127.0.0.1:$((port + OFFSET))  health ${h:-none}"
    else
      echo "$name  stopped"
    fi
  done <<<"$list"
  echo "memory available: $(avail_gib) GiB (floor ${FLOOR_GIB})"
}

env_lines() {
  local name port limit candidate list
  list="$(servers)"
  while read -r name port limit candidate; do
    echo "export UTINIX_CORTEX_URL_$(env_name "$name")=http://127.0.0.1:$((port + OFFSET))"
  done <<<"$list"
}

case "${1:-}" in
  start) shift; start "$@" ;;
  stop) shift; stop "$@" ;;
  status) status ;;
  env) env_lines ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
