#!/bin/bash
# PR 검사의 e2e — 조각이 쓰는 앱(`CODEMIT_E2E_TARGETS` 기준, #1136)의 프로덕션 이미지 스택을 띄워 프로젝트를 돌린다
# (2026-10-02 Jenkinsfile.pr 에서 시작, 10-03~11-05 열차, 지금은 GitHub Actions `pr-check.yml` 의 e2e 잡이 부른다).
#
# **이미지는 두 길이다**(#712).
#   CODEMIT_IMAGE_TAG=<sha>-<arch>   PR 검사의 길 — `images.sh <arch>` 가 레지스트리에 올린 그 이미지를 받아
#                                    띄운다(`compose.ci-images.yaml`). 시험한 digest = 배포되는 digest.
#                                    받을 때 GHCR_TOKEN 이 있으면 그것으로 로그인한다(ghcr-login.sh).
#                                    받은 이미지는 지우지 않는다 — 다음 실행의 층 캐시다(macos-sweep.sh 가
#                                    저장소마다 가장 새것 하나만 남긴다).
#   (없음)                           스택이 `up --build` 로 직접 굽는다 — 로컬 `scripts/test.sh e2e` 와 같다. macos 노드는 실행기가
# 하나라 다른 빌드와 겹치지 않으므로 노드를 통째로 쓴다. 시험 하나 3초·재시도 0 은
# playwright.config.ts 가 정한다. 프로젝트마다 두 패스는 frontend/scripts/e2e-two-pass.sh 가 정의하고,
# 첫 패스가 붉어도 둘째(`@exclusive`) 패스까지 돈다 — 실패를 더 많이 남기려는 것이다(#700).
#
# 끝나면(성공·실패·중단 모두) 스택을 지운다 — 굽는 길이면 그 실행이 구운 이미지까지(`--rmi local`). 프로젝트
# 이름이 실행마다 달라(CODEMIT_CI_RUN_ID) 이미지가 새 이름으로 구워지므로, 남기면 Docker VM 디스크가
# 찬다(2026-10-14, 이미지 1,283개·51GB). 빌드 캐시는 남으니 다음 실행의 굽기는 캐시 히트다.
# 공용 base 이미지(postgres·redis·minio)는 compose 가 구운 것이 아니라 남는다.
# 프로젝트 하나가 실패해도 나머지는 끝까지 돈다.
#
# **Playwright 를 어디서 돌리나(#1109).** CODEMIT_E2E_PLAYWRIGHT_IMAGE=1(GitHub Actions 의 e2e 잡)이면 Playwright 만 공식
# 이미지(`scripts/ci/playwright-image`, 판·다이제스트 고정)에서 `--network host` 로 돈다 — 스택은 그대로 호스트의 docker
# compose 이고, 시험은 127.0.0.1 의 공개 포트로만 닿는다. 브라우저와 그 시스템 라이브러리·글꼴이 이미지에 있어 잡이 apt 도
# 브라우저 CDN 도 부르지 않는다(실행기 미러가 느린 날 조각 하나가 대기열을 붙잡았다). 이미지 판이 lockfile 의
# `@playwright/test` 와 다르면 시험 전에 실패한다(`playwright_image.py`). node_modules 는 호스트에서 깔고 저장소를 같은
# 경로로 마운트해 그대로 쓴다. 이미지 받기는 스택 굽기와 겹쳐 돈다. 없으면 예전처럼 호스트의 Playwright 다(로컬).
set -uo pipefail
cd "$(dirname "$0")/../.."
# playwright.config 의 입구 검사 — 이 노드는 Jenkins 가 통째로 쓰므로 test.sh 의 칸을 거치지 않는다.
export CODEMIT_TEST_ENTRY="scripts/ci/e2e.sh"

