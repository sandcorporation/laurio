import { afterEach, describe, expect, it, vi } from "vitest";

import { createBffClient } from "./client";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

describe("createBffClient takeEarly", () => {
  it("미리 보낸 GET 의 응답을 첫 시도로 쓰고 새로 보내지 않는다", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const client = createBffClient({
      onUnauthorized: () => {},
      takeEarly: (path) => (path === "/api/backend/a" ? Promise.resolve(json(200, { id: 1 })) : null),
    });
    expect(await client.get("/api/backend/a")).toEqual({ ok: true, status: 200, data: { id: 1 } });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("미리 보낸 응답이 없으면(null) 평소처럼 보낸다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, { id: 2 }));
    vi.stubGlobal("fetch", fetchMock);
    const client = createBffClient({ onUnauthorized: () => {}, takeEarly: () => Promise.resolve(null) });
    expect(await client.get("/api/backend/a")).toEqual({ ok: true, status: 200, data: { id: 2 } });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("GET 이 아니면 묻지도 않는다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(200, {}));
    vi.stubGlobal("fetch", fetchMock);
    const takeEarly = vi.fn(() => Promise.resolve(json(200, { stale: true })));
    const client = createBffClient({ onUnauthorized: () => {}, takeEarly });
    await client.post("/api/backend/a", {});
    expect(takeEarly).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("실패 응답(404)도 평소와 같이 해석한다", async () => {
    vi.stubGlobal("fetch", vi.fn());
    const client = createBffClient({
      onUnauthorized: () => {},
      takeEarly: () => Promise.resolve(json(404, { detail: "없다" })),
    });
    const result = await client.get("/api/backend/a");
    expect(result.ok).toBe(false);
    expect(result.ok ? 0 : result.status).toBe(404);
  });
});
