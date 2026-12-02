import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 클래스 상세의 참여자 탭(시안 v2, #634). 명단과 격자를 합친 한 표에서 내보내기까지 간다:
// ⋮ → 내보내기 → 확인 → 새로고침해도 「내보냄」. 내보내기는 서버 상태를 바꾸므로 화면만 보고 끝내지
// 않는다. 칸 모양·달성률 색 같은 판정은 백엔드 pytest 와 단위 시험이 고정한다. 준비는 API 로 직접 친다.

test("참여자 탭 — 한 표에서 가입일·통과 n/N 을 보고 내보내면 새로고침해도 내보냄이다", async ({ page }) => {
  const seed = `participants-tab-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `참여자 탭 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const classId = (await created.json()).id as number;
  const joinCode = (await (await api.get(`/api/backend/classroom/classes/${classId}`)).json()).join_code as string;
  const problemResponse = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title: "참여자 탭 문제", submission_formats: ["repository"] },
  });
  const problemId = (await problemResponse.json()).id as number;
  await api.post(`/api/backend/classroom/classes/${classId}/problems/${problemId}/checklist-items`, {
    data: { label: "통과 조건", required: true },
  });
  await api.post(`/api/backend/classroom/classes/${classId}/problems/${problemId}/open`);
  await page.context().clearCookies();
  await establishClassroomSession(page, `${seed}-participant`);
  const joined = await api.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "나가는사람" } });
  expect(joined.ok()).toBeTruthy();
  await page.context().clearCookies();
  await establishClassroomSession(page, seed);

  await page.goto(`/classes/${classId}?tab=participants`);
  const members = (await (await api.get(`/api/backend/classroom/classes/${classId}/members`)).json()) as {
    id: number;
    display_name: string;
  }[];
  const memberId = members.find((m) => m.display_name === "나가는사람")!.id;
  // 칸·범례·확인창의 문구와 이름은 컴포넌트 시험(`classroom/test/participants/participants-tab.test.tsx`)이 본다.
  // 범례는 긴 표 아래가 아니라 위에 있다(#1422) — 자리는 레이아웃이 있어야 안다.
  await expect(page.getByTestId("participants-legend")).toBeVisible();
  const legendTop = (await page.getByTestId("participants-legend").boundingBox())!.y;
  const tableTop = (await page.getByTestId("participants-table").boundingBox())!.y;
  expect(legendTop).toBeLessThan(tableTop);

  await page.getByTestId(`participant-row-${memberId}-menu`).click();
  await page.getByTestId(`participant-row-${memberId}-expel`).click();
  await page.getByTestId("expel-confirm").click();
  await expect(page.getByTestId(`participant-row-${memberId}-expelled-badge`)).toBeVisible();

  await page.reload();
  await expect(page.getByTestId(`participant-row-${memberId}-expelled-badge`)).toBeVisible();

  // 예전 명단 주소는 탭으로 돌아온다.
  await page.goto(`/classes/${classId}/members`);
  await expect(page).toHaveURL(`/classes/${classId}?tab=participants`);
  await expect(page.getByTestId("participants-table")).toBeVisible();
});

// 스스로 나간 공동 강사는 「내보냄」이 아니라 「나감」이다(#1492-5). 참여자였던 사람이 공동 강사가 됐다가 떠나면
// 참여자 행도 닫히는데(`co_instructors.depart`), 그것은 누가 내보낸 것이 아니다. 참여자 표·내 클래스·제출 안내
// 셋이 같은 값(`left`·`submit_blocked_reason: "left"`)을 읽는다. 390px 에서 본다 — 넓은 화면은 같은 마크업이다.
test("참여자 탭 — 스스로 나간 공동 강사는 「나감」이고 본인 화면도 내보내졌다고 하지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const seed = `participants-left-${test.info().workerIndex}-${Date.now()}`;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);
  const base = `/api/backend/classroom/classes`;
  const classId = (await (
    await api.post(base, { data: { name: `나간 조교 ${Date.now()}`, instructor_display_name: "강사" } })
  ).json()).id as number;
  const problemId = (await (
    await api.post(`${base}/${classId}/problems`, { data: { title: "나감 문제", submission_formats: ["repository"] } })
  ).json()).id as number;
  await api.post(`${base}/${classId}/problems/${problemId}/checklist-items`, { data: { label: "통과 조건", required: true } });
  expect((await api.post(`${base}/${classId}/problems/${problemId}/open`)).ok()).toBeTruthy();
  const joinCode = (await (await api.get(`${base}/${classId}`)).json()).join_code as string;
  const token = (await (await api.post(`${base}/${classId}/co-instructor-invites`)).json()).token as string;

  await page.context().clearCookies();
  await establishClassroomSession(page, `${seed}-helper`);
  expect((await api.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "조교였던학생" } })).ok()).toBeTruthy();
  expect(
    (await api.post(`/api/backend/classroom/co-instructor-invites/${token}/accept`, { data: { display_name: "조교" } })).ok(),
  ).toBeTruthy();
  expect((await api.post(`${base}/${classId}/instructors/me/leave`)).status()).toBe(204);

  // 나간 본인 — 내 클래스 줄과 제출 안내.
  await page.goto("/");
  const joinedRow = page.getByTestId(`classroom-joined-row-${classId}`);
  await expect(joinedRow.getByTestId(`classroom-joined-row-${classId}-left-badge`)).toHaveText("나감");
  await expect(joinedRow).not.toContainText("내보내짐");
  await page.goto(`/classes/${classId}/problems/${problemId}/submit`);
  const note = page.getByRole("alert").filter({ hasText: "이 클래스에서 나가 새로 제출할 수 없습니다." });
  await expect(note).toBeVisible();
  await expect(page.getByTestId("member-expelled-note")).toHaveCount(0);
  await expect(page.getByTestId("submit-repository")).toHaveCount(0);

  // 소유자 — 참여자 표. 낭독기는 칸 내용으로 「나감」을 듣는다.
  await page.context().clearCookies();
  await establishClassroomSession(page, seed);
  const members = (await (await api.get(`${base}/${classId}/members`)).json()) as { id: number; display_name: string }[];
  const memberId = members.find((m) => m.display_name === "조교였던학생")!.id;
  await page.goto(`/classes/${classId}?tab=participants`);
  const nameCell = page.getByTestId(`participant-row-${memberId}-name`);
  await expect(page.getByRole("cell", { name: /조교였던학생\s*나감/ })).toBeVisible();
  await expect(page.getByTestId(`participant-row-${memberId}-left-badge`)).toHaveText("나감");
  await expect(page.getByTestId(`participant-row-${memberId}-expelled-badge`)).toHaveCount(0);
  await expect(nameCell).not.toContainText("내보냄");
  // 취소선은 「내보냄」만의 표시다.
  await expect(nameCell.getByText("조교였던학생", { exact: true })).not.toHaveCSS("text-decoration-line", "line-through");
  await expect(page.getByTestId(`participant-row-${memberId}-menu`)).toHaveCount(0);
});
