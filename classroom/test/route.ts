// `next/navigation` 대역의 상태 — 시험이 지금 주소를 정하고, 이동 호출을 읽는다. `push`·`replace` 는 주소를 실제로 바꾸고
// 주소를 읽는 화면을 다시 그리게 한다(탭이 주소로 말하는 화면을 위해).
import { useSyncExternalStore } from "react";
import { vi } from "vitest";

const listeners = new Set<() => void>();
let version = 0;

function notify() {
  version += 1;
  for (const listener of listeners) listener();
}

function navigate(href: string) {
  const url = new URL(href, "http://localhost");
  routeState.pathname = url.pathname;
  routeState.search = url.search.replace(/^\?/, "");
  notify();
}

export const routeState = {
  pathname: "/",
  search: "",
  params: {} as Record<string, string>,
  router: {
    push: vi.fn((href: string) => navigate(href)),
    replace: vi.fn((href: string) => navigate(href)),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
  },
};

/** 주소를 읽는 훅이 바뀐 주소를 다시 읽게 한다. */
export function useRouteVersion(): number {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => version,
    () => version,
  );
}

/** 지금 주소(경로와 질의). */
export function currentUrl(): string {
  return routeState.search ? `${routeState.pathname}?${routeState.search}` : routeState.pathname;
}

export function setRoute(route: { pathname: string; search?: string; params?: Record<string, string> }) {
  routeState.pathname = route.pathname;
  routeState.search = route.search ?? "";
  routeState.params = route.params ?? {};
  notify();
}

export function resetRoute() {
  routeState.pathname = "/";
  routeState.search = "";
  routeState.params = {};
  for (const fn of Object.values(routeState.router)) fn.mockClear();
}
