// 청크를 못 받으면 한 번 새로고침한다(#1638) — 배포가 바뀌면 열려 있던 탭이 가리키는 청크 파일이 사라진다.
import { describe, expect, it, vi } from "vitest";

import { isChunkLoadError, reloadOnceForChunkError, type ReloadablePage } from "./chunk-reload";

function fakePage(overrides: Partial<ReloadablePage> = {}) {
  const store = new Map<string, string>();
  const page = {
    online: true,
    now: () => 1_000_000,
    storage: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) },
    reload: vi.fn(),
    ...overrides,
  };
  return page;
}

// Turbopack 프로덕션 런타임이 던지는 모양 — 이름은 그냥 Error 다.
const turbopack = new Error("Failed to load chunk /_next/static/chunks/abc.js from module 42");
const webpack = Object.assign(new Error("Loading chunk 123 failed."), { name: "ChunkLoadError" });

describe("청크 로드 실패 판정", () => {
  it.each([turbopack, webpack, new Error("Loading CSS chunk 5 failed.")])("%s 는 청크 실패다", (error) => {
    expect(isChunkLoadError(error)).toBe(true);
  });

  it.each([new Error("Cannot read properties of undefined"), "Failed to load chunk x", undefined])(
    "%s 는 아니다",
    (error) => {
      expect(isChunkLoadError(error)).toBe(false);
    },
  );
});

describe("한 번만 새로고침", () => {
  it("처음 실패하면 새로고침하고, 바로 또 실패하면 하지 않는다", () => {
    const page = fakePage();
    expect(reloadOnceForChunkError(turbopack, page)).toBe(true);
    expect(reloadOnceForChunkError(turbopack, page)).toBe(false);
    expect(page.reload).toHaveBeenCalledTimes(1);
  });

  it("시간이 지난 뒤의 실패(다음 배포)는 다시 한 번 새로고침한다", () => {
    let now = 1_000_000;
    const page = fakePage({ now: () => now });
    reloadOnceForChunkError(turbopack, page);
    now += 10 * 60 * 1000;
    expect(reloadOnceForChunkError(turbopack, page)).toBe(true);
    expect(page.reload).toHaveBeenCalledTimes(2);
  });

  it("끊긴 상태에서는 새로고침하지 않는다 — 브라우저 오류 화면으로 바뀐다", () => {
    const page = fakePage({ online: false });
    expect(reloadOnceForChunkError(turbopack, page)).toBe(false);
    expect(page.reload).not.toHaveBeenCalled();
  });

  it("저장소를 못 쓰면 새로고침하지 않는다 — 되풀이를 막을 수 없다", () => {
    const page = fakePage({
      storage: {
        getItem: () => {
          throw new Error("SecurityError");
        },
        setItem: () => {},
      },
    });
    expect(reloadOnceForChunkError(turbopack, page)).toBe(false);
    expect(page.reload).not.toHaveBeenCalled();
  });

  it("다른 오류에는 아무것도 하지 않는다", () => {
    const page = fakePage();
    expect(reloadOnceForChunkError(new Error("boom"), page)).toBe(false);
    expect(page.reload).not.toHaveBeenCalled();
  });
});
