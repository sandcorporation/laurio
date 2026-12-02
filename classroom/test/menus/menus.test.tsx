// e2e `menu-keyboard.spec.ts`·`tabs-and-order.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 메뉴 단추의 키 규약과 순서 안내.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";
import { ThemeToggle } from "@/app/components/theme-toggle";

import { expectDisabled } from "../aria";
import { failure, mockBff, type BffMock } from "../bff";
import { fakeClassServer } from "../class-server";
import { problemOut } from "../fixtures";
import { renderScreen } from "../render";

function openProblems(titles: string[]) {
  const bff: BffMock = mockBff();
  fakeClassServer(bff, { problem_count: titles.length });
  let problems = titles.map((title, index) => problemOut({ id: 21 + index, title, order: index, status: "open" }));
  bff.on("get", "/api/classroom/classes/{class_id}/problems", () => problems);
  bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
  bff.on("get", "/api/classroom/classes/{class_id}/instructors", []);
  bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
  bff.on(
    "post",
    "/api/classroom/classes/{class_id}/problems/reorder",
    (call) => {
      const ids = (call.body as { problem_ids: number[] }).problem_ids;
      problems = ids.map((id, order) => ({ ...problems.find((p) => p.id === id)!, order }));
      return problems;
    },
    200,
  );
  renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", search: "tab=problems", params: { id: "7" } } });
  return bff;
}

describe("문제 순서 행 메뉴", () => {
  it("키보드만으로 열고 오가고 닫으며, 항목을 고르면 ⋮ 로 돌아온다", async () => {
    const user = userEvent.setup();
    openProblems(["첫째 문제", "둘째 문제"]);

    const trigger = await screen.findByTestId("problem-row-22-menu");
    // 마지막 행: 「아래로」는 꺼져 있다 — 열면 첫 항목 「위로」, 꺼진 항목은 건너뛴다.
    trigger.focus();
    await user.keyboard("{Enter}");
    const menu = screen.getByRole("menu", { name: "둘째 문제 순서 메뉴" });
    const up = within(menu).getByRole("menuitem", { name: "위로" });
    expect(menu).toBeVisible();
    expect(up).toHaveFocus();
    for (const key of ["{ArrowDown}", "{ArrowUp}", "{End}", "{Home}"]) {
      await user.keyboard(key);
      expect(up).toHaveFocus();
    }
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: "둘째 문제 순서 메뉴" })).toBeNull();
    expect(trigger).toHaveFocus();

    // 첫 행: 「위로」가 꺼져 있고 ↑↓ 는 「아래로」에 머문다. Tab 은 메뉴를 닫는다.
    const firstTrigger = screen.getByTestId("problem-row-21-menu");
    firstTrigger.focus();
    await user.keyboard("{Enter}");
    const firstMenu = screen.getByRole("menu", { name: "첫째 문제 순서 메뉴" });
    expect(within(firstMenu).getByRole("menuitem", { name: "아래로" })).toHaveFocus();
    await user.keyboard("{Tab}");
    expect(screen.queryByRole("menu", { name: "첫째 문제 순서 메뉴" })).toBeNull();
    expect(document.body).not.toHaveFocus();

    // 항목을 고르면 메뉴는 닫히고 초점이 ⋮ 에 남는다.
    screen.getByTestId("problem-row-22-menu").focus();
    await user.keyboard("{Enter}");
    expectDisabled(within(screen.getByRole("menu", { name: "둘째 문제 순서 메뉴" })).getByRole("menuitem", { name: "아래로" }));
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.queryByRole("menu", { name: /순서 메뉴/ })).toBeNull());
    expect(document.activeElement?.getAttribute("data-testid")).toMatch(/^problem-row-\d+-menu$/);
  });
});

describe("문제 순서 안내", () => {
  const moveStatus = () => screen.getByTestId("problems-move-status");

  it("순서를 옮기면 상태 영역이 「<문제> — N번째로 옮겼습니다」를 읽는다", async () => {
    const user = userEvent.setup();
    openProblems(["첫째 문제", "둘째 문제", "셋째 문제"]);

    await screen.findByTestId("problem-row-21-menu");
    expect(moveStatus()).toBeEmptyDOMElement();
    await user.click(screen.getByTestId("problem-row-21-menu"));
    await user.click(screen.getByTestId("problem-row-21-move-down"));
    await waitFor(() => expect(moveStatus()).toHaveTextContent(/^첫째 문제 — 2번째로 옮겼습니다$/));

    await user.click(screen.getByTestId("problem-row-23-menu"));
    await user.click(screen.getByTestId("problem-row-23-move-up"));
    await waitFor(() => expect(moveStatus()).toHaveTextContent(/^셋째 문제 — 2번째로 옮겼습니다$/));
  });

  it("서버가 거절하면 상태 영역은 성공 대신 원래 자리로 돌아갔다고 읽고 순서도 원복된다", async () => {
    const user = userEvent.setup();
    const bff = openProblems(["첫째 문제", "둘째 문제"]);
    bff.on("post", "/api/classroom/classes/{class_id}/problems/reorder", () => failure(400, "거절"));

    await screen.findByTestId("problem-row-21-menu");
    await user.click(screen.getByTestId("problem-row-21-menu"));
    await user.click(screen.getByTestId("problem-row-21-move-down"));

    await waitFor(() => expect(moveStatus()).toHaveTextContent("첫째 문제 — 순서를 바꾸지 못해 원래 자리로 돌아갔습니다"));
    expect(moveStatus()).not.toHaveTextContent("옮겼습니다");
    const rows = Array.from(document.querySelectorAll("[data-testid^='problem-row-'][data-testid$='-menu']"));
    expect(rows[0]).toHaveAttribute("data-testid", "problem-row-21-menu");
  });
});

describe("테마 메뉴", () => {
  it("열면 첫 항목에 초점이 서고 ↑↓·Home/End·Escape 로 다루며 고르면 단추로 돌아온다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    bff.local("put", "/api/theme", () => new Response(null, { status: 204 }));
    bff.local("post", "/api/theme", () => new Response(null, { status: 204 }));
    // 헤더에는 테마 단추 뒤에도 눌리는 것이 있다 — Tab 이 이어 갈 곳.
    renderScreen(
      <>
        <ThemeToggle initialPreference="system" />
        <button type="button">다음 단추</button>
      </>,
      { bff, route: { pathname: "/" } },
    );

    const trigger = await screen.findByTestId("theme-toggle-trigger");
    trigger.focus();
    await user.keyboard("{Enter}");
    const menu = screen.getByRole("menu", { name: "테마 선택" });
    const items = within(menu).getAllByRole("menuitemradio");
    expect(menu).toBeVisible();
    expect(items[0]).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(items[1]).toHaveFocus();
    await user.keyboard("{End}");
    expect(items[2]).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(items[0]).toHaveFocus();
    await user.keyboard("{ArrowUp}");
    expect(items[2]).toHaveFocus();
    await user.keyboard("{Home}");
    expect(items[0]).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu", { name: "테마 선택" })).toBeNull();
    expect(trigger).toHaveFocus();

    await user.keyboard("{Enter}");
    await user.keyboard("{Tab}");
    expect(screen.queryByRole("menu", { name: "테마 선택" })).toBeNull();
    // Tab 은 ⋮ 에서 이어 간다 — 초점이 body 로 빠지지 않는다.
    expect(document.body).not.toHaveFocus();

    trigger.focus();
    await user.keyboard("{Enter}");
    await user.keyboard("{ArrowDown}");
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("menu", { name: "테마 선택" })).toBeNull();
    expect(trigger).toHaveFocus();
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
  });
});
