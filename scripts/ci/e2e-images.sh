#!/bin/bash
# e2e 이미지를 레지스트리로 넘긴다(#1572) — PR 검사의 e2e 조각마다 같은 Next 빌드를 되풀이하던 것(조각당 116초)을 없애고,
# 아티팩트 받기·압축 풀기를 레지스트리 받기로 바꾼다(`pr-images.sh`). 태그는 그 앱의 빌드 문맥 해시라 앱이 안 바뀐 PR·실행은 이미 있는 이미지를 쓴다.
#
#   scripts/ci/e2e-images.sh build <backend|frontend|operator|classroom|db>
#       compose 로 그 서비스 하나를 굽는다(층 캐시는 CODEMIT_BK_CACHE) — 굽는 잡이 부른다. 토큰 없이.
#       `db` 는 앱 이미지가 아니라 마이그레이션이 적용된 DB 다(backend 를 굽고 빈 DB 에 `migrate` 한 PGDATA 를 `docker commit`, #1572)
#   scripts/ci/e2e-images.sh push <서비스>
#       구운 이미지를 레지스트리에 올린다(GH_TOKEN 이 있는 단계)
#   scripts/ci/e2e-images.sh get <서비스>...
#       받아서 고정된 이름(`codemit-e2e-<서비스>:prebuilt`)으로 붙인다. 하나라도 없으면 1 — 조각이 직접 굽는 길로 간다(포크 PR 의 읽기 전용 길)
#
# 이름은 docker/compose.ci-prebuilt.yaml 과 compose.ci-backend-shared.yaml 이 못 박는다(태그 `prebuilt`). e2e.sh 가
# CODEMIT_E2E_PREBUILT=1 이면 같은 겹치기로 굽지 않고 띄운다 — 이미지가 없으면 조각이 실패한다(조용히 다시 굽지 않는다).
set -euo pipefail
cd "$(dirname "$0")/../.."

TAG=prebuilt
cmd="${1:-}"
case "$cmd" in
  build)
    service="${2:?서비스 이름}"
    export CODEMIT_E2E_BACKEND_TAG="$TAG"
    if [ "$service" = db ]; then
      # 마이그레이션이 적용된 DB — e2e 스택의 backend 가 기동마다 돌던 `migrate`(약 19초)를 한 번만 한다. 컴포즈 정의 그대로 백엔드를 한 번 띄워(실행 환경·DB 계정이 e2e 와 같다) 적용한 뒤 DB 를 멈추고 커밋한다.
      export CODEMIT_MINIO_PORT=9000
      C=(docker compose -p codemit-e2e-dbseed -f docker/compose.dev.yaml -f docker/compose.ci.yaml)
      if [ -n "${CODEMIT_BK_CACHE:-}" ]; then C+=(-f docker/compose.ci-cache.yaml); fi
      C+=(-f docker/compose.ci-backend-shared.yaml -f docker/compose.ci-prebuilt.yaml -f docker/compose.ci-db.yaml)
      started=$SECONDS
      "${C[@]}" build backend
      # shellcheck disable=SC2046
      bash scripts/ci/pull.sh $("${C[@]}" config --images db redis)
      "${C[@]}" up -d --wait db redis
      "${C[@]}" run --rm --no-deps backend python manage.py migrate --noinput
      "${C[@]}" stop -t 60 db
      docker commit "$("${C[@]}" ps -aq db)" "codemit-e2e-db:$TAG" >/dev/null
      "${C[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
      echo "굽기 $((SECONDS - started))초"
      exit 0
    fi
    C=(docker compose -p codemit-e2e-prebuilt -f docker/compose.dev.yaml -f docker/compose.ci.yaml)
    if [ -n "${CODEMIT_BK_CACHE:-}" ]; then C+=(-f docker/compose.ci-cache.yaml); fi
    C+=(-f docker/compose.ci-backend-shared.yaml -f docker/compose.ci-prebuilt.yaml)
    started=$SECONDS
    # 굽는 동안(PR 의 Dockerfile·소스가 도는 동안)에는 토큰이 없다 — 올리기(push)는 따로 한 단계다.
    "${C[@]}" build "$service"
    echo "굽기 $((SECONDS - started))초"
    ;;
  push)
    service="${2:?서비스 이름}"
    case "$service" in backend) image="codemit-e2e-backend:$TAG" ;; *) image="codemit-e2e-$service:$TAG" ;; esac
    docker image inspect "$image" >/dev/null
    tag=$(bash scripts/ci/pr-images.sh e2e-tag "$service")
    started=$SECONDS
    bash scripts/ci/pr-images.sh login
    bash scripts/ci/pr-images.sh push "$image" "$tag"
    echo "올리기 $((SECONDS - started))초 — $tag"
    ;;
  get)
    shift
    [ $# -gt 0 ] || { echo "서비스를 준다" >&2; exit 2; }
    bash scripts/ci/pr-images.sh login >/dev/null
    started=$SECONDS
    pids=()
    names=()
    for service in "$@"; do
      tag=$(bash scripts/ci/pr-images.sh e2e-tag "$service")
      bash scripts/ci/pr-images.sh pull "$tag" "codemit-e2e-$service:$TAG" &
      pids+=($!); names+=("$service")
    done
    rc=0
    for i in "${!pids[@]}"; do
      if ! wait "${pids[$i]}"; then
        # 마이그레이션이 적용된 DB 는 없어도 된다 — backend 가 직접 `migrate` 한다(느릴 뿐)
        if [ "${names[$i]}" = db ]; then echo "db 이미지를 못 받았다 — backend 가 직접 migrate 한다"; else rc=1; fi
      fi
    done
    echo "받기 $((SECONDS - started))초"
    exit "$rc"
    ;;
  *)
    echo "사용: e2e-images.sh build <서비스> | push <서비스> | get <서비스>..." >&2
    exit 2
    ;;
esac
