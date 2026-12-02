#!/bin/bash
# CI 이미지(docker/ci.Dockerfile)를 한 번 굽고 조각이 받아 불러온다(#1572) — checks 조각(pytest 6·static·web)마다 되풀이하던
# 굽기 61초(층 캐시가 적중해도 `--load` 로 내보내는 시간)를 없앤다.
#
#   scripts/ci/ci-image.sh build <출력 파일.tar.zst>   굽고(층 캐시는 CODEMIT_BK_CACHE/ci) 고정 이름으로 내보낸다
#   scripts/ci/ci-image.sh load <입력 파일.tar.zst>    docker 에 불러온다
#
# 이미지 이름은 `codemit-ci:shared`. sub-checks.sh 가 CODEMIT_CI_IMAGE_TAR 가 있으면 굽지 않고 이 이름을 쓴다.
set -euo pipefail
cd "$(dirname "$0")/../.."
IMAGE=codemit-ci:shared
case "${1:-}" in
  build)
    out="${2:?출력 파일}"
    started=$SECONDS
    build_cache=()
    if [ -n "${CODEMIT_BK_CACHE:-}" ]; then build_cache=(--load --cache-from "type=local,src=$CODEMIT_BK_CACHE/ci"); fi
    docker build -q -f docker/ci.Dockerfile ${build_cache[@]+"${build_cache[@]}"} -t "$IMAGE" . >/dev/null
    echo "굽기 $((SECONDS - started))초"
    started=$SECONDS
    mkdir -p "$(dirname "$out")"
    docker save "$IMAGE" | zstd -T0 -1 -q -o "$out"
    echo "내보내기 $((SECONDS - started))초, $(du -m "$out" | cut -f1)MB"
    ;;
  load)
    in="${2:?입력 파일}"
    started=$SECONDS
    zstd -dc -T0 "$in" | docker load -q
    echo "불러오기 $((SECONDS - started))초"
    ;;
  *)
    echo "사용: ci-image.sh build <파일> | load <파일>" >&2
    exit 2
    ;;
esac
