// e2e `instructors-tab.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 강사 탭의 공동 강사 초대 취소 확인.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";

import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { renderScreen } from "../render";

describe("공동 강사 초대", () => {
  it("「정말 취소」를 눌러야 취소되고, 확인이 열리면 「그대로 두기」가 초점을 받으며 닫히면 「취소」로 돌아온다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    fakeClassServer(bff);
    let invites = [
      { created_at: "2026-12-03T00:00:00Z", created_by_me: true, created_by_name: "김소유", expires_at: "2026-12-10T00:00:00Z", id: 5, token: "tok5" },
    ];
    bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
    bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
    bff.on("get", "/api/classroom/classes/{class_id}/instructors", [
      { accepted_at: null, co_instructor_id: null, display_name: "김소유", is_me: true, joined_by: null, role: "owner" },
    ]);
    bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", () => invites);
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/co-instructor-invites/{invite_id}/cancel",
      () => {
        invites = [];
        return {} as never;
      },
      204,
    );
    renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", search: "tab=instructors", params: { id: "7" } } });

    await screen.findByTestId("co-instructor-invite-cancel");
    // 닫히면 단추가 새로 그려지니 다시 찾는다.
    const trigger = () => screen.getByTestId("co-instructor-invite-cancel");
    const confirm = () => screen.queryByTestId("co-instructor-invite-cancel-confirm-button");

    // 한 번 눌러서는 취소되지 않는다.
    await user.click(trigger());
    expect(confirm()).toHaveTextContent(/^정말 취소$/);
    // 되돌릴 수 없다는 결과가 확인 묶음의 설명으로 읽힌다.
    const group = confirm()!.closest("[role=group]") as HTMLElement;
    expect(group).toHaveAccessibleDescription(/다시 쓸 수 없습니다/);
    expect(bff.countOf("post", "/cancel")).toBe(0);

    // 확인이 열리면 초점은 「그대로 두기」에 있고, 닫히면 「취소」로 돌아온다 — body 로 빠지지 않는다.
    const keep = screen.getByTestId("co-instructor-invite-cancel-keep");
    expect(keep).toHaveFocus();
    await user.click(keep);
    expect(confirm()).toBeNull();
    expect(trigger()).toHaveFocus();

    // 키보드로 열고 Esc 로 닫는다.
    await user.keyboard("{Enter}");
    expect(screen.getByTestId("co-instructor-invite-cancel-keep")).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(confirm()).toBeNull();
    expect(trigger()).toHaveFocus();

    await user.click(trigger());
    await user.click(confirm()!);
    await waitFor(() => expect(screen.queryAllByTestId("co-instructor-invite-row")).toHaveLength(0));
    expect(screen.getByTestId("co-instructor-invite-create")).toHaveFocus();
  });
});
