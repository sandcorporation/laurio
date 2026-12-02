import { type BrowserContext, expect, test } from "@playwright/test";

import { runSeed } from "../lib/seed-http";
import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 「최근 제출」의 「전체」 → 「제출」 화면, 「채점 실패」 시도의 「다시 채점」(#1317). 확인 창을 거쳐 걸면
// 상주 grader 가 정정을 돌리고 화면이 신호로 다시 읽으며, 새로고침해도 그 줄은 정정된 판정(통과)이고 버튼이 없다.
// 「채점 실패」 점수는 흉내 채점기가 내지 않으므로 키 없이 낸 시도(채점 대기)에 시드로 심고, 그 뒤에 키를 넣는다 —
// 정정은 키가 있어야 돈다. 체크리스트 문구를 저장소 URL 에 심어 두면 흉내 채점기가 통과시킨다.
// 준비(클래스·제출·시드·키)는 시험 한도(3초) 밖 beforeAll 에서 한다 — 한 시험으로 걸으면 CI 에서 3초를 넘었다.
test.describe.configure({ mode: "serial" });

type State = Awaited<ReturnType<BrowserContext["storageState"]>>;
let ownerState: State;
let classId: number;
let submissionId: number;
let secondSubmissionId: number;
// 연 단추가 사라진 뒤 그만두는 시험 둘이 각자 쓴다(다시 채점을 걸면 그 단추는 없어진다).
const goneOpenerIds: Record<"Escape" | "취소 단추", number> = { Escape: 0, "취소 단추": 0 };

test.beforeAll(async ({ browser }) => {
  test.setTimeout(30_000);
  const seed = `class-attempts-regrade-${test.info().workerIndex}-${Date.now()}`;
  const marker = `codemit-e2e-marker-${test.info().workerIndex}-${Date.now()}`;

  const owner = await browser.newContext();
  const ownerPage = await owner.newPage();
  await establishClassroomSession(ownerPage, seed);
  const api = classroomApi(ownerPage);
  classId = (
    await (
      await api.post("/api/backend/classroom/classes", {
        data: { name: `다시 채점 ${Date.now()}`, instructor_display_name: "강사" },
      })
    ).json()
  ).id as number;
  const problemId = (
    await (
      await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
        data: { title: "1주차", submission_formats: ["repository"] },
      })
    ).json()
  ).id as number;
  const base = `/api/backend/classroom/classes/${classId}/problems/${problemId}`;
  await api.post(`${base}/checklist-items`, { data: { label: marker, required: true } });
  await api.post(`${base}/open`);
  const joinCode = (await (await api.get(`/api/backend/classroom/classes/${classId}`)).json()).join_code as string;

  const member = await browser.newContext();
  const memberPage = await member.newPage();
  await establishClassroomSession(memberPage, `${seed}-a`);
  const memberApi = classroomApi(memberPage);
  await memberApi.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "서지우" } });
  const submitted = await memberApi.post(`${base}/submissions`, {
    data: { value: `https://github.com/octocat/${marker}`, submission_format: "repository" },
  });
  expect(submitted.ok()).toBeTruthy();
  submissionId = (await submitted.json()).id as number;
  await member.close();
  // 둘째 시도 — 다른 탭 갱신 시험이 쓴다(첫째는 뒤 시험이 다시 채점한다).
  const second = await browser.newContext();
  const secondPage = await second.newPage();
  await establishClassroomSession(secondPage, `${seed}-b`);
  const secondApi = classroomApi(secondPage);
  await secondApi.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "민하준" } });
  const secondSubmitted = await secondApi.post(`${base}/submissions`, {
    data: { value: `https://github.com/octocat/${marker}`, submission_format: "repository" },
  });
  expect(secondSubmitted.ok()).toBeTruthy();
  secondSubmissionId = (await secondSubmitted.json()).id as number;
  await second.close();
  for (const [how, name] of [["Escape", "오세린"], ["취소 단추", "문도현"]] as const) {
    const ctx = await browser.newContext();
    const ctxPage = await ctx.newPage();
    await establishClassroomSession(ctxPage, `${seed}-${how === "Escape" ? "c" : "d"}`);
    const ctxApi = classroomApi(ctxPage);
    await ctxApi.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: name } });
    const made = await ctxApi.post(`${base}/submissions`, {
      data: { value: `https://github.com/octocat/${marker}`, submission_format: "repository" },
    });
    expect(made.ok()).toBeTruthy();
    goneOpenerIds[how] = (await made.json()).id as number;
    await ctx.close();
    await runSeed("classroom-failed-score", { submission_id: goneOpenerIds[how] });
  }
  await runSeed("classroom-failed-score", { submission_id: submissionId });
  await runSeed("classroom-failed-score", { submission_id: secondSubmissionId });

  expect(
    (await api.put(`/api/backend/classroom/classes/${classId}/openai-key`, { data: { api_key: "sk-e2e-test-key" } })).ok(),
  ).toBeTruthy();
  ownerState = await owner.storageState();
  await owner.close();
});

