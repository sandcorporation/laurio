import { expect, test } from "@playwright/test";

import {
  classroomApi,
  establishClassroomSession,
} from "./lib/cross-app-session";

// 강의실 알림 목록의 빈 상태는 강사인 클래스가 있든 없든 「아직 알림이 없습니다.」 한 줄이다
// (#1389 시나리오 1·1-2). 강사 여부를 판정하는 동안의 대기 문구도, 언제 채워지는지 말하는 꼬리도 없다.

async function openEmptyList(page: import("@playwright/test").Page) {
  await page.goto("/notifications");
  // 빈 목록의 한 줄(문구·대기 문구 없음)은 컴포넌트 시험(`classroom/test/notifications/notifications.test.tsx`)이 본다.
  await expect(page.getByTestId("notifications-heading")).toBeVisible();
}

test("다른 탭에서 로그아웃하고 알림 탭으로 돌아오면 이전 목록이 남지 않는다", async ({
  page,
}) => {
  await establishClassroomSession(
    page,
    `e2e-notifications-logout-${test.info().workerIndex}-${Date.now()}`,
  );
  await openEmptyList(page);

  // 다른 탭의 로그아웃 — 같은 쿠키 저장소를 쓰는 요청이라 이 탭은 알지 못한다.
  const loggedOut = await classroomApi(page).post("/api/auth/logout");
  expect(loggedOut.ok()).toBeTruthy();
  const toLogin = page.waitForRequest(
    (request) => request.isNavigationRequest() && new URL(request.url()).pathname === "/login",
    { timeout: 2_000 },
  );
  // 헤드리스는 창 전환을 흉내 내지 못한다 — 돌아올 때 브라우저가 내는 사건을 직접 낸다.
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await toLogin;
});

test("다른 탭에서 계정을 바꾸고 알림 탭으로 돌아오면 화면을 새로 읽는다", async ({
  page,
}) => {
  const stamp = `${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, `e2e-notifications-switch-a-${stamp}`);
  await openEmptyList(page);

  await establishClassroomSession(page, `e2e-notifications-switch-b-${stamp}`);
  const reloaded = page.waitForRequest(
    (request) => request.isNavigationRequest() && new URL(request.url()).pathname === "/notifications",
    { timeout: 2_000 },
  );
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await reloaded;
});
