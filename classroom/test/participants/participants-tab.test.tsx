// e2e `participants-tab`·`focus-after-action` 에서 옮긴 화면 단언(ADR-0086) — 참여자 탭(표·행 메뉴·내보내기 확인창).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ParticipantsTab } from "@/app/classes/[id]/participants-tab";

import { alertContaining } from "../aria";
import { failure, mockBff, type BffMock } from "../bff";
import { gridMember, gridProblem, memberOut } from "../fixtures";
import { renderScreen } from "../render";

type Member = ReturnType<typeof gridMember>;

function openParticipants(members: Member[], problems = [gridProblem({ id: 21, member_count: 1 })]) {
  const bff: BffMock = mockBff();
  let current = members;
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", () => ({ members: current, problems }));
  bff.on(
    "post",
    "/api/classroom/classes/{class_id}/members/{member_id}/expel",
    (call) => {
      const id = Number(call.path.split("/").at(-2));
      current = current.map((m) => (m.id === id ? { ...m, expelled: true } : m));
      return memberOut({ id, expelled: true });
    },
    200,
  );
  renderScreen(<ParticipantsTab classId={7} />, { bff, route: { pathname: "/classes/7", search: "tab=participants", params: { id: "7" } } });
  return bff;
}

const cell = (problemId: number, status = "not_submitted") => ({ late: null, problem_id: problemId, status });

describe("참여자 표", () => {
  it("한 표에서 가입일·통과 n/N·초안 열·강사 본인 행을 보인다", async () => {
    openParticipants(
      [
        gridMember({ id: 31, display_name: "나가는사람", cells: [cell(21)] }),
        gridMember({ id: 32, display_name: "강사", is_instructor: true, cells: [cell(21)] }),
      ],
      [gridProblem({ id: 21, member_count: 1 }), gridProblem({ id: 22, status: "draft", title: "초안 문제" })],
    );

    expect(await screen.findByTestId("participant-row-31-name")).toHaveTextContent("나가는사람");
    expect(screen.getByTestId("participant-row-31-joined-at")).toHaveTextContent(/^\d{1,2}\/\d{1,2} 가입$/);
    expect(screen.getByTestId("participant-row-31-passed")).toHaveTextContent(/^0\/1$/);
    expect(screen.getByTestId("participants-header-problem-22-draft-badge")).toHaveTextContent(/^초안$/);
    expect(screen.getByTestId("participants-achievement-22")).toHaveTextContent(/^—$/);
    // 강사 본인 행은 내보낼 수 없다 — ⋮ 가 없다.
    expect(screen.getByTestId("participant-row-32-instructor-badge")).toBeVisible();
    expect(screen.queryByTestId("participant-row-32-menu")).toBeNull();
    expect(screen.getByTestId("participant-cell-31-21")).toHaveAttribute("data-status", "not_submitted");
    // 칸은 모양으로만 그리니 뜻은 범례·툴팁·표식 이름이 진다. 이름은 칸 안의 표식에 있어야 낭독기에도 빈 칸이 아니다.
    const target = screen.getByTestId("participant-cell-31-21");
    expect(screen.getByTestId("participants-legend-not_submitted")).toHaveTextContent(/^미제출$/);
    expect(screen.getByTestId("participants-legend-attempted_not_passed")).toHaveTextContent(/^시도했으나 미통과$/);
    expect(target).toHaveAttribute("title", "미제출");
    expect(within(target).getByRole("img", { name: "미제출" })).toBeVisible();
  });

  it("내보내기 확인창은 낭독기에 누가 어떻게 되는지 읽히고, 내보내면 「내보냄」이 붙고 ⋮ 가 사라진다", async () => {
    const user = userEvent.setup();
    openParticipants([gridMember({ id: 31, display_name: "나가는사람", cells: [cell(21)] })]);

    await user.click(await screen.findByTestId("participant-row-31-menu"));
    await user.click(screen.getByTestId("participant-row-31-expel"));
    expect(screen.getByTestId("expel-dialog")).toHaveTextContent("나가는사람");
    expect(screen.getByRole("dialog", { name: "참여자 내보내기" })).toHaveAccessibleDescription(
      /나가는사람님을 내보냅니다.*이름과 지난 제출·판정은 그대로 남습니다/,
    );
    await user.click(screen.getByTestId("expel-confirm"));

    await waitFor(() => expect(screen.getByTestId("participant-row-31-expelled-badge")).toBeVisible());
    expect(screen.queryByTestId("participant-row-31-menu")).toBeNull();
  });
});

