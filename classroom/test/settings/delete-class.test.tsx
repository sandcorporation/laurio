// e2e `class-deletion.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 클래스 삭제 확인.
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassSettingsPage from "@/app/classes/[id]/settings/page";

import { expectDisabled, expectEnabled } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { checklistItem, problemOut } from "../fixtures";
import { renderScreen } from "../render";

function openSettings(initial = {}, problems = [problemOut({ checklist_items: [checklistItem()] })]) {
  const bff = mockBff();
  const server = fakeClassServer(bff, { name: "삭제 테스트 클래스", problem_count: problems.length, ...initial });
  bff.on("get", "/api/classroom/classes/{class_id}/problems", problems);
  renderScreen(<ClassSettingsPage />, { bff, route: { pathname: "/classes/7/settings", params: { id: "7" } } });
  return { bff, server };
}

describe("클래스 삭제 확인", () => {
  it("지워질 것을 먼저 보이고, 경고가 입력과 삭제 단추의 설명으로 읽히며, 이름을 다시 쳐야 눌린다", async () => {
    const user = userEvent.setup();
    openSettings();

    await user.click(await screen.findByRole("button", { name: "클래스 삭제" }));
    // 지워질 것(문제 1개·체크리스트 1개·참여자 0명)을 먼저 보여준다.
    expect(screen.getByTestId("delete-class-warning")).toHaveTextContent("문제 1개");
    expect(screen.getByTestId("delete-class-warning")).toHaveTextContent("체크리스트 항목 1개");
    // 되돌릴 수 없다는 경고가 입력과 삭제 단추의 설명으로 이어 읽힌다.
    const warned = /문제 1개.*되돌릴 수 없습니다.*템플릿으로 공개한 것은/s;
    expect(screen.getByTestId("delete-class-confirm-input")).toHaveAccessibleDescription(warned);
    expect(screen.getByRole("button", { name: "정말 삭제" })).toHaveAccessibleDescription(warned);

    // 잘못된 이름으로는 눌리지 않는다.
    await user.type(screen.getByTestId("delete-class-confirm-input"), "아무 이름");
    expectDisabled(screen.getByTestId("delete-class-confirm"));
    await user.clear(screen.getByTestId("delete-class-confirm-input"));
    await user.type(screen.getByTestId("delete-class-confirm-input"), "삭제 테스트 클래스");
    expectEnabled(screen.getByTestId("delete-class-confirm"));
  });

  it("제출이 있는 클래스는 삭제 버튼 대신 보관 안내가 뜬다", async () => {
    openSettings({ has_submissions: true });

    expect(await screen.findByTestId("delete-class-blocked")).toHaveTextContent("지울 수 없습니다");
    expect(screen.queryByTestId("delete-class-open")).toBeNull();
  });

  it("확인을 열면 이름 입력칸으로, 취소하면 「클래스 삭제」 단추로 초점이 간다", async () => {
    const user = userEvent.setup();
    openSettings();

    const open = await screen.findByRole("button", { name: "클래스 삭제" });
    open.focus();
    await user.keyboard("{Enter}");

    // 입력칸이 초점을 받는다 — 낭독기는 이름·경고 설명을 이어 읽는다.
    const input = document.getElementById("delete-class-confirm-input") as HTMLElement;
    expect(input).toHaveFocus();
    expect(input).toHaveAccessibleDescription(/되돌릴 수 없습니다.*템플릿으로 공개한 것은/s);
    expect(screen.getByRole("textbox", { name: /계속하려면 클래스 이름/ })).toHaveFocus();

    screen.getByRole("button", { name: "취소" }).focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "클래스 삭제" })).toHaveFocus();
  });

  it("지우는 중에도 눌린 「정말 삭제」가 초점을 지키고 aria-disabled 로 알린다", async () => {
    const user = userEvent.setup();
    const { bff } = openSettings({ name: "삭제 뒤 초점" });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    bff.on("delete", "/api/classroom/classes/{class_id}", async () => {
      await gate;
      return new Response(null, { status: 204 });
    });

    await user.click(await screen.findByRole("button", { name: "클래스 삭제" }));
    await user.type(screen.getByTestId("delete-class-confirm-input"), "삭제 뒤 초점");
    screen.getByTestId("delete-class-confirm").focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(screen.getByTestId("delete-class-confirm")).toHaveAttribute("aria-disabled", "true"));
    expect(screen.getByTestId("delete-class-confirm")).toHaveFocus();
    await act(async () => release());
  });
});
