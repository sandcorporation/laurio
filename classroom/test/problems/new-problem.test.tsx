// e2e `input-limits.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 새 문제 화면의 상한과 422 한국어.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import NewProblemPage from "@/app/classes/[id]/problems/new/page";

import { expectDisabled } from "../aria";
import { failure, mockBff } from "../bff";
import { classOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

function openNewProblem() {
  const bff = mockBff();
  bff.on("get", "/api/classroom/classes/{class_id}", classOut());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
  renderScreen(<NewProblemPage />, {
    bff,
    route: { pathname: "/classes/7/problems/new", params: { id: "7" } },
  });
  return bff;
}

async function fillLong(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, text = "가".repeat(600)) {
  await user.clear(input);
  await user.click(input);
  await user.paste(text);
}

describe("새 문제 화면", () => {
  it("제목·체크리스트·직접 입력 지침은 상한에서 멈춘다", async () => {
    const user = userEvent.setup();
    openNewProblem();

    const title = await screen.findByTestId("new-problem-title-input");
    await fillLong(user, title);
    expect(title).toHaveValue("가".repeat(200));
    expect(screen.getByTestId("new-problem-title-count")).toHaveTextContent("200/200");

    const newItem = screen.getByTestId("new-problem-new-checklist-item-label-input");
    await fillLong(user, newItem);
    expect(newItem).toHaveValue("가".repeat(200));
    expect(screen.getByTestId("new-problem-new-checklist-item-label-count")).toHaveTextContent("200/200");

    await user.click(screen.getByTestId("new-problem-new-checklist-item-submit"));
    const item = screen.getByTestId("new-problem-checklist-item-0-label-input");
    await fillLong(user, item);
    expect(item).toHaveValue("가".repeat(200));
    expect(screen.getByTestId("new-problem-checklist-item-0-label-count")).toHaveTextContent("200/200");

    await user.click(screen.getByTestId("new-problem-grading-strictness-custom"));
    const guideline = screen.getByTestId("new-problem-grading-guideline-text-input");
    await fillLong(user, guideline);
    expect(guideline).toHaveValue("가".repeat(500));
    expect(screen.getByTestId("new-problem-grading-guideline-text-count")).toHaveTextContent("500/500");
  });

  it("저장이 422 면 라벨을 붙인 한국어가 보이고 영어 원문은 없다", async () => {
    const user = userEvent.setup();
    const bff = openNewProblem();
    bff.on("post", "/api/classroom/classes/{class_id}/problems", () =>
      failure(422, [
        {
          type: "string_too_long",
          loc: ["body", "payload", "title"],
          msg: "String should have at most 200 characters",
          ctx: { max_length: 200 },
        },
      ]),
    );

    await user.type(await screen.findByTestId("new-problem-title-input"), "제목");
    await user.click(screen.getByTestId("new-problem-submit"));

    await waitFor(() => expect(screen.getByTestId("new-problem-error")).toHaveTextContent("제목: 200자까지 쓸 수 있습니다."));
    expect(screen.queryByText("String should")).toBeNull();
  });
});

describe("새 문제 화면 — 안내", () => {
  it("항목 입력칸 아래에 채점이 확인할 수 있는 것을 알리는 한 줄이 선다", async () => {
    openNewProblem();

    expect(await screen.findByTestId("new-problem-checklist-gradability-note")).toHaveTextContent("정적 내용만 확인합니다");
  });

  it("필수 항목이 없으면 꺼진 단추 옆에 이유가 보이고 단추가 그 글을 가리킨다", async () => {
    const user = userEvent.setup();
    openNewProblem();

    await user.type(await screen.findByTestId("new-problem-title-input"), "필수 없는 문제");

    const open = screen.getByTestId("new-problem-create-and-open-submit");
    const reason = screen.getByTestId("new-problem-open-blocked-reason");
    expectDisabled(open);
    expect(reason).toBeVisible();
    expect(reason).toHaveTextContent("필수 항목이 없어 아직 열 수 없습니다.");
    expect(open).toHaveAttribute("aria-describedby", reason.getAttribute("id") ?? "");
    expect(open).not.toHaveAttribute("title");
  });
});
