// e2e `class-settings.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 기한 순서 안내(새 문제·문제 편집).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import EditProblemPage from "@/app/classes/[id]/problems/[problemId]/page";
import NewProblemPage from "@/app/classes/[id]/problems/new/page";

import { alertContaining } from "../aria";
import { failure, mockBff, type BffMock } from "../bff";
import { checklistItem, classOut, problemOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

function serve(bff: BffMock) {
  bff.on("get", "/api/classroom/classes/{class_id}", classOut());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
}

const DUE_FIELDS = [
  "new-problem-recommended-due-date",
  "new-problem-recommended-due-time",
  "new-problem-due-date",
  "new-problem-due-time",
];

describe("기한 순서", () => {
  it("권장 기한이 마감보다 늦으면 문구가 보이고 날짜·시각 칸이 그것을 가리킨다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    serve(bff);
    renderScreen(<NewProblemPage />, { bff, route: { pathname: "/classes/7/problems/new", params: { id: "7" } } });

    fireEvent.change(await screen.findByTestId("new-problem-recommended-due-date"), { target: { value: "2030-05-10" } });
    fireEvent.change(screen.getByTestId("new-problem-due-date"), { target: { value: "2030-05-01" } });
    await user.type(screen.getByTestId("new-problem-title-input"), "기한 순서 시험");
    await user.click(screen.getByTestId("new-problem-submit"));

    expect(alertContaining("권장 기한이 마감보다 늦습니다")).toBeVisible();
    for (const id of DUE_FIELDS) {
      expect(screen.getByTestId(id)).toHaveAccessibleDescription(/권장 기한이 마감보다 늦습니다/);
      expect(screen.getByTestId(id)).toHaveAttribute("aria-invalid", "true");
    }
  });

  it("서버가 거절해도 새 문제 화면의 문구는 기한 카드의 alert 하나뿐이다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    serve(bff);
    bff.on("post", "/api/classroom/classes/{class_id}/problems", () => failure(422, "권장 기한은 마감보다 늦을 수 없습니다."));
    renderScreen(<NewProblemPage />, { bff, route: { pathname: "/classes/7/problems/new", params: { id: "7" } } });

    await user.type(await screen.findByTestId("new-problem-title-input"), "서버 거절");
    await user.click(screen.getByTestId("new-problem-submit"));

    await waitFor(() => expect(screen.getByTestId("new-problem-due-order-note")).toBeVisible());
    expect(screen.getAllByRole("alert").filter((el) => /권장 기한(은|이) 마감보다 늦/.test(el.textContent ?? ""))).toHaveLength(1);
    expect(screen.queryByTestId("new-problem-error")).toBeNull();
  });

  it("서버가 거절해도 문제 편집 화면의 문구는 기한 카드의 alert 하나뿐이다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    serve(bff);
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", problemOut({ checklist_items: [checklistItem()] }));
    bff.on("patch", "/api/classroom/classes/{class_id}/problems/{problem_id}", () => failure(422, "권장 기한은 마감보다 늦을 수 없습니다."));
    renderScreen(<EditProblemPage />, {
      bff,
      route: { pathname: "/classes/7/problems/21", params: { id: "7", problemId: "21" } },
    });

    const title = await screen.findByTestId("edit-problem-title-input");
    await user.clear(title);
    await user.type(title, "편집 거절 2");
    await user.click(screen.getByTestId("edit-problem-submit"));

    await waitFor(() => expect(screen.getByTestId("edit-problem-due-order-note")).toBeVisible());
    expect(screen.getAllByRole("alert").filter((el) => /권장 기한(은|이) 마감보다 늦/.test(el.textContent ?? ""))).toHaveLength(1);
    expect(screen.queryByTestId("edit-problem-error-message")).toBeNull();
  });
});
