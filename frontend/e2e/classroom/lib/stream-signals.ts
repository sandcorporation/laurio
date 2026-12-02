// 실시간 스트림 신호를 시험이 쥔다(#1577) — 「신호가 늦게 와도」「신호가 두 번 와도」를 시간으로 흉내 내지 않고
// 순서로 만든다. 예전에는 `EventSource` 를 감싸 신호를 1.5초 미루고(`window.setTimeout`) 시험이 그만큼 기다렸다.
// 그 시험이 보려는 것은 간격이 아니라 **순서**다 — 신호가 응답·재조회가 끝난 뒤에 닿는가, 조회가 도는 사이에 닿는가.
// 그래서 신호를 붙잡았다가(`hold`) 시험이 원하는 사건 뒤에 풀어 준다(`release`) — 느린 머신에서도 순서가 바뀌지
// 않고, 빠른 머신에서도 남는 시간이 없다.
//
// 신호가 화면에 닿았음을 `arrived`·`next` 로 기다릴 수 있다 — 「더 오는 요청이 없다」는 부정 단언 앞에서 그 변경의
// 신호가 이미 닿았다는 사건을 이름 붙이는 데 쓴다(신호가 영영 안 오면 부정 단언이 거저 통과하지 않고 시험이 멈춘다).
//
// 화면을 열기 **전에** 건다(`page.goto` 전) — 앱이 스트림을 열며 `addEventListener` 를 부르는 순간을 감싸야 한다.
import type { Page, Request } from "@playwright/test";

export interface TapOptions {
  /** 이 종류는 화면에 바로 넘기지 않고 `release()` 가 부를 때까지 붙잡는다. */
  hold?: string[];
  /** 이 종류는 같은 본문으로 두 번 넘긴다 — 첫 번째는 바로, 두 번째는 `release()` 가 부를 때. */
  twice?: string[];
  /** 이 종류는 신호 본문의 `rev` 를 뺀다(번호를 모르는 옛 서버). */
  stripRev?: string[];
}

export interface SignalTap {
  /** 지금까지 화면에 닿은 그 종류의 신호 수(붙잡은 것도 센다). */
  count(kind: string): number;
  /** 그 종류의 신호가 `atLeast` 개 닿을 때까지. 붙잡은 신호는 닿은 것이지 앱이 받은 것은 아니다. */
  arrived(kind: string, atLeast: number): Promise<void>;
  /** 지금 이후 그 종류의 신호가 하나 더 닿을 때까지 — 변경을 일으키기 **전에** 부른다. */
  next(kind: string): Promise<void>;
  /** 붙잡은(`hold`) 신호와 두 번째(`twice`) 신호를 앱에 넘긴다. */
  release(): Promise<void>;
}

interface Waiter {
  kind: string;
  atLeast: number;
  resolve: () => void;
}

const BINDING = "__streamSignalTap";
const RELEASE = "__streamSignalRelease";

