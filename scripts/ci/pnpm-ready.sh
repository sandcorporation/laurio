#!/bin/bash
# 실행기에 `packageManager` 판 pnpm 을 갖춘다(#1606). pnpm 본체는 워크플로가 되살린 corepack 캐시(~/.cache/node/corepack)에서 온다.
#
# 캐시에 없을 때만 받고 30초로 끊는다 — corepack 은 응답 몸통이 멈추면 node 의 기본값 5분을 기다린다(실행 47024966489 의 e2e 잡이
# 시험 전에 그렇게 5분 46초를 썼다). 갖춘 뒤에는 GITHUB_ENV 에 COREPACK_ENABLE_NETWORK=0 을 남겨 이 잡의 뒤 단계(e2e.sh 의 호스트
# 설치·Playwright 컨테이너)가 pnpm 을 다시 받지 않고, 캐시가 어긋나면 곧바로 실패한다.
set -euo pipefail
cd "$(dirname "$0")/../.."
limit="${CODEMIT_PNPM_FETCH_LIMIT:-30}"

corepack enable
if ! COREPACK_ENABLE_NETWORK=0 corepack install >/dev/null 2>&1; then
  echo "corepack 캐시에 pnpm 이 없다 — 받는다(${limit}초 한도)"
  timeout "$limit" corepack install || {
    echo "::error::pnpm 을 ${limit}초 안에 받지 못했다(npm 레지스트리)"
    exit 1
  }
fi
if [ -n "${GITHUB_ENV:-}" ]; then echo "COREPACK_ENABLE_NETWORK=0" >>"$GITHUB_ENV"; fi
echo "pnpm $(COREPACK_ENABLE_NETWORK=0 pnpm --version)"
