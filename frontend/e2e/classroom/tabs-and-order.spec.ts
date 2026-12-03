import { expect, test, type Page } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 11차 사용 리뷰 #1478 1·2·6 — 탭 목록의 화살표 키(WAI-ARIA 탭 규약), 390px 가져오기 시트, 문제 순서 이동 안내.

async function newClass(page: Page, label: string) {
  await establishClassroomSession(page, `${label}-${test.info().workerIndex}-${Date.now()}`);
  const api = classroomApi(page);
  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `${label} ${Date.now()}`, instructor_display_name: "강사" },
  });
  expect(created.ok()).toBeTruthy();
  return { api, classId: (await created.json()).id as number };
}

async function newProblem(api: ReturnType<typeof classroomApi>, classId: number, title: string) {
  const response = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title, submission_formats: ["repository"] },
  });
  const problemId = (await response.json()).id as number;
  await api.post(`/api/backend/classroom/classes/${classId}/problems/${problemId}/open`);
  return problemId;
}

test("390px 에서 가져오기 시트의 탭이 잘리지 않고, 문제를 골라도 목록이 한 줄로 줄지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 667 });
  const { api, classId } = await newClass(page, "시트 390 원본");
  const longDescription = Array.from({ length: 30 }, (_, i) => `설명 ${i + 1}번째 줄입니다.`).join("\n\n");
  for (let i = 1; i <= 8; i++) {
    const response = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
      data: { title: `가져올 문제 ${i}`, description: longDescription, submission_formats: ["repository"] },
    });
    expect(response.ok()).toBeTruthy();
  }
  const target = await api.post("/api/backend/classroom/classes", {
    data: { name: `시트 390 대상 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const targetId = (await target.json()).id as number;

  await page.goto(`/classes/${targetId}/problems/new`);
  await page.getByTestId("open-problem-import").click();
  const dialog = page.getByTestId("problem-import-sheet");
  const box = (await dialog.boundingBox())!;
  const tablist = page.getByRole("tablist", { name: "가져올 곳" });
  expect(await tablist.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
  for (const name of ["공개된 문제", "내가 올린 것", "다른 클래스", "공모전"]) {
    const tab = page.getByRole("tab", { name });
    await expect(tab).toBeVisible();
    const tabBox = (await tab.boundingBox())!;
    expect(tabBox.x).toBeGreaterThanOrEqual(box.x - 0.5);
    expect(tabBox.x + tabBox.width).toBeLessThanOrEqual(box.x + box.width + 0.5);
  }

  await page.getByRole("tab", { name: "다른 클래스" }).click();
  const rows = page.locator("[data-testid^=problem-import-row-other-classes-]");
  await expect(rows).toHaveCount(8);
  await rows.first().check();
  await expect(page.getByTestId("problem-import-preview-title")).toBeVisible();
  const list = (await rows.first().locator("xpath=ancestor::div[contains(@class,'overflow-y-auto')][1]").boundingBox())!;
  expect(list.height).toBeGreaterThanOrEqual(120);
  // 방향을 가리키는 말이 없다 — 390 에서는 목록이 위에 있다.
  await expect(dialog).not.toContainText("왼쪽");
});
