// 두 시임을 한 러너에 둔다.
//
// - `pure`: 순수 함수 시임(ADR-0026) — `lib/**/*.test.ts`. node 환경에 react·next 임포트 가드가
//   그대로 걸린다.
// - `components`: 컴포넌트 시험 층(ADR-0086) — `test/**/*.test.tsx`, jsdom. 가드를 쓰지 않는다.
//
// 쪼개지 않는다(대표 2026-12-02): 파일도 시험도 한 일꾼에서 차례로 돈다.
import { defineConfig } from "vitest/config";

import { pureModuleGuard } from "../vitest.shared.mts";

export default defineConfig({
  test: {
    maxWorkers: 1,
    fileParallelism: false,
    projects: [
      {
        plugins: [pureModuleGuard()],
        test: {
          name: "pure",
          environment: "node",
          include: ["lib/**/*.test.ts"],
        },
      },
      {
        resolve: { alias: { "@": new URL(".", import.meta.url).pathname } },
        oxc: { jsx: { runtime: "automatic" } },
        test: {
          name: "components",
          environment: "jsdom",
          include: ["test/**/*.test.tsx"],
          setupFiles: ["./test/setup.tsx"],
        },
      },
    ],
  },
});
