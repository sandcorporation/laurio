// 시험의 「장면」(클래스·문제·초대·참여자)을 파일 범위 `beforeAll` 에서 API 로 한꺼번에 짓는다(#1584).
//
// 서버 상태를 바꾸는 시험은 시험마다 자기 클래스가 있어야 서로 새지 않는다. 그래서 장면을 **나누지 않고**, 짓는 때와 방식만 바꾼다:
// 시험마다 로그인·클래스·초대·참여를 차례로 부르던 것을 `beforeAll` 에서 장면 여럿을 **동시에** 짓는다(백엔드는 gunicorn 일꾼이
// 여럿이라 서로 다른 계정·클래스의 호출은 겹쳐 돈다). 시험은 제 장면 하나만 받아 쓰고, 그 장면의 클래스를 다른 시험이 만지지 않는다.
// 브라우저 컨텍스트·페이지를 만들지 않는다 — 준비에는 화면이 필요 없다.
import { expect, test } from "@playwright/test";

import { publicOrigin } from "../../lib/session";

function classroomOrigin(): string {
  return new URL(process.env.CODEMIT_CLASSROOM_E2E_BASE_URL ?? "http://127.0.0.1:53002").origin;
}

/** 응답 — Playwright 의 `APIResponse` 와 같은 낱말(`ok()`·`status()`·`json()`)만 둔다. 본문은 미리 읽어 둔다. */
export type SceneResponse = {
  ok: () => boolean;
  status: () => number;
  url: () => string;
  text: () => Promise<string>;
  json: () => Promise<any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  /** 응답이 심으려던 쿠키(`이름=값` 앞부분만) — 로그인에서 세션 쿠키를 꺼낸다. */
  setCookies: string[];
};

type SceneRequestOptions = { data?: unknown };

/** 장면을 짓는 쪽의 API — `classroomApi(page)` 와 같은 모양(상태를 바꾸는 요청에 Origin 을 붙인다)이되 페이지·컨텍스트 없이 서 있다. */
export type SceneApi = {
  get: (url: string, options?: SceneRequestOptions) => Promise<SceneResponse>;
  post: (url: string, options?: SceneRequestOptions) => Promise<SceneResponse>;
  dispose: () => Promise<void>;
};

async function send(url: string, init: RequestInit): Promise<SceneResponse> {
  // 연결이 끊긴 것(일시 오류)만 두 번 더 건다 — `establishClassroomSession` 의 `maxRetries: 2` 와 같다.
  let last: unknown;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const response = await fetch(url, { ...init, redirect: "manual" });
      const body = await response.text();
      return {
        ok: () => response.status >= 200 && response.status < 300,
        status: () => response.status,
        url: () => url,
        text: async () => body,
        json: async () => JSON.parse(body),
        setCookies: response.headers.getSetCookie().map((line) => line.split(";")[0]),
      };
    } catch (cause) {
      last = cause;
    }
  }
  throw last;
}

/**
 * 공개 앱에 화면 없이 로그인하고(`establishClassroomSession` 과 같은 길, 같은 시드는 같은 계정이다) 강의실 BFF 를 부르는 API 를 돌려준다.
 * Playwright 의 컨텍스트·요청 객체를 만들지 않는다 — 시험마다 수십 개를 만들면 추적(trace)이 그만큼 불어난다.
 */
export async function sceneSession(seed: string): Promise<SceneApi> {
  const origin = publicOrigin();
  const login = await send(`${origin}/api/auth/social/kakao/login`, {
    method: "POST",
    headers: { "content-type": "application/json", origin },
    body: JSON.stringify({ access_token: `${seed}:${seed}@example.test` }),
  });
  if (!login.ok()) {
    throw new Error(`공개 앱 세션을 세우지 못했다(seed=${seed}, ${login.status()}): ${(await login.text()).slice(0, 300)}`);
  }
  // 로그인 응답의 Set-Cookie 에서 두 쿠키 값을 꺼낸다 — `fetch` 에는 쿠키 저장소가 없다.
  const cookieValue = (name: string) =>
    login.setCookies.find((line) => line.startsWith(`${name}=`))?.slice(name.length + 1);
  const access = cookieValue("codemit_access");
  const refresh = cookieValue("codemit_refresh");
  if (!access || !refresh) throw new Error("로그인 응답에 codemit_access/codemit_refresh 쿠키가 없다.");

  const classroom = classroomOrigin();
  const cookie = `codemit_access=${access}; codemit_refresh=${refresh}`;
  const call = (method: "GET" | "POST", url: string, options?: SceneRequestOptions) =>
    send(`${classroom}${url}`, {
      method,
      headers: {
        cookie,
        ...(method === "GET" ? {} : { origin: classroom }),
        ...(options?.data === undefined ? {} : { "content-type": "application/json" }),
      },
      body: options?.data === undefined ? undefined : JSON.stringify(options.data),
    });
  return {
    get: (url, options) => call("GET", url, options),
    post: (url, options) => call("POST", url, options),
    dispose: async () => {},
  };
}

