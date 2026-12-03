import { expect, test, type Page } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";
import { createClassScene, expectScenesIsolated, okJson, registerScenes, sceneSession, type SceneApi } from "./lib/scene";
import { tapSignals, untilQuiet } from "./lib/stream-signals";

// 강의실 — 집계 대상이 바뀌면 열어 둔 참여자 격자와 문제 목록이 새로고침 없이 다시 읽는다(#1471 ⑦).
// 참여자가 공동 강사가 되면(instructors-changed) 그 행은 강사 행이 되고, 문제가 열리면(participation-changed)
// n/N 의 N 이 는다. 새 참여·내보내기도 그 클래스 강사에게 instructors-changed 로 온다(#1471 ⑦ 후속) — 격자 줄이
// 늘고 「내보냄」이 붙는다. 신호 하나에 격자(`roster-grid`)와 문제 목록(`problems`)을 각각 한 번만 다시 읽는다.
// `page.reload()` 를 어디서도 부르지 않는 것이 이 스펙의 단언이다.

// 격자·문제 목록 GET 을 센다. 화면을 열 때 읽고, 스트림이 이어질 때 마운트돼 있던 훅은 한 번 더 읽는다 — 그
// 재조회까지 끝난 뒤부터 센다(그 전에 상대가 움직이면 재연결 재조회가 바뀐 상태를 주워 신호 없이도 통과한다).
async function openParticipantsTab(page: Page, classId: number) {
  const base = `/api/backend/classroom/classes/${classId}`;
  const reads = { grid: 0, problems: 0 };
  page.on("response", (response) => {
    if (response.request().method() !== "GET") return;
    const path = new URL(response.url()).pathname;
    if (path === `${base}/roster-grid`) reads.grid += 1;
    else if (path === `${base}/problems`) reads.problems += 1;
  });
  const tap = await tapSignals(page);
  const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
  await page.goto(`/classes/${classId}?tab=participants`);
  await stream;
  await expect(page.getByTestId("participants-achievement-row")).toBeVisible();
  // 탭이 스트림보다 먼저 마운트됐는지에 따라 재연결 재조회가 있기도 없기도 해 이름 붙일 사건이 하나로 정해지지 않는다.
  await untilQuiet(page);
  const problemsRead = () =>
    page.waitForResponse(
      (r) => r.request().method() === "GET" && new URL(r.url()).pathname === `${base}/problems`,
    );
  return { reads, problemsRead, tap };
}

// 장면 — 시험마다 자기 클래스(계정·클래스가 모두 다르다)를 파일 범위 `beforeAll` 에서 동시에 짓는다. 시험은 화면을 열고 그 위에서
// 일어나는 변경(합류·내보내기·문제 만들기·열기·보관·수락)만 직접 만든다. 그 변경이 시험의 사건이라 장면에는 넣지 않는다.
type RosterScene = {
  seed: string;
  classId: number;
  joinCode: string;
  problemId: number;
  token: string;
  memberId: number;
  draftId: number;
};

async function memberIdIn(owner: SceneApi, classId: number, name: string) {
  const members = await okJson<{ id: number; display_name: string }[]>(
    await owner.get(`/api/backend/classroom/classes/${classId}/members`),
  );
  return members.find((m) => m.display_name === name)!.id;
}

// 소유자의 클래스 하나와 열린 문제 하나.
async function buildBase(owner: SceneApi, seed: string) {
  const { classId, joinCode } = await createClassScene(owner, seed, `집계 ${seed}`);
  const { id: problemId } = await okJson<{ id: number }>(
    await owner.post(`/api/backend/classroom/classes/${classId}/problems`, {
      data: { title: "열린 문제", submission_formats: ["repository"], checklist_items: [{ label: "통과 조건", required: true }], open: true },
    }),
  );
  return { classId, joinCode, problemId };
}

async function join(seed: string, joinCode: string, name: string) {
  const who = await sceneSession(seed);
  await okJson(await who.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: name } }));
  await who.dispose();
}

async function invite(owner: SceneApi, classId: number) {
  return (
    await okJson<{ token: string }>(await owner.post(`/api/backend/classroom/classes/${classId}/co-instructor-invites`))
  ).token;
}

const NONE = { token: "", memberId: 0, draftId: 0 };

