import { expect, test, type Page } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";
import { createClassScene, expectScenesIsolated, okJson, registerScenes, sceneSession } from "./lib/scene";

// 강의실 클래스 상세 — 지난 소유권 안내(넘겨받음·거절)를 걷을 때 그 안에 있던 초점이 BODY 로 떨어지지 않는다(#1525 ①).
// 20초 뒤 걷기는 시계를 앞당겨 보고, 새 이전 요청이 와서 걷는 길은 실제 신호로 본다.

const viewports = [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
];

// 장면 — 소유자(seed)가 클래스를 만들고 공동 강사(`${seed}-helper`)가 초대를 수락한 뒤 소유자가 이전 요청을 보낸다. 시험마다 자기
// 클래스라(계정·클래스가 모두 다르다) 한 시험의 거절·수락이 다른 시험에 새지 않는다. 파일 범위 `beforeAll` 에서 동시에 짓고,
// 시험은 화면을 여는 공동 강사로 로그인만 한다.
const KINDS = ["timer", "key", "outside", "new", "new-owner", "keyadded", "keyerr", "keygone"] as const;
const SCENE_KEYS = viewports.flatMap((viewport) => KINDS.map((kind) => `${kind}-${viewport.width}`));

async function buildRequestScene(seed: string) {
  const owner = await sceneSession(seed);
  const { classId } = await createClassScene(owner, seed, `지난 안내 ${seed}`);
  const { token } = await okJson<{ token: string }>(
    await owner.post(`/api/backend/classroom/classes/${classId}/co-instructor-invites`),
  );
  const helper = await sceneSession(`${seed}-helper`);
  await okJson(
    await helper.post(`/api/backend/classroom/co-instructor-invites/${token}/accept`, { data: { display_name: "박조교" } }),
  );
  await helper.dispose();
  const roster = await okJson<{ co_instructor_id: number | null }[]>(
    await owner.get(`/api/backend/classroom/classes/${classId}/instructors`),
  );
  const coId = roster.find((row) => row.co_instructor_id !== null)!.co_instructor_id as number;
  await okJson(
    await owner.post(`/api/backend/classroom/classes/${classId}/ownership-transfers`, { data: { co_instructor_id: coId } }),
  );
  await owner.dispose();
  return { seed, classId, coId };
}

const scenes = registerScenes("past", SCENE_KEYS, (_key, seed) => buildRequestScene(seed), 4);

/** 이 시험의 장면을 받아 공동 강사(`${seed}-helper`)로 로그인한다 — 그 쿠키가 화면을 연다. */
async function classWithRequestForHelper(page: Page, key: string) {
  const scene = scenes[key];
  await establishClassroomSession(page, `${scene.seed}-helper`);
  return scene;
}

async function openWithStream(page: Page, url: string) {
  const stream = page.waitForResponse((r) => r.url().includes("/api/backend/classroom/events/stream"));
  await page.goto(url);
  await stream;
}

test("장면마다 클래스·계정이 달라 시험끼리 상태가 새지 않는다", () => {
  expectScenesIsolated(scenes);
});

