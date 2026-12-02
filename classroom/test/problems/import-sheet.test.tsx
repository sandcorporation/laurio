// e2e `problem-import`·`tabs-and-order` 에서 옮긴 화면 단언(ADR-0086) — 「문제 가져오기」 시트의 초점·탭 키.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import NewProblemPage from "@/app/classes/[id]/problems/new/page";

import { mockBff, type BffMock } from "../bff";
import { classOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

function openNewProblem() {
  const bff: BffMock = mockBff();
  bff.on("get", "/api/classroom/classes/{class_id}", classOut());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
  bff.on("get", "/api/classroom/problem-templates", { count: 0, items: [] });
  bff.on("get", "/api/classroom/problem-templates/mine", []);
  bff.on("get", "/api/classroom/classes/{class_id}/problems/from-other-classes", []);
  bff.on("get", "/api/classroom/classes/{class_id}/importable-contests", { items: [], next: null });
  renderScreen(<NewProblemPage />, { bff, route: { pathname: "/classes/7/problems/new", params: { id: "7" } } });
  return bff;
}

describe("「문제 가져오기」 시트", () => {
  it("초점이 안으로 들어가 갇히고 Escape 로 닫히며 단추로 돌아온다", async () => {
    const user = userEvent.setup();
    openNewProblem();

    const opener = await screen.findByTestId("open-problem-import");
    opener.focus();
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "문제 가져오기" });
    expect(dialog).toBeVisible();
    // 낭독기는 이름과 함께 무엇이 일어나는지를 듣는다.
    expect(dialog).toHaveAccessibleDescription(/고른 문제가 지금 이 클래스에 초안으로 들어옵니다/);
    expect(dialog.contains(document.activeElement)).toBe(true);
    for (let i = 0; i < 30; i++) {
      await user.keyboard("{Tab}");
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    for (let i = 0; i < 30; i++) {
      await user.keyboard("{Shift>}{Tab}{/Shift}");
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "문제 가져오기" })).toBeNull();
    expect(opener).toHaveFocus();
  });

  for (const how of ["Escape", "닫기 단추"] as const) {
    it(`초점 없이 연 시트를 ${how}로 닫으면 초점이 연 단추에 있다`, async () => {
      const user = userEvent.setup();
      openNewProblem();

      const opener = await screen.findByTestId("open-problem-import");
      (document.activeElement as HTMLElement).blur();
      expect(document.activeElement === document.body).toBe(true);
      opener.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      const dialog = await screen.findByRole("dialog", { name: "문제 가져오기" });
      expect(dialog).toBeVisible();
      if (how === "Escape") await user.keyboard("{Escape}");
      else await user.click(screen.getByTestId("problem-import-close"));
      expect(screen.queryByRole("dialog", { name: "문제 가져오기" })).toBeNull();
      expect(opener).toHaveFocus();
    });
  }

  it("탭이 화살표 키로 옮겨 간다", async () => {
    const user = userEvent.setup();
    openNewProblem();

    await user.click(await screen.findByTestId("open-problem-import"));
    const dialog = await screen.findByRole("dialog", { name: "문제 가져오기" });
    const first = within(dialog).getByRole("tab", { name: "공개된 문제" });
    first.focus();
    await user.keyboard("{ArrowRight}");
    expect(within(dialog).getByRole("tab", { name: "내가 올린 것" })).toHaveFocus();
    expect(within(dialog).getByRole("tabpanel", { name: "내가 올린 것" })).toBeVisible();
    await user.keyboard("{End}");
    expect(within(dialog).getByRole("tab", { name: "공모전" })).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(first).toHaveFocus();
  });
});
