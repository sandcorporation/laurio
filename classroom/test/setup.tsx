// 컴포넌트 시험 층의 공통 준비(ADR-0086) — jest-dom 단언, 시험마다 정리, next 의 라우팅 표면 대역.
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import type { AnchorHTMLAttributes, ReactNode } from "react";
import { afterEach, beforeEach, vi } from "vitest";

import { assertNoUnhandled } from "./bff";
import { resetRoute } from "./route";

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...rest
  }: { href: string; children?: ReactNode } & AnchorHTMLAttributes<HTMLAnchorElement>) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

// ToastUI 편집기는 실제 브라우저가 있어야 뜬다 — 편집기 위젯 자체는 e2e 가 본다(`e2e-layers.md` 의 KB). 여기서는 글자만 받는 칸이다.
vi.mock("@/app/components/MarkdownEditor", () => ({
  MarkdownEditor: ({
    id,
    label,
    value,
    onChange,
    testId,
  }: {
    id: string;
    label: string;
    value: string;
    onChange: (value: string) => void;
    testId: string;
  }) => <textarea id={id} aria-label={label} data-testid={testId} value={value} onChange={(e) => onChange(e.target.value)} />,
}));

vi.mock("next/navigation", async () => {
  const { routeState } = await import("./route");
  return {
    useRouter: () => routeState.router,
    useParams: () => routeState.params,
    usePathname: () => routeState.pathname,
    useSearchParams: () => new URLSearchParams(routeState.search),
    notFound: () => {
      throw new Error("NEXT_NOT_FOUND");
    },
    redirect: (to: string) => {
      routeState.router.replace(to);
    },
  };
});

// jsdom 에는 EventSource 가 없다 — 실시간 신호는 e2e 의 몫이라 대역은 아무 신호도 보내지 않는다.
class SilentEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onerror: (() => void) | null = null;
  addEventListener() {}
  removeEventListener() {}
  close() {
    this.readyState = 2;
  }
}
beforeEach(() => {
  // jsdom 은 레이아웃이 없다 — 스크롤 호출은 받기만 한다. 화면 안에 들어왔는지(`toBeInViewport`)는 e2e 에 남긴다.
  Element.prototype.scrollIntoView = vi.fn();
  vi.stubGlobal("EventSource", SilentEventSource);
  vi.stubGlobal(
    "matchMedia",
    (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener() {},
      removeEventListener() {},
      addListener() {},
      removeListener() {},
      dispatchEvent: () => false,
    }),
  );
});

afterEach(() => {
  cleanup();
  assertNoUnhandled();
  resetRoute();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
