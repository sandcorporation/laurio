#!/bin/bash
# PR CI 의 home 쪽 — 백엔드 시험·단위 시험·생성물·문서 검사·타입 검사 (2026-10-02, Jenkinsfile.pr).
#
# 저장소를 담은 CI 이미지(docker/ci.Dockerfile)를 굽고, 사이드카 postgres 와 같은 망에서 그 안의
# `scripts/ci/sub-checks-inside.sh` 를 돌린다. 끝나면(성공·실패·중단 모두) 컨테이너·망·이미지를
# 지운다. 결과는 test-results/(junit·요약)로 꺼내 온다.
set -uo pipefail
cd "$(dirname "$0")/../.."

run_id=$(printf '%s' "${CODEMIT_CI_RUN_ID:-codemit-ci-$$}" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9-' '-' | cut -c1-60)
image="codemit-ci:$run_id"
net="$run_id"
pg="$run_id-pg"
box="$run_id-box"

cleanup() {
  docker rm -fv "$pg" "$box" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  docker rmi "$image" >/dev/null 2>&1 || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM

rm -rf test-results && mkdir -p test-results

# 사이드카 postgres 는 이미지를 얹는 동안 먼저 띄운다(#1572) — 받기·기동 15초가 소스 얹기와 겹친다. 건강 확인은 얹은 뒤에 한다.
docker network create "$net" >/dev/null
# 버릴 DB 라 디스크 동기화를 끈다 — dev compose 와 같은 이유(커밋 대기가 시험 시간을 먹는다).
# `docker run` 이 이미지를 받는 동안 막히니 배경으로 띄운다. 받기는 pull.sh(시간 한도, #1615)가 먼저 한다.
{ bash scripts/ci/pull.sh postgres:17-alpine && docker run -d --name "$pg" --network "$net" --network-alias postgres --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_DB=codemit -e POSTGRES_USER=codemit -e POSTGRES_PASSWORD=codemit \
  --health-cmd "pg_isready -U codemit -d codemit" --health-interval 1s \
  postgres:17-alpine -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c jit=off >/dev/null; } &
pg_pid=$!
pg_wait() {
  wait "$pg_pid" || { echo "postgres 를 띄우지 못했다"; exit 1; }
  for _ in $(seq 1 60); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$pg")" = healthy ] && break
    sleep 1
  done
}

if [ -n "${CODEMIT_CI_DEPS:-}" ]; then
  # 의존은 레지스트리에서 받아 왔다(#1572, scripts/ci/ci-image.sh get) — 그 위에 소스만 얹는다. 굽는 잡을 기다리지도, 조각마다 굽지도 않는다.
  started=$SECONDS
  docker build -q --pull=false -f docker/ci.Dockerfile --build-arg "CI_DEPS=$CODEMIT_CI_DEPS" -t "$image" . >/dev/null || { echo "CI 이미지를 얹지 못했다"; exit 1; }
  echo "CI 이미지 소스 얹음($((SECONDS - started))초)"
else
  echo "CI 이미지 굽는 중($image)…"
  # 층 캐시(GitHub Actions, #932): CODEMIT_BK_CACHE 가 있으면 복원한 층을 읽고(containerd 이미지 저장소의 기본 드라이버가 읽는다, #1615 — docker-ready.sh),
  # 저장은 release-cache.yml 의 cache 잡이 한다(#1090).
  build_cache=()
  if [ -n "${CODEMIT_BK_CACHE:-}" ]; then
    build_cache=(--load --cache-from "type=local,src=$CODEMIT_BK_CACHE/ci")
  fi
  docker build -q -f docker/ci.Dockerfile ${build_cache[@]+"${build_cache[@]}"} -t "$image" . >/dev/null || { echo "CI 이미지를 굽지 못했다"; exit 1; }
fi

pg_wait

# 마이그레이션 호환 검사(#1091)의 base — 병합 대상 커밋의 backend 마이그레이션 경로 목록. 이미지에는 .git 이 없어
# 여기서 뽑아 넣는다. CODEMIT_MIGRATION_BASE 는 pr-check.yml 이 준다(PR·대기열·main push 각각의 base). 없으면
# origin/main 과의 merge-base(로컬). 얕은 클론이면 그 커밋 하나만 받는다.
mounts=()
case "${1:-all}" in
  all|static)
    base="${CODEMIT_MIGRATION_BASE:-$(git merge-base HEAD origin/main 2>/dev/null || true)}"
    if [ -n "$base" ] && { git cat-file -e "$base^{commit}" 2>/dev/null || git fetch -q --no-tags --depth=1 origin "$base"; }; then
      git ls-tree -r --name-only "$base" -- backend | grep -E '^backend/[^/]+/migrations/[^/]+\.py$' >test-results/base-migrations.txt || true
      mounts=(-v "$PWD/test-results/base-migrations.txt:/tmp/base-migrations.txt:ro")
    else
      echo "마이그레이션 호환 검사의 base(${base:-없음})를 받지 못했다 — 그 단계가 실패한다"
    fi
    ;;
esac

# 시험 DB 템플릿 덤프(#1575) — 워크플로가 복원한 폴더가 있으면 pytest·pgtpl 묶음 앞뒤로 되살리고 남긴다(pgtpl.sh)
pgtpl="${CODEMIT_PGTPL_CACHE:-}"
case "${1:-all}" in all|pytest|pgtpl) ;; *) pgtpl="" ;; esac
[ -z "$pgtpl" ] || bash scripts/ci/pgtpl.sh restore "$pg" "$pgtpl"

status=0
# CODEMIT_PYTEST_FILES(#1088): PR 의 선택 실행이 고른 시험 파일 — 없으면 전부(pytest_plan.py)
docker run --name "$box" --network "$net" --env-file scripts/ci/backend-test.env -e CI=true -e CODEMIT_PYTEST_FILES -e CODEMIT_TEST_DEADLINE \
  ${mounts[@]+"${mounts[@]}"} "$image" bash scripts/ci/sub-checks-inside.sh "$@" || status=$?
docker cp "$box:/repo/test-results/." test-results/ >/dev/null 2>&1 || true
[ -z "$pgtpl" ] || bash scripts/ci/pgtpl.sh save "$pg" "$pgtpl"
exit "$status"
