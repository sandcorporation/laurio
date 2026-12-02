#!/bin/bash
# e2e 이미지를 한 번 굽고 조각이 받아 불러온다(#1572) — PR 검사의 e2e 조각마다 같은 Next 빌드를 되풀이하던 것(조각당 116초)을 없앤다.
#
#   scripts/ci/e2e-images.sh build <backend|frontend|operator|classroom> <출력 파일.tar.zst>
#       compose 로 그 서비스 하나를 굽고(층 캐시는 CODEMIT_BK_CACHE) 고정된 이름으로 내보낸다. 굽는 잡이 부른다.
#   scripts/ci/e2e-images.sh load <받은 폴더>
#       폴더의 *.tar.zst 를 모두 docker 에 불러온다. e2e 조각이 부른다.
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
    out="${3:?출력 파일}"
    export CODEMIT_E2E_BACKEND_TAG="$TAG"
    C=(docker compose -p codemit-e2e-prebuilt -f docker/compose.dev.yaml -f docker/compose.ci.yaml)
    if [ -n "${CODEMIT_BK_CACHE:-}" ]; then C+=(-f docker/compose.ci-cache.yaml); fi
    C+=(-f docker/compose.ci-backend-shared.yaml -f docker/compose.ci-prebuilt.yaml)
    started=$SECONDS
    "${C[@]}" build "$service"
    echo "굽기 $((SECONDS - started))초"
    case "$service" in backend) image="codemit-e2e-backend:$TAG" ;; *) image="codemit-e2e-$service:$TAG" ;; esac
    docker image inspect "$image" >/dev/null
    started=$SECONDS
    mkdir -p "$(dirname "$out")"
    docker save "$image" | zstd -T0 -1 -q -o "$out"
    echo "내보내기 $((SECONDS - started))초, $(du -m "$out" | cut -f1)MB"
    ;;
  load)
    dir="${2:?받은 폴더}"
    started=$SECONDS
    found=0
    for f in "$dir"/*.tar.zst; do
      [ -e "$f" ] || continue
      found=1
      zstd -dc -T0 "$f" | docker load -q
    done
    [ "$found" = 1 ] || { echo "$dir 에 이미지가 없다"; exit 1; }
    echo "불러오기 $((SECONDS - started))초"
    ;;
  *)
    echo "사용: e2e-images.sh build <서비스> <파일> | load <폴더>" >&2
    exit 2
    ;;
esac
