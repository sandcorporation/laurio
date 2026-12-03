import { afterEach, describe, expect, it } from "vitest";

import { EARLY_MAX_AGE_MS, EARLY_STORE_KEY, earlyFetchScript, earlyPathsFor } from "./rules";
import { takeEarlyFetch } from "./take";

// 스크립트는 브라우저의 `<head>` 에서 돈다 — 같은 본문을 가짜 window·fetch 로 돌려 무엇을 보내는지 본다.
function runScript(pathname: string): { sent: string[]; window: Record<string, unknown> } {
  const sent: string[] = [];
  const window: Record<string, unknown> = {};
  const fetchFake = (url: string, init: RequestInit) => {
    expect(init).toEqual({ cache: "no-store" });
    sent.push(url);
    return Promise.resolve(new Response("{}"));
  };
  new Function("window", "location", "fetch", earlyFetchScript())(window, { pathname }, fetchFake);
  return { sent, window };
}

describe("earlyFetchScript", () => {
  it.each(["/", "/classes/7", "/classes/7/settings", "/classes/7/problems/mine", "/classes/7/members", "/notifications"])(
    "%s — 브라우저에서 보내는 것이 earlyPathsFor 와 같다",
    (pathname) => {
      expect(runScript(pathname).sent).toEqual(earlyPathsFor(pathname));
    },
  );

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
    expect(runScript("/notifications").sent).toEqual(["/api/backend/feedback/permission"]);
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