const SCENE_BUILDERS = {
  // 참여자 「박참여」가 있고 초대가 수락 전이다 — 수락이 시험의 사건이다.
  instr: async (seed: string): Promise<RosterScene> => {
    const owner = await sceneSession(seed);
    const base = await buildBase(owner, seed);
    const token = await invite(owner, base.classId);
    await join(`${seed}-helper`, base.joinCode, "박참여");
    const memberId = await memberIdIn(owner, base.classId, "박참여");
    await owner.dispose();
    return { seed, ...base, ...NONE, token, memberId };
  },
  // participation-changed 는 그 클래스의 참여자에게 간다 — 강사가 자기 클래스에 참여자로도 들어와 있어야 받는다.
  part: async (seed: string): Promise<RosterScene> => {
    const owner = await sceneSession(seed);
    const base = await buildBase(owner, seed);
    await okJson(await owner.post(`/api/backend/classroom/join/${base.joinCode}`, { data: { display_name: "김소유" } }));
    const memberId = await memberIdIn(owner, base.classId, "김소유");
    const { id: draftId } = await okJson<{ id: number }>(
      await owner.post(`/api/backend/classroom/classes/${base.classId}/problems`, {
        data: { title: "초안 문제", submission_formats: ["repository"], checklist_items: [{ label: "통과 조건", required: true }] },
      }),
    );
    await owner.dispose();
    return { seed, ...base, ...NONE, memberId, draftId };
  },
  // 소유자(`${seed}-owner`)·공동 강사(`seed`, 화면을 여는 쪽)·참여자 「앨리스」가 있는 클래스 — 공동 강사는 참여자 행이 없다.
  join: (seed: string) => buildCoInstructorScene(seed),
  expel: (seed: string) => buildCoInstructorScene(seed),
  newcol: (seed: string) => buildCoInstructorScene(seed),
  // 참여자 「앨리스」(`seed`)가 문제 목록을 연다 — 강사가 문제를 만드는 것이 시험의 사건이다.
  newrow: async (seed: string): Promise<RosterScene> => {
    const owner = await sceneSession(`${seed}-owner`);
    const base = await buildBase(owner, seed);
    await owner.dispose();
    await join(seed, base.joinCode, "앨리스");
    return { seed, ...base, ...NONE };
  },
  // 참여자 행이 있는 강사(`seed`) — 클래스를 보관하는 것이 시험의 사건이다.
  "archive-once-participation-changed": (seed: string) => buildArchiveScene(seed),
  "archive-once-instructors-changed": (seed: string) => buildArchiveScene(seed),
};

async function buildCoInstructorScene(seed: string): Promise<RosterScene> {
  const owner = await sceneSession(`${seed}-owner`);
  const base = await buildBase(owner, seed);
  const token = await invite(owner, base.classId);
  const coInstructor = await sceneSession(seed);
  await okJson(
    await coInstructor.post(`/api/backend/classroom/co-instructor-invites/${token}/accept`, { data: { display_name: "박조교" } }),
  );
  await coInstructor.dispose();
  await join(`${seed}-alice`, base.joinCode, "앨리스");
  const memberId = await memberIdIn(owner, base.classId, "앨리스");
  await owner.dispose();
  return { seed, ...base, ...NONE, token, memberId };
}

async function buildArchiveScene(seed: string): Promise<RosterScene> {
  const owner = await sceneSession(seed);
  const base = await buildBase(owner, seed);
  await okJson(await owner.post(`/api/backend/classroom/join/${base.joinCode}`, { data: { display_name: "김소유" } }));
  await owner.dispose();
  return { seed, ...base, ...NONE };
}

type SceneKey = keyof typeof SCENE_BUILDERS;
const scenes = registerScenes("rt-roster", Object.keys(SCENE_BUILDERS) as SceneKey[], (key, seed) => SCENE_BUILDERS[key](seed));

test("장면마다 클래스·계정이 달라 시험끼리 상태가 새지 않는다", () => {
  expectScenesIsolated(scenes);
});

