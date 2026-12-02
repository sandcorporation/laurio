import { expect, test, type Browser } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 13차 사용 리뷰 #1507 B·C·D — 학생의 문제 목록·홈 링크.
//  B: 보관된 클래스는 목록 위에 「보관됨 · 읽기 전용」이 있고 마감을 재촉하지 않으며, 홈 링크는 읽기 전용을 말한다.
//  C: 홈의 「문제 풀기」·「지난 시도 보기」 링크는 접근성 이름에 클래스 이름을 담는다.
//  D: 「채점 대기 · 마감 기한 뒤」 배지가 행 상자 안에 머문다(데스크톱·390px).

async function setup(browser: Browser, baseURL: string | undefined, seed: string, className: string) {
  const instructorContext = await browser.newContext({ baseURL });
  const instructorPage = await instructorContext.newPage();
  await establishClassroomSession(instructorPage, seed);
  const api = classroomApi(instructorPage);
  const classId = (
    await (
      await api.post("/api/backend/classroom/classes", { data: { name: className, instructor_display_name: "강사" } })
    ).json()
  ).id as number;
  const base = `/api/backend/classroom/classes/${classId}`;
  async function openProblem(title: string, due: Date): Promise<number> {
    const created = await api.post(`${base}/problems`, {
      data: { title, submission_formats: ["repository"], due_at: due.toISOString() },
    });
    expect(created.ok()).toBeTruthy();
    const id = (await created.json()).id as number;
    expect(
      (await api.post(`${base}/problems/${id}/checklist-items`, { data: { label: "통과 조건", required: true } })).ok(),
    ).toBeTruthy();
    expect((await api.post(`${base}/problems/${id}/open`)).ok()).toBeTruthy();
    return id;
  }
  const joinCode = (await (await api.get(base)).json()).join_code as string;
  return { api, classId, base, openProblem, joinCode };
}

for (const viewport of [
  { name: "데스크톱", width: 1280, height: 900 },
  { name: "390px", width: 390, height: 844 },
]) {
  test(`채점 대기 · 마감 기한 뒤 배지가 행 안에 머문다 (${viewport.name})`, async ({ page, browser }) => {
    const stamp = `${test.info().workerIndex}-${Date.now()}`;
    const seed = `participant-badge-${viewport.width}-${stamp}`;
    const klass = await setup(browser, test.info().project.use.baseURL, seed, `배지 클래스 ${stamp}`);
    const past = await klass.openProblem("마감 지난 문제", new Date(Date.now() - 36 * 3600_000));

    await establishClassroomSession(page, `${seed}-participant`);
    const participantApi = classroomApi(page);
    expect(
      (await participantApi.post(`/api/backend/classroom/join/${klass.joinCode}`, { data: { display_name: "서지우" } })).ok(),
    ).toBeTruthy();
    const submitted = await participantApi.post(`${klass.base}/problems/${past}/submissions`, {
      data: { value: `https://github.com/octocat/e2e-${past}`, submission_format: "repository" },
    });
    expect(submitted.ok()).toBeTruthy();

    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.goto(`/classes/${klass.classId}/problems/mine`);
    const status = page.getByTestId(`my-problem-row-${past}-status`);
    await expect(status).toHaveText("채점 대기 · 마감 기한 뒤");

    const row = (await page.getByTestId(`my-problem-row-${past}-link`).boundingBox())!;
    const badge = (await status.locator("span").first().boundingBox())!;
    // 상태 칸 경계 안에 든다 — 행은 칸보다 넓어 칸 밖으로 넘친 배지가 이웃 칸(마감)과 겹쳐도 행 경계만 보면 통과한다(#1510 이전 판).
    const cell = (await status.boundingBox())!;
    expect(badge.x).toBeGreaterThanOrEqual(cell.x - 1);
    expect(badge.x + badge.width).toBeLessThanOrEqual(cell.x + cell.width + 1);
    expect(badge.y).toBeGreaterThanOrEqual(cell.y - 1);
    expect(badge.y + badge.height).toBeLessThanOrEqual(cell.y + cell.height + 1);
    // 한 픽셀 여유 — 테두리 반올림.
    expect(badge.x).toBeGreaterThanOrEqual(row.x - 1);
    expect(badge.x + badge.width).toBeLessThanOrEqual(row.x + row.width + 1);
    expect(badge.y).toBeGreaterThanOrEqual(row.y - 1);
    expect(badge.y + badge.height).toBeLessThanOrEqual(row.y + row.height + 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

// #1507 A — 보관된 클래스의 제출 화면은 마감 지남 배지·붉은 마감 줄로 재촉하지 않는다.