export async function tapSignals(page: Page, options: TapOptions = {}): Promise<SignalTap> {
  const counts = new Map<string, number>();
  const waiters: Waiter[] = [];
  const count = (kind: string) => counts.get(kind) ?? 0;

  await page.exposeFunction(BINDING, (kind: string) => {
    const total = count(kind) + 1;
    counts.set(kind, total);
    for (const waiter of [...waiters]) {
      if (waiter.kind !== kind || total < waiter.atLeast) continue;
      waiters.splice(waiters.indexOf(waiter), 1);
      waiter.resolve();
    }
  });

  await page.addInitScript(
    ({ hold, twice, strip, binding, release }) => {
      const scope = window as unknown as Record<string, unknown>;
      const queued: Array<() => void> = [];
      scope[release] = () => {
        for (const deliver of queued.splice(0)) deliver();
      };
      const original = EventSource.prototype.addEventListener;
      EventSource.prototype.addEventListener = function (
        this: EventSource,
        kind: string,
        listener: unknown,
        ...rest: unknown[]
      ) {
        const call = original as (...args: unknown[]) => void;
        if (typeof listener !== "function") return call.call(this, kind, listener, ...rest);
        const tapped = (event: Event) => {
          let delivered = event;
          if (strip.includes(kind)) {
            const payload = JSON.parse((event as MessageEvent<string>).data) as Record<string, unknown>;
            delete payload.rev;
            delivered = new MessageEvent(kind, { data: JSON.stringify(payload) });
          }
          const deliver = () => (listener as (e: Event) => void)(delivered);
          if (twice.includes(kind)) queued.push(deliver);
          if (hold.includes(kind)) queued.push(deliver);
          else deliver();
          const report = scope[binding] as ((kind: string) => Promise<void>) | undefined;
          Promise.resolve(report?.(kind)).catch(() => undefined);
        };
        return call.call(this, kind, tapped, ...rest);
      } as typeof EventSource.prototype.addEventListener;
    },
    {
      hold: options.hold ?? [],
      twice: options.twice ?? [],
      strip: options.stripRev ?? [],
      binding: BINDING,
      release: RELEASE,
    },
  );

  const arrived = (kind: string, atLeast: number) =>
    count(kind) >= atLeast
      ? Promise.resolve()
      : new Promise<void>((resolve) => waiters.push({ kind, atLeast, resolve }));

  return {
    count,
    arrived,
    next: (kind) => arrived(kind, count(kind) + 1),
    release: async () => {
      await page.evaluate((name) => (window as unknown as Record<string, () => void>)[name]?.(), RELEASE);
    },
  };
}

// 이 시간 동안 요청이 하나도 나가거나 끝나지 않으면 조용한 것이다. 신호가 닿으면 앱의 재조회는 같은 렌더 한두 번 안에 나간다
// (신호 핸들러 → 상태 갱신 → 효과 → fetch) — 수 ms 다. 예전 시험은 1.5~2.5초를 못 박아 기다렸다.
const QUIET_MS = 400;

/**
 * 요청이 조용해질 때까지 — 「더 오는 요청이 없다」를 보기 전, 또는 열릴 때의 재연결 재조회가 있을지 없을지 모르는 화면에서
 * 세기 전의 한 곳. 이름 붙일 사건이 하나로 정해지지 않는 부정 단언의 앞자리라 **부른 순간부터** `QUIET_MS` 동안 요청이
 * 나가지도 끝나지도 않을 때까지 기다린다(요청이 보이면 다시 센다, 스트림 연결은 세지 않는다). Playwright 의 `networkidle`
 * 은 쓰지 않는다 — 이미 조용했던 화면에서는 부르는 즉시 돌아와, 방금 놓은 신호의 재조회가 나가기 전에 센다.
 * 그 변경의 신호가 이미 닿았음은 `tapSignals` 의 `next`·`arrived` 로 먼저 기다린다 — 이 대기 하나가 전부를 대신하지 않는다.
 */
export function untilQuiet(page: Page): Promise<void> {
  return new Promise((resolve) => {
    let inflight = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const counted = (request: Request) => request.resourceType() !== "eventsource";
    const arm = () => {
      clearTimeout(timer);
      // TEST-WAIT-EXCEPTION: 「더 오는 요청이 없다」는 사건이 없는 부정 단언이라 요청이 조용한 창을 잰다 — 시험 쪽 유일한 자리.
      if (inflight === 0) timer = setTimeout(finish, QUIET_MS);
    };
    const started = (request: Request) => {
      if (!counted(request)) return;
      inflight += 1;
      clearTimeout(timer);
    };
    const ended = (request: Request) => {
      if (!counted(request)) return;
      inflight = Math.max(0, inflight - 1);
      arm();
    };
    const finish = () => {
      page.off("request", started);
      page.off("requestfinished", ended);
      page.off("requestfailed", ended);
      resolve();
    };
    page.on("request", started);
    page.on("requestfinished", ended);
    page.on("requestfailed", ended);
    arm();
  });
}
