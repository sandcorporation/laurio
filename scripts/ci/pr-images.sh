#!/bin/bash
# PR 검사 이미지를 레지스트리로 넘기는 한 자리(#1572) — 굽는 잡이 올리고 조각이 받는다. 조각 사이에 아티팩트를 주고받지 않는다
# (500MB 를 받는 데 6~93초가 흔들렸고, 압축 풀기·불러오기가 20초 더 들었다).
#
#   pr-images.sh repo                  패키지 이름(ghcr.io/<소유자>/pr-images)
#   pr-images.sh login                 GITHUB_TOKEN 으로 로그인(토큰은 stdin 으로만). 실패해도 0 — 읽기는 로그인 없이도 될 수 있다
#   pr-images.sh have <태그>            레지스트리에 그 태그가 있으면 0
#   pr-images.sh push <로컬 이미지> <태그>
#   pr-images.sh pull <태그> <로컬 이미지>
#   pr-images.sh ci-tag                CI `deps` 이미지의 태그 — `ci-deps-<내용 해시>`
#   pr-images.sh e2e-tag <서비스>       e2e 이미지의 태그 — `e2e-<서비스>-<빌드 문맥 해시>`
#
# 태그는 내용 해시라 같은 입력은 같은 태그다 — 굽는 잡은 이미 있는 태그를 다시 굽지 않고, PR 사이·실행 사이에 나눠 쓴다.
# 하나의 패키지에 태그만 달리한다(서비스마다 패키지를 만들지 않는다 — 패키지는 공개라 받기는 로그인 없이도 된다). 쓰기는 `packages: write` 를 준 굽는 잡만 한다 —
# 새 secret·토큰은 없고, 포크 PR 은 쓰기 토큰이 없어 읽기만 한다(없으면 조각이 직접 굽는다).
set -uo pipefail
cd "$(dirname "$0")/../.."

owner="${GITHUB_REPOSITORY_OWNER:-}"
[ -n "$owner" ] || owner="$(git remote get-url origin 2>/dev/null | sed -E 's#.*[:/]([^/]+)/[^/]+$#\1#')"
repo="${CODEMIT_PR_IMAGES_REPO:-ghcr.io/$(printf '%s' "$owner" | tr 'A-Z' 'a-z')/pr-images}"

# e2e 이미지의 빌드 문맥 해시 + 그 이미지를 정하는 compose 겹치기 파일들(타깃·인자가 거기 있다)
e2e_key() {
  local ctx compose
  if [ "$1" = db ]; then
    # 마이그레이션이 적용된 DB(#1572) — 마이그레이션 파일의 내용이 같으면 같은 DB 다(git 객체 해시)
    ctx=$(git ls-files -s -- 'backend/*/migrations/*.py' | sha256sum | cut -c1-24)
  else
    ctx=$(python3 scripts/ci/image_context.py hash "$1" amd64) || return 1
  fi
  compose=$(cat docker/compose.dev.yaml docker/compose.ci.yaml docker/compose.ci-cache.yaml docker/compose.ci-backend-shared.yaml docker/compose.ci-prebuilt.yaml docker/compose.ci-db.yaml | sha256sum | cut -c1-8)
  echo "$ctx-$compose"
}

# 레지스트리 요청은 가끔 EOF 로 끊긴다(#1572 첫 실행에서 올리기 하나가 그래서 실패해 실행이 취소됐다) — 다섯 번까지 다시 한다(3·6·9·12초 쉬고)
retry() {
  local n
  for n in 1 2 3 4 5; do
    "$@" && return 0
    [ "$n" -lt 5 ] || break
    echo "다시 시도($n/5): $*" >&2
    sleep $((n * 3))
  done
  return 1
}

case "${1:-}" in
  repo) echo "$repo" ;;
  login)
    [ -n "${GH_TOKEN:-}" ] || { echo "GH_TOKEN 이 없다 — 로그인하지 않는다(읽기만)"; exit 0; }
    printf '%s' "$GH_TOKEN" | docker login ghcr.io -u "${GITHUB_ACTOR:-github-actions}" --password-stdin >/dev/null 2>&1 \
      && echo "ghcr 로그인" || echo "ghcr 로그인 실패 — 읽기만 시도한다"
    exit 0
    ;;
  have) docker manifest inspect "$repo:${2:?태그}" >/dev/null 2>&1 ;;
  push)
    docker tag "${2:?로컬 이미지}" "$repo:${3:?태그}" && retry docker push -q "$repo:$3" >/dev/null
    ;;
  pull)
    started=$SECONDS
    retry docker pull -q "$repo:${2:?태그}" >/dev/null && docker tag "$repo:$2" "${3:?로컬 이미지}" \
      && echo "받음 $2 ($((SECONDS - started))초)"
    ;;
  ci-tag) echo "ci-deps-$(python3 scripts/ci/ci_deps_key.py)" ;;
  e2e-tag) echo "e2e-${2:?서비스}-$(e2e_key "$2")" ;;
  *)
    sed -n '2,15p' "$0" >&2
    exit 2
    ;;
esac
