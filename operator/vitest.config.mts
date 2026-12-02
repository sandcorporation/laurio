// 순수 함수 시임(#160, ADR-0026) — 운영자 앱의 순수 모듈만 대상으로 한다.
//
// `environment: "node"`가 기본값이라 DOM 전역(window·document)이 애초에 없다 — 참조하는
// 순간 ReferenceError로 터진다. `pureModuleGuard()`가 react·next(next/server 제외)
// 임포트를 자리에서 거부한다(../vitest.shared.mts 주석 참고). 대상은 `lib/**` 아래의
// `*.test.ts`뿐이다 — e2e는 `frontend/e2e/operator/**/*.spec.ts`로 확장자 자체가
// 갈려 있어 이 러너와 절대 겹치지 않는다.
import { defineConfig } from "vitest/config";

import { pureModuleGuard } from "../vitest.shared.mts";

export default defineConfig({
  plugins: [pureModuleGuard()],
  test: {
    environment: "node",
    // 일꾼 하나 — 시험을 일꾼으로 갈라 돌리지 않는다(PR 검사 잡 하나는 3분 이하이고 시험을 쪼개 맞추지 않는다, docs/ops/ci-speed.md)
    maxWorkers: 1,
    include: ["lib/**/*.test.ts"],
  },
});
