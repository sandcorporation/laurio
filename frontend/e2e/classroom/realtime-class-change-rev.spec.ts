import { expect, test, type Browser, type Page } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";
import { tapSignals, untilQuiet } from "./lib/stream-signals";

// #1484 ④ — 내가 보낸 변경(초대 만들기·취소, 이전 요청·취소)의 재조회는 신호가 응답과 얼마나 벌어져도 클래스·강사·초대
// 한 번씩이다. 시간 창이 아니라 신호 본문의 변경 번호와 클래스 응답의 번호로 이미 읽은 신호를 알아본다 — 신호를 응답과
// 재조회가 끝난 뒤에(신호를 붙잡았다 놓는다) 또는 응답을 신호가 닿은 뒤에(응답을 붙잡았다 놓는다) 오게 한다. 보증하는 것은
// 간격이 아니라 순서라서 시계로 당기지 않고 사건에서 푼다(#1577).

const INSTRUCTORS_CHANGED = "instructors-changed";

async function otherSession(browser: Browser, seed: string) {
  const context = await browser.newContext({ baseURL: test.info().project.use.baseURL });
  const page = await context.newPage();
  await establishClassroomSession(page, seed);
  return { context, api: classroomApi(page) };
}

async function openWithStream(page: Page, url: string) {
  const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
  await page.goto(url);
  await stream;
}

for (const mode of ["signal-late", "response-late"] as const) {
  test(`${mode === "signal-late" ? "신호가 응답보다 늦게" : "응답이 신호보다 늦게"} 와도 내 변경의 클래스·강사·초대 재조회는 한 번씩이다`, async ({
    page,
    browser,
  }) => {
    test.setTimeout(60_000);
    const seed = `rt-rev-${mode}-${test.info().workerIndex}-${Date.now()}`;
    await establishClassroomSession(page, seed);
    const api = classroomApi(page);
    const created = await api.post("/api/backend/classroom/classes", {
      data: { name: `번호 ${seed}`, instructor_display_name: "김소유" },
    });
    expect(created.ok()).toBeTruthy();
    const classId = (await created.json()).id as number;
    const invited = await api.post(`/api/backend/classroom/classes/${classId}/co-instructor-invites`);
    const token = (await invited.json()).token as string;
    const helper = await otherSession(browser, `${seed}-helper`);
    expect(
      (
        await helper.api.post(`/api/backend/classroom/co-instructor-invites/${token}/accept`, {
          data: { display_name: "박조교" },
        })
      ).ok(),
    ).toBeTruthy();
    await helper.context.close();

    // 신호가 늦는 쪽은 신호를 붙잡아 두고, 응답이 늦는 쪽은 명령 응답을 신호가 닿을 때까지 붙잡는다.
    const tap = await tapSignals(page, { hold: mode === "signal-late" ? [INSTRUCTORS_CHANGED] : [] });
    if (mode === "response-late") {
      await page.route(
        (url) => /\/classes\/\d+\/(co-instructor-invites|ownership-transfers)/.test(url.pathname),
        async (route) => {
          if (route.request().method() === "GET") return route.continue();
          const signal = tap.next(INSTRUCTORS_CHANGED);
          const response = await route.fetch();
          await signal;
          await route.fulfill({ response });
        },
      );
    }

    const base = `/api/backend/classroom/classes/${classId}`;
    const reads = { classes: 0, roster: 0, invites: 0 };
    let invitesTotal = 0;
    let secondInvitesRead!: () => void;
    const invitesReadTwice = new Promise<void>((resolve) => (secondInvitesRead = resolve));
    page.on("request", (request) => {
      if (request.method() !== "GET") return;
      const path = new URL(request.url()).pathname;
      if (path === base) reads.classes += 1;
      if (path === `${base}/instructors`) reads.roster += 1;
      if (path === `${base}/co-instructor-invites`) {
        reads.invites += 1;
        invitesTotal += 1;
        if (invitesTotal === 2) secondInvitesRead();
      }
    });
    await openWithStream(page, `/classes/${classId}?tab=instructors`);
    await invitesReadTwice;
    await untilQuiet(page);

    const isRead = (path: string) => (r: { request(): { method(): string }; url(): string }) =>
      r.request().method() === "GET" && new URL(r.url()).pathname === path;

    async function measure(act: () => Promise<void>, done: () => Promise<void>) {
      reads.classes = reads.roster = reads.invites = 0;
      const signal = tap.next(INSTRUCTORS_CHANGED);
      // 신호가 늦는 쪽: 명령의 응답이 부른 재조회가 다 끝난 뒤에 붙잡아 둔 신호를 놓는다.
      const ownReads =
        mode === "signal-late"
          ? Promise.all([base, `${base}/instructors`, `${base}/co-instructor-invites`].map((path) => page.waitForResponse(isRead(path))))
          : null;
      await act();
      await done();
      if (ownReads) {
        await ownReads;
        await signal; // 신호는 이미 화면에 닿아 붙잡혀 있다
        await tap.release();
      }
      await signal;
      await untilQuiet(page);
      return { ...reads };
    }

    const inviteCreated = await measure(
      () => page.getByRole("button", { name: "초대 링크 만들기" }).click(),
      () => expect(page.getByTestId("co-instructor-invite-row")).toHaveCount(1),
    );
    expect(inviteCreated).toEqual({ classes: 1, roster: 1, invites: 1 });

    const inviteCancelled = await measure(
      async () => {
        await page.getByTestId("co-instructor-invite-cancel").click();
        await page.getByTestId("co-instructor-invite-cancel-confirm-button").click();
      },
      () => expect(page.getByTestId("co-instructor-invite-row")).toHaveCount(0),
    );
    expect(inviteCancelled).toEqual({ classes: 1, roster: 1, invites: 1 });

    const requested = await measure(
      async () => {
        await page.getByTestId("ownership-transfer-start").click();
        await page.getByTestId("ownership-transfer-confirm-button").click();
      },
      () => expect(page.getByTestId("ownership-transfer-pending")).toBeVisible(),
    );
    expect(requested).toEqual({ classes: 1, roster: 1, invites: 1 });

    const cancelled = await measure(
      () => page.getByTestId("ownership-transfer-cancel").press("Enter"),
      () => expect(page.getByTestId("ownership-transfer-pending")).toHaveCount(0),
    );
    expect(cancelled).toEqual({ classes: 1, roster: 1, invites: 1 });
  });
}