test("참여자 탭을 연 채로 참여자가 공동 강사가 되면 그 행이 강사 행이 되고 격자·문제 목록을 한 번씩 다시 읽는다", async ({
  page,
}) => {
  const { seed, classId, token, memberId } = scenes.instr;
  await establishClassroomSession(page, seed);

  const { reads, problemsRead, tap } = await openParticipantsTab(page, classId);
  await expect(page.getByTestId(`participant-row-${memberId}-name`)).toContainText("박참여");
  await expect(page.getByTestId(`participant-row-${memberId}-instructor-badge`)).toHaveCount(0);
  const before = { ...reads };
  const problemsReread = problemsRead();
  const changed = tap.next("instructors-changed");

  const helper = await sceneSession(`${seed}-helper`);
  await okJson(
    await helper.post(`/api/backend/classroom/co-instructor-invites/${token}/accept`, { data: { display_name: "박조교" } }),
  );
  await helper.dispose();

  await expect(page.getByTestId(`participant-row-${memberId}-instructor-badge`)).toBeVisible();
  await problemsReread;
  await changed; // 그 변경의 신호가 화면에 닿은 뒤에야 「더 오는 요청이 없다」를 센다
  await untilQuiet(page);
  expect(reads.grid - before.grid).toBe(1);
  expect(reads.problems - before.problems).toBe(1);
});

test("참여자이기도 한 강사가 참여자 탭을 연 채로 문제가 열리면 n/N 이 바뀌고 격자·문제 목록을 한 번씩 다시 읽는다", async ({
  page,
}) => {
  const { seed, classId, memberId, draftId } = scenes.part;
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const { reads, problemsRead, tap } = await openParticipantsTab(page, classId);
  await expect(page.getByTestId(`participant-row-${memberId}-passed`)).toHaveText("0/1");
  const before = { ...reads };
  const problemsReread = problemsRead();
  const changed = tap.next("participation-changed");

  // 다른 탭에서 연 것과 같다 — 이 페이지의 화면 조작이 아니라 API 로 연다.
  expect((await api.post(`/api/backend/classroom/classes/${classId}/problems/${draftId}/open`)).ok()).toBeTruthy();

  await expect(page.getByTestId(`participant-row-${memberId}-passed`)).toHaveText("0/2");
  await problemsReread;
  await changed; // 그 변경의 신호가 화면에 닿은 뒤에야 「더 오는 요청이 없다」를 센다
  await untilQuiet(page);
  expect(reads.grid - before.grid).toBe(1);
  expect(reads.problems - before.problems).toBe(1);
});

test("공동 강사가 참여자 탭을 연 채로 학생이 새로 참여하면 줄과 참여자 수가 늘고 격자·문제 목록을 한 번씩 다시 읽는다", async ({
  page,
}) => {
  const { seed, classId, joinCode } = scenes.join;
  await establishClassroomSession(page, seed);
  const bob = await sceneSession(`${seed}-bob`);

  const rows = page.getByTestId(/^participant-row-\d+$/);
  const { reads, problemsRead, tap } = await openParticipantsTab(page, classId);
  await expect(rows).toHaveCount(1);
  await expect(page.getByTestId("class-stat-members")).toContainText("1");
  const before = { ...reads };
  const problemsReread = problemsRead();
  const changed = tap.next("instructors-changed");

  expect((await bob.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "밥" } })).ok()).toBeTruthy();
  await bob.dispose();

  await expect(rows).toHaveCount(2);
  await expect(page.getByTestId("class-stat-members")).toContainText("2");
  await problemsReread;
  await changed; // 그 변경의 신호가 화면에 닿은 뒤에야 「더 오는 요청이 없다」를 센다
  await untilQuiet(page);
  expect(reads.grid - before.grid).toBe(1);
  expect(reads.problems - before.problems).toBe(1);
});

test("공동 강사가 참여자 탭을 연 채로 소유자가 참여자를 내보내면 그 줄에 「내보냄」이 붙고 참여자 수가 준다", async ({
  page,
}) => {
  const { seed, classId, memberId: aliceId } = scenes.expel;
  await establishClassroomSession(page, seed);
  const owner = await sceneSession(`${seed}-owner`);

  await openParticipantsTab(page, classId);
  await expect(page.getByTestId(`participant-row-${aliceId}-name`)).toContainText("앨리스");
  await expect(page.getByTestId(`participant-row-${aliceId}-expelled-badge`)).toHaveCount(0);
  await expect(page.getByTestId("class-stat-members")).toContainText("1");

  expect((await owner.post(`/api/backend/classroom/classes/${classId}/members/${aliceId}/expel`)).ok()).toBeTruthy();
  await owner.dispose();

  await expect(page.getByTestId(`participant-row-${aliceId}-expelled-badge`)).toBeVisible();
  await expect(page.getByTestId("class-stat-members")).toContainText("0");
});

