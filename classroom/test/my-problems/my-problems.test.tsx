// e2e `busy-button-focus`·`focus-after-action`·`participant-problem-list`·`participant-archived-list` 에서 옮긴 화면 단언(ADR-0086) — 내 문제 목록.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import MyProblemsPage from "@/app/classes/[id]/problems/mine/page";

import { mockBff, type BffMock } from "../bff";
import { myProblems, problemListItem } from "../fixtures";
import { renderScreen } from "../render";

function openMine(data = myProblems(), bff: BffMock = mockBff()) {
  bff.on("get", "/api/classroom/classes/{class_id}/problems/mine", () => data);
  renderScreen(<MyProblemsPage />, { bff, route: { pathname: "/classes/7/problems/mine", params: { id: "7" } } });
  return bff;
}

describe("내 이름 바꾸기", () => {
  it("취소하면 「바꾸기」로 초점이 돌아온다", async () => {
    const user = userEvent.setup();
    openMine(myProblems({ member_display_name: "처음이름", problems: [problemListItem()] }));

    await user.click(await screen.findByTestId("my-display-name-edit"));
    await user.click(screen.getByTestId("my-display-name-cancel"));
    expect(screen.getByTestId("my-display-name-edit")).toHaveFocus();
  });

  it("저장 중에도 초점이 단추에 있고 aria-disabled 로 이름이 읽히며, 끝나면 「바꾸기」가 초점을 받고 상태 영역이 알린다", async () => {
    const user = userEvent.setup();
    const bff = openMine(myProblems({ member_display_name: "처음이름", problems: [problemListItem()] }));
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    let current = "처음이름";
    bff.on("get", "/api/classroom/classes/{class_id}/problems/mine", () => myProblems({ member_display_name: current, problems: [problemListItem()] }));
    bff.on(
      "patch",
      "/api/classroom/classes/{class_id}/members/me",
      async (call) => {
        await gate;
        current = (call.body as { display_name: string }).display_name;
        return { display_name: current };
      },
      200,
    );

    await user.click(await screen.findByTestId("my-display-name-edit"));
    const input = screen.getByTestId("my-display-name-input");
    await user.clear(input);
    await user.type(input, "바뀐이름");
    const save = screen.getByTestId("my-display-name-submit");
    save.focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(save).toHaveAccessibleName("저장하는 중..."));
    expect(save).toHaveAttribute("aria-disabled", "true");
    expect(save).toHaveFocus();
    // 저장 중 한 번 더 눌러도 두 번째 요청이 나가지 않는다 — 눌림이 막힌다.
    await user.keyboard("{Enter}");
    release();

    await waitFor(() => expect(screen.getByTestId("my-display-name")).toHaveTextContent("바뀐이름"));
    expect(screen.getByTestId("my-display-name-edit")).toHaveFocus();
    expect(bff.bodiesOf("patch", "/members/me")).toHaveLength(1);
    expect(screen.getByTestId("my-display-name-status")).toHaveTextContent("이름을 바꿨습니다.");
  });
});

describe("참여자 문제 목록", () => {
  it("진행 한 줄과 한 줄 행으로 보이고, 숨겨진 문제는 접혀 있다가 펼치면 보인다", async () => {
    const user = userEvent.setup();
    openMine(
      myProblems({
        class_name: "목록 테스트",
        instructor_display_names: ["강사"],
        problems: [
          problemListItem({ id: 21, title: "제출한 문제", status: "needs_setup", attempt_count: 1, last_attempted_at: "2026-12-03T00:00:00Z" }),
          problemListItem({ id: 22, title: "안 낸 문제", status: "not_submitted" }),
        ],
        hidden_problems: [problemListItem({ id: 23, title: "숨길 문제", status: "needs_setup", attempt_count: 1, last_attempted_at: "2026-12-03T00:00:00Z" })],
      }),
    );

    expect(await screen.findByTestId("my-problems-progress-count")).toHaveTextContent(/^0\/2 통과$/);
    expect(screen.getByText(/^목록 테스트 · 강사$/)).toBeVisible();
    expect(screen.getByTestId("my-problems-progress-rest")).toHaveTextContent(/^채점 대기 1 · 미제출 1$/);
    expect(screen.getByTestId("my-problem-row-21-status")).toHaveTextContent(/^채점 대기$/);
    expect(screen.getByTestId("my-problem-row-21-attempts")).toHaveTextContent("시도 1회 · 마지막");
    expect(screen.getByTestId("my-problem-row-22-status")).toHaveTextContent(/^미제출$/);
    expect(screen.queryByTestId("my-problem-row-22-attempts")).toBeNull();

    const toggle = screen.getByTestId("hidden-problems-toggle");
    expect(toggle).toHaveTextContent(/숨겨진 문제 1/);
    expect(screen.queryByTestId("hidden-problems-list")).toBeNull();
    await user.click(toggle);
    expect(screen.getByTestId("my-problem-row-23-status")).toHaveTextContent(/^채점 대기$/);
    expect(screen.getByTestId("my-problem-row-22-link")).toHaveAttribute("href", "/classes/7/problems/22/submit");
  });
});

describe("보관된 클래스의 목록", () => {
  it("보관을 알리고 「곧 마감」·「마감 지남」·주의색으로 재촉하지 않는다", async () => {
    const soon = new Date(Date.now() + 40 * 60_000).toISOString();
    const past = new Date(Date.now() - 36 * 3600_000).toISOString();
    openMine(
      myProblems({
        archived: true,
        problems: [
          problemListItem({ id: 21, title: "곧 마감 문제", due_at: soon }),
          problemListItem({ id: 22, title: "마감 지난 문제", due_at: past }),
        ],
      }),
    );

    expect(await screen.findByTestId("my-problems-archived-note")).toHaveTextContent(/^보관됨 · 읽기 전용$/);
    for (const id of [21, 22]) {
      const due = screen.getByTestId(`my-problem-row-${id}-due`);
      expect(due).toBeVisible();
      expect(due).not.toHaveTextContent("곧 마감");
      expect(due).not.toHaveTextContent("마감 지남");
      expect(due).toHaveAttribute("data-tone", "faint");
    }
  });

  it("진행 중인 클래스에는 보관 안내가 없고 곧 마감이 보인다", async () => {
    const soon = new Date(Date.now() + 40 * 60_000).toISOString();
    openMine(myProblems({ problems: [problemListItem({ id: 21, title: "마감 임박", due_at: soon })] }));

    await screen.findByTestId("my-problem-row-21-status");
    expect(screen.queryByTestId("my-problems-archived-note")).toBeNull();
    expect((document.querySelector('[data-testid$="-due"]') as HTMLElement)).toHaveTextContent("곧 마감");
  });
});
