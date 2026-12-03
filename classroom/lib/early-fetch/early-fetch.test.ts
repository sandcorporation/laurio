import { afterEach, describe, expect, it } from "vitest";

import { EARLY_MAX_AGE_MS, EARLY_STORE_KEY, earlyFetchScript, earlyPathsFor } from "./rules";
import { takeEarlyFetch } from "./take";

// 스크립트는 브라우저의 `<head>` 에서 돈다 — 같은 본문을 가짜 window·fetch 로 돌려 무엇을 보내는지 본다.
function runScript(pathname: string, search?: string): { sent: string[]; window: Record<string, unknown> } {
  const sent: string[] = [];
  const window: Record<string, unknown> = {};
  const fetchFake = (url: string, init: RequestInit) => {
    expect(init).toEqual({ cache: "no-store" });
    sent.push(url);
    return Promise.resolve(new Response("{}"));
  };
  new Function("window", "location", "fetch", earlyFetchScript())(window, search === undefined ? { pathname } : { pathname, search }, fetchFake);
  return { sent, window };
}

describe("earlyFetchScript", () => {
  it.each(["/", "/classes/7", "/classes/7/settings", "/classes/7/problems/mine", "/classes/7/members", "/notifications"])(
    "%s — 브라우저에서 보내는 것이 earlyPathsFor 와 같다",
    (pathname) => {
      expect(runScript(pathname).sent).toEqual(earlyPathsFor(pathname));
    },
  );

  it.each([
    ["/classes/7", "?tab=instructors"],
    ["/classes/7", "?tab=participants"],
    ["/classes/7", "?x=1&tab=participants"],
  ])("%s%s — 쿼리까지 보고 보내는 것이 브라우저와 earlyPathsFor 가 같다", (pathname, search) => {
    expect(runScript(pathname, search).sent).toEqual(earlyPathsFor(pathname, search));
  });

  it("강사 탭은 강사 명단·초대를, 참여자 탭은 격자를 클래스 상세의 세 요청에 더해 보낸다", () => {
    const base = ["/api/backend/feedback/permission", "/api/backend/classroom/classes/12", "/api/backend/classroom/classes/12/problems", "/api/backend/classroom/classes/12/recent-attempts"];
    expect(runScript("/classes/12", "?tab=instructors").sent).toEqual([
      ...base,
      "/api/backend/classroom/classes/12/instructors",
      "/api/backend/classroom/classes/12/co-instructor-invites",
    ]);
    expect(runScript("/classes/12", "?tab=participants").sent).toEqual([...base, "/api/backend/classroom/classes/12/roster-grid"]);
    expect(runScript("/classes/12", "?tab=participantsx").sent).toEqual(base);
    expect(runScript("/classes/12", "").sent).toEqual(base);
  });

  it("문제 화면은 번호가 둘이다 — 클래스와 문제 번호가 각자 자리에 들어간다", () => {
    expect(runScript("/classes/12/problems/34").sent).toEqual([
      "/api/backend/feedback/permission",
      "/api/backend/classroom/classes/12",
      "/api/backend/classroom/classes/12/scoring-models",
      "/api/backend/classroom/classes/12/problems/34",
      "/api/backend/classroom/classes/12/scoring-cost?problem_id=34",
    ]);
    expect(runScript("/classes/12/problems/34/submit").sent).toEqual([
      "/api/backend/feedback/permission",
      "/api/backend/classroom/classes/12/problems/34/mine",
    ]);
    expect(runScript("/classes/12/problems/new").sent).toEqual([
      "/api/backend/feedback/permission",
      "/api/backend/classroom/classes/12",
      "/api/backend/classroom/classes/12/scoring-models",
      "/api/backend/classroom/classes/12/scoring-cost",
    ]);
  });

  it("알림 화면은 목록 첫 쪽을 보낸다 — 개수(unread-count)는 여전히 아니다", () => {
    expect(runScript("/notifications").sent).toEqual([
      "/api/backend/feedback/permission",
      "/api/backend/notifications/me?classroom_only=true",
    ]);
  });

  it("클래스 상세는 클래스·문제·최근 시도를, 헤더 둘과 함께 한 번씩 보낸다", () => {
    expect(runScript("/classes/12").sent).toEqual([
      "/api/backend/feedback/permission",
      "/api/backend/classroom/classes/12",
      "/api/backend/classroom/classes/12/problems",
      "/api/backend/classroom/classes/12/recent-attempts",
    ]);
  });

  it("알림 개수는 세션이 확인된 뒤에만 묻는다(#237) — 미리 보내지 않는다", () => {
    expect(earlyFetchScript()).not.toContain("unread-count");
  });

  it("세션 확인(accounts/me)은 미리 보내지 않는다 — 실시간 스트림이 첫 읽기보다 먼저 열리면 신호의 초점 이동이 건너뛴다", () => {
    expect(earlyFetchScript()).not.toContain("accounts/me");
  });

  it("규칙에 없는 화면은 헤더의 제보 권한만 보낸다", () => {
    expect(runScript("/templates").sent).toEqual(["/api/backend/feedback/permission"]);
  });

  it("규칙 표는 고정 문자열이고, 경로에 들어가는 조각은 숫자뿐이며, 탭은 정해진 값만 본다 — 쿼리 문자열을 경로에 붙이지 않는다", () => {
    const sent = runScript("/classes/12", "?tab=instructors&next=%2Fevil%3Fx%3D1&q=<script>").sent;
    expect(sent.every((path) => /^\/api\/backend\/[a-z\-/]+(\/\d+)*(\/[a-z\-]+)*(\?(classroom_only=true|problem_id=\d+))?$/.test(path))).toBe(true);
    expect(sent.join()).not.toContain("evil");
    // 번호 자리에 숫자가 아닌 것이 오면 어떤 규칙도 맞지 않는다.
    expect(runScript("/classes/12abc/problems/3x").sent).toEqual(["/api/backend/feedback/permission"]);
    expect(runScript("/classes/12/problems/34/../../x").sent).toEqual(["/api/backend/feedback/permission"]);
    // JSON 안의 `<` 는 이스케이프된 채로 문서에 실린다.
    expect(earlyFetchScript()).not.toContain("</");
  });

  it("문서를 다시 읽으면(새 로그인·사용자 바뀜 뒤) 이전 문서의 미리 받은 응답은 남지 않는다 — 저장소가 매번 새로 만들어진다", async () => {
    const window: Record<string, unknown> = {};
    const first = new Response('{"user":"A"}');
    const run = (pathname: string, response: Response) =>
      new Function("window", "location", "fetch", earlyFetchScript())(window, { pathname }, () => Promise.resolve(response));
    run("/notifications", first);
    const stale = window[EARLY_STORE_KEY] as Record<string, unknown>;
    expect(Object.keys(stale)).toContain("/api/backend/notifications/me?classroom_only=true");
    run("/notifications", new Response('{"user":"B"}'));
    const fresh = window[EARLY_STORE_KEY] as Record<string, { p: Promise<Response> }>;
    expect(fresh).not.toBe(stale);
    const taken = await fresh["/api/backend/notifications/me?classroom_only=true"].p;
    expect(await taken.json()).toEqual({ user: "B" });
  });

  it("fetch 가 던져도 화면을 깨지 않는다", () => {
    const window: Record<string, unknown> = {};
    const boom = () => {
      throw new Error("blocked");
    };
    expect(() => new Function("window", "location", "fetch", earlyFetchScript())(window, { pathname: "/classes/1" }, boom)).not.toThrow();
  });
});