/** 호출이 성공했는지 확인하고 본문을 돌려준다 — 준비 단계의 실패를 화면 단언까지 끌고 가지 않는다. */
export async function okJson<T>(response: SceneResponse): Promise<T> {
  expect(response.ok(), `${response.url()} → ${response.status()}`).toBeTruthy();
  return (await response.json()) as T;
}

/**
 * 장면 여럿을 동시에 짓는다. 장면마다 시드가 다르고(= 계정·클래스가 다르다) 서로의 결과를 읽지 않으므로 순서가 상관없다.
 * 같은 이름이 둘이거나 클래스 번호가 겹치면 시험끼리 상태가 샌다는 뜻이라 여기서 멈춘다.
 */
export async function buildScenes<K extends string, S extends { classId: number }>(
  builders: Record<K, () => Promise<S>>,
): Promise<Record<K, S>> {
  const keys = Object.keys(builders) as K[];
  const built = await Promise.all(keys.map((key) => builders[key]()));
  const ids = built.map((scene) => scene.classId);
  expect(new Set(ids).size, "장면마다 자기 클래스가 있어야 시험끼리 상태가 새지 않는다").toBe(ids.length);
  return Object.fromEntries(keys.map((key, index) => [key, built[index]])) as unknown as Record<K, S>;
}

/** 클래스 하나(소유자는 `seed` 의 계정) — 가장 흔한 장면의 바닥. */
export async function createClassScene(owner: SceneApi, seed: string, name = `실시간 ${seed}`) {
  const created = await okJson<{ id: number; join_code: string }>(
    await owner.post("/api/backend/classroom/classes", { data: { name, instructor_display_name: "김소유" } }),
  );
  return { classId: created.id, joinCode: created.join_code };
}

/**
 * 시험 파일 위쪽에서 한 번 부른다 — 장면 이름마다 `build(이름, 시드)` 를 `beforeAll` 에서 동시에 짓고, 짓는 대로 채워지는 표를 돌려준다.
 * 장면이 많으면 훅을 여럿으로 나눈다(훅 하나도 시험 한도 3초 안이다 — 한도를 늘리지 않는다). 시드는 `접두-이름-일꾼-시각` 이라
 * 파일·이름이 다르면 계정·클래스가 다르다.
 */
export function registerScenes<K extends string, S extends { classId: number }>(
  prefix: string,
  keys: readonly K[],
  build: (key: K, seed: string) => Promise<S>,
  perHook = 6,
): Record<K, S> {
  const scenes = {} as Record<K, S>;
  for (let at = 0; at < keys.length; at += perHook) {
    const chunk = keys.slice(at, at + perHook);
    test.beforeAll(async () => {
      const stamp = `${test.info().workerIndex}-${Date.now()}`;
      const built = await buildScenes(
        Object.fromEntries(chunk.map((key) => [key, () => build(key, `${prefix}-${key}-${stamp}`)])) as Record<K, () => Promise<S>>,
      );
      Object.assign(scenes, built);
    });
  }
  return scenes;
}

/**
 * 장면끼리 상태가 새지 않음을 보이는 시험 하나 — 장면마다 클래스·계정이 다르고, 그 클래스에는 그 장면의 계정만 있다.
 * 시험이 바꾸는 것(보관·내보내기·수락·이전 요청…)은 제 장면의 클래스에만 닿으므로 다른 시험의 장면은 시험 순서와 상관없이 그대로다.
 */
export function expectScenesIsolated(scenes: Record<string, { seed: string; classId: number }>) {
  const list = Object.values(scenes);
  expect(list.length).toBeGreaterThan(0);
  expect(new Set(list.map((scene) => scene.classId)).size, "클래스가 겹치면 시험끼리 상태가 샌다").toBe(list.length);
  expect(new Set(list.map((scene) => scene.seed)).size, "계정이 겹치면 시험끼리 상태가 샌다").toBe(list.length);
}