describe("내보낸 뒤의 초점", () => {
  it("취소하면 ⋮ 로, 내보낸 행은 다음 행의 ⋮ 로, 마지막 행이면 표 머리로 간다", async () => {
    const user = userEvent.setup();
    openParticipants(
      [gridMember({ id: 31, display_name: "가나" }), gridMember({ id: 32, display_name: "다라" })],
      [gridProblem({ id: 21, member_count: 2 })],
    );

    await user.click(await screen.findByTestId("participant-row-31-menu"));
    await user.click(screen.getByTestId("participant-row-31-expel"));
    await user.click(screen.getByTestId("expel-cancel"));
    expect(screen.getByTestId("participant-row-31-menu")).toHaveFocus();

    await user.click(screen.getByTestId("participant-row-31-menu"));
    await user.click(screen.getByTestId("participant-row-31-expel"));
    await user.click(screen.getByTestId("expel-confirm"));
    await waitFor(() => expect(screen.getByTestId("participant-row-31-expelled-badge")).toBeVisible());
    expect(screen.getByTestId("participant-row-32-menu")).toHaveFocus();

    await user.click(screen.getByTestId("participant-row-32-menu"));
    await user.click(screen.getByTestId("participant-row-32-expel"));
    await user.click(screen.getByTestId("expel-confirm"));
    await waitFor(() => expect(screen.getByTestId("participant-row-32-expelled-badge")).toBeVisible());
    expect(screen.getByTestId("participants-header-name")).toHaveFocus();
  });

  it("내보내기가 실패하면 알림 영역에 까닭이 보이고 초점은 ⋮ 로 돌아온다", async () => {
    const user = userEvent.setup();
    const bff = openParticipants([gridMember({ id: 31, display_name: "남는사람" })]);
    bff.on("post", "/api/classroom/classes/{class_id}/members/{member_id}/expel", () => failure(500, "서버가 내보내기를 거절했습니다."));

    await user.click(await screen.findByTestId("participant-row-31-menu"));
    await user.click(screen.getByTestId("participant-row-31-expel"));
    await user.click(screen.getByTestId("expel-confirm"));

    await waitFor(() => expect(alertContaining(/내보내지 못했습니다|거절했습니다/)).toBeVisible());
    expect(screen.getByTestId("participants-expel-error")).not.toBeEmptyDOMElement();
    expect(screen.getByTestId("participant-row-31-menu")).toHaveFocus();
  });
});

describe("키보드만으로", () => {
  it("행 메뉴는 열면 첫 항목에 초점이 서고 ↑↓·Home/End·Escape·Tab 으로 다루며, 확인창은 초점이 갇히고 Escape 로 ⋮ 에 돌아온다", async () => {
    const user = userEvent.setup();
    openParticipants([gridMember({ id: 31, display_name: "키보드참여자" })]);

    const trigger = await screen.findByTestId("participant-row-31-menu");
    // 메뉴: 열면 첫 항목에 초점, ↑↓·Home/End, Escape 는 닫고 ⋮ 로.
    trigger.focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("menu", { name: "키보드참여자 메뉴" })).toBeVisible();
    const item = screen.getByRole("menuitem", { name: "내보내기" });
    expect(item).toHaveFocus();
    for (const key of ["{ArrowDown}", "{ArrowUp}", "{End}", "{Home}"]) {
      await user.keyboard(key);
      expect(item).toHaveFocus();
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menuitem", { name: "내보내기" })).toBeNull();
    expect(trigger).toHaveFocus();
    // 항목에서 Tab 은 메뉴를 닫는다.
    await user.keyboard("{Enter}");
    expect(screen.getByRole("menuitem", { name: "내보내기" })).toHaveFocus();
    await user.keyboard("{Tab}");
    expect(screen.queryByRole("menuitem", { name: "내보내기" })).toBeNull();

    // 확인창: 열리면 「취소」, Tab 을 여러 번 눌러도 창 안, Escape 로 닫히고 ⋮ 로 돌아온다.
    trigger.focus();
    await user.keyboard("{Enter}");
    await user.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog", { name: "참여자 내보내기" });
    expect(dialog).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "취소" })).toHaveFocus();
    for (const key of ["{Tab}", "{Tab}", "{Tab}", "{Shift>}{Tab}{/Shift}", "{Shift>}{Tab}{/Shift}", "{Shift>}{Tab}{/Shift}", "{Shift>}{Tab}{/Shift}"]) {
      await user.keyboard(key);
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "참여자 내보내기" })).toBeNull();
    expect(screen.getByTestId("participant-row-31-menu")).toHaveFocus();
  });
});
