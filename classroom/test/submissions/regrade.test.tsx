// e2e `class-attempts-regrade.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 「제출」 화면과 「다시 채점」 확인 창.
// 다른 탭의 다시 채점이 신호로 화면을 바꾸는 시험은 실시간이라 e2e 에 남는다.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassSubmissionsPage from "@/app/classes/[id]/submissions/page";

import { statusContaining } from "../aria";
import { failure, mockBff, type BffMock } from "../bff";
import { attemptRow, classOut, scoringCalculator } from "../fixtures";
import { renderScreen } from "../render";

/** 금액 조회(`scoring-calculator`)를 응답 직전에 붙잡아 둔다 — `release` 가 놓아 준다. */
function openAttempts({ gated = false }: { gated?: boolean } = {}) {
  const bff: BffMock = mockBff();
  bff.on("get", "/api/classroom/classes/{class_id}", classOut());
  bff.on("get", "/api/classroom/classes/{class_id}/attempts", { has_next: false, page: 1, rows: [attemptRow()] });
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-calculator", async () => {
    if (gated) await gate;
    return scoringCalculator();
  });
  renderScreen(<ClassSubmissionsPage />, { bff, route: { pathname: "/classes/7/submissions", params: { id: "7" } } });
  return { bff, release: () => release() };
}

