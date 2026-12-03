// 순수 함수 시임(ADR-0026) — `detail` 번역처럼 react 없이 도는 파일만 대상으로 한다(#1390).
import { defineConfig } from "vitest/config";

import { pureModuleGuard } from "../../vitest.shared.mts";

export default defineConfig({
  plugins: [pureModuleGuard()],
  test: {
    environment: "node",
    // 일꾼 하나 — 시험을 일꾼으로 갈라 돌리지 않는다(PR 검사 잡 하나는 3분 이하이고 시험을 쪼개 맞추지 않는다, docs/ops/ci-speed.md)
    maxWorkers: 1,
    include: ["src/**/*.test.ts"],
  },
});