// 제출 화면·확인 창의 문구·초점·금액·판정 펼침은 컴포넌트 시험(`classroom/test/submissions/regrade.test.tsx`)이 본다.
// 여기에는 다른 탭의 다시 채점이 신호로 화면을 바꾸는 것(실시간)과 걸고 나서 새로고침해도 정정된 판정인 것(흐름)만 남긴다.

// 조회 중 원래 단추가 다른 탭의 다시 채점으로 사라진 뒤 그만두면 — 클릭이든 Escape 든 초점은 제목으로 간다(#1503 ④).
for (const how of ["Escape", "취소 단추"] as const) {
  test(`금액 조회 중 연 단추가 사라진 뒤 ${how}로 그만두면 초점이 제목으로 간다`, async ({ browser }) => {
    const page = await (await browser.newContext({ storageState: ownerState })).newPage();
    await page.route("**/scoring-calculator**", async (route) => {
      await new Promise(() => {});
      await route.continue();
    });
    await page.goto(`/classes/${classId}/submissions`);
    const opener = page.getByTestId(`regrade-${goneOpenerIds[how]}`);
    await opener.focus();
    await page.keyboard.press("Enter");
    const loading = page.getByRole("status").filter({ hasText: "예상 금액을 불러오는 중" });
    await expect(loading).toBeVisible();

    const other = await (await browser.newContext({ storageState: ownerState })).newPage();
    await other.goto(`/classes/${classId}/submissions`);
    const response = await classroomApi(other).post(`/api/backend/classroom/classes/${classId}/score-corrections`, {
      data: { submission_ids: [goneOpenerIds[how]] },
    });
    expect(response.ok()).toBeTruthy();
    await expect(opener).toHaveCount(0);

    if (how === "Escape") await page.keyboard.press("Escape");
    else await loading.getByRole("button", { name: "취소" }).click();
    await expect(loading).toHaveCount(0);
    await expect(page.getByTestId("class-attempts-heading")).toBeFocused();
  });
}

// 창을 연 동안 다른 탭이 같은 시도를 다시 채점하면 원래 단추가 사라진다 — 취소해도 초점은 body 로 빠지지 않고 제목에 간다(#1484 ①).
test("「다시 채점」 창을 연 동안 다른 탭이 같은 시도를 다시 채점해 단추가 사라져도, 취소하면 초점이 제목으로 간다", async ({ browser }) => {
  const page = await (await browser.newContext({ storageState: ownerState })).newPage();
  await page.goto(`/classes/${classId}/submissions`);
  const opener = page.getByTestId(`regrade-${secondSubmissionId}`);
  await opener.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "다시 채점" });
  await expect(dialog).toBeVisible();

  const other = await (await browser.newContext({ storageState: ownerState })).newPage();
  await other.goto(`/classes/${classId}/submissions`);
  const response = await classroomApi(other).post(`/api/backend/classroom/classes/${classId}/score-corrections`, {
    data: { submission_ids: [secondSubmissionId] },
  });
  expect(response.ok()).toBeTruthy();

  await expect(opener).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("class-attempts-heading")).toBeFocused();
  expect(await page.evaluate(() => document.activeElement !== document.body)).toBe(true);
});

test("「다시 채점」은 확인 창을 거쳐 걸리고, 새로고침 뒤 그 줄은 정정된 판정이며 버튼이 없다", async ({ browser }) => {
  const page = await (await browser.newContext({ storageState: ownerState })).newPage();
  await page.goto(`/classes/${classId}/submissions`);
  const row = page.getByTestId(`class-attempt-${submissionId}`);
  await expect(row).toContainText("채점 실패");

  await page.getByTestId(`regrade-${submissionId}`).click();
  await page.getByTestId("regrade-confirm").click();

  // 정정이 끝나면 grader 가 attempt-scored 를 내고 화면이 다시 읽는다 — 그다음 새로고침해도 그대로다.
  await expect(page.getByTestId(`regrade-${submissionId}`)).toHaveCount(0);
  await expect(row).not.toContainText("채점 실패");
  // 단추가 사라진 뒤에도 초점은 제목에 있다 — body 로 빠지지 않는다(#1471 ④).
  await expect(page.getByTestId("class-attempts-heading")).toBeFocused();
  await page.reload();
  await expect(row).toContainText("통과");
  await expect(row).not.toContainText("채점 실패");
  await expect(page.getByTestId(`regrade-${submissionId}`)).toHaveCount(0);
});
