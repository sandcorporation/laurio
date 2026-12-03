// e2e `my-classes`·`named-links`·`participant-archived-list` 에서 옮긴 화면 단언(ADR-0086) — 내 클래스(루트).
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ClassroomHome from "@/app/components/classroom-home";

import { mockBff, type BffMock } from "../bff";
import { classOut, joinedClass } from "../fixtures";
import { renderScreen } from "../render";

function openHome(taught: ReturnType<typeof classOut>[], joined: ReturnType<typeof joinedClass>[]) {
  const bff: BffMock = mockBff();
  bff.on("get", "/api/classroom/classes", taught);
  bff.on("get", "/api/classroom/classes/joined", joined);
  renderScreen(<ClassroomHome />, { bff, route: { pathname: "/" } });
  return bff;
}

describe("내 클래스", () => {
  it("가르치는·참여 중·보관 순으로 수치와 함께 보인다", async () => {
    openHome(
      [
        classOut({ id: 11, name: "내 클래스", member_count: 0, problem_count: 1, average_pass_rate: null }),
        classOut({ id: 12, name: "공동 클래스", role: "co_instructor" }),
        classOut({ id: 13, name: "지난 기수", archived: true }),
      ],
      [joinedClass({ id: 21, name: "참여 클래스", instructor_display_name: "박지훈", open_problem_count: 2, passed_count: 0 })],
    );

    // 머리에 설명 문장이 없다.
    expect(await screen.findByTestId("classroom-home-heading")).toHaveTextContent(/^내 클래스$/);
    expect(screen.queryByTestId("classroom-home-heading-note")).toBeNull();

    // 가르치는 행 — 참여자(강사 제외) 0명 · 문제 1개, 제출이 없으니 달성률은 「—」.
    const ownRow = await screen.findByTestId("classroom-row-11");
    expect(within(ownRow).getByTestId("classroom-row-11-stats")).toHaveTextContent(/^참여자 0명 · 문제 1개$/);
    expect(within(ownRow).getByTestId("classroom-row-11-rate")).toHaveTextContent("—");
    expect(within(ownRow).getByTestId("classroom-row-11-open")).toHaveTextContent(/^열기$/);
    expect(screen.getByTestId("classroom-row-12-co-instructor-badge")).toBeVisible();

    // 참여 중 행 — 「강사 … · 문제 2개」, 「0/2 통과」, 「문제 풀기」는 참여자 화면으로.
    const joinedRow = await screen.findByTestId("classroom-joined-row-21");
    expect(joinedRow).toHaveTextContent("강사 박지훈 · 문제 2개");
    expect(within(joinedRow).getByTestId("classroom-joined-row-21-progress")).toHaveTextContent("0/2");
    expect(within(joinedRow).getByTestId("classroom-joined-row-21-solve")).toHaveAttribute("href", "/classes/21/problems/mine");

    // 보관 행 — 두 버튼, 복사는 설정의 「보관과 삭제」 구획으로 곧장 간다.
    const archivedRow = screen.getByTestId("classroom-row-13");
    expect(within(archivedRow).getByTestId("classroom-row-13-view")).toHaveTextContent(/^지난 기록 보기$/);
    expect(within(archivedRow).getByTestId("classroom-row-13-copy")).toHaveTextContent(/^복사해서 새 기수 열기$/);
    expect(within(archivedRow).getByTestId("classroom-row-13-copy")).toHaveAttribute("href", "/classes/13/settings#class-archive");

    // 순서 — 가르치는 → 참여 중 → 보관.
    const headings = Array.from(document.querySelectorAll("main h2")).map((h) => h.textContent?.trim());
    expect(headings).toEqual(["내가 가르치는 클래스", "참여 중인 클래스", "보관"]);
  });

  it("링크는 대상을 이름에 담고 보이는 글자는 그대로다", async () => {
    openHome(
      [classOut({ id: 11, name: "이름 링크" }), classOut({ id: 13, name: "지난 이름 링크", archived: true })],
      [],
    );

    const open = await screen.findByRole("link", { name: "열기 이름 링크" });
    expect(open).toHaveTextContent(/^열기$/);
    expect(open).toHaveAttribute("href", "/classes/11");
    expect(screen.getByRole("link", { name: "지난 기록 보기 지난 이름 링크" })).toHaveTextContent(/^지난 기록 보기$/);
    expect(screen.getByRole("link", { name: "복사해서 새 기수 열기 지난 이름 링크" })).toHaveTextContent(/^복사해서 새 기수 열기$/);
  });

  it("보관된 클래스의 참여 링크는 지난 시도 보기로 읽기 전용을 말하고 진행 중인 클래스는 문제 풀기다", async () => {
    openHome(
      [],
      [
        joinedClass({ id: 21, name: "보관된 클래스", archived: true }),
        joinedClass({ id: 22, name: "진행 중 클래스" }),
      ],
    );

    const archivedLink = await screen.findByRole("link", { name: "지난 시도 보기 보관된 클래스" });
    expect(archivedLink).toHaveTextContent(/^지난 시도 보기$/);
    expect(archivedLink).toHaveAttribute("href", "/classes/21/problems/mine");
    expect(screen.getByRole("link", { name: "문제 풀기 진행 중 클래스" })).toHaveTextContent(/^문제 풀기$/);
  });
});