describe("takeEarlyFetch", () => {
  const store = (entries: Record<string, { t: number; p: Promise<Response> }>) => {
    (globalThis as unknown as { window: unknown }).window = { [EARLY_STORE_KEY]: entries };
  };
  afterEach(() => {
    delete (globalThis as unknown as { window?: unknown }).window;
  });

  it("미리 보낸 응답을 한 번만 내준다", async () => {
    store({ "/a": { t: 1000, p: Promise.resolve(new Response("{}", { status: 200 })) } });
    const first = await takeEarlyFetch("/a", 1500);
    expect(first?.status).toBe(200);
    expect(takeEarlyFetch("/a", 1500)).toBeNull();
  });

  it("없는 경로·window 없는 서버는 null 이다", () => {
    store({});
    expect(takeEarlyFetch("/x")).toBeNull();
    delete (globalThis as unknown as { window?: unknown }).window;
    expect(takeEarlyFetch("/x")).toBeNull();
  });

  it("묵은 응답은 버린다", async () => {
    store({ "/a": { t: 0, p: Promise.resolve(new Response("{}")) } });
    expect(takeEarlyFetch("/a", EARLY_MAX_AGE_MS + 1)).toBeNull();
  });

  it("401 이나 네트워크 오류는 버려 평소 길(되살리기·재시도)이 처음부터 가게 한다", async () => {
    store({
      "/a": { t: 0, p: Promise.resolve(new Response("{}", { status: 401 })) },
      "/b": { t: 0, p: Promise.reject(new TypeError("network")) },
    });
    expect(await takeEarlyFetch("/a", 10)).toBeNull();
    expect(await takeEarlyFetch("/b", 10)).toBeNull();
  });

  it("404 같은 다른 실패는 그대로 내준다 — 화면이 평소처럼 해석한다", async () => {
    store({ "/a": { t: 0, p: Promise.resolve(new Response("{}", { status: 404 })) } });
    expect((await takeEarlyFetch("/a", 10))?.status).toBe(404);
  });
});
