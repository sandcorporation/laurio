# syntax=docker/dockerfile:1

# 운영자 앱(#63, ADR-0019/0021) 이미지. docker/frontend.Dockerfile과 같은
# 세 스테이지 구조를 그대로 따른다 — 두 앱이 같은 워크스페이스 멤버라서 install
# 레이어까지 동일하다. 차이는 어느 앱 디렉터리에서 build/dev를 도는지뿐이다.

FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS base
ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH \
    NEXT_TELEMETRY_DISABLED=1
RUN corepack enable

WORKDIR /app

# pnpm 본체는 package.json 의 packageManager 판만 보는 자기 층에서 받는다(#1606) — 층 캐시에 남고, 레지스트리가 멈추면 30초에 실패한다.
COPY package.json ./
RUN timeout 30 corepack install

COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY operator/package.json ./operator/package.json
COPY packages/bff-shared/package.json ./packages/bff-shared/package.json
COPY packages/bff-client/package.json ./packages/bff-client/package.json
# route-audit 는 테스트 전용 정적 분석 도구지만(#166) 여기 빠지면 안 된다 —
# 각 앱의 `lib/routes/allowlist.ts` 가 그 타입을 쓰므로 builder 의 타입 검사가
# 통째로 깨진다. runner 스테이지는 `.next/standalone` 만 가져가므로 실행
# 이미지에는 들어가지 않는다.
COPY packages/route-audit/package.json ./packages/route-audit/package.json
RUN --mount=type=cache,id=pnpm,target=/pnpm/store \
    pnpm install --frozen-lockfile

# ---- dev: 소스를 바인드 마운트하고 `next dev`로 돈다 (compose.dev.yaml이
# target: dev로 고른다). ----
FROM base AS dev
COPY operator/ ./operator/
COPY packages/bff-shared/ ./packages/bff-shared/
COPY packages/bff-client/ ./packages/bff-client/
COPY packages/route-audit/ ./packages/route-audit/
WORKDIR /app/operator
EXPOSE 3000
CMD ["pnpm", "dev"]

# ---- builder: 프로덕션 산출물을 만든다. ----
FROM base AS builder
COPY operator/ ./operator/
COPY packages/bff-shared/ ./packages/bff-shared/
COPY packages/bff-client/ ./packages/bff-client/
COPY packages/route-audit/ ./packages/route-audit/
WORKDIR /app/operator

RUN pnpm build

# ---- runner: staging/prod가 실제로 쓰는 얇은 이미지. ----
FROM node:22-bookworm-slim@sha256:e9f565d32859f0cbfb52125eafe8be39390f24dac302dc3cdf566e8ba3ab21ee AS runner
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

WORKDIR /app

RUN groupadd --system --gid 1001 nodejs \
    && useradd --system --uid 1001 --gid nodejs nextjs


COPY --from=builder --chown=nextjs:nodejs /app/operator/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/operator/.next/static ./operator/.next/static
# backend 가 응답할 때까지 기다렸다가 server.js 를 연다(#869) — 재부팅 때 콜드 스타트 틈의 500 을 막는다.
COPY --chown=nextjs:nodejs docker/entrypoint/wait-for-backend.cjs ./wait-for-backend.cjs

USER nextjs
EXPOSE 3000

# instrumentation.ts의 register()가 이 프로세스 시작 시 호출되므로, 배포
# 설정 가드는 여기서도 그대로 작동한다.
CMD ["node", "wait-for-backend.cjs", "operator/server.js"]