for (const viewport of viewports) {
  test(`${viewport.width}px — 거절 안내는 20초 뒤 걷히고 초점은 제목이 받는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `timer-${viewport.width}`);
    await page.clock.install();
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-decline").click();
    const note = page.getByRole("status").filter({ has: page.getByTestId("ownership-transfer-declined-note") });
    await expect(note).toBeFocused();

    await page.clock.fastForward(21_000);
    await expect(page.getByTestId("ownership-transfer-declined-note")).toHaveCount(0);
    await expect(page.getByTestId("classroom-detail-heading")).toBeFocused();
  });

  test(`${viewport.width}px — 채점 키 안내는 20초가 지나도 걷히지 않고 초점도 그대로, 닫으면 제목이 초점을 받는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `key-${viewport.width}`);
    await page.clock.install();
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-accept").click();
    const note = page.getByRole("status").filter({ has: page.getByTestId("ownership-transfer-accepted-note") });
    await expect(note).toBeFocused();
    const keyLink = page.getByRole("link", { name: "채점 키 넣기" });
    await keyLink.focus();

    await page.clock.fastForward(60_000);
    await expect(page.getByTestId("ownership-transfer-accepted-note")).toBeVisible();
    await expect(keyLink).toBeFocused();

    await page.getByRole("button", { name: "닫기" }).click();
    await expect(page.getByTestId("ownership-transfer-accepted-note")).toHaveCount(0);
    await expect(page.getByTestId("classroom-detail-heading")).toBeFocused();
  });

  test(`${viewport.width}px — 초점이 안내 밖이면 거절 안내를 걷어도 초점을 빼앗지 않는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `outside-${viewport.width}`);
    await page.clock.install();
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-decline").click();
    await expect(page.getByTestId("ownership-transfer-declined-note")).toBeVisible();
    const settings = page.getByTestId("class-settings-link");
    await settings.focus();

    await page.clock.fastForward(21_000);
    await expect(page.getByTestId("ownership-transfer-declined-note")).toHaveCount(0);
    await expect(settings).toBeFocused();
  });

  test(`${viewport.width}px — 거절 안내에 초점이 있을 때 새 이전 요청이 오면 새 요청 카드가 초점을 받는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page, browser }) => {
    await page.setViewportSize(viewport);
    const { seed, classId } = await classWithRequestForHelper(page, `new-${viewport.width}`);
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-decline").click();
    const note = page.getByRole("status").filter({ has: page.getByTestId("ownership-transfer-declined-note") });
    await expect(note).toBeFocused();

    // 소유자가 다시 요청한다 — 지난 「거절했습니다」는 걷히고 초점은 새 요청 카드로 간다.
    const owner = await browser.newContext({ baseURL: test.info().project.use.baseURL });
    const ownerPage = await owner.newPage();
    await establishClassroomSession(ownerPage, seed);
    const roster = (await (await classroomApi(ownerPage).get(`/api/backend/classroom/classes/${classId}/instructors`)).json()) as {
      co_instructor_id: number | null;
    }[];
    const coId = roster.find((row) => row.co_instructor_id !== null)!.co_instructor_id;
    const again = await classroomApi(ownerPage).post(`/api/backend/classroom/classes/${classId}/ownership-transfers`, {
      data: { co_instructor_id: coId },
    });
    expect(again.ok()).toBeTruthy();
    await owner.close();

    await expect(page.getByTestId("ownership-transfer-declined-note")).toHaveCount(0, { timeout: 10_000 });
    await expect(page.getByRole("region", { name: "소유권 이전 요청" })).toBeFocused();
  });

  test(`${viewport.width}px — 넘겨받은 안내에 초점이 있을 때 새 이전 요청을 보내면 제목이 초점을 받는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `new-owner-${viewport.width}`);
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-accept").click();
    await expect(page.getByTestId("ownership-transfer-accepted-note")).toBeVisible();
    await page.getByRole("link", { name: "채점 키 넣기" }).focus();

    // 새 소유자가 예전 소유자에게 다시 넘기려 한다 — 요청은 같은 쿠키(새 소유자)로 API 가 보낸다.
    const roster = (await (await classroomApi(page).get(`/api/backend/classroom/classes/${classId}/instructors`)).json()) as {
      co_instructor_id: number | null;
    }[];
    const back = roster.find((row) => row.co_instructor_id !== null)!.co_instructor_id;
    const requested = await classroomApi(page).post(`/api/backend/classroom/classes/${classId}/ownership-transfers`, {
      data: { co_instructor_id: back },
    });
    expect(requested.ok()).toBeTruthy();

    await expect(page.getByTestId("ownership-transfer-accepted-note")).toHaveCount(0, { timeout: 10_000 });
    await expect(page.getByTestId("classroom-detail-heading")).toBeFocused();
  });
}

// 넘겨받은 안내의 「채점 키 넣기」는 키가 들어와 채점 연결이 확인되면 걷힌다(#1532 ②).
for (const viewport of viewports) {
  test(`${viewport.width}px — 다른 탭에서 키를 넣고 다시 불러오면 키 안내가 걷히고 완료를 한 번 알리며 초점은 제목이 받는다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `keyadded-${viewport.width}`);
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-accept").click();
    await expect(page.getByRole("link", { name: "채점 키 넣기" })).toBeVisible();
    await page.getByRole("link", { name: "채점 키 넣기" }).focus();

    // 새 소유자가 같은 사용자의 다른 탭에서 키만 저장한다 — 이 탭은 클래스 신호만으로 스스로 다시 읽는다.
    const otherTab = await page.context().newPage();
    await otherTab.goto("/");
    const key = await classroomApi(otherTab).put(`/api/backend/classroom/classes/${classId}/openai-key`, { data: { api_key: "sk-e2e-test-key" } });
    expect(key.ok()).toBeTruthy();
    await otherTab.close();

    await expect(page.getByRole("link", { name: "채점 키 넣기" })).toHaveCount(0, { timeout: 10_000 });
    await expect(page.getByTestId("ownership-transfer-accepted-note")).toHaveCount(0);
    await expect(page.getByTestId("scoring-key-added-note")).toHaveText("채점 키를 넣었습니다");
    await expect(page.getByTestId("classroom-detail-heading")).toBeFocused();
  });
}

