# PR CI 가 home(Jenkins 내장 노드)에서 백엔드·단위 시험·생성물·문서 검사를 돌리는 이미지
# (2026-10-02, `Jenkinsfile.pr`·`scripts/ci/sub-checks.sh`).
#
# Jenkins 는 컨테이너 안에서 돌고 호스트 docker 를 쓴다 — 워크스페이스 경로가 호스트와
# 달라 bind mount 가 엉뚱한 곳을 본다(CLAUDE.md 「Jenkins 는 staging 배포 호스트에 있다」).
# 그래서 저장소를 이미지에 담아 그 안에서 돌린다. 그 컨테이너에는 node·pnpm·uv 도 없다.
#
# 바탕은 backend 이미지와 같은 uv 이미지이고(파이썬·uv 판이 같다), Node 는 앱 이미지와
# 같은 node:22 에서 가져온다.
# 두 단계다(#1572) — `deps`(의존만: 파이썬·node·pnpm 설치까지)와 그 위에 소스를 얹는 마지막 단계. PR 검사는 `deps` 를 레지스트리에서
# 받아(`CI_DEPS` 로 그 이미지를 준다) 소스만 얹는다 — 조각마다 굽지도, 굽는 잡을 기다리지도 않는다(scripts/ci/ci-image.sh).
# `deps` 에는 소스가 들어가지 않으니 그 이미지의 이름은 이 단계가 읽는 파일의 내용 해시다(scripts/ci/ci_deps_key.py).
ARG CI_DEPS=deps

FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS node

FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim@sha256:7cf77f594be8042dab6daa9fe326f90962252268b4f120a7f5dccce4d947e6c1 AS deps

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    XDG_CACHE_HOME=/opt/codemit-cache

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
# pango·harfbuzz-subset 은 상장 PDF 시험(#1126)이 쓴다 — backend.Dockerfile 과 같은 묶음.
RUN ln -s ../lib/node_modules/corepack/dist/corepack.js /usr/local/bin/corepack \
    && corepack enable \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /repo

# pnpm 본체는 package.json 의 packageManager 판만 보는 자기 층에서 받는다(#1606) — 층 캐시에 남고, 레지스트리가 멈추면 30초에 실패한다.
COPY package.json ./
RUN timeout 30 corepack install

# 의존이 같으면 이 두 층은 캐시에서 온다. 공용 키트 휠(#1553)은 backend/pyproject.toml 의 `../vendor/python/…` 자리다.
COPY vendor/python/sandcorp_kit-0.4.0-py3-none-any.whl vendor/python/
COPY backend/pyproject.toml backend/uv.lock backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    cd backend && uv sync --locked

# node_modules 도 의존이 같으면 캐시에서 온다(#1081) — 소스보다 먼저 워크스페이스 매니페스트만 넣고 설치한다.
# 워크스페이스에 패키지를 더하면 여기에도 더한다. 빠뜨리면 --frozen-lockfile 이 lockfile 과 어긋난다며 멈춘다.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY frontend/package.json frontend/
COPY operator/package.json operator/
COPY classroom/package.json classroom/
COPY packages/banned-words/package.json packages/banned-words/
COPY packages/bff-client/package.json packages/bff-client/
COPY packages/bff-shared/package.json packages/bff-shared/
COPY packages/markdown/package.json packages/markdown/
COPY packages/route-audit/package.json packages/route-audit/
RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile

FROM ${CI_DEPS}
# 시험이 도는 컨테이너는 pnpm 본체를 받지 않는다(#1606) — 위 층의 것이 없거나 판이 어긋나면 곧바로 실패한다.
ENV COREPACK_ENABLE_NETWORK=0
COPY . .
