// 화면 하나를 앱이 실제로 감싸는 것(`BusyGuard`·`MeProvider`·`EventStreamProvider`)과 함께 그린다 — 주소는 `setRoute`, 서버는 `mockBff` 가 정한다.
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

import { BusyGuard } from "@codemit/bff-client/busy-guard";

import { MeProvider } from "@/lib/auth/me-context";
import { EventStreamProvider } from "@/lib/events/stream-context";

import { mockBff, type BffMock } from "./bff";
import { me } from "./fixtures";
import { setRoute } from "./route";

export type Screen = { bff: BffMock; route: Parameters<typeof setRoute>[0] };

/** 대역과 주소를 정해 화면을 그린다. `signedIn: false` 면 `/accounts/me` 가 401 이다. */
export function renderScreen(
  ui: ReactElement,
  options: { route: Parameters<typeof setRoute>[0]; signedIn?: boolean; bff?: BffMock },
) {
  const bff = options.bff ?? mockBff();
  if (options.signedIn !== false) bff.on("get", "/api/accounts/me", me());
  setRoute(options.route);
  const view = render(
    <>
      <BusyGuard />
      <MeProvider>
        <EventStreamProvider>{ui}</EventStreamProvider>
      </MeProvider>
    </>,
  );
  return { bff, ...view };
}
