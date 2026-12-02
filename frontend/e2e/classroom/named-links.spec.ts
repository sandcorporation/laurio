import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 12차 사용 리뷰 #1492-4 — 줄마다 같은 글자의 링크는 접근성 이름에 대상이 있다(보이는 글자는 이름의 앞머리 그대로).
test("템플릿 목록의 「미리보기」 링크가 템플릿 이름을 이름에 담는다", async ({ page }) => {
  const stamp = `${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, `named-links-tpl-${stamp}`);
  const api = classroomApi(page);
  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `템플릿 링크 ${stamp}`, instructor_display_name: "강사" },
  });
  const classId = (await created.json()).id as number;
  const title = `공개 문제 ${stamp}`;
  const made = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title, submission_formats: ["repository"] },
  });
  const problemId = (await made.json()).id as number;
  const published = await api.post(
    `/api/backend/classroom/classes/${classId}/problems/${problemId}/publish-template`,
    { data: { publisher_display_name: "공유하는 강사" } },
  );
  expect(published.ok()).toBeTruthy();

  await page.goto("/templates");
  const preview = page.getByRole("link", { name: `미리보기 ${title}`, exact: true });
  await expect(preview).toHaveText("미리보기");
});