describe("제출 화면", () => {
  it("「채점 실패」 줄에 「다시 채점」이 있다", async () => {
    openAttempts();

    expect(await screen.findByTestId("class-attempts-heading")).toHaveTextContent(/^제출$/);
    const row = await screen.findByTestId("class-attempt-301");
    expect(row).toHaveTextContent("서지우");
    expect(row).toHaveTextContent("채점 실패");
    expect(screen.getByTestId("regrade-301")).toBeVisible();
  });

  it("줄을 누르면 정정된 현재 판정이 펼쳐지고 다시 누르면 접힌다", async () => {
    const user = userEvent.setup();
    const { bff } = openAttempts();
    bff.on("get", "/api/classroom/classes/{class_id}/attempts/{submission_id}/verdicts", {
      checklist_items: [{ id: 11, label: "목록을 그린다" }],
      score: {
        corrected: true,
        created_at: "2026-12-03T00:10:00Z",
        is_platform_failure: false,
        model_version: "gpt-4.1-mini",
        reasoning: [{ checklist_item_id: 11, is_met: true, reasoning: "충족", verdict: "met" }],
        reused: false,
        unseen_files: 0,
      },
    });

    const toggle = await screen.findByTestId("class-attempt-301-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByTestId("class-attempt-301-verdicts")).toBeNull();

    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(await screen.findByTestId("class-attempt-301-verdicts")).toBeVisible();
    expect(screen.getByTestId("class-attempt-301-corrected")).toBeVisible();
    expect(screen.getByTestId("class-attempt-301-verdicts")).toHaveTextContent("충족");

    await user.click(toggle);
    expect(screen.queryByTestId("class-attempt-301-verdicts")).toBeNull();
  });
});

describe("「다시 채점」 확인 창", () => {
  it("초점이 안으로 들어가 갇히고 Escape 로 닫히며 단추로 돌아온다", async () => {
    const user = userEvent.setup();
    openAttempts();

    const opener = await screen.findByTestId("regrade-301");
    // 줄마다 같은 글자의 단추 — 누구 것인지가 이름에 있다.
    expect(opener).toHaveAccessibleName(/^다시 채점 서지우 1주차$/);
    opener.focus();
    await user.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "다시 채점" });
    expect(dialog).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "취소" })).toHaveFocus();
    // 낭독기는 이름과 함께 누구의 어느 문제인지·예상 금액을 듣는다.
    expect(dialog).toHaveAccessibleDescription(/서지우 · 1주차\s*예상 금액 .*원/);
    for (const key of ["{Tab}", "{Tab}", "{Tab}", "{Shift>}{Tab}{/Shift}", "{Shift>}{Tab}{/Shift}", "{Shift>}{Tab}{/Shift}"]) {
      await user.keyboard(key);
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "다시 채점" })).toBeNull();
    expect(screen.getByTestId("regrade-301")).toHaveFocus();
  });

  it("예상 금액을 받은 뒤에야 열리고, 초점이 들어갈 때 읽는 설명에 금액이 들어 있다", async () => {
    const user = userEvent.setup();
    const { release } = openAttempts({ gated: true });

    await user.click(await screen.findByTestId("regrade-301"));
    expect(screen.queryByRole("dialog", { name: "다시 채점" })).toBeNull();
    await act(async () => release());

    const dialog = await screen.findByRole("dialog", { name: "다시 채점" });
    expect(dialog).toBeVisible();
    expect(dialog).toHaveAccessibleDescription(/예상 금액 .*원/);
    expect(within(dialog).getByRole("button", { name: "취소" })).toHaveFocus();
  });

  for (const how of ["Escape", "취소 단추"] as const) {
    it(`금액 조회 중 ${how}로 그만두면 응답이 와도 확인 창이 열리지 않고 초점은 단추에 있다`, async () => {
      const user = userEvent.setup();
      const { release } = openAttempts({ gated: true });

      const opener = await screen.findByTestId("regrade-301");
      opener.focus();
      await user.keyboard("{Enter}");
      const loading = statusContaining("예상 금액을 불러오는 중");
      expect(loading).toBeVisible();
      if (how === "Escape") await user.keyboard("{Escape}");
      else await user.click(within(loading).getByRole("button", { name: "취소" }));
      expect(screen.queryByTestId("regrade-loading")).toBeNull();
      // 단추가 사라진 직후에도 초점은 body 가 아니라 연 단추다.
      expect(opener).toHaveFocus();
      await act(async () => release());
      expect(screen.queryByRole("dialog", { name: "다시 채점" })).toBeNull();
      expect(opener).toHaveFocus();
    });

    it(`초점 없이 연 금액 조회를 ${how}로 그만두면 초점이 연 단추에 있다`, async () => {
      const user = userEvent.setup();
      openAttempts({ gated: true });

      const opener = await screen.findByTestId("regrade-301");
      opener.blur();
      expect(document.activeElement === document.body).toBe(true);
      opener.dispatchEvent(new MouseEvent("click", { bubbles: true }));
      const loading = await waitFor(() => statusContaining("예상 금액을 불러오는 중"));
      expect(loading).toBeVisible();
      if (how === "Escape") await user.keyboard("{Escape}");
      else await user.click(within(loading).getByRole("button", { name: "취소" }));
      expect(screen.queryByTestId("regrade-loading")).toBeNull();
      expect(opener).toHaveFocus();
    });
  }

  it("서버가 거절하면 창 안 상태 영역이 실패를 읽고 시작 알림은 없다", async () => {
    const user = userEvent.setup();
    const { bff } = openAttempts();
    bff.on("post", "/api/classroom/classes/{class_id}/score-corrections", () => failure(422, "no"));

    await user.click(await screen.findByTestId("regrade-301"));
    const dialog = await screen.findByRole("dialog", { name: "다시 채점" });
    const status = within(dialog).getByRole("status");
    expect(status).toBeEmptyDOMElement();
    await user.click(within(dialog).getByRole("button", { name: "다시 채점" }));

    await waitFor(() => expect(status).toHaveTextContent("다시 채점을 걸지 못했습니다."));
    expect(dialog).toBeVisible();
    expect(screen.getByTestId("regrade-started")).toBeEmptyDOMElement();
  });

  it("확인 창에서 걸면 창이 닫히고 초점이 제목으로 가며 상태 영역이 누구의 어느 문제인지 말한다", async () => {
    const user = userEvent.setup();
    const { bff } = openAttempts();
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/score-corrections",
      {
        corrections: [
          {
            certificates_issued: 0,
            created_at: "2026-12-03T00:20:00Z",
            error: "",
            finished_at: null,
            id: 1,
            model_version: "gpt-4.1-mini",
            operator_id: 1,
            original_model_version: "gpt-4.1-mini",
            original_percentage: "0",
            percentage: null,
            reason: "다시 채점",
            status: "pending",
            submission_id: 301,
          },
        ],
        contest_id: 0,
        prize_settled: false,
        skipped: [],
      },
      200,
    );

    await user.click(await screen.findByTestId("regrade-301"));
    const dialog = await screen.findByTestId("regrade-dialog");
    expect(dialog).toHaveTextContent("서지우 · 1주차");
    expect(screen.getByTestId("regrade-amount")).toHaveTextContent("원");
    await user.click(screen.getByTestId("regrade-confirm"));

    await waitFor(() => expect(screen.queryByTestId("regrade-dialog")).toBeNull());
    expect(screen.getByTestId("class-attempts-heading")).toHaveFocus();
    expect(statusContaining("다시 채점을 시작했습니다")).toHaveTextContent("서지우 · 1주차 다시 채점을 시작했습니다.");
  });
});
