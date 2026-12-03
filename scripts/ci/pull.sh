#!/bin/bash
# 바깥 레지스트리에서 이미지를 받는 한 자리(#1615) — `scripts/ci/pull.sh <이미지>...`. 이미 있는 이미지는 받지 않고, 없는 것은 함께 받는다.
#
# 한 번 받기는 CODEMIT_PULL_LIMIT 초(기본 60)에서 끊고 한 번만 다시 한다. 그래도 안 되면 1 — 멈춤이 잡 한도까지 가지 않고
# 이 줄에서 드러난다. `timeout` 이 없는 곳(macOS)에서는 한도 없이 받는다.
set -uo pipefail
limit="${CODEMIT_PULL_LIMIT:-60}"

bounded() {
  if command -v timeout >/dev/null 2>&1; then timeout "$limit" "$@"; else "$@"; fi
}

one() {
  docker image inspect "$1" >/dev/null 2>&1 && return 0
  bounded docker pull -q "$1" >/dev/null && return 0
  echo "::warning::$1 을 받지 못했다(한도 ${limit}초) — 한 번 더"
  bounded docker pull -q "$1" >/dev/null && return 0
  echo "::error::$1 을 두 번 다 받지 못했다(한 번에 ${limit}초 한도) — 바깥 레지스트리"
  return 1
}

[ $# -gt 0 ] || { echo "사용: pull.sh <이미지>..." >&2; exit 2; }
pids=()
for image in "$@"; do
  one "$image" &
  pids+=($!)
done
rc=0
for pid in "${pids[@]}"; do wait "$pid" || rc=1; done
exit "$rc"
