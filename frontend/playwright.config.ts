import { defineConfig, devices } from "@playwright/test";

// ADR-0021(ADR-0017 개정) — 이 프로젝트의 프론트엔드 테스트 시임은 **앱마다 실행
// 중인 Next 앱 하나**다. 앱이 둘(공개 앱·운영자 앱)이 됐지만 그 아래로 내려가는
// 컴포넌트 테스트·모킹은 여전히 없다 — Playwright 프로젝트를 둘로 나눠 한 번의
// 실행으로 둘 다 검증한다.
//
// 그래서 여기에는 `webServer` 블록이 없다. 테스트가 앱의 수명을 소유하지 않는다는
// 뜻이며, 의도적이다. 앱은 compose 로 띄우고 테스트는 그걸 친다:
//
//   docker compose -f docker/compose.dev.yaml up -d
//   pnpm --dir frontend test
//
// 브라우저가 필요한 것은 `page` 로, 아닌 것(라우트 핸들러·프록시 허용목록·Origin
// 검증)은 raw `request` 로 친다 — 같은 시임, 같은 입구다.
//
// 스펙 파일은 앱별로 디렉터리로 갈린다: 공개 앱은 `e2e/*.spec.ts`(기존과 동일),
// 운영자 앱은 `e2e/operator/*.spec.ts`. 프로젝트마다 자기 testDir 과 baseURL 을
// 갖는다 — 허용목록의 내용이 앱마다 갈려 있다는 사실(ADR-0021)이 여기서도 같은
// 모양으로 반복된다.

// **로컬 실행은 `scripts/test.sh e2e` 를 거쳐야만 한다**(2026-10-02) — 그 스크립트가 기계 전체 동시
// 둘·코어 1/3 을 지키고, 이 워크트리 코드로 구운 프로덕션 이미지 스택을 띄운다. 칸을 잡은 뒤
// `CODEMIT_TEST_ENTRY` 를 내보낸다. CI(Jenkins 의 scripts/ci/e2e.sh)도 같은 표식을 준다.
if (!process.env.CI && !process.env.CODEMIT_TEST_ENTRY) {
  throw new Error(
    "로컬 e2e 는 scripts/test.sh e2e 로만 돌린다 — 예) scripts/test.sh e2e --project=operator e2e/operator/appeals.spec.ts",
  );
}

const publicBaseURL = process.env.CODEMIT_E2E_BASE_URL ?? "http://127.0.0.1:53000";
const operatorBaseURL = process.env.CODEMIT_OPERATOR_E2E_BASE_URL ?? "http://127.0.0.1:53001";
const classroomBaseURL = process.env.CODEMIT_CLASSROOM_E2E_BASE_URL ?? "http://127.0.0.1:53002";

export default defineConfig({
  // 운영자 큐 시드가 "이번 실행"과 "이전 실행"을 구별할 토큰을 스위트 시작 시
  // 한 번 발급한다(코드리뷰 지적, #70 — e2e/lib/run-id.ts 상단 주석 참고).
  globalSetup: require.resolve("./e2e/global-setup.ts"),
  fullyParallel: true,
  // **일꾼 하나다** — 시험을 일꾼으로 갈라 돌리지 않는다(PR 검사 잡 하나는 3분 이하이고 그 한도는 시험·준비를 줄여 맞춘다, docs/ops/ci-speed.md).
  // 환경변수로 늘리는 길도 없다. 예전(#104)에는 워커 여럿으로 돌았고 `@exclusive` 둘째 패스(scripts/e2e-two-pass.sh)가 전역 상태를 건드리는 스펙을
  // 하나만 돌리는 보장을 졌다 — 그 두 패스는 그대로다. 시드 충돌을 막던 워커별 네임스페이스(e2e/lib/seed.ts 의 workerNamespace)도 남는다(일꾼 하나면 하나뿐).
  workers: 1,
  forbidOnly: !!process.env.CI,
  // **재시도하지 않는다**(2026-10-02). 예전에는 CI 에서 한 번 재시도했는데, 그것이
  // 흔들리는 시험을 초록으로 덮었다 — 강의실 「죽은 세션」 시험이 30초 타임아웃으로
  // 떨어졌다가 재시도로 통과한 것이 로그에만 남아 아무도 보지 못했다. 흔들리는
  // 시험은 지우지 않고 그 자리에서 원인을 고친다.
  retries: 0,
  // **시험 하나는 3초 안에 끝난다**(앞뒤 걸이 포함, 2026-10-02). 넘으면 한도를
  // 늘리지 않고 원인을 줄인다 — 준비는 화면이 아니라 API 로, 기다림은 시간이 아니라
  // 사건으로 한다.
  timeout: 3_000,
  // PLAYWRIGHT_JSON_OUTPUT_FILE 가 있으면 시험 시간 리포트도 남긴다(#1112) — e2e-two-pass.sh 가 패스마다 정한다.
  // 느린 시험 상위를 가려 줄일 몫을 정하는 데 쓴다(docs/ops/ci-speed.md) — 시험을 조각으로 나누는 데 쓰지 않는다.
  reporter: [
    ...(process.env.CI ? ([["github"], ["list"]] as const) : ([["list"]] as const)),
    ...(process.env.PLAYWRIGHT_JSON_OUTPUT_FILE ? ([["json"]] as const) : []),
  ],
  use: {
    // 재시도가 없으니 "on-first-retry" 는 영영 남지 않는다 — 실패한 시험의 것만 남긴다.
    trace: "retain-on-failure",
    // 브라우저는 루프백 밖의 이름을 풀지 못한다 — 외부 글꼴·스크립트·영상이 느리거나 죽어도 시험 시간이 흔들리지 않는다.
    launchOptions: { args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost, EXCLUDE [::1]"] },
  },
  projects: [
    {
      name: "public",
      testDir: "./e2e",
      testIgnore: ["**/operator/**", "**/classroom/**"],
      use: { ...devices["Desktop Chrome"], baseURL: publicBaseURL },
    },
    {
      name: "operator",
      testDir: "./e2e/operator",
      use: { ...devices["Desktop Chrome"], baseURL: operatorBaseURL },
    },
    {
      name: "classroom",
      testDir: "./e2e/classroom",
      use: { ...devices["Desktop Chrome"], baseURL: classroomBaseURL },
    },
  ],
});
