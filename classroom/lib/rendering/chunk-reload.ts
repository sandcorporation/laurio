// 청크를 못 받으면 한 번 새로고침한다(#1638). 배포가 바뀌면 열려 있던 탭이 가리키는 청크 파일이 사라지고,
// Turbopack 은 실패한 로드를 기억해 같은 탭에서 다시 불러도 같은 실패를 돌려준다 — 새 문서를 받아야 풀린다.

const RELOADED_AT_KEY = "codemit.chunk-reloaded-at";
/** 이 안에 또 실패하면 새로고침해도 낫지 않는 것이다 — 되풀이하지 않고 오류를 그대로 둔다. */
const RELOAD_AGAIN_AFTER_MS = 5 * 60 * 1000;

export interface ReloadablePage {
  online: boolean;
  now: () => number;
  storage: Pick<Storage, "getItem" | "setItem">;
  reload: () => void;
}

function browserPage(): ReloadablePage {
  return {
    online: navigator.onLine,
    now: Date.now,
    // `sessionStorage` 는 읽는 것만으로 던질 수 있어 쓸 때 꺼낸다.
    storage: {
      getItem: (key) => window.sessionStorage.getItem(key),
      setItem: (key, value) => window.sessionStorage.setItem(key, value),
    },
    reload: () => window.location.reload(),
  };
}

/** webpack 은 이름이 `ChunkLoadError`, Turbopack 프로덕션 런타임은 이름 없이 문구만 남긴다. */
export function isChunkLoadError(error: unknown): boolean {
  if (!(error instanceof Error)) return false;
  return error.name === "ChunkLoadError" || /^(Failed to load chunk |Loading (CSS )?chunk )/.test(error.message);
}

/** 새로고침을 걸었으면 true. */
export function reloadOnceForChunkError(error: unknown, page: ReloadablePage = browserPage()): boolean {
  if (!isChunkLoadError(error) || !page.online) return false;
  try {
    const last = Number(page.storage.getItem(RELOADED_AT_KEY) ?? 0);
    if (page.now() - last < RELOAD_AGAIN_AFTER_MS) return false;
    page.storage.setItem(RELOADED_AT_KEY, String(page.now()));
  } catch {
    return false;
  }
  page.reload();
  return true;
}
