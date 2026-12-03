// 첫 방문의 `/api` 를 JS 보다 먼저 쏜다(#1588).
//
// 문서가 오면 브라우저는 JS 청크를 받고 읽은 **뒤에야** 화면 코드가 `/api` 를 부른다 — 첫 방문의 표시 시간은
// 「JS 도착 + 응답」이 직렬이다. 그래서 `<head>` 의 작은 인라인 스크립트가 문서를 읽는 즉시 첫 화면에 필요한
// GET 을 미리 보내 두고, 화면 코드의 첫 호출이 같은 경로면 그 응답을 그대로 가져다 쓴다
// (`take.ts` → `createBffClient` 의 `takeEarly`).
//
// **브라우저가 보내는 요청 그대로다.** 같은 쿠키·같은 BFF 프록시 경로를 거치므로 권한·인증 판정은 백엔드가 같은
// 방식으로 하고, e2e 의 `page.route`·`waitForResponse` 도 이 요청을 본다(서버에서 미리 읽어 HTML 에 실으면
// 브라우저가 못 보는 요청이 되어 가로채기 시험이 어긋난다). 가져다 쓰는 쪽은 401 을 버리고 평소대로 되살리기·재시도를
// 한다. 한 번 가져다 쓰면 사라지고(다시 읽기·새로고침은 평소처럼 새로 부른다) 10초가 지나도 버린다.
//
// **쓰지 않을 요청은 보내지 않는다** — 규칙은 화면 코드가 첫 마운트에 **반드시** 부르는 경로만 둔다. 알림 개수는
// 세션이 확인된 뒤에만 묻는다는 규율(#237) 때문에 넣지 않는다. 로그인 쿠키가 없으면 스크립트 자체를 싣지 않는다
// (`app/layout.tsx`).

export const EARLY_STORE_KEY = "__codemitEarly";
/** 가져다 쓸 수 있는 시간 — 이보다 묵은 응답은 버리고 새로 부른다. */
export const EARLY_MAX_AGE_MS = 10_000;

type Rule = {
  /** `location.pathname` 과 맞는 정규식 원문. 캡처 그룹은 `$1`·`$2` 로 경로에 들어간다. */
  pattern: string;
  /** 있으면 `location.search` 도 이 정규식과 맞아야 한다 — 같은 경로에서 쿼리로 갈리는 화면(탭)용. */
  search?: string;
  paths: string[];
};

const CLASS_API = "/api/backend/classroom/classes";

/** 어느 화면에서나 헤더가 첫 마운트에 부르는 것. **`accounts/me` 는 넣지 않는다** — 세션이 확인돼야 실시간 스트림이 열리고
 * (`lib/events/stream-context.tsx`), 스트림이 열리면 화면이 한 번 다시 읽는다. `me` 를 미리 받으면 스트림이 첫 화면 읽기보다
 * 먼저 열려 「첫 읽기 → 스트림 → 다시 읽기」 순서가 뒤집히고, 그 사이에 바뀐 상태를 첫 읽기가 줍는다 — 보관·숨김 신호의 초점 이동이
 * 「바뀌는 순간」이 없어져 건너뛴다(`realtime-class-changes.spec.ts` 의 보관 시험 셋이 이렇게 빨개졌다). */
export const SHARED_PATHS = ["/api/backend/feedback/permission"];

export const EARLY_RULES: Rule[] = [
  { pattern: "^/$", paths: [CLASS_API, `${CLASS_API}/joined`] },
  {
    pattern: "^/classes/(\\d+)$",
    paths: [`${CLASS_API}/$1`, `${CLASS_API}/$1/problems`, `${CLASS_API}/$1/recent-attempts`],
  },
  {
    pattern: "^/classes/(\\d+)/settings$",
    paths: [
      `${CLASS_API}/$1`,
      `${CLASS_API}/$1/scoring-models`,
      `${CLASS_API}/$1/scoring-cost`,
      `${CLASS_API}/$1/scoring-calculator`,
      `${CLASS_API}/$1/problems`,
      `${CLASS_API}/$1/members`,
    ],
  },
  // 같은 `/classes/N` 에서 탭이 첫 마운트에 부르는 것 — 위 규칙(클래스·문제·최근 시도)에 더해 보낸다.
  { pattern: "^/classes/(\\d+)$", search: "(^|[?&])tab=instructors(&|$)", paths: [`${CLASS_API}/$1/instructors`, `${CLASS_API}/$1/co-instructor-invites`] },
  { pattern: "^/classes/(\\d+)$", search: "(^|[?&])tab=participants(&|$)", paths: [`${CLASS_API}/$1/roster-grid`] },
  {
    pattern: "^/classes/(\\d+)/problems/new$",
    paths: [`${CLASS_API}/$1`, `${CLASS_API}/$1/scoring-models`, `${CLASS_API}/$1/scoring-cost`],
  },
  {
    pattern: "^/classes/(\\d+)/problems/(\\d+)$",
    paths: [`${CLASS_API}/$1`, `${CLASS_API}/$1/scoring-models`, `${CLASS_API}/$1/problems/$2`, `${CLASS_API}/$1/scoring-cost?problem_id=$2`],
  },
  { pattern: "^/classes/(\\d+)/problems/(\\d+)/submit$", paths: [`${CLASS_API}/$1/problems/$2/mine`] },
  { pattern: "^/notifications$", paths: ["/api/backend/notifications/me?classroom_only=true"] },
  {
    pattern: "^/classes/(\\d+)/problems/mine$",
    paths: [`${CLASS_API}/$1/problems/mine`, CLASS_API, `${CLASS_API}/joined`, `${CLASS_API}/former-instructor`],
  },
];

/** 경로 하나에 맞는 미리 보낼 GET 목록 — 인라인 스크립트가 브라우저에서 하는 일과 같다(시험용). */
export function earlyPathsFor(pathname: string, search: string = ""): string[] {
  const paths = [...SHARED_PATHS];
  for (const rule of EARLY_RULES) {
    const match = new RegExp(rule.pattern).exec(pathname);
    if (match && (!rule.search || new RegExp(rule.search).test(search))) {
      paths.push(...rule.paths.map((path) => path.replace(/\$(\d)/g, (_, index) => match[Number(index)] ?? "")));
    }
  }
  return paths;
}

/** `<head>` 에 싣는 스크립트 본문 — 규칙 표를 그대로 직렬화한다. 실패는 조용히 삼킨다(미리 부르기는 덤이다). */
export function earlyFetchScript(): string {
  const table = JSON.stringify({ shared: SHARED_PATHS, rules: EARLY_RULES }).replace(/</g, "\\u003c");
  return (
    `(function(){try{var t=${table};var s=window.${EARLY_STORE_KEY}={};var p=location.pathname;` +
    `var q=location.search||"";` +
    `var go=function(u){try{s[u]={t:Date.now(),p:fetch(u,{cache:"no-store"})}}catch(e){}};` +
    `t.shared.forEach(go);` +
    `t.rules.forEach(function(r){var m=new RegExp(r.pattern).exec(p);` +
    `if(m&&(!r.search||new RegExp(r.search).test(q)))r.paths.forEach(function(u){go(u.replace(/\\$(\\d)/g,function(_,i){return m[i]||""}))})})}catch(e){}})();`
  );
}
