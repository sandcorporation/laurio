// 청크를 못 받아 화면이 깨지면 오류 화면이 한 번 새로고침한다(#1638).
import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import ErrorScreen from "@/app/error";

vi.mock("@sentry/nextjs", () => ({ captureException: vi.fn() }));

function stubReload() {
  const reload = vi.fn();
  vi.stubGlobal("location", { ...window.location, reload });
  return reload;
}

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

describe("오류 화면", () => {
  it("청크 로드 실패면 새로고침한다", () => {
    const reload = stubReload();
    render(<ErrorScreen error={new Error("Failed to load chunk /_next/static/chunks/a.js from module 1")} reset={() => {}} />);
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("다른 오류는 새로고침하지 않는다", () => {
    const reload = stubReload();
    render(<ErrorScreen error={new Error("boom")} reset={() => {}} />);
    expect(reload).not.toHaveBeenCalled();
  });
});
