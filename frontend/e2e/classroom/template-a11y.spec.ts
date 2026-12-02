import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 템플릿 공개·내리기·신고, 클래스 이름 저장 실패의 접근성(#1446, #1447 1-3·2-1·11).
// 렌더된 컨트롤의 초점·접근성 이름·상태 영역을 본다 — 구현 줄을 지우면 붉어져야 한다.

const API = "/api/backend/classroom";

// 두 세션을 오가는 시험이 있어 기본 3초는 콜드 스타트에 빠듯하다.
test.describe.configure({ timeout: 15_000 });

async function newClass(page: import("@playwright/test").Page, name: string) {
  const created = await classroomApi(page).post(`${API}/classes`, {
    data: { name, instructor_display_name: "김소유" },
  });
  expect(created.ok()).toBeTruthy();
  return (await created.json()).id as number;
}

test("공개자가 아닌 강사에게는 내리기 단추가 없고 공개한 사람만 보인다", async ({ page: coPage, browser }) => {
  let page = coPage;
  const stamp = `${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, `e2e-tpl-owner-${stamp}`);
  const classId = await newClass(page, `공개자 구분 ${stamp}`);
  const invite = await classroomApi(page).post(`${API}/classes/${classId}/co-instructor-invites`);
  const token = (await invite.json()).token as string;

  await page.context().clearCookies();
  await establishClassroomSession(page, `e2e-tpl-co-${stamp}`);
  const accepted = await classroomApi(page).post(`${API}/co-instructor-invites/${token}/accept`, {
    data: { display_name: "박공동" },
  });
  expect(accepted.ok()).toBeTruthy();
  const published = await classroomApi(page).post(`${API}/classes/${classId}/publish-template`, {
    data: { publisher_display_name: "박공동" },
  });
  expect(published.ok()).toBeTruthy();

  // 공개한 사람 — 내리기가 있다.
  await page.goto(`/classes/${classId}/settings#class-template`);
  await expect(page.getByRole("button", { name: "내리기" })).toBeVisible();

  // 소유자 — 공개자가 아니므로 단추 대신 공개한 사람. 세션이 다른 사람이라 새 컨텍스트로 연다.
  const ownerContext = await browser.newContext({ baseURL: test.info().project.use.baseURL });
  const ownerPage = await ownerContext.newPage();
  await establishClassroomSession(ownerPage, `e2e-tpl-owner-${stamp}`);
  page = ownerPage;
  await page.goto(`/classes/${classId}/settings#class-template`);
  await expect(page.getByTestId("publish-class-template-done")).toBeVisible();
  await expect(page.getByRole("button", { name: "내리기" })).toHaveCount(0);
  await expect(page.getByText("공개: 박공동")).toBeVisible();
});
