#!/bin/bash
# CI 이미지(docker/ci.Dockerfile)의 의존 단계 `deps` 를 레지스트리로 넘긴다(#1572) — checks 조각(pytest·static·web)마다 되풀이하던 굽기 61초를
# 없앤다. 의존은 내용 해시 태그로 한 번만 올리고, 조각은 받아서 소스만 얹는다(얹기는 `COPY . .` 하나라 몇 초).
#
#   scripts/ci/ci-image.sh build          deps 를 굽는다(층 캐시는 CODEMIT_BK_CACHE/ci) — 굽는 잡이 부른다. 토큰 없이
#   scripts/ci/ci-image.sh push           구운 deps 를 레지스트리에 올린다(GH_TOKEN 이 있는 단계) — 굽는 잡이 이어서 부른다
#   scripts/ci/ci-image.sh get            deps 를 받아 `codemit-ci-deps:shared` 로 붙인다. 없으면 1(조각이 직접 굽는다 — 포크 PR 의 읽기 전용 길)
#
# sub-checks.sh 가 CODEMIT_CI_DEPS(이 로컬 이름)가 있으면 그 위에 소스를 얹고, 없으면 처음부터 굽는다.
set -euo pipefail
cd "$(dirname "$0")/../.."
LOCAL=codemit-ci-deps:shared
tag=$(bash scripts/ci/pr-images.sh ci-tag)
case "${1:-}" in
  build)
    started=$SECONDS
    # 굽는 동안(PR 의 Dockerfile·잠금 파일이 도는 동안)에는 토큰이 없다 — 올리기(push)는 따로 한 단계다.
    cache=()
    if [ -n "${CODEMIT_BK_CACHE:-}" ]; then cache=(--cache-from "type=local,src=$CODEMIT_BK_CACHE/ci"); fi
    docker buildx build -q --load --target deps -f docker/ci.Dockerfile ${cache[@]+"${cache[@]}"} -t "$LOCAL" . >/dev/null
    echo "굽기 $((SECONDS - started))초"
    ;;
  push)
    started=$SECONDS
    bash scripts/ci/pr-images.sh login
    bash scripts/ci/pr-images.sh push "$LOCAL" "$tag"
    echo "올리기 $((SECONDS - started))초 — $tag"
    ;;
  get)
    bash scripts/ci/pr-images.sh login >/dev/null
    # 사이드카 postgres 이미지도 같이 받는다(네트워크 두 줄이 겹친다) — sub-checks.sh 가 곧 띄운다
    bash scripts/ci/pull.sh postgres:17-alpine >/dev/null &
    pg_pull=$!
    rc=0
    bash scripts/ci/pr-images.sh pull "$tag" "$LOCAL" || rc=1
    wait "$pg_pull" || true
    exit "$rc"
    ;;
  *)
    echo "사용: ci-image.sh build | push | get" >&2
    exit 2
    ;;
esac
