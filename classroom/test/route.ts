// `next/navigation` 대역의 상태 — 시험이 지금 주소를 정하고, 이동 호출을 읽는다.
import { vi } from "vitest";

export const routeState = {
  pathname: "/",
  search: "",
  params: {} as Record<string, string>,
  router: {
    push: vi.fn(),
    replace: vi.fn(),
    back: vi.fn(),
    forward: vi.fn(),
    refresh: vi.fn(),
    prefetch: vi.fn(),
  },
};

export function setRoute(route: { pathname: string; search?: string; params?: Record<string, string> }) {
  routeState.pathname = route.pathname;
  routeState.search = route.search ?? "";
  routeState.params = route.params ?? {};
}

export function resetRoute() {
  routeState.pathname = "/";
  routeState.search = "";
  routeState.params = {};
  for (const fn of Object.values(routeState.router)) fn.mockReset();
}
