import { expect, test, type Browser, type Page } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 강사 탭 — 공동 강사가 다른 곳에서 떠나거나 내보내져 줄이 사라질 때(#1517 1), 소유자 탭은 그 사실을 상태로
// 읽어 주고 줄 안에 있던 초점을 늘 있는 「초대 링크 만들기」로 옮긴다. 묵은 안내는 새 상태가 오면 걷힌다(취향 1).

async function otherSession(browser: Browser, seed: string) {
  const context = await browser.newContext({ baseURL: test.info().project.use.baseURL });
  const page = await context.newPage();
  await establishClassroomSession(page, seed);
  return { context, api: classroomApi(page) };
}

async function ownerClass(page: Page, seed: string) {
  await establishClassroomSession(page, seed);
  const api = classroomApi(page);
  const classId = (
    await (await api.post("/api/backend/classroom/classes", { data: { name: `떠남 ${seed}`, instructor_display_name: "김소유" } })).json()
  ).id as number;
  const invite = async () =>
    (await (await api.post(`/api/backend/classroom/classes/${classId}/co-instructor-invites`)).json()).token as string;
  return { classId, api, invite };
}

async function openWithStream(page: Page, url: string) {
  const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
  await page.goto(url);
  await stream;
}

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
]) {
  for (const how of ["leave", "remove"] as const) {
    test(`${viewport.width}px — 다른 곳에서 공동 강사가 ${how === "leave" ? "떠나면" : "내보내지면"} 소유자 탭이 읽어 주고 초점이 초대 링크 만들기로 간다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({
      page,
      browser,
    }) => {
      await page.setViewportSize(viewport);
      const seed = `depart-${how}-${viewport.width}-${test.info().workerIndex}-${Date.now()}`;
      const { classId, api, invite } = await ownerClass(page, seed);
      const helper = await otherSession(browser, `${seed}-helper`);
      const accepted = await helper.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, {
        data: { display_name: "박조교" },
      });
      expect(accepted.ok()).toBeTruthy();

      await openWithStream(page, `/classes/${classId}?tab=instructors`);
      await expect(page.getByTestId("class-instructors-count")).toHaveText("2명");
      await page.getByTestId("co-instructor-remove").focus();

      if (how === "leave") {
        expect((await helper.api.post(`/api/backend/classroom/classes/${classId}/instructors/me/leave`)).ok()).toBeTruthy();
      } else {
        const roster = (await (await api.get(`/api/backend/classroom/classes/${classId}/instructors`)).json()) as Array<{
          co_instructor_id: number | null;
        }>;
        const id = roster.find((r) => r.co_instructor_id !== null)!.co_instructor_id;
        expect((await api.post(`/api/backend/classroom/classes/${classId}/co-instructors/${id}/remove`)).ok()).toBeTruthy();
      }
      await helper.context.close();

      await expect(page.getByTestId("class-instructors-count")).toHaveText("1명", { timeout: 10_000 });
      const note = page.getByTestId("co-instructor-departed-note");
      await expect(note).toHaveText(how === "leave" ? "박조교님이 클래스를 떠났습니다" : "박조교님이 클래스에서 내보내졌습니다");
      await expect(note).toHaveAttribute("role", "status");
      await expect(page.getByTestId("co-instructor-invite-create")).toBeFocused();
    });
  }
}

test("묵은 안내 — 초대 수락 문구는 새 소유권 이전 요청이 걸리면 걷힌다", async ({ page, browser }) => {
  const seed = `depart-stale-${test.info().workerIndex}-${Date.now()}`;
  const { classId, invite } = await ownerClass(page, seed);
  await openWithStream(page, `/classes/${classId}?tab=instructors`);
  const helper = await otherSession(browser, `${seed}-helper`);
  expect(
    (
      await helper.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, {
        data: { display_name: "박조교" },
      })
    ).ok(),
  ).toBeTruthy();
  await helper.context.close();
  const accepted = page.getByTestId("co-instructor-accepted-note");
  await expect(accepted).toHaveText("박조교 님이 초대를 수락했습니다", { timeout: 10_000 });

  await page.getByTestId("ownership-transfer-start").click();
  await page.getByTestId("ownership-transfer-confirm-button").click();
  await expect(page.getByTestId("ownership-transfer-pending")).toBeVisible();
  await expect(accepted).toHaveText("");
});

test("묵은 안내 — 「넘겨받았습니다」 안내는 새 이전 요청이 오면 클래스 상세에서 사라진다", async ({ page, browser }) => {
  const seed = `stale-taken-${test.info().workerIndex}-${Date.now()}`;
  const { classId, api, invite } = await ownerClass(page, seed);
  const helper = await otherSession(browser, `${seed}-helper`);
  expect(
    (
      await helper.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, {
        data: { display_name: "박조교" },
      })
    ).ok(),
  ).toBeTruthy();
  const base = `/api/backend/classroom/classes/${classId}`;
  const rosterOf = async (who: typeof api) =>
    (await (await who.get(`${base}/instructors`)).json()) as { co_instructor_id: number | null }[];
  const toHelper = (await rosterOf(api)).find((r) => r.co_instructor_id !== null)!.co_instructor_id;
  const requested = await api.post(`${base}/ownership-transfers`, { data: { co_instructor_id: toHelper } });
  expect(requested.ok()).toBeTruthy();
  const transferId = (await requested.json()).id as number;

  await openWithStream(page, `/classes/${classId}?tab=instructors`);
  expect((await helper.api.post(`${base}/ownership-transfers/${transferId}/accept`)).ok()).toBeTruthy();
  const taken = page.getByTestId("ownership-transfer-taken-note");
  await expect(taken).toBeVisible({ timeout: 10_000 });

  // 새 소유자가 나에게 다시 넘기려 한다 — 지난 「넘겨받았습니다」는 새 요청 카드와 함께 남지 않는다.
  const back = (await rosterOf(helper.api)).find((r) => r.co_instructor_id !== null)!.co_instructor_id;
  expect((await helper.api.post(`${base}/ownership-transfers`, { data: { co_instructor_id: back } })).ok()).toBeTruthy();
  // 지난 안내 안에 있던 초점은 걷히기 전에 새 요청 카드로 간다(#1525 ①) — 카드가 이름·설명으로 읽힌다.
  await expect(taken).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByRole("region", { name: "소유권 이전 요청" })).toBeFocused();
  await helper.context.close();
});

test("한 명단 응답에 떠남과 초대 수락이 같이 오면 두 사실이 한 안내로 읽힌다 (#1525 ②)", async ({ page, browser }) => {
  const seed = `depart-and-join-${test.info().workerIndex}-${Date.now()}`;
  const { classId, invite } = await ownerClass(page, seed);
  const leaver = await otherSession(browser, `${seed}-leaver`);
  expect(
    (await leaver.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, { data: { display_name: "박조교" } })).ok(),
  ).toBeTruthy();
  await openWithStream(page, `/classes/${classId}?tab=instructors`);
  await expect(page.getByTestId("class-instructors-count")).toHaveText("2명");

  // 명단 응답을 붙들어 두 변경이 모두 끝난 뒤에 한 번에 읽히게 한다.
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  let holding = true;
  let reached!: () => void;
  const held = new Promise<void>((resolve) => (reached = resolve));
  await page.route(`**/classroom/classes/${classId}/instructors`, async (route) => {
    if (holding) {
      reached();
      await gate;
    }
    await route.continue();
  });
  const joiner = await otherSession(browser, `${seed}-joiner`);
  expect((await leaver.api.post(`/api/backend/classroom/classes/${classId}/instructors/me/leave`)).ok()).toBeTruthy();
  expect(
    (await joiner.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, { data: { display_name: "최조교" } })).ok(),
  ).toBeTruthy();
  await held;
  holding = false;
  release();
  await leaver.context.close();
  await joiner.context.close();

  const note = page.getByTestId("co-instructor-departed-note");
  await expect(note).toContainText("박조교님이 클래스를 떠났습니다", { timeout: 10_000 });
  await expect(note).toContainText("최조교 님이 초대를 수락했습니다");
});

test("떠남 신호가 명단 갱신보다 늦게 와도 떠남 안내가 남는다 (#1630)", async ({ page, browser }) => {
  // 서버 신호(`instructors-changed`)의 전달을 붙잡아 둔다 — 소유자 탭의 다른 재조회가 신호보다 먼저 새 명단을 읽는 순서를 만든다.
  await page.addInitScript(() => {
    const held: Array<() => void> = [];
    let holding = false;
    Object.assign(window, {
      __holdSignals: () => (holding = true),
      __releaseSignals: () => {
        holding = false;
        held.splice(0).forEach((deliver) => deliver());
      },
    });
    const original = EventSource.prototype.addEventListener;
    EventSource.prototype.addEventListener = function (this: EventSource, type: string, listener: unknown, options?: unknown) {
      if (type !== "instructors-changed" || typeof listener !== "function") {
        return original.call(this, type, listener as EventListener, options as boolean);
      }
      const wrapped = (event: Event) => {
        if (holding) held.push(() => (listener as EventListener).call(this, event));
        else (listener as EventListener).call(this, event);
      };
      return original.call(this, type, wrapped, options as boolean);
    } as typeof EventSource.prototype.addEventListener;
  });
  const seed = `depart-late-${test.info().workerIndex}-${Date.now()}`;
  const { classId, invite } = await ownerClass(page, seed);
  const helper = await otherSession(browser, `${seed}-helper`);
  expect(
    (await helper.api.post(`/api/backend/classroom/co-instructor-invites/${await invite()}/accept`, { data: { display_name: "박조교" } })).ok(),
  ).toBeTruthy();
  await openWithStream(page, `/classes/${classId}?tab=instructors`);
  await expect(page.getByTestId("class-instructors-count")).toHaveText("2명");

  await page.evaluate(() => (window as unknown as { __holdSignals: () => void }).__holdSignals());
  expect((await helper.api.post(`/api/backend/classroom/classes/${classId}/instructors/me/leave`)).ok()).toBeTruthy();
  await helper.context.close();
  // 소유자가 신호를 받기 전에 자기 명령(초대 링크 만들기)으로 명단을 다시 읽는다 — 새 명단은 이미 떠난 뒤다.
  await page.getByTestId("co-instructor-invite-create").click();
  await expect(page.getByTestId("class-instructors-count")).toHaveText("1명", { timeout: 10_000 });
  // 내 명령의 안내(한 번에 한 안내만 남는다)가 먼저 끝나야 뒤늦은 신호의 안내가 그 위에 남는지 볼 수 있다.
  await expect(page.getByTestId("co-instructor-created-note")).toHaveText("초대 링크를 만들었습니다");

  await page.evaluate(() => (window as unknown as { __releaseSignals: () => void }).__releaseSignals());
  await expect(page.getByTestId("co-instructor-departed-note")).toHaveText("박조교님이 클래스를 떠났습니다", { timeout: 10_000 });
});
