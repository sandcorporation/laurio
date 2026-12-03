// e2e `submissions-status`·`submission-list-names` 에서 옮긴 화면 단언(ADR-0086) — 문제 하나의 제출 현황.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ProblemSubmissionsPage from "@/app/classes/[id]/problems/[problemId]/submissions/page";

import { mockBff, type BffMock } from "../bff";
import { fakeClassServer } from "../class-server";
import { checklistItem, gridMember, gridProblem, problemOut, scoredSubmission } from "../fixtures";
import { renderScreen } from "../render";

type Submission = ReturnType<typeof scoredSubmission>;

function openStatus({
  submissions,
  members,
  klass = {},
  items = [checklistItem({ id: 11, label: "README 가 있다" })],
  perfectCount = null,
}: {
  submissions: Submission[];
  members: ReturnType<typeof gridMember>[];
  klass?: Parameters<typeof fakeClassServer>[1];
  items?: ReturnType<typeof checklistItem>[];
  perfectCount?: number | null;
}) {
  const bff: BffMock = mockBff();
  fakeClassServer(bff, klass);
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", problemOut({ id: 21, title: "1주차", status: "open", checklist_items: items }));
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", submissions);
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality", {
    failed_count: 0,
    failed_names: [],
    quality_public: false,
    queued_count: 0,
    rows: [],
    target_count: 0,
  });
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members, problems: [gridProblem({ id: 21, member_count: members.length, perfect_count: perfectCount })] });
  renderScreen(<ProblemSubmissionsPage />, {
    bff,
    route: { pathname: "/classes/7/problems/21/submissions", params: { id: "7", problemId: "21" } },
  });
  return bff;
}

const two = [gridMember({ id: 31, display_name: "서지우" }), gridMember({ id: 32, display_name: "한도현" })];

describe("제출 현황", () => {
  it("통계 바·참여자별 최신 시도·판정 펼치기·안 낸 사람 수를 보인다", async () => {
    const user = userEvent.setup();
    openStatus({
      submissions: [
        scoredSubmission({ id: 302, attempt_number: 2, created_at: "2026-12-03T00:10:00Z" }),
        scoredSubmission({ id: 301, attempt_number: 1, passed: false }),
      ],
      members: two,
      klass: { has_openai_key: true },
    });

    // 분모(참여자 수)는 명단 응답에서 온다 — 칸이 선 뒤 글이 채워질 때까지 기다린다.
    await waitFor(() => expect(screen.getByTestId("submissions-stat-passed")).toHaveTextContent("1/2"));
    expect(within(screen.getByTestId("submissions-stat-passed")).getByText("1/2")).toHaveClass("text-success");
    expect(screen.getByTestId("submissions-stat-attempts")).toHaveTextContent("2");
    // 최신 시도 한 줄 — 두 번째 시도.
    const list = screen.getByTestId("problem-submissions-list");
    expect(list.querySelectorAll(":scope > li")).toHaveLength(1);
    expect(list).toHaveTextContent("서지우");
    expect(list).toHaveTextContent("시도 2");
    expect(list).toHaveTextContent("필수 2/2");

    await user.click(within(list).getByRole("button", { name: /^판정/ }));
    expect(list.querySelector('[data-testid$="-verdicts"]')).toBeVisible();
    expect(screen.getByTestId("submissions-sort")).toHaveTextContent("정렬: 최근 제출순");

    await user.click(screen.getByTestId("submissions-view-all"));
    expect(list.querySelectorAll(":scope > li")).toHaveLength(2);
    expect(screen.queryByTestId("submissions-sort")).toBeNull();

    expect(screen.getByTestId("submissions-not-submitted")).toHaveTextContent("아직 내지 않은 참여자 1명");
    expect(screen.getByTestId("submissions-not-submitted-link")).toHaveAttribute("href", "/classes/7?tab=participants");
  });

  it("채점 연결이 없으면 배너가 원인을 말하고 「넣기」로 이어진다", async () => {
    openStatus({
      submissions: [scoredSubmission({ id: 301, status: "needs_setup", passed: false, score: null, pending_reason: "no_api_key" })],
      members: [gridMember({ id: 31, display_name: "서지우" })],
    });

    expect(await screen.findByTestId("submissions-no-api-key-note")).toHaveTextContent(
      /^채점 연결이 없어 참여자의 제출이 채점되지 않고 있습니다 — 클래스 설정에서 채점 키를 넣으면 밀린 제출부터 채점됩니다\.$/,
    );
    const settingsLink = screen.getByTestId("submissions-no-api-key-settings-link");
    expect(settingsLink).toHaveTextContent(/^클래스 설정에서 넣기$/);
    expect(settingsLink).toHaveAttribute("href", "/classes/7/settings#scoring-key");
  });

  it("완벽 시도는 완벽 도장 하나만, 통계 바에 완벽 칸이 있다", async () => {
    openStatus({
      submissions: [scoredSubmission({ id: 301, perfect: true })],
      members: [gridMember({ id: 31, display_name: "서지우" })],
      klass: { has_openai_key: true },
      // 심화(선택) 항목이 있는 문제여야 서버가 완벽 개수를 주고 통계 바에 완벽 칸이 선다.
      perfectCount: 1,
      items: [checklistItem({ id: 11, label: "필수" }), checklistItem({ id: 12, label: "심화", grade: "optional", required: false })],
    });

    await waitFor(() => expect(screen.getByTestId("submissions-stat-passed")).toHaveTextContent("1/1"));
    expect(screen.getByTestId("submissions-stat-perfect")).toHaveTextContent("1/1");
    const list = screen.getByTestId("problem-submissions-list");
    expect(list.querySelectorAll('[data-stamp="perfect"]')).toHaveLength(1);
    expect(list.querySelectorAll('[data-stamp="passed"]')).toHaveLength(0);
  });

  it("「판정」 단추·「저장소」 링크는 이름에 누구의 시도인지를 담는다", async () => {
    openStatus({
      submissions: [scoredSubmission({ id: 301 })],
      members: [gridMember({ id: 31, display_name: "서지우" })],
      klass: { has_openai_key: true },
    });

    const verdict = await screen.findByRole("button", { name: "판정 서지우 시도 1" });
    expect(verdict).toBeVisible();
    expect(verdict).toHaveTextContent(/^판정$/);
    const repository = screen.getByRole("link", { name: "저장소 서지우 시도 1" });
    expect(repository).toHaveTextContent(/^저장소$/);
  });
});
