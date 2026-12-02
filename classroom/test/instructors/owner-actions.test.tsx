// e2e `realtime-class-changes.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 소유자가 이 탭에서 하는 행동의 낭독과 초점(신호가 필요 없는 것).
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";

import { statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { renderScreen } from "../render";

const OWNER = { accepted_at: null, co_instructor_id: null, display_name: "김소유", is_me: true, joined_by: null, role: "owner" } as const;
const HELPER = { accepted_at: null, co_instructor_id: 9, display_name: "박조교", is_me: false, joined_by: "invite", role: "co_instructor" } as const;

function openAsOwner(roster: (typeof OWNER | typeof HELPER)[]) {
  const bff = mockBff();
  const server = fakeClassServer(bff);
  bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
  bff.on("get", "/api/classroom/classes/{class_id}/instructors", roster);
  renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", search: "tab=instructors", params: { id: "7" } } });
  return { bff, server };
}

describe("소유자의 행동", () => {
  it("「초대 링크 만들기」를 누르면 만들었다는 안내가 읽히고 초점이 새 링크의 「복사」로 간다", async () => {
    const user = userEvent.setup();
    const { bff } = openAsOwner([OWNER]);
    let invites: { created_at: string; created_by_me: boolean; created_by_name: string; expires_at: string; id: number; token: string }[] = [];
    bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", () => invites);
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/co-instructor-invites",
      () => {
        const invite = { created_at: "2026-12-03T00:00:00Z", created_by_me: true, created_by_name: "김소유", expires_at: "2026-12-10T00:00:00Z", id: 5, token: "tok5" };
        invites = [invite];
        return { ...invite };
      },
      201,
    );

    const note = await screen.findByTestId("co-instructor-created-note");
    expect(note).toHaveAttribute("role", "status");
    expect(note).toBeEmptyDOMElement();
    const create = screen.getByRole("button", { name: "초대 링크 만들기" });
    create.focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(note).toHaveTextContent(/^초대 링크를 만들었습니다$/));
    await waitFor(() => expect(screen.getAllByTestId("co-instructor-invite-row")).toHaveLength(1));
    await waitFor(() => expect(screen.getByTestId("co-instructor-invite-copy")).toHaveFocus());
  });

  it("「요청 취소」로 이전 요청을 거두면 취소가 읽히고 초점이 강사 표 제목으로 간다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openAsOwner([OWNER, HELPER]);
    bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
    const pending = {
      expires_at: "2026-12-10T00:00:00Z",
      id: 3,
      recipient_co_instructor_id: 9,
      recipient_display_name: "박조교",
      recipient_is_me: false,
      requested_at: "2026-12-03T00:00:00Z",
    };
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/ownership-transfers",
      () => {
        server.set({ pending_ownership_transfer: pending });
        return pending;
      },
      201,
    );
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/ownership-transfers/{transfer_id}/cancel",
      () => {
        server.set({ pending_ownership_transfer: null });
        return undefined;
      },
      204,
    );

    await user.click(await screen.findByTestId("ownership-transfer-start"));
    await user.click(screen.getByTestId("ownership-transfer-confirm-button"));
    await waitFor(() => expect(screen.getByTestId("ownership-transfer-pending")).toHaveFocus());

    screen.getByTestId("ownership-transfer-cancel").focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByTestId("ownership-transfer-pending")).toBeNull());
    await waitFor(() => expect(statusContaining("소유권 이전 요청을 취소했습니다.")).toBeVisible());
    expect(screen.getByRole("heading", { name: /이 클래스의 강사/ })).toHaveFocus();
  });
});
