#!/bin/bash
# 로컬 시험의 입구 (2026-10-02). 전체 시험은 여기서 돌리지 않는다 — 브랜치 PR 의 CI 가 돌린다.
#
#   scripts/test.sh backend [pytest 인자…]      예) scripts/test.sh backend tests/test_refunds.py -q
#   scripts/test.sh e2e [playwright 인자…]      예) scripts/test.sh e2e --project=operator e2e/operator/appeals/appeals.spec.ts
#   scripts/test.sh affected [--base <커밋>] [--list] [--only backend,vitest,e2e]   바뀐 파일에서 셋을 골라 돈다(#1330)
#
# - 기계 전체에서 동시에 둘까지 — 셋째부터는 빈 칸을 기다린다(flock, 워크트리가 달라도 같은 칸을 센다).
# - 한 칸은 호스트 코어의 1/3 을 고정해서 쓴다(이 머신 12코어면 4) — pytest·Playwright 는 taskset,
#   e2e 스택 컨테이너는 `docker update --cpuset-cpus`. `--cpus` 몫 제한이 아니라 코어를 못 박는 이유는
#   web-rpg 가 겪었다: 몫이 차면 0.1초씩 통째로 멈춰 시험이 흔들린다.
# - 한 번에 400개를 넘게 돌리지 않는다 — pytest 는 conftest 가, e2e 는 이 스크립트가 미리 세어 거절한다.
# - e2e 는 CI 와 같은 프로덕션 이미지 스택(compose.dev + compose.ci)을 이 워크트리 전용 이름으로 띄우고,
#   끝나면 지운다. 되풀이할 때는 CODEMIT_E2E_KEEP=1 로 남겨 두고, 다 쓰면 `scripts/test.sh e2e-down`.
#   CODEMIT_IMAGE_TAG=<sha>-<arch> 를 주면 굽지 않고 `images.sh` 가 올린 이미지를 받아 띄운다 — PR 검사와 같은 길
#   (`compose.ci-images.yaml`, 레지스트리는 CODEMIT_IMAGE_REGISTRY).
set -euo pipefail

cd "$(dirname "$0")/.."
kind="${1:-}"
[ $# -gt 0 ] && shift

SLOTS=2
LOCAL_TEST_LIMIT=400
# macOS 에는 nproc·taskset·flock 이 없다(bash 도 3.2) — 있으면 쓰고 없으면 비켜 간다(#1006).
if command -v nproc >/dev/null 2>&1; then
  NCPU=$(nproc)
else
  NCPU=$(sysctl -n hw.ncpu)
fi
CPUS=$((NCPU / 3))
[ "$CPUS" -ge 1 ] || CPUS=1
# e2e 일꾼은 코어 둘에 하나(web-rpg 와 같은 비율) — 정하지 않으면 Playwright 가 호스트 코어를 보고
# 여섯을 띄워 칸이 넘친다.
E2E_WORKERS=$(((CPUS + 1) / 2))
LOCK_DIR="${CODEMIT_TEST_LOCK_DIR:-/tmp/codemit-test-slots}"

usage() { sed -n '2,18p' "$0"; exit 2; }
case "$kind" in backend|e2e|e2e-down) ;; affected) exec python3 scripts/affected_tests.py "$@" ;; *) usage ;; esac

eval "$(sh docker/dev-env.sh)"
E2E_PROJECT="${COMPOSE_PROJECT_NAME}-e2e"
C=(docker compose -p "$E2E_PROJECT" -f docker/compose.dev.yaml -f docker/compose.ci.yaml)
E2E_BUILD=(--build)
if [ -n "${CODEMIT_IMAGE_TAG:-}" ]; then
  C+=(-f docker/compose.ci-images.yaml)
  E2E_BUILD=()
fi

if [ "$kind" = e2e-down ]; then
  "${C[@]}" down -v --remove-orphans
  . docker/dev-stack-orphans.sh
  e2e_stack_unmark "$E2E_PROJECT"
  exit 0
fi

# 빈 칸을 잡는다 — flock 이 있으면 fd 를 쥔 채 이 스크립트가 끝나면 풀린다(bash 3.2 에서도 되게
# 고정 fd 9 를 쓴다). flock 이 없으면(macOS) 칸마다 디렉터리를 만들어 잡고, 쥔 프로세스가 죽었으면 뺏는다.
mkdir -p "$LOCK_DIR"
if command -v flock >/dev/null 2>&1; then
  take_slot() {
    exec 9>"$LOCK_DIR/slot-$1.lock"
    if flock -n 9; then return 0; fi
    exec 9>&-
    return 1
  }
