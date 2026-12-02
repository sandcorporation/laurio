import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 제출이 없는 클래스를 강사가 지운다 (#330).
//
// 이 플랫폼의 첫 진짜 삭제(하드 딜리트)다 — 되돌릴 수 없고, 잘못 누르면 문제·
// 체크리스트·참여자 가입이 통째로 사라진다. 백엔드 pytest가 판정 로직(제출
// 유무·소유권·cascade·템플릿 독립성)을 이미 고정하므로, 여기서 브라우저로
// 걷는 것은 화면의 확인 절차(이름을 다시 쳐야 눌린다)와 두 상태(가능/불가능)가
// 실제로 다르게 보이는지뿐이다 — 시임 규약(ADR-0017/0021)대로 준비 단계는
// `request`로 API를 직접 친다.

test("제출이 없는 클래스는 이름을 다시 쳐야 지워지고, 지우면 목록에서 사라진다", async ({
  page,
}) => {
  const seed = `class-deletion-${test.info().workerIndex}-${Date.now()}`;
  const className = `삭제 테스트 클래스 ${Date.now()}`;

  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const classResponse = await api.post("/api/backend/classroom/classes", {
    data: { name: className, instructor_display_name: "강사" },
  });
  expect(classResponse.ok()).toBeTruthy();
  const classId = (await classResponse.json()).id as number;

  const problemResponse = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title: "1주차", submission_formats: ["repository"] },
  });
  expect(problemResponse.ok()).toBeTruthy();
  const problemId = (await problemResponse.json()).id as number;
  await api.post(
    `/api/backend/classroom/classes/${classId}/problems/${problemId}/checklist-items`,
    { data: { label: "통과 조건", required: true } },
  );

  await page.goto(`/classes/${classId}/settings`);
  await page.getByTestId("delete-class-open").click();

  // 경고 문구·입력칸 설명·잘못된 이름에서 꺼져 있음은 컴포넌트 시험(`classroom/test/settings/delete-class.test.tsx`)이 본다.
  await page.getByTestId("delete-class-confirm-input").fill(className);
  await page.getByTestId("delete-class-confirm").click();

  await expect(page).toHaveURL("/");
  await expect(page.getByTestId(`classroom-row-${classId}`)).toHaveCount(0);
});

// 초점·입력칸 설명은 컴포넌트 시험이 본다. 입력칸이 실제로 화면 안에 들어오는지는 레이아웃이 있어야 안다(jsdom 불가).
test("삭제 확인을 열면 이름 입력칸이 화면 안에 들어온다 (#1517)", async ({ page }) => {
  const seed = `class-deletion-viewport-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);
  const classResponse = await api.post("/api/backend/classroom/classes", {
    data: { name: `화면 클래스 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const classId = (await classResponse.json()).id as number;

  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 700 }]) {
    await page.setViewportSize(viewport);
    await page.goto(`/classes/${classId}/settings`);
    await page.getByTestId("delete-class-open").click();
    await expect(page.locator("#delete-class-confirm-input")).toBeInViewport();
  }
});

test("삭제가 끝나 목록으로 가면 초점이 body 에 남지 않는다 (#1517)", async ({ page }) => {
  const seed = `class-deletion-after-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);
  const name = `삭제 뒤 초점 ${Date.now()}`;
  const classId = (await (await api.post("/api/backend/classroom/classes", { data: { name, instructor_display_name: "강사" } })).json()).id as number;
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto(`/classes/${classId}/settings`);
  await page.getByTestId("delete-class-open").click();
  await page.getByTestId("delete-class-confirm-input").fill(name);
  await page.getByTestId("delete-class-confirm").press("Enter");
  await expect(page).toHaveURL("/");
  await expect(page.getByTestId("classroom-home-heading")).toBeFocused();
});
