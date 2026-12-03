// 브라우저 쪽 — `rules.ts` 의 스크립트가 미리 보내 둔 응답을 한 번만 내준다(#1588).
import { EARLY_MAX_AGE_MS, EARLY_STORE_KEY } from "./rules";

type Entry = { t: number; p: Promise<Response> };
type Store = Record<string, Entry | undefined>;

/** 같은 경로를 미리 보내 뒀으면 그 응답을 내주고 지운다. 없거나 묵었거나 네트워크 오류·401 이면 `null` — 부른 쪽이
 * 평소처럼 새로 보낸다(되살리기·재시도·오류 표시는 평소 길이 맡는다). */
export function takeEarlyFetch(path: string, now: number = Date.now()): Promise<Response | null> | null {
  if (typeof window === "undefined") return null;
  const store = (window as unknown as Record<string, Store | undefined>)[EARLY_STORE_KEY];
  const entry = store?.[path];
  if (!store || !entry) return null;
  delete store[path];
  if (now - entry.t > EARLY_MAX_AGE_MS) return null;
  return entry.p.then(
    (response) => (response.status === 401 ? null : response),
    () => null,
  );
}
