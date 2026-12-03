// e2e `realtime-class-changes.spec.ts`·`instructors-tab.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 소유자가 이 탭에서 하는 행동의 낭독과 초점(신호가 필요 없는 것).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";

import { statusContaining } from "../aria";
import { failure, mockBff } from "../bff";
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

describe("소유권 넘기기 확인 창", () => {
  it("줄마다 대상 이름이 붙은 단추를 열면 묶음 설명과 「그만두기」 초점이 있고, 보낸 뒤에는 대기 줄이 읽히고 초점을 받으며 내보내기가 사라진다", async () => {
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

    // 소유자에게는 「떠나기」가 없다. 줄마다 같은 이름이 되지 않게 대상 이름이 붙는다(#1436 4번).
    await screen.findByRole("button", { name: "박조교에게 소유권 넘기기" });
    expect(screen.queryByTestId("class-leave")).toBeNull();
    expect(screen.getByRole("button", { name: "공동 강사 박조교 내보내기" })).toBeVisible();

    await user.click(screen.getByTestId("ownership-transfer-start"));
    const confirm = screen.getByTestId("ownership-transfer-confirm");
    await waitFor(() => expect(within(confirm).getByRole("button", { name: "그만두기" })).toHaveFocus());
    expect(confirm).toHaveAttribute("role", "group");
    expect(confirm).toHaveAccessibleDescription(/소유권을 넘길까요/);
    // 되돌리기 어려운 결과(채점 키가 비워져 채점이 멈춘다)도 같은 묶음 설명으로 읽힌다(#1489).
    expect(confirm).toHaveAccessibleDescription(/새 소유자가 자기 키를 넣을 때까지 참여자의 제출은 채점되지 않고 기다립니다/);

    await user.click(screen.getByTestId("ownership-transfer-confirm-button"));
    // 보낸 뒤 초점이 BODY 로 떨어지지 않고 보낸 요청의 상태로 옮겨 가며, 읽힌다(#1435).
    await waitFor(() => expect(screen.getByTestId("ownership-transfer-pending")).toHaveFocus());
    expect(statusContaining("까지 답을 기다립니다")).toBeVisible();
    expect(screen.queryByTestId("ownership-transfer-start")).toBeNull();
    // 대기 중인 줄에는 「요청 취소」만 — 내보내기가 없다(#669).
    expect(screen.queryByTestId("co-instructor-remove")).toBeNull();
  });
});

describe("이미 넘어간 요청의 취소", () => {
  it("넘어간 뒤 「요청 취소」를 누르면 「이미 넘겨받았습니다」가 읽히고 초점을 받으며 대기 줄은 사라진다", async () => {
    const user = userEvent.setup();
    const pending = {
      expires_at: "2026-12-10T00:00:00Z",
      id: 3,
      recipient_co_instructor_id: 9,
      recipient_display_name: "박조교",
      recipient_is_me: false,
      requested_at: "2026-12-03T00:00:00Z",
    };
    const bff = mockBff();
    const server = fakeClassServer(bff, { pending_ownership_transfer: pending });
    bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
    bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
    bff.on("get", "/api/classroom/classes/{class_id}/instructors", [OWNER, HELPER]);
    bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
    // 취소를 누르기 전에 그 사이 받는 사람이 넘겨받았다 — 서버는 거절하고, 다시 읽은 클래스는 이미 넘어간 모습이다.
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/ownership-transfers/{transfer_id}/cancel",
      () => {
        server.set({ role: "co_instructor", pending_ownership_transfer: null, instructor_display_name: "박조교" });
        return failure(409, "이미 끝난 요청입니다");
      },
      204,
    );
    renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", search: "tab=instructors", params: { id: "7" } } });

    await user.click(await screen.findByTestId("ownership-transfer-cancel"));
    const note = await waitFor(() => statusContaining("이미 박조교님이 넘겨받았습니다"));
    expect(note).toHaveTextContent("이미 박조교님이 넘겨받았습니다");
    await waitFor(() => expect(note).toHaveFocus());
    expect(screen.queryByTestId("ownership-transfer-pending")).toBeNull();
  });
});