else
  take_slot() {
    d="$LOCK_DIR/slot-$1.d"
    if mkdir "$d" 2>/dev/null; then
      echo $$ >"$d/pid"
      trap 'rm -f "$d/pid"; rmdir "$d" 2>/dev/null || true' EXIT
      return 0
    fi
    holder=$(cat "$d/pid" 2>/dev/null || true)
    if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then
      rm -f "$d/pid"; rmdir "$d" 2>/dev/null || true
    fi
    return 1
  }
fi
waited=0
while :; do
  for i in $(seq 1 "$SLOTS"); do
    if take_slot "$i"; then
      echo "$$ $kind $(pwd) $(date +%H:%M:%S)" >"$LOCK_DIR/slot-$i.who"
      slot=$i
      break 2
    fi
  done
  if [ $((waited % 30)) -eq 0 ]; then
    echo "시험 칸 빈 곳 기다림($SLOTS/$SLOTS 사용 중):"
    cat "$LOCK_DIR"/slot-*.who 2>/dev/null | sed 's/^/  /' || true
  fi
  sleep 5
  waited=$((waited + 5))
done
first=$(((slot - 1) * CPUS % NCPU))
CPUSET="$first-$((first + CPUS - 1))"
# taskset 이 없으면(macOS) 코어를 못 박지 못한다 — 고정 없이 돈다.
PIN=()
if command -v taskset >/dev/null 2>&1; then
  PIN=(taskset -c "$CPUSET")
  echo "시험 칸 $slot — 코어 $CPUSET (호스트 ${NCPU}코어의 1/3)"
else
  echo "시험 칸 $slot — taskset 없음: CPU 고정 없이 돈다(일꾼 $CPUS)"
fi
# conftest·playwright.config 가 이 표식이 없는 로컬 실행을 거절한다 — 칸을 건너뛴 실행을 막는다.
export CODEMIT_TEST_ENTRY="scripts/test.sh 칸 $slot"

