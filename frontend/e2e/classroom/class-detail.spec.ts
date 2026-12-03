import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 클래스 상세 화면(시안 v2, #633). 판정 로직(집계·채점 상태 조건)은 백엔드 pytest 와 프런트
// 단위 시험이 고정하므로, 여기서 브라우저로 걷는 것은 화면의 두 갈래뿐이다 — 방금 연 클래스의
// 「시작하기」와, 문제·참여자가 생긴 뒤의 머리·가입 링크·표·「채점」 카드(키가 없는 상태).
// 준비는 API 로 직접 친다(ADR-0017/0021).

// 화면의 문구·카드·표·링크 이름은 컴포넌트 시험(`classroom/test/class-detail/class-detail.test.tsx`)이 본다.
// 여기서는 서버를 거쳐야 하는 두 가지만 본다 — 탭이 주소를 바꾸고, 가입 링크를 다시 뽑으면 주소가 바뀐다.
test("탭은 주소가 말하고, 가입 링크를 다시 뽑으면 주소가 바뀐다", async ({ page }) => {
  const seed = `class-detail-empty-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `방금 연 클래스 ${Date.now()}`, instructor_display_name: "강사" },
  });
  expect(created.ok()).toBeTruthy();
  const classId = (await created.json()).id as number;

  await page.goto(`/classes/${classId}`);
  const before = await page.getByTestId("join-link").innerText();
  await page.getByTestId("join-link-regenerate").click();
  await expect(page.getByTestId("join-link")).not.toHaveText(before);

  await page.getByTestId("detail-tab-instructors").click();
  await expect(page).toHaveURL(`/classes/${classId}?tab=instructors`);
  await page.getByTestId("detail-tab-participants").click();
  await expect(page).toHaveURL(`/classes/${classId}?tab=participants`);
});

test("긴 제목의 문제 표는 390px 에서 가로로 넘치지 않고, 중간 폭에서 옆 칸 밑으로 들어가지 않는다 (#983)", async ({ page }) => {
  const seed = `class-detail-width-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `폭 확인용 클래스 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const classId = (await created.json()).id as number;
  const titles = [
    "로그인과 회원가입 화면을 구현하고 세션 관리를 직접 작성하는 아주 긴 제목의 문제",
    "EmailVerificationAndPasswordResetFlowImplementationWithoutSpacesAtAll",
  ];
  for (const title of titles) {
    const response = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
      data: { title, submission_formats: ["repository"] },
    });
    const problemId = (await response.json()).id as number;
    await api.post(`/api/backend/classroom/classes/${classId}/problems/${problemId}/open`);
  }

  for (const width of [390, 1024, 1280, 1320, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/classes/${classId}`);
    await expect(page.getByTestId("problems-list")).toBeVisible();
    const measured = await page.evaluate(() => {
      const root = document.documentElement;
      const table = document.querySelector("[data-testid=problems-list]")!.closest("table")!;
      const side = table.closest(".min-w-0")?.nextElementSibling ?? null;
      const sideStyle = side ? getComputedStyle(side) : null;
      return {
        docOverflow: root.scrollWidth - window.innerWidth,
        tableRight: table.getBoundingClientRect().right,
        // 옆 칸이 한 열로 쌓이면(좁은 폭) 왼쪽 끝을 견줄 필요가 없다.
        sideLeft: side && sideStyle && side.getBoundingClientRect().top < table.getBoundingClientRect().bottom ? side.getBoundingClientRect().left : null,
      };
    });
    expect(measured.docOverflow, `${width}px 문서 가로 넘침`).toBeLessThanOrEqual(0);
    expect(measured.tableRight, `${width}px 표 오른쪽 끝`).toBeLessThanOrEqual(width);
    if (measured.sideLeft !== null) {
      expect(measured.tableRight, `${width}px 표가 옆 칸을 넘음`).toBeLessThanOrEqual(measured.sideLeft);
    }
  }
});
