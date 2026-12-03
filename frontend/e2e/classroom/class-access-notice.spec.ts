import { expect, test, type Page, type Route } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 볼 수 없는 클래스 화면의 안내(#1390). 백엔드는 비강사에게 같은 404 를 주고(계약은
// pytest `test_classroom_access_contract.py`), 화면이 그 사람의 목록 둘로 문구와 돌아갈 곳을 고른다.
const NOT_FOUND = "클래스를 찾을 수 없습니다";
const INSTRUCTOR_ONLY = "강사만 볼 수 있는 화면입니다";
const JOINED_PATH = "/api/backend/classroom/classes/joined";

// 이 파일의 시험은 모두 이 클래스를 읽기만 한다 — 한 번 짓고(파일 범위 beforeAll) 시험마다 그 클래스의 강사·참여자·무관한
// 사람으로 새 컨텍스트에서 로그인만 다시 한다. 시험마다 클래스·문제를 새로 짓던 준비(건당 약 0.45초)가 한 번이 된다.
// 강사(별도 컨텍스트)가 클래스 하나와 저장소 형식 문제 둘(열린 것·초안)을 만들고 참여자 한 명이 가입한다.
const world = {
  classId: 0,
  openId: 0,
  draftId: 0,
  seed: "",
  get instructorSeed() {
    return this.seed;
  },
  get participantSeed() {
    return `${this.seed}-participant`;
  },
  get strangerSeed() {
    return `${this.seed}-stranger`;
  },
};

test.beforeAll(async ({ browser }) => {
  test.setTimeout(15_000);
  world.seed = `access-${test.info().workerIndex}-${Date.now()}`;
  const context = await browser.newContext({ baseURL: test.info().project.use.baseURL });
  const instructor = await context.newPage();
  await establishClassroomSession(instructor, world.instructorSeed);
  const api = classroomApi(instructor);
  const created = await api.post("/api/backend/classroom/classes", {
    data: { name: `접근 안내 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const { id: classId, join_code: joinCode } = (await created.json()) as { id: number; join_code: string };
  const base = `/api/backend/classroom/classes/${classId}`;
  const addProblem = async (title: string, open: boolean) => {
    const response = await api.post(`${base}/problems`, {
      data: { title, submission_formats: ["repository"], checklist_items: [{ label: "목록을 그린다", required: true }], open },
    });
    expect(response.ok()).toBeTruthy();
    return (await response.json()).id as number;
  };
  world.openId = await addProblem("열린 문제", true);
  world.draftId = await addProblem("초안 문제", false);
  world.classId = classId;
  await context.close();

  const participantContext = await browser.newContext({ baseURL: test.info().project.use.baseURL });
  const participant = await participantContext.newPage();
  await establishClassroomSession(participant, world.participantSeed);
  const joined = await classroomApi(participant).post(`/api/backend/classroom/join/${joinCode}`, {
    data: { display_name: "서지우" },
  });
  expect(joined.ok()).toBeTruthy();
  await participantContext.close();
});

/** 강사 전용 화면의 주소 일곱과 그 안내 제목의 test id. */
function instructorScreens(classId: number, problemId: number) {
  const root = `/classes/${classId}`;
  return [
    [root, "classroom-detail-not-found"],
    [`${root}/members`, "classroom-detail-not-found"],
    [`${root}/settings`, "class-settings-not-found"],
    [`${root}/submissions`, "class-attempts-not-found"],
    [`${root}/problems/new`, "new-problem-not-found"],
    [`${root}/problems/${problemId}`, "edit-problem-not-found"],
    [`${root}/problems/${problemId}/submissions`, "problem-submissions-not-found"],
  ] as const;
}

async function expectNotice(page: Page, testId: string, title: string, label: string, href: string) {
  await expect(page.getByTestId(testId)).toHaveText(title);
  // 안내 화면의 탭 제목은 어느 주소든 안내 제목이다(#1406).
  await expect(page).toHaveTitle(`${title} · Codemit`);
  const link = page.getByTestId("access-notice-link");
  await expect(link).toHaveText(label);
  await expect(link).toHaveAttribute("href", href);
}

/** 새 문제 폼의 제목 칸이 DOM 에 한 번이라도 붙었는지 적어 두는 감시자. */
async function watchForNewProblemForm(page: Page) {
  await page.addInitScript(() => {
    new MutationObserver(() => {
      if (document.querySelector('[data-testid="new-problem-title-input"]')) {
        sessionStorage.setItem("saw-new-problem-form", "yes");
      }
    }).observe(document, { childList: true, subtree: true });
  });
}

const sawNewProblemForm = (page: Page) =>
  page.evaluate(() => sessionStorage.getItem("saw-new-problem-form") !== null);

// 화면 한 벌을 둘씩 나눠 걷는다 — 시험 하나의 시간 한도(3초) 안에 들게.
function pairs<T>(items: readonly T[]): T[][] {
  return Array.from({ length: Math.ceil(items.length / 2) }, (_, index) => items.slice(index * 2, index * 2 + 2));
}

const INSTRUCTOR_SCREEN_GROUPS = pairs(instructorScreens(0, 0).map((_, index) => index));

for (const [group, indexes] of INSTRUCTOR_SCREEN_GROUPS.entries()) {
  test(`참여자는 강사 전용 화면에서 안내를 읽는다 ${group + 1}`, async ({ page }) => {
    const { classId, openId } = world;
    await establishClassroomSession(page, world.participantSeed);
    await watchForNewProblemForm(page);
    const screens = instructorScreens(classId, openId);

    for (const [url, testId] of indexes.map((index) => screens[index])) {
      await page.goto(url);
      await expectNotice(page, testId, INSTRUCTOR_ONLY, "문제 목록으로", `/classes/${classId}/problems/mine`);
      if (url.endsWith("/members")) await expect(page).toHaveURL(/\?tab=participants$/);
      if (url.endsWith("/problems/new")) expect(await sawNewProblemForm(page)).toBe(false);
      if (url.endsWith(`${classId}/submissions`)) {
        await expect(page.getByText("제출을 불러오지 못했습니다.")).toHaveCount(0);
      }
    }
  });
}

test("강사 전용 안내의 링크를 누르면 내 문제 목록이다", async ({ page }) => {
  const { classId, openId } = world;
  await establishClassroomSession(page, world.participantSeed);

  await page.goto(`/classes/${classId}`);
  await page.getByTestId("access-notice-link").click();

  await expect(page).toHaveURL(new RegExp(`/classes/${classId}/problems/mine$`));
  await expect(page.getByTestId(`my-problem-row-${openId}`)).toBeVisible();
});

const strangerScreens = (classId: number, problemId: number) =>
  [
    ...instructorScreens(classId, problemId),
    [`/classes/${classId}/problems/mine`, "my-problems-not-found"],
    [`/classes/${classId}/problems/${problemId}/submit`, "my-problem-not-found"],
  ] as const;

for (const [group, indexes] of pairs(strangerScreens(0, 0).map((_, index) => index)).entries()) {
  test(`무관한 사람에게는 모든 화면이 같은 안내다 ${group + 1}`, async ({ page }) => {
    const { classId, openId } = world;
    await establishClassroomSession(page, world.strangerSeed);
    await watchForNewProblemForm(page);
    const screens = strangerScreens(classId, openId);

    for (const [url, testId] of indexes.map((index) => screens[index])) {
      await page.goto(url);
      await expectNotice(page, testId, NOT_FOUND, "홈으로", "/");
      await expect(page.getByText(INSTRUCTOR_ONLY)).toHaveCount(0);
      if (url.endsWith("/problems/new")) expect(await sawNewProblemForm(page)).toBe(false);
    }
  });
}

test("목록이 늦으면 불러오는 중만 보이고, 안내를 고르는 목록은 404 뒤에 새로 묻는다", async ({ page }) => {
  const { classId } = world;
  await establishClassroomSession(page, world.participantSeed);
  // 홈이 목록을 이미 한 번 받았어도 안내는 그것을 쓰지 않는다.
  await page.goto("/");

  const events: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === JOINED_PATH) events.push("joined 요청");
  });
  page.on("response", (response) => {
    if (new URL(response.url()).pathname === `/api/backend/classroom/classes/${classId}`) {
      events.push(`class ${response.status()}`);
    }
  });
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    (url) => url.pathname === JOINED_PATH,
    async (route: Route) => {
      await held;
      await route.continue();
    },
  );

  await page.goto(`/classes/${classId}`);
  await expect(page.getByTestId("access-notice-loading")).toHaveText("불러오는 중...");
  await expect(page.getByText(NOT_FOUND)).toHaveCount(0);
  await expect(page.getByText(INSTRUCTOR_ONLY)).toHaveCount(0);
  release();
  await expect(page.getByTestId("classroom-detail-not-found")).toHaveText(INSTRUCTOR_ONLY);
  expect(events.indexOf("joined 요청")).toBeGreaterThan(events.indexOf("class 404"));
  expect(events).toContain("class 404");
});

test("강사의 낡은 404 는 한 번만 다시 부른다", async ({ page: instructor }) => {
  const { classId } = world;
  await establishClassroomSession(instructor, world.instructorSeed);
  const classPath = `/api/backend/classroom/classes/${classId}`;
  // 실시간 스트림을 열지 않는다 — 스트림이 이어지는 순간 클래스 화면은 끊긴 사이의 변경을 줍기 위해 한 번 더 읽는다
  // (`decideStreamRefresh`, 404 재시도와 무관한 재조회). 그 순간이 404 재시도 앞이냐 뒤냐에 따라 호출 수가 2·3 으로
  // 흔들렸다(#1496) — 이 시험은 404 재시도만 센다.
  await instructor.route(
    (url) => url.pathname === "/api/backend/classroom/events/stream",
    (route) => route.abort(),
  );
  let calls = 0;
  let stale = 1;
  await instructor.route(
    (url) => url.pathname === classPath,
    async (route) => {
      calls += 1;
      if (calls <= stale) {
        await route.fulfill({ status: 404, json: { detail: `${NOT_FOUND}.` } });
      } else {
        await route.continue();
      }
    },
  );

  await instructor.goto(`/classes/${classId}`);
  await expect(instructor.getByRole("heading", { level: 1 })).toContainText("접근 안내");
  expect(calls).toBe(2);

  calls = 0;
  stale = Number.POSITIVE_INFINITY;
  await instructor.goto(`/classes/${classId}`);
  await expectNotice(instructor, "classroom-detail-not-found", NOT_FOUND, "홈으로", "/");
  // 안내를 따라 홈까지 가는 동안에도 셋째 호출은 없다.
  await instructor.getByTestId("access-notice-link").click();
  await expect(instructor).toHaveURL(/\/$/);
  expect(calls).toBe(2);
});