// 오류 뒤 회복(#1535 ①)과 완료 status 비우기(#1535 ③).
for (const viewport of viewports) {
  test(`${viewport.width}px — 다시 불러오기가 한 번 실패한 뒤 회복해도 키 안내가 걷히고 완료를 알린다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `keyerr-${viewport.width}`);
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-accept").click();
    await expect(page.getByRole("link", { name: "채점 키 넣기" })).toBeVisible();

    const detail = `**/api/backend/classroom/classes/${classId}`;
    await page.route(detail, (route) => (route.request().method() === "GET" ? route.fulfill({ status: 500, body: "{}" }) : route.fallback()));
    const otherTab = await page.context().newPage();
    await otherTab.goto("/");
    const put = () => classroomApi(otherTab).put(`/api/backend/classroom/classes/${classId}/openai-key`, { data: { api_key: "sk-e2e-test-key" } });
    expect((await put()).ok()).toBeTruthy();
    await expect(page.getByTestId("classroom-detail-error")).toBeVisible({ timeout: 10_000 });

    await page.unroute(detail);
    expect((await put()).ok()).toBeTruthy();
    await otherTab.close();
    await expect(page.getByTestId("scoring-key-added-note")).toHaveText("채점 키를 넣었습니다", { timeout: 10_000 });
    await expect(page.getByRole("link", { name: "채점 키 넣기" })).toHaveCount(0);
    await expect(page.getByTestId("classroom-detail-heading")).toBeFocused();
  });

  test(`${viewport.width}px — 다른 탭에서 키를 지우면 지난 완료 status 가 비워진다`, { tag: viewport.width < 1280 ? ["@nightly"] : [] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    const { classId } = await classWithRequestForHelper(page, `keygone-${viewport.width}`);
    await openWithStream(page, `/classes/${classId}`);
    await page.getByTestId("ownership-transfer-accept").click();
    await expect(page.getByRole("link", { name: "채점 키 넣기" })).toBeVisible();

    const otherTab = await page.context().newPage();
    await otherTab.goto("/");
    const keyUrl = `/api/backend/classroom/classes/${classId}/openai-key`;
    expect((await classroomApi(otherTab).put(keyUrl, { data: { api_key: "sk-e2e-test-key" } })).ok()).toBeTruthy();
    await expect(page.getByTestId("scoring-key-added-note")).toHaveText("채점 키를 넣었습니다", { timeout: 10_000 });

    expect((await classroomApi(otherTab).delete(keyUrl)).ok()).toBeTruthy();
    await otherTab.close();
    await expect(page.getByTestId("scoring-key-added-note")).toHaveText("", { timeout: 10_000 });
  });
}
