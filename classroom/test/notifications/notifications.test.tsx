// e2e `notifications-*.spec.ts`·`ownership-transfer-notification.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 알림 목록.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import NotificationsPage from "@/app/notifications/page";

import { mockBff, type BffMock } from "../bff";
import { classOut, notificationOut } from "../fixtures";
import { renderScreen } from "../render";

type Row = ReturnType<typeof notificationOut>;

function openNotifications(items: Row[], { taught = false }: { taught?: boolean } = {}) {
  const bff: BffMock = mockBff();
  bff.on("get", "/api/notifications/me", { count: items.length, items, next: null });
  bff.on("get", "/api/notifications/unread-count", { count: items.filter((row) => row.read_at === null).length });
  bff.on("get", "/api/classroom/classes", taught ? [classOut()] : []);
  renderScreen(<NotificationsPage />, { bff, route: { pathname: "/notifications" } });
  return bff;
}

const EMPTY = "아직 알림이 없습니다.";

describe("빈 알림 목록", () => {
  for (const [name, taught] of [
    ["강사인 클래스가 없는 계정", false],
    ["강사인 클래스가 있는 계정", true],
  ] as const) {
    it(`${name}의 빈 알림 목록은 한 줄이다`, async () => {
      openNotifications([], { taught });

      expect(await screen.findByTestId("notifications-heading")).toBeVisible();
      expect(await screen.findByTestId("notifications-empty")).toHaveTextContent(EMPTY);
      expect(screen.queryByTestId("notifications-empty-pending")).toBeNull();
      expect(screen.queryByText("채점 연결에 문제가 생기면")).toBeNull();
      expect(screen.queryByText("제출이 채점되면")).toBeNull();
    });
  }
});

describe("「모두 읽음」", () => {
  it("Enter 로 누르면 초점이 알림 제목으로 가고 status 가 결과를 읽는다", async () => {
    const user = userEvent.setup();
    const unread = notificationOut({
      notification_type: "classroom_ownership_transfer_requested",
      context: { class_name: "모두 읽음", requester_display_name: "김소유" },
      transfer_status: "pending",
    });
    let read = false;
    const bff = openNotifications([unread]);
    bff.on("get", "/api/notifications/me", () => ({
      count: 1,
      items: [read ? { ...unread, read_at: "2026-12-03T02:00:00Z" } : unread],
      next: null,
    }));
    bff.on("get", "/api/notifications/unread-count", () => ({ count: read ? 0 : 1 }));
    // 서버가 읽음으로 바꾼 뒤의 목록과 개수를 돌려준다.
    bff.on(
      "post",
      "/api/notifications/mark-read",
      () => {
        read = true;
        return { marked_count: 1 };
      },
      200,
    );

    const status = await screen.findByTestId("notifications-status");
    expect(status).toHaveAttribute("role", "status");
    expect(status).toBeEmptyDOMElement();

    const markAll = await screen.findByTestId("notifications-mark-all-read");
    markAll.focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(screen.queryByTestId("notifications-mark-all-read")).toBeNull());
    expect(screen.getByTestId("notifications-heading")).toHaveFocus();
    expect(status).toHaveTextContent("알림을 모두 읽음으로 표시했습니다");
  });
});

describe("알림 줄", () => {
  it("링크 없는 안 읽은 알림 줄의 「읽음」 단추는 어느 알림 것인지를 이름에 담는다", async () => {
    openNotifications([
      notificationOut({ id: 9001, context: { class_name: "가나 클래스" } }),
      notificationOut({ id: 9002, context: { class_name: "다라 클래스" } }),
    ]);

    const first = await screen.findByRole("button", { name: /^읽음 '가나 클래스' 클래스에서 내보내졌습니다/ });
    const second = await screen.findByRole("button", { name: /^읽음 '다라 클래스' 클래스에서 내보내졌습니다/ });
    expect(first).toHaveTextContent(/^읽음$/);
    expect(second).toHaveTextContent(/^읽음$/);
    expect(screen.queryByRole("button", { name: "읽음" })).toBeNull();
  });

  it("지워진 요청의 알림은 끝난 요청이라고 말하고 키보드 초점을 받는다", async () => {
    openNotifications([
      notificationOut({
        notification_type: "classroom_ownership_transfer_requested",
        context: { class_name: "이전 알림", requester_display_name: "김소유", class_id: 7 },
        transfer_status: "gone",
      }),
    ]);
    const GONE = "소유권 이전 요청은 이미 끝났습니다 — 더 답할 것이 없습니다.";

    const row = await screen.findByRole("link", { name: new RegExp(GONE) });
    expect(row).toBeVisible();
    expect(screen.queryByText("수락하거나 거절해 주세요")).toBeNull();
    row.focus();
    expect(row).toHaveFocus();
  });
});

describe("같은 문제의 묶음 줄", () => {
  it("서버가 말하는 지금 상태와 시도 수를 적는다", async () => {
    const scored = (id: number, attempt: number, passed: boolean) =>
      notificationOut({
        id,
        notification_type: "classroom_submission_scored",
        context: { class_name: "알림 묶음 클래스", class_id: 7, problem_id: 21, problem_title: "묶음 문제", attempt_number: attempt, passed },
        problem_status: { attempt_count: 2, passed: true },
      });
    openNotifications([scored(9002, 2, false), scored(9001, 1, true)]);

    expect(await screen.findByTestId("notification-group-21")).toHaveTextContent("'묶음 문제' 문제 — 지금 상태 통과 (시도 2건)");
  });
});
