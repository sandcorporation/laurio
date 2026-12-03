// e2e `ownership-transfer-offer-announce.spec.ts`·`instructors-tab.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 받는 공동 강사의 소유권 이전 제안 카드.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";

import { statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { renderScreen } from "../render";

const PENDING = {
  expires_at: "2026-12-10T00:00:00Z",
  id: 3,
  recipient_co_instructor_id: 9,
  recipient_display_name: "박조교",
  recipient_is_me: true,
  requested_at: "2026-12-03T00:00:00Z",
};

function openAsRecipient(search = "tab=instructors", instructorsGate = Promise.resolve()) {
  const bff = mockBff();
  const server = fakeClassServer(bff, { role: "co_instructor", pending_ownership_transfer: PENDING, instructor_display_name: "김소유" });
  bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
  bff.on("get", "/api/classroom/classes/{class_id}/instructors", async () => {
    await instructorsGate;
    return [
      { accepted_at: null, co_instructor_id: null, display_name: "김소유", is_me: false, joined_by: null, role: "owner" as const },
      { accepted_at: null, co_instructor_id: 9, display_name: "박조교", is_me: true, joined_by: "invite" as const, role: "co_instructor" as const },
    ];
  });
  bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
  renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", search, params: { id: "7" } } });
  return { bff, server };
}

describe("받는 공동 강사의 제안 카드", () => {
  // 카드는 클래스 응답으로, 강사 줄의 문구는 강사 목록 응답으로 따로 온다 — 둘째 경우는 목록을 카드 뒤에 놓아 준다(#1612).
  it.each([
    ["강사 목록이 바로 올 때", false],
    ["강사 목록이 카드보다 늦게 올 때", true],
  ])("처음 열 때 이미 와 있는 제안이 초점으로 낭독되고 보내는 쪽 문구는 상태로 읽히지 않으며, Tab 한 번에 수락 단추다 — %s", async (_, late) => {
    const user = userEvent.setup();
    let release: () => void = () => {};
    openAsRecipient("tab=instructors", late ? new Promise<void>((resolve) => (release = resolve)) : undefined);

    const region = await screen.findByRole("region", { name: "소유권 이전 요청" });
    await waitFor(() => expect(region).toHaveFocus());
    expect(region).toHaveAccessibleDescription(/김소유님이 이 클래스의 소유권을 나에게 넘기려 합니다/);
    if (late) expect(screen.queryByTestId("ownership-transfer-pending-other")).toBeNull();
    release();
    expect(await screen.findByTestId("ownership-transfer-pending-other")).toHaveTextContent(/나에게 온 요청 · .* 까지 답할 수 있습니다/);
    // 강사 줄이 그려진 뒤에 본다 — 줄이 오기 전에는 늘 0 이다.
    expect(screen.queryAllByRole("status").filter((el) => el.textContent?.includes("까지 답을 기다립니다"))).toHaveLength(0);
    // 키보드: 카드에서 Tab 한 번에 수락 단추.
    await user.keyboard("{Tab}");
    expect(screen.getByTestId("ownership-transfer-accept")).toHaveFocus();
  });

  it("거절하면 결과 문구가 읽히고 초점을 받는다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openAsRecipient("");
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/ownership-transfers/{transfer_id}/decline",
      () => {
        server.set({ pending_ownership_transfer: null });
        return undefined;
      },
      204,
    );

    await user.click(await screen.findByTestId("ownership-transfer-decline"));
    const note = await waitFor(() => statusContaining("소유권 이전 요청을 거절했습니다"));
    expect(note).toBeVisible();
    await waitFor(() => expect(note).toHaveFocus());
  });
});