case "$kind" in
  backend)
    docker compose -f docker/compose.dev.yaml up -d db >/dev/null
    docker update --cpuset-cpus "$CPUSET" "${COMPOSE_PROJECT_NAME}-db-1" >/dev/null
    cd backend
    # macOS 에서만 다르게 — 이 셋이 없으면 mac 에서 백엔드 시험이 바꾼 것 없이 깨진다(#1419).
    if [ "$(uname -s)" = Darwin ]; then
      # (1) Apple Silicon 의 Homebrew 는 /opt/homebrew/lib 에 두는데 dlopen 기본 경로 밖이라 WeasyPrint 가
      #     libgobject 를 못 찾는다 — 상장 PDF 시험이 전부 setup 에서 죽는다.
      if [ -d /opt/homebrew/lib ]; then
        export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib${DYLD_FALLBACK_LIBRARY_PATH:+:$DYLD_FALLBACK_LIBRARY_PATH}"
      fi
      # (2) /usr/bin/git 은 Xcode 를 거치는 얇은 껍데기라 실행마다 CPU 8ms 가 든다(진짜 git 은 3ms) — git 을
      #     백 번 가까이 부르는 배포 계획 시험이 시험 하나 CPU 한도(1초)를 넘는다. 진짜 git 을 앞에 둔다.
      real_git=$(xcrun -f git 2>/dev/null || true)
      [ -x "$real_git" ] && export PATH="$(dirname "$real_git"):$PATH"
    fi
    # tree-sitter 문법은 처음 쓸 때 인터넷에서 받는다 — 캐시가 빈 머신(새 mac)에서는 문법 검사 시험이 「AI 판정으로
    # 넘김」 길로 빠져 셋이 깨진다. 받아 둔다(이미 있으면 그대로, 못 받아도 시험은 계속 돈다).
    uv run python classroom/grammar_prefetch.py >/dev/null 2>&1 || echo "tree-sitter 문법을 받지 못했다 — 문법 검사 시험이 깨질 수 있다"
    # pyproject 의 `-n auto` 를 칸 크기로 덮는다 — 뒤에 준 값이 이긴다.
    exec ${PIN[@]+"${PIN[@]}"} uv run pytest -n "$CPUS" "$@"
    ;;
  e2e)
    # SIGKILL 이면 아래 trap 이 안 돈다 — 표식(`.owner`=이 pid)을 남겨 다음 `reap`·다음 e2e 시작이 고아를 판정하게
    # 한다(#1192). 먼저 남의 고아(mac 은 reap 타이머가 없다)를 걷고 나서 이 스택을 표시한다.
    . docker/dev-stack-orphans.sh
    e2e_stack_reap
    e2e_stack_mark "$E2E_PROJECT" "$$" "${CODEMIT_E2E_KEEP:-}"
    cleanup() {
      if [ -z "${CODEMIT_E2E_KEEP:-}" ]; then
        "${C[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
        e2e_stack_unmark "$E2E_PROJECT"
      fi
    }
    trap cleanup EXIT
    trap 'exit 130' INT TERM HUP

    read_port() { "${C[@]}" port "$1" "$2" | head -n 1 | sed 's/.*://'; }

    "${C[@]}" up -d minio >/dev/null
    CODEMIT_MINIO_PORT=$(read_port minio 9000)
    export CODEMIT_MINIO_PORT
    echo "e2e 스택 띄우는 중($E2E_PROJECT, ${CODEMIT_IMAGE_TAG:-캐시로 굽는다})…"
    "${C[@]}" up -d ${E2E_BUILD[@]+"${E2E_BUILD[@]}"} frontend operator classroom grader >/dev/null
    docker ps -q --filter "label=com.docker.compose.project=$E2E_PROJECT" |
      xargs docker update --cpuset-cpus "$CPUSET" >/dev/null

    CODEMIT_API_PORT=$(read_port backend 8000)
    # dev-env.sh 가 dev 스택의 주소로 채워 둔 값을 이 스택으로 덮는다 — 시드(`seed-http.ts`)는
    # 이 값을 포트보다 먼저 본다.
    CODEMIT_API_BASE_URL="http://127.0.0.1:$CODEMIT_API_PORT"
    CODEMIT_E2E_BASE_URL="http://127.0.0.1:$(read_port frontend 3000)"
    CODEMIT_OPERATOR_E2E_BASE_URL="http://127.0.0.1:$(read_port operator 3000)"
    CODEMIT_CLASSROOM_E2E_BASE_URL="http://127.0.0.1:$(read_port classroom 3000)"
    export CODEMIT_API_PORT CODEMIT_API_BASE_URL CODEMIT_E2E_BASE_URL CODEMIT_OPERATOR_E2E_BASE_URL CODEMIT_CLASSROOM_E2E_BASE_URL
    for url in "$CODEMIT_E2E_BASE_URL" "$CODEMIT_OPERATOR_E2E_BASE_URL" "$CODEMIT_CLASSROOM_E2E_BASE_URL"; do
      for _ in $(seq 1 90); do
        curl --fail --silent "$url/healthz" >/dev/null 2>&1 && break
        sleep 2
      done
      curl --fail --silent "$url/healthz" >/dev/null || { echo "$url 이 응답하지 않는다"; "${C[@]}" logs --tail 50; exit 1; }
    done

    pw=(${PIN[@]+"${PIN[@]}"} pnpm --dir frontend exec playwright test)
    count=$("${pw[@]}" --list "$@" 2>/dev/null | grep -c ' › ' || true)
    if [ "$count" -gt "$LOCAL_TEST_LIMIT" ]; then
      echo "시험 ${count}개를 한 번에 돌리려 했다 — 로컬은 ${LOCAL_TEST_LIMIT}개까지다. 파일·--project 로 좁히고, 전체는 브랜치 PR 의 CI 로 본다."
      exit 4
    fi

    # 두 패스는 package.json 의 test:*·CI 와 같은 frontend/scripts/e2e-two-pass.sh 다(#702) — 전역 상태를
    # 건드리는 `@exclusive` 는 일꾼 하나로 따로 돈다. 뒤 패스의 출력은 `test-results/exclusive/` 다 — 같은
    # 폴더면 뒤 패스(시험 0개여도)가 앞 패스의 실패 trace 를 지운다(#699). 파일 하나로 좁히면 한쪽 패스가
    # 빌 수 있어 E2E_ALLOW_EMPTY 로 두 패스 모두 「시험 없음」을 통과로 친다.
    PLAYWRIGHT_WORKERS="$E2E_WORKERS" E2E_ALLOW_EMPTY=1 \
      ${PIN[@]+"${PIN[@]}"} frontend/scripts/e2e-two-pass.sh all "$@"
    ;;
esac
