// 순수 함수 시임 — 공개 앱·운영자 앱의 vitest.config.mts와 같은 규약이다.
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
