// e2e `quality.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 강사 제출 현황의 「완성도 순위」: 비용 확인 줄의 초점·낭독과 순위 표·근거.
// 걸기→순위가 서버 왕복으로 이어지는 흐름(몇 명이 새로 채점되고 누가 몇 등인가)은 e2e 에 남는다.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ProblemSubmissionsPage from "@/app/classes/[id]/problems/[problemId]/submissions/page";
import type { components } from "@codemit/bff-client/schema";

import { statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { checklistItem, gridProblem, problemOut } from "../fixtures";
import { renderScreen } from "../render";

type Row = components["schemas"]["QualityRankRowOut"];
type Board = components["schemas"]["QualityBoardOut"];

function item(over: Partial<Row["items"][number]> = {}): Row["items"][number] {
  return { bonus: false, hidden: false, item_id: 11, item_points: 2, label: "README 가 있다", points: 2, rated: true, reasoning: "충족", required: true, score: 5, ...over };
}

function row(over: Partial<Row>): Row {
  return {
    attempt_number: 1,
    bonus_needs_rerate: false,
    completeness: 5,
    display_name: "가람",
    items: [item()],
    max_total: 3,
    max_weighted_score: 3,
    member_id: 31,
    rank: 1,
    raw_total: 15,
    submission_id: 301,
    total: 3,
    weighted_score: 3,
    ...over,
  };
}

const ROWS = [
  row({ display_name: "가람", member_id: 31, rank: 1, submission_id: 301, total: 3, raw_total: 15 }),
  row({ display_name: "나래", member_id: 32, rank: 2, submission_id: 302, total: 2.2, raw_total: 11, items: [item({ item_points: 1.2, score: 3 })] }),
];

function openQuality({ estimate }: { estimate: { new_count: number; cost_krw: number | null } }) {
  const bff = mockBff();
  fakeClassServer(bff, { has_openai_key: true });
  let board: Board = { failed_count: 0, failed_names: [], quality_public: false, queued_count: 0, rows: [], target_count: 2 };
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", problemOut({ id: 21, title: "1주차", status: "open", checklist_items: [checklistItem({ id: 11, label: "README 가 있다" })] }));
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", []);
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [gridProblem({ id: 21 })] });
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality", () => board);
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/estimate", () => ({
    blocked_reason: null,
    cost_krw: estimate.cost_krw,
    new_count: estimate.new_count,
    reuse_count: 0,
  }));
  bff.on(
    "post",
    "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/run",
    () => {
      board = { ...board, rows: ROWS };
      estimate.new_count = 0;
      return { queued_count: 2 };
    },
    200,
  );
  renderScreen(<ProblemSubmissionsPage />, { bff, route: { pathname: "/classes/7/problems/21/submissions", params: { id: "7", problemId: "21" } } });
  return bff;
}

describe("완성도 순위", () => {
  it("채점을 걸면 초점이 확인 줄의 「채점」으로, 끝나면 「완성도 채점」으로 가고 순위 표가 점수와 근거를 보인다", async () => {
    const user = userEvent.setup();
    openQuality({ estimate: { new_count: 2, cost_krw: 40 } });

    await user.click(await screen.findByTestId("quality-run-button"));
    expect(await screen.findByTestId("quality-confirm-line")).toHaveTextContent("새로 채점할 2명");
    // 단추를 누른 뒤 초점이 body 로 떨어지지 않는다(#1436 9번).
    await waitFor(() => expect(screen.getByTestId("quality-confirm-run")).toHaveFocus());
    await user.click(screen.getByTestId("quality-confirm-run"));
    await waitFor(() => expect(screen.getByTestId("quality-run-button")).toHaveFocus());

    const list = await screen.findByTestId("quality-list");
    const rows = list.querySelectorAll(":scope > li");
    expect(rows).toHaveLength(2);
    // 기본 배점(필수 2·선택 1, #904) — 서버가 준 합을 소수 첫째 자리와 만점으로 그린다.
    expect(rows[0]).toHaveTextContent("1등");
    expect(rows[0]).toHaveTextContent("가람");
    expect(rows[0]).toHaveTextContent("3.0 / 3점");
    expect(rows[1]).toHaveTextContent("2.2 / 3점");

    await user.click(within(rows[0] as HTMLElement).getByRole("button", { name: "근거" }));
    expect(rows[0].querySelector('[data-testid$="-reasons"]')).toHaveTextContent("5/5");
  });

  it("할 일이 없으면 「새로 채점할 사람이 없습니다」가 상태로 읽히고 「닫기」가 그 줄을 설명으로 가진다", async () => {
    const user = userEvent.setup();
    openQuality({ estimate: { new_count: 0, cost_krw: null } });

    await user.click(await screen.findByTestId("quality-run-button"));
    await waitFor(() => expect(screen.getByTestId("quality-confirm-line")).toHaveTextContent(/^새로 채점할 사람이 없습니다$/));
    // 낭독기: 줄은 role=status 로 읽히고, 「닫기」는 그 줄을 설명으로 가진다(#1448 ⑤).
    expect(statusContaining("새로 채점할 사람이 없습니다")).toBeVisible();
    expect(screen.getByRole("button", { name: "닫기" })).toHaveAccessibleDescription("새로 채점할 사람이 없습니다");
  });
});