project=$(printf '%s' "${CODEMIT_CI_RUN_ID:-codemit-e2e-$$}-e2e" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9-' '-' | cut -c1-60)
C=(docker compose -p "$project" -f docker/compose.dev.yaml -f docker/compose.ci.yaml)
build_flag=(--build)
if [ -n "${CODEMIT_IMAGE_TAG:-}" ]; then
  C+=(-f docker/compose.ci-images.yaml)
  build_flag=()
  # shellcheck source=scripts/ci/ghcr-login.sh
  . scripts/ci/ghcr-login.sh
elif [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ]; then
  # 미리 구운 길(#1572) — 굽는 잡이 한 번 구워 올린 이미지를 조각이 불러와 둔 채로 온다(`e2e-images.sh load`). 조각마다 같은 Next 빌드를
  # 되풀이하던 것(116초)이 없다. 이름은 compose.ci-prebuilt.yaml 이 못 박는다. 이미지가 없으면 굽지 않고 실패한다.
  export CODEMIT_E2E_BACKEND_TAG=prebuilt
  build_flag=()
else
  # 굽는 길 — backend·events·grader 는 한 번만 굽는다(#1136). 이미지 이름은 실행마다 달라야 해 프로젝트 이름을 태그로 쓴다.
  export CODEMIT_E2E_BACKEND_TAG="$project"
fi
# 이미지 층 캐시(GitHub Actions, #932) — 워크플로가 CODEMIT_BK_CACHE 를 주면 복원한 층을 읽는다(저장은 release-cache.yml 의 cache 잡, #1090).
if [ -n "${CODEMIT_BK_CACHE:-}" ]; then
  C+=(-f docker/compose.ci-cache.yaml)
fi
# 겹치는 순서가 중요하다 — 층 캐시 파일이 events·grader 에 build 를 다시 달므로 이 파일이 그 뒤여야 build 가 비워진 채 남는다.
if [ -z "${CODEMIT_IMAGE_TAG:-}" ]; then C+=(-f docker/compose.ci-backend-shared.yaml); fi
if [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ] && [ -z "${CODEMIT_IMAGE_TAG:-}" ]; then C+=(-f docker/compose.ci-prebuilt.yaml); fi
# 마이그레이션이 적용된 DB 이미지가 있으면 그것으로 띄운다(#1572) — backend 의 `migrate` 가 「적용할 것 없음」만 확인한다(약 19초 → 몇 초). 없으면 빈 DB 에서 `migrate` 한다.
if [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ] && [ -z "${CODEMIT_IMAGE_TAG:-}" ] && docker image inspect codemit-e2e-db:prebuilt >/dev/null 2>&1; then
  export CODEMIT_E2E_DB_IMAGE=codemit-e2e-db:prebuilt
  C+=(-f docker/compose.ci-db.yaml)
fi
# 정리에서 구운 이미지를 지운다(`--rmi local`) — 일회용 GitHub 호스팅 실행기(GITHUB_ACTIONS=true)에서는 뺀다(#1136): 실행기째
# 버려져 지울 이유가 없고 지우는 데 26초가 들었다. 굽는 길의 Docker VM 이 남는 노드·로컬에서는 그대로다.
rmi_flag=(--rmi local)
[ "${GITHUB_ACTIONS:-}" = true ] && rmi_flag=()
# 조각이 쓰는 Next 앱만 굽고 띄운다(#1136) — 앱 셋을 4코어 실행기 하나에서 동시에 굽는 게 조각 시간의 2/3 였다.
# 남기는 의존: classroom 시험은 공개 앱에 로그인해 쿠키를 강의실로 옮긴다(`e2e/classroom/lib/cross-app-session.ts`,
# ADR-0038 — 강의실은 자기 로그인이 없다)와 계정 메뉴가 공개 앱으로 간다 → classroom 조각은 frontend 도 띄운다.
# public·operator 시험은 다른 앱의 주소를 열지 않는다(operator 는 `establishOperatorSession` 만 쓴다).
# 백엔드·events·grader·minio 는 늘 띄운다. 새 조각이 다른 앱에 기대면 여기에 더한다.
want_frontend=0; want_operator=0; want_classroom=0
for target in ${CODEMIT_E2E_TARGETS:-public operator classroom}; do
  case "$target" in
    public) want_frontend=1 ;;
    operator) want_operator=1 ;;
    classroom) want_classroom=1; want_frontend=1 ;;
    *) want_frontend=1; want_operator=1; want_classroom=1 ;; # 모르는 이름은 전부 — 모자라 붉어지느니 굽는다
  esac
