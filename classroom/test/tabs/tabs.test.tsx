// e2e `tabs-and-order.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 탭의 키보드 규약(고른 탭만 Tab 이 닿고 ←/→·Home/End 로 옮겨 간다).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";
import NewProblemPage from "@/app/classes/[id]/problems/new/page";
import TemplatesPage from "@/app/templates/page";

import { currentUrl } from "../route";
import { mockBff, type BffMock } from "../bff";
import { fakeClassServer } from "../class-server";
import { classOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

describe("클래스 상세 탭", () => {
  it("고른 탭만 Tab 이 닿고 ←/→·Home/End 로 옮겨 가며 탭 패널이 탭 이름을 갖는다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    fakeClassServer(bff);
    bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
    bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
    bff.on("get", "/api/classroom/classes/{class_id}/instructors", []);
    bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
    renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", params: { id: "7" } } });

    const problems = await screen.findByRole("tab", { name: "문제" });
    const participants = screen.getByRole("tab", { name: "참여자" });
    const instructors = screen.getByRole("tab", { name: "강사" });
    expect(problems).toHaveAttribute("tabindex", "0");
    expect(participants).toHaveAttribute("tabindex", "-1");
    expect(instructors).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("tabpanel", { name: "문제" })).toBeVisible();

    problems.focus();
    await user.keyboard("{ArrowRight}");
    expect(currentUrl()).toMatch(/tab=participants/);
    expect(participants).toHaveFocus();
    expect(participants).toHaveAttribute("aria-selected", "true");
    expect(participants).toHaveAttribute("tabindex", "0");
    expect(problems).toHaveAttribute("tabindex", "-1");
    const panelId = participants.getAttribute("aria-controls");
    expect(document.getElementById(panelId ?? "")).toHaveAttribute("role", "tabpanel");
    expect(await screen.findByRole("tabpanel", { name: "참여자" })).toBeVisible();

    await user.keyboard("{End}");
    expect(currentUrl()).toMatch(/tab=instructors/);
    expect(instructors).toHaveFocus();
    await user.keyboard("{ArrowRight}");
    expect(problems).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(instructors).toHaveFocus();
    await user.keyboard("{Home}");
    expect(problems).toHaveFocus();
  });
});

describe("새 문제의 작성·미리보기 탭", () => {
  it("화살표 키로 옮겨 간다", async () => {
    const user = userEvent.setup();
    const bff: BffMock = mockBff();
    bff.on("get", "/api/classroom/classes/{class_id}", classOut());
    bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
    bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
    renderScreen(<NewProblemPage />, { bff, route: { pathname: "/classes/7/problems/new", params: { id: "7" } } });

    const write = await screen.findByRole("tab", { name: "작성" });
    const preview = screen.getByRole("tab", { name: "미리보기" });
    expect(preview).toHaveAttribute("tabindex", "-1");
    write.focus();
    await user.keyboard("{ArrowRight}");
    expect(preview).toHaveFocus();
    expect(screen.getByRole("tabpanel", { name: "미리보기" })).toBeVisible();
    await user.keyboard("{ArrowLeft}");
    expect(write).toHaveFocus();
    expect(screen.getByRole("tabpanel", { name: "작성" })).toBeVisible();
  });
});

describe("템플릿 종류 탭", () => {
  it("화살표 키로 문제에서 클래스로 옮겨 간다", async () => {
    const user = userEvent.setup();
    const bff: BffMock = mockBff();
    bff.on("get", "/api/classroom/problem-templates", { count: 0, items: [] });
    bff.on("get", "/api/classroom/class-templates", { count: 0, items: [] } as never);
    renderScreen(<TemplatesPage />, { bff, route: { pathname: "/templates" } });

    const problemKind = await screen.findByRole("tab", { name: "문제" });
    const classKind = screen.getByRole("tab", { name: "클래스" });
    expect(classKind).toHaveAttribute("tabindex", "-1");
    problemKind.focus();
    await user.keyboard("{ArrowRight}");
    expect(classKind).toHaveFocus();
    expect(classKind).toHaveAttribute("aria-selected", "true");
    expect(within(document.body).getByRole("tabpanel", { name: "클래스" })).toBeVisible();
  });
});