// #1471 ⑦ 후속 2 — 문제 쓰기(만들기·가져오기·고치기·지우기·순서·체크리스트)도 강사에게 instructors-changed, 참여자에게
// 보이는 문제면 participation-changed 로 온다. 화면 하나씩: 강사 격자의 열, 참여자 문제 목록의 줄.
test("공동 강사가 참여자 탭을 연 채로 소유자가 초안 문제를 만들면 그 열이 「초안」으로 생긴다", async ({ page }) => {
  const { seed, classId } = scenes.newcol;
  await establishClassroomSession(page, seed);
  const owner = await sceneSession(`${seed}-owner`);

  await openParticipantsTab(page, classId);
  await expect(page.getByTestId(/^participants-header-problem-\d+$/)).toHaveCount(1);

  const created = await owner.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title: "새 초안", submission_formats: ["repository"] },
  });
  expect(created.ok()).toBeTruthy();
  const draftId = (await created.json()).id as number;
  await owner.dispose();

  await expect(page.getByTestId(`participants-header-problem-${draftId}-draft-badge`)).toHaveText("초안");
  await expect(page.getByTestId(/^participants-header-problem-\d+$/)).toHaveCount(2);
});

test("참여자가 문제 목록을 연 채로 강사가 문제를 바로 열어 만들면 그 줄이 생긴다", async ({ page }) => {
  const { seed, classId } = scenes.newrow;
  await establishClassroomSession(page, seed);
  const owner = await sceneSession(`${seed}-owner`);

  const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
  await page.goto(`/classes/${classId}/problems/mine`);
  await stream;
  await expect(page.getByTestId(/^my-problem-row-\d+$/)).toHaveCount(1);
  await untilQuiet(page);

  const created = await owner.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: {
      title: "바로 연 문제",
      submission_formats: ["repository"],
      open: true,
      checklist_items: [{ label: "통과 조건", required: true }],
    },
  });
  expect(created.ok()).toBeTruthy();
  const openedId = (await created.json()).id as number;
  await owner.dispose();

  await expect(page.getByTestId(`my-problem-row-${openedId}`)).toContainText("바로 연 문제");
  await expect(page.getByTestId(/^my-problem-row-\d+$/)).toHaveCount(2);
});

// #1484 ③·#1496 ⑤ — 참여자 행이 있는 강사는 보관 한 번에 participation-changed·instructors-changed 를 함께 받는다. 열어 둔
// 제출 화면은 그 둘을 한 번의 재조회로 받는다 — 시간 창이 아니라 두 신호의 같은 변경 번호로 알아본다. 한 신호를 붙잡았다가
// 다른 신호의 재조회가 끝난 뒤에 놓아(어느 쪽이 먼저든) 창으로는 묶이지 않는 간격을 만든다. 보증은 간격이 아니라 순서다.
for (const late of ["participation-changed", "instructors-changed"] as const) {
  test(`참여자 행이 있는 강사가 제출 화면을 연 채로 클래스가 보관되면 ${late} 가 재조회가 끝난 뒤에 닿아도 내 시도를 한 번만 다시 읽는다`, async ({
    page,
  }) => {
    test.setTimeout(20_000);
    const { seed, classId, problemId } = scenes[`archive-once-${late}`];
    await establishClassroomSession(page, seed);
    const api = classroomApi(page);
    const mine = `/api/backend/classroom/classes/${classId}/problems/${problemId}/mine`;
    const tap = await tapSignals(page, { hold: [late] });
    let reads = 0;
    page.on("response", (response) => {
      if (response.request().method() === "GET" && new URL(response.url()).pathname === mine) reads += 1;
    });

    const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
    await page.goto(`/classes/${classId}/problems/${problemId}/submit`);
    await stream;
    await untilQuiet(page);
    const before = reads;
    const reread = page.waitForResponse((r) => r.request().method() === "GET" && new URL(r.url()).pathname === mine);
    const held = tap.next(late);

    expect((await api.post(`/api/backend/classroom/classes/${classId}/archive`)).ok()).toBeTruthy();

    await reread;
    await held; // 붙잡은 신호도 화면에 닿았다 — 읽은 뒤에 앱에 놓는다
    await tap.release();
    await untilQuiet(page);
    expect(reads - before).toBe(1);
  });
}