done
apps=()
[ "$want_frontend" = 1 ] && apps+=(frontend)
[ "$want_operator" = 1 ] && apps+=(operator)
[ "$want_classroom" = 1 ] && apps+=(classroom)
echo "앱: ${apps[*]}"
# Playwright 일꾼은 하나다 — 시험을 일꾼으로 갈라 돌리지 않는다(PR 검사 잡 하나는 4분 이하이고 시험을 쪼개 맞추지 않는다, docs/ops/ci-speed.md). 늘리는 길이 없다(playwright.config.ts 도 workers: 1).
echo "코어 $(getconf _NPROCESSORS_ONLN) · Playwright 일꾼 1"

# 스택 로그는 **서비스마다 통째로** `test-results/stack/<서비스>.log` 에 남긴다(#699). 예전의
# `--tail 80` 한 파일은 앞선 celery 줄로 다 차서, 시험이 붉어진 그 몇 초의 줄이 하나도 없었다
# (열차 #1840). 줄마다 Docker 타임스탬프(나노초)를 붙여 서비스끼리, 그리고 Playwright trace 와
# 시각으로 맞춰 본다. 무엇을 거둘지 실패해도 `down` 까지는 간다.
sampler=""
cleanup() {
  [ -n "$sampler" ] && kill "$sampler" 2>/dev/null
  mkdir -p test-results/stack
  for service in $("${C[@]}" ps -a --services 2>/dev/null); do
    "${C[@]}" logs --no-color --timestamps "$service" >"test-results/stack/$service.log" 2>&1 || true
  done
  "${C[@]}" down -v --remove-orphans ${rmi_flag[@]+"${rmi_flag[@]}"} >/dev/null 2>&1 || true
  # 이름 붙인 backend 이미지는 `--rmi local` 이 안 지운다 — 호스팅 실행기가 아니면 직접 지운다.
  if [ -n "${CODEMIT_E2E_BACKEND_TAG:-}" ] && [ ${#rmi_flag[@]} -gt 0 ]; then docker image rm "codemit-e2e-backend:$CODEMIT_E2E_BACKEND_TAG" >/dev/null 2>&1 || true; fi
  if [ -n "${CODEMIT_IMAGE_TAG:-}" ]; then ghcr_logout; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM
if [ -n "${CODEMIT_IMAGE_TAG:-}" ]; then ghcr_login; fi
rm -rf test-results && mkdir -p test-results
summary=test-results/summary.txt
: >"$summary"
# 호스트(mac)의 1초 샘플 — 메모리 압력·스왑·load·Docker VM 프로세스·docker stats 를
# `test-results/host/*.log` 에(#716). 다음에 backend 요청 0건 틈이 생기면 VM·호스트 쪽을 배제하거나 짚는
# 증거다(#721). macOS 에서만 띄운다 — 다른 곳에서는 샘플러가 곧바로 끝나, 몇 분 뒤 cleanup 이 다른
# 프로세스가 물려받았을지 모르는 옛 pid 로 신호를 보내게 된다. 명령이 없어도 e2e 를 붉게 만들지 않는다.
if [ "$(uname -s 2>/dev/null)" = "Darwin" ]; then
  bash scripts/ci/host-sample.sh test-results/host </dev/null >/dev/null 2>&1 &
  sampler=$!
fi

# 미리 구운 이미지가 불러와져 있는지 — 없으면 compose 가 조용히 굽기 시작하지 않게 여기서 멈춘다(#1572)
if [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ] && [ -z "${CODEMIT_IMAGE_TAG:-}" ]; then
  for service in backend "${apps[@]}"; do
    image="codemit-e2e-$service:prebuilt"
    docker image inspect "$image" >/dev/null 2>&1 || { echo "미리 구운 이미지가 없다: $image (e2e-images.sh load 를 먼저)"; exit 1; }
  done
fi

read_port() { "${C[@]}" port "$1" "$2" | head -n 1 | sed 's/.*://'; }

pw_image=""; pw_pull=""
if [ "${CODEMIT_E2E_PLAYWRIGHT_IMAGE:-}" = 1 ]; then
  pw_image=$(python3 scripts/ci/playwright_image.py) || exit 1
  echo "Playwright 이미지 $pw_image"
  # 받기는 1.4GB 라 디스크를 붙들어, 스택 첫 컨테이너(minio)를 만드는 데 18~30초가 걸렸다(#1572 측정). 미리 구운 길(굽기가 없다)에서는
  # 스택을 띄운 뒤로 미룬다(아래). 굽는 길은 굽기와 겹쳐 처음부터 받는다.
  pw_pull_now() {
    pw_started=$SECONDS
    { CODEMIT_PULL_LIMIT=120 bash scripts/ci/pull.sh "$pw_image" && echo "받기 $((SECONDS - pw_started))초"; } >test-results/playwright-pull.log 2>&1 &
    pw_pull=$!
  }
  [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ] || pw_pull_now
fi

# 굽기는 minio·인프라 이미지 받기보다 먼저 배경으로 시작한다(#1171) — 예전에는 `up -d --build` 가 인프라 이미지를 다 받은 뒤에야
# 굽기 시작해 그 앞 12~37초(중앙 26)가 굽기와 차례로 돌았다(#1165 측정). 받기는 네트워크·디스크, 굽기는 CPU 라 겹쳐도 서로 안 막는다.
# 굽는 길이 아니면(CODEMIT_IMAGE_TAG: 이미 구운 이미지를 받는다) 건너뛴다.
bake_pid=""; bake_started=$SECONDS
if [ ${#build_flag[@]} -gt 0 ]; then
  "${C[@]}" build backend "${apps[@]}" events grader >test-results/bake.log 2>&1 &
  bake_pid=$!
fi

# 바깥 이미지는 compose 에 맡기지 않고 먼저 함께 받는다 — 받기에 시간 한도를 두려는 것이다(#1615). 미리 구운 db 이미지는 이미 있어 건너뛴다.
# shellcheck disable=SC2046
bash scripts/ci/pull.sh $("${C[@]}" config --images db redis minio minio-init) || exit 1
"${C[@]}" up -d minio >/dev/null
CODEMIT_MINIO_PORT=$(read_port minio 9000)
export CODEMIT_MINIO_PORT
echo "스택 띄우는 중($project, ${CODEMIT_IMAGE_TAG:-여기서 굽는다})…"
if [ -n "$bake_pid" ]; then
  wait "$bake_pid" || { tail -n 60 test-results/bake.log; echo "이미지를 굽지 못했다"; exit 1; }
  echo "굽기 $((SECONDS - bake_started))초(minio·이미지 받기와 겹쳐)"
fi
# 구운 뒤에는 `--build` 없이 띄운다 — 다시 굽기를 걸면 층이 CACHED 여도 이미지를 한 번 더 내보내고 들인다.
"${C[@]}" up -d "${apps[@]}" events grader || { echo "스택을 띄우지 못했다"; exit 1; }
# 미리 받아 온 이미지 길(#1572): Playwright 이미지 받기는 앱을 띄운 뒤에 시작한다. minio 직후로 앞당겨 보았으나 이득이 없었고(받기와 겹친 스택 기동이
# 14초 → 32초로 느려져 합이 같았다) 스택이 뜬 뒤 시험이 시작하기까지의 틈만 줄었다 — 3초 한도 시험이 흔들린 실행들과 겹쳐 되돌렸다(원인으로 확정하지는 못했다).
if [ -n "$pw_image" ] && [ "${CODEMIT_E2E_PREBUILT:-}" = 1 ]; then pw_pull_now; fi
# 이 실행이 띄운 이미지의 digest — 「e2e 가 본 이미지 = prod 에 간 이미지」를 나중에 맞춰 본다(#712).
for service in backend "${apps[@]}"; do
  image=$("${C[@]}" images -q "$service" 2>/dev/null | head -n 1)
  [ -n "$image" ] || continue
  printf '%s %s\n' "$service" "$(docker image inspect -f '{{join .RepoDigests " "}}' "$image" 2>/dev/null || echo "$image")"
done | tee test-results/images.txt

CODEMIT_API_PORT=$(read_port backend 8000)
CODEMIT_API_BASE_URL="http://127.0.0.1:$CODEMIT_API_PORT"
export CODEMIT_API_PORT CODEMIT_API_BASE_URL
urls=()
# 띄우지 않은 앱의 주소는 내보내지 않는다 — playwright.config.ts 가 기본 포트로 되돌아가 거기 아무도 없으면 곧바로 거절된다.
if [ "$want_frontend" = 1 ]; then
  CODEMIT_E2E_BASE_URL="http://127.0.0.1:$(read_port frontend 3000)"; export CODEMIT_E2E_BASE_URL; urls+=("$CODEMIT_E2E_BASE_URL")
fi
if [ "$want_operator" = 1 ]; then
  CODEMIT_OPERATOR_E2E_BASE_URL="http://127.0.0.1:$(read_port operator 3000)"; export CODEMIT_OPERATOR_E2E_BASE_URL; urls+=("$CODEMIT_OPERATOR_E2E_BASE_URL")
fi
if [ "$want_classroom" = 1 ]; then
  CODEMIT_CLASSROOM_E2E_BASE_URL="http://127.0.0.1:$(read_port classroom 3000)"; export CODEMIT_CLASSROOM_E2E_BASE_URL; urls+=("$CODEMIT_CLASSROOM_E2E_BASE_URL")
fi
for url in "${urls[@]}"; do
  ok=0
  for _ in $(seq 1 90); do
    curl --fail --silent "$url/healthz" >/dev/null 2>&1 && { ok=1; break; }
    sleep 2
  done
  [ "$ok" = 1 ] || { echo "$url 이 응답하지 않는다"; exit 1; }
done

# backend 의 gunicorn 워커를 모두 데운다(#1572) — 워커마다 첫 요청이 URLconf·뷰를 import 하느라 0.8~1.2초다. 컴포즈 헬스체크와 `warmRoutes` 는 워커 셋쯤만
# 지나가서, 남은 워커의 첫 요청이 시험 안에서(3초 한도) 일어났다 — 3초 실패 5건 중 둘(operator 로그인 1086ms·classroom 클래스 만들기 933ms, 둘 다 그 워커의
# 첫 요청이다). 워커마다 요청을 받았다는 사건(로그의 pid 가 워커 수만큼 나옴)을 기다린다 — 시간으로 때우지 않는다.
warm_backend() {
  local want got n
  want=$("${C[@]}" config 2>/dev/null | grep -o -- '--workers [0-9]*' | head -n 1 | awk '{print $2}')
  want=${want:-4}
  got=0
  for n in 1 2 3 4 5 6 7 8; do
    seq 1 $((want * 8)) | xargs -P $((want * 4)) -I{} sh -c 'curl --silent --output /dev/null "$0/api/health?scope=ready"; curl --silent --output /dev/null "$0/api/contests/categories"' "$CODEMIT_API_BASE_URL"
    got=$("${C[@]}" logs --no-color backend 2>/dev/null | grep -F 'GET /api/health?scope=ready' | grep -o 'pid=<[0-9]*>' | sort -u | wc -l)
    [ "$got" -ge "$want" ] && break
  done
  echo "backend 워커 $got/$want 데움($n회)"
}
warm_backend

corepack enable >/dev/null 2>&1 || true
pnpm install --frozen-lockfile >/dev/null || { echo "pnpm install 실패"; exit 1; }
if [ -n "$pw_image" ]; then
  pw_waited=$SECONDS
  wait "$pw_pull" || { cat test-results/playwright-pull.log; echo "Playwright 이미지를 받지 못했다"; exit 1; }
  echo "Playwright 이미지 $(tail -n 1 test-results/playwright-pull.log), 스택 뒤 기다림 $((SECONDS - pw_waited))초"
else
  pnpm --dir frontend exec playwright install --only-shell chromium >/dev/null || { echo "Playwright 브라우저를 받지 못했다"; exit 1; }
fi

# 두 패스(`@exclusive` 는 일꾼 하나로 따로)는 package.json 의 `test:*`·scripts/test.sh 와 같은
# frontend/scripts/e2e-two-pass.sh 다(#702). Playwright 는 실행마다 출력 폴더를 비우므로 패스마다
# `test-results/playwright/<프로젝트>[-exclusive]/` 에 따로 둔다(#699, 경로는 frontend 기준이라 `../`).
# 성공한 시험의 것은 `retain-on-failure` 가 남기지 않는다.
# CODEMIT_E2E_PATHS — 이 실행기가 돌 시험 파일(공백으로 나눈 Playwright 걸러내기 인자, e2e_plan.py #1089). 없으면 프로젝트 전부.
# 조각에는 `@exclusive` 시험이 없을 수 있어 빈 패스를 허용한다.
# 시험 시간 리포트(#1112) — 패스마다 `test-results/timings/<대상>[-exclusive].json`. 매시 e2e.yml 이 모아 조각 시간 기록을 만든다.
export E2E_TIMINGS_DIR="$PWD/test-results/timings"
run_target() {
  if [ -n "${CODEMIT_E2E_PATHS:-}" ]; then export E2E_ALLOW_EMPTY=1; fi
  export PLAYWRIGHT_WORKERS=1
  export E2E_OUTPUT_DIR="../test-results/playwright/$1"
  export E2E_EXCLUSIVE_OUTPUT_DIR="../test-results/playwright/$1-exclusive"
  if [ -z "$pw_image" ]; then
    # CODEMIT_E2E_PATHS 는 공백으로 나눈 경로 목록이다
    # shellcheck disable=SC2086
    frontend/scripts/e2e-two-pass.sh "$1" ${CODEMIT_E2E_PATHS:-}
    return
  fi
  # 이미지 안: 호스트 사용자로(남는 파일이 root 것이 되지 않게), 시험이 읽는 환경만 넘긴다 — PLAYWRIGHT_BROWSERS_PATH 는
  # 이미지의 것(/ms-playwright)을 쓴다. pnpm 본체는 아래에서 마운트하는 호스트의 corepack 캐시를 쓴다 — CI 는 COREPACK_ENABLE_NETWORK=0 이라 컨테이너가 받지 않는다(#1606).
  local envs=() name
  while IFS= read -r name; do envs+=(-e "$name"); done < <(compgen -e | grep -E '^(CODEMIT_|E2E_|INTERNAL_API_TOKEN$|PLAYWRIGHT_WORKERS$|CI$|GITHUB_ACTIONS$)')
  # 작은따옴표 안은 안쪽 셸이 펼친다, CODEMIT_E2E_PATHS 는 공백으로 나눈 경로 목록이다
  # shellcheck disable=SC2016,SC2086
  # corepack 이 pnpm 을 받는 곳은 호스트의 캐시를 그대로 쓴다(#1572) — 패스마다 새 컨테이너가 pnpm 을 다시 내려받던 2~3초가 없다
  corepack_cache="${COREPACK_HOME:-$HOME/.cache/node/corepack}"
  mkdir -p "$corepack_cache"
  docker run --rm --init --network host --ipc host --user "$(id -u):$(id -g)" \
    -v "$PWD:$PWD" -v "$corepack_cache:/tmp/corepack" -w "$PWD" -e HOME=/tmp -e COREPACK_HOME=/tmp/corepack -e COREPACK_ENABLE_DOWNLOAD_PROMPT=0 -e COREPACK_ENABLE_NETWORK \
    "${envs[@]}" "$pw_image" \
    bash -c 'mkdir -p /tmp/bin && corepack enable --install-directory /tmp/bin && PATH=/tmp/bin:$PATH exec frontend/scripts/e2e-two-pass.sh "$@"' \
    _ "$1" ${CODEMIT_E2E_PATHS:-}
}

failed=0
# GitHub Actions 는 실행기 둘로 나눠 `CODEMIT_E2E_TARGETS` 로 프로젝트를 고른다(#932). 없으면 셋 다.
for target in ${CODEMIT_E2E_TARGETS:-public operator classroom}; do
  started=$SECONDS
  if run_target "$target"; then
    echo "통과  e2e $target ($((SECONDS - started))초)" | tee -a "$summary"
  else
    echo "실패  e2e $target ($((SECONDS - started))초)" | tee -a "$summary"
    failed=1
  fi
done
exit "$failed"
