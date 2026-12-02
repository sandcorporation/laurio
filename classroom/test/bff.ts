// BFF 대역 — 컴포넌트가 부르는 `/api/backend/...` 를 가로채 백엔드 OpenAPI 스키마의 응답 꼴로만 답한다(ADR-0086).
//
// 응답 본문의 타입은 `schema.gen.ts` 의 경로·메서드에서 뽑는다 — 손으로 쓴 임의 객체가 아니라 백엔드가 실제로 주는
// 꼴이어야 컴파일된다. 길을 등록하지 않은 요청은 시험을 실패시킨다(`assertNoUnhandled`).
import type { paths } from "@codemit/bff-client/schema";
import { vi } from "vitest";

type Method = "get" | "post" | "put" | "patch" | "delete";

type SuccessBody<P extends keyof paths, M extends Method> = M extends keyof paths[P]
  ? paths[P][M] extends { responses: infer R }
    ? {
        [S in keyof R & (200 | 201 | 202 | 204)]: R[S] extends { content: { "application/json": infer B } } ? B : undefined;
      }[keyof R & (200 | 201 | 202 | 204)]
    : never
  : never;

export type Call = { method: string; path: string; query: URLSearchParams; body: unknown };

type Responder<B> = B | ((call: Call) => B | Response | Promise<B | Response>);

type Route = {
  method: string;
  pattern: RegExp;
  template: string;
  /** 브라우저가 우리 서버를 거치지 않고 직접 치는 바깥 주소(예: 벤더의 키 확인). */
  external?: string;
  respond: (call: Call) => Response | Promise<Response>;
};

function patternOf(template: string): RegExp {
  const bffPath = template.replace(/^\/api\//, "/api/backend/");
  const source = bffPath.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{[^}]+\}/g, "[^/]+");
  return new RegExp(`^${source}/?$`);
}

function json(body: unknown, status = 200): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function failure(status: number, detail: unknown): Response {
  return json({ detail }, status);
}

const active: BffMock[] = [];

/** 한 시험 안에서 쓰는 BFF 대역. 시험 끝에 `unstubAllGlobals` 로 되돌아간다. */
export function mockBff() {
  const routes: Route[] = [];
  const calls: Call[] = [];
  const unhandled: string[] = [];

  async function handle(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
    const request = input instanceof Request ? input : null;
    const url = new URL(request ? request.url : String(input), "http://localhost");
    const method = (request?.method ?? init?.method ?? "GET").toUpperCase();
    let body: unknown;
    const raw = request ? await request.clone().text() : typeof init?.body === "string" ? init.body : "";
    if (raw) {
      try {
        body = JSON.parse(raw);
      } catch {
        body = raw;
      }
    }
    const call: Call = { method, path: url.pathname, query: url.searchParams, body };
    calls.push(call);
    // 뒤에 등록한 길이 이긴다 — 시험이 기본값 위에 덮어쓴다.
    const absolute = request || /^https?:\/\//.test(String(input)) ? `${url.origin}${url.pathname}` : null;
    // 글자 그대로인 길이 이긴다(`/classes/joined` 가 `/classes/{class_id}` 보다) — 같은 구체성이면 뒤에 등록한 것이 이긴다.
    const route = routes
      .map((r, order) => ({ r, order, params: (r.template.match(/\{/g) ?? []).length }))
      .filter(({ r }) => r.method === method && (r.external ? r.external === absolute : r.pattern.test(url.pathname)))
      .sort((a, b) => a.params - b.params || b.order - a.order)[0]?.r;
    if (!route) {
      unhandled.push(`${method} ${absolute && !url.pathname.startsWith("/api/") ? absolute : url.pathname}`);
      return failure(404, "대역이 없는 요청");
    }
    return route.respond(call);
  }

  vi.stubGlobal("fetch", vi.fn(handle));

  function on<P extends keyof paths, M extends Method>(
    method: M,
    path: P,
    respond: Responder<SuccessBody<P, M>>,
    status = method === "post" ? 201 : 200,
  ) {
    routes.push({
      method: method.toUpperCase(),
      pattern: patternOf(path),
      template: path,
      respond: async (call) => {
        const value = typeof respond === "function" ? await (respond as (c: Call) => unknown)(call) : respond;
        if (value instanceof Response) return value;
        return json(value, value === undefined ? 204 : status);
      },
    });
  }

  /** 백엔드 스키마에 없는 이 앱 자신의 길(`/api/theme` 같은 라우트 핸들러)에 답한다 — 상태만 정한다. */
  function local(method: Method, path: string, respond: (call: Call) => Response | Promise<Response>) {
    routes.push({ method: method.toUpperCase(), pattern: new RegExp(`^${path.replace(/[.*+?^$()|[\]\\]/g, "\\$&")}/?$`), template: path, respond });
  }

  /** 바깥 주소로 나가는 호출에 답한다(스키마 타입이 없다) — 상태와 본문만 정한다. */
  function external(method: Method, url: string, respond: (call: Call) => Response | Promise<Response>) {
    routes.push({ method: method.toUpperCase(), pattern: /^$/, template: url, external: url, respond });
  }

  /** 같은 길의 마지막 호출 본문. */
  function bodiesOf(method: string, pathPart: string): unknown[] {
    return calls.filter((c) => c.method === method.toUpperCase() && c.path.includes(pathPart)).map((c) => c.body);
  }

  function countOf(method: string, pathPart: string): number {
    return calls.filter((c) => c.method === method.toUpperCase() && c.path.includes(pathPart)).length;
  }

  const mock = { on, local, external, calls, unhandled, bodiesOf, countOf };
  active.push(mock);
  return mock;
}

export type BffMock = {
  on: <P extends keyof paths, M extends Method>(
    method: M,
    path: P,
    respond: Responder<SuccessBody<P, M>>,
    status?: number,
  ) => void;
  local: (method: Method, path: string, respond: (call: Call) => Response | Promise<Response>) => void;
  external: (method: Method, url: string, respond: (call: Call) => Response | Promise<Response>) => void;
  calls: Call[];
  unhandled: string[];
  bodiesOf: (method: string, pathPart: string) => unknown[];
  countOf: (method: string, pathPart: string) => number;
};

/** 시험 끝마다(setup 의 afterEach) 부른다 — 길을 등록하지 않은 요청이 있었으면 시험을 실패시킨다. */
export function assertNoUnhandled() {
  const missed = active.flatMap((mock) => mock.unhandled);
  active.length = 0;
  if (missed.length > 0) {
    throw new Error(`대역이 없는 요청: ${[...new Set(missed)].join(", ")}`);
  }
}
