// e2e `class-detail.spec.ts`·`class-archive-read-only.spec.ts`·`named-links.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 클래스 상세.
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ClassDetailPage from "@/app/classes/[id]/page";
import NewProblemPage from "@/app/classes/[id]/problems/new/page";

import { mockBff, type BffMock } from "../bff";
import { fakeClassServer } from "../class-server";
import { checklistItem, classOut, problemOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

type ClassPatch = Parameters<typeof classOut>[0];
type Problem = ReturnType<typeof problemOut>;

function openDetail(klass: ClassPatch = {}, problems: Problem[] = []) {
  const bff = mockBff();
  fakeClassServer(bff, klass);
  bff.on("get", "/api/classroom/classes/{class_id}/problems", problems);
  bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
  bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
  bff.on("get", "/api/classroom/classes/{class_id}/instructors", []);
  bff.on("get", "/api/classroom/classes/{class_id}/co-instructor-invites", []);
  renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", params: { id: "7" } } });
  return bff;
}

describe("방금 연 클래스", () => {
  it("시작하기 카드와 빈 목록의 입구를 보인다", async () => {
    openDetail();

    // 빈 목록은 문제 목록 응답이 온 뒤에 선다.
    expect(await screen.findByTestId("problems-empty-state")).toHaveTextContent("아직 문제가 없습니다.");
    expect(screen.getByTestId("class-stat-members")).toHaveTextContent("0");
    expect(screen.getByTestId("class-stat-average-rate")).toHaveTextContent("—");
    expect(screen.getByTestId("join-link")).toHaveTextContent("/join/");
    expect(screen.getByTestId("getting-started")).toBeVisible();
    expect(screen.getByTestId("getting-started-connect")).toHaveAttribute("data-done", "false");
    // 시작하기 1단계와 채점 카드는 같은 행동을 같은 말로 부른다.
    expect(screen.getByTestId("classroom-missing-api-key-settings-link")).toHaveTextContent("채점 연결 넣기");
    expect(screen.getByTestId("problems-empty-import")).toBeVisible();
    // 방금 연 클래스에는 「채점」 카드가 아직 없다 — 시작하기가 그 자리다.
    expect(screen.queryByTestId("scoring-card-status")).toBeNull();
  });
});

describe("문제와 참여자가 생긴 클래스", () => {
  it("표와 채점 카드가 들어오고, 키가 없으면 연결 없음과 갈 곳을 말한다", async () => {
    openDetail({ member_count: 1, problem_count: 1 }, [
      problemOut({ id: 21, title: "표 확인 문제", status: "open", checklist_items: [checklistItem()] }),
    ]);

    expect(await screen.findByTestId("problem-row-21")).toHaveTextContent("표 확인 문제");
    expect(screen.getByTestId("class-stat-members")).toHaveTextContent("1");
    expect(screen.getByTestId("class-stat-problems")).toHaveTextContent("1");
    expect(screen.getByTestId("problem-row-21-submissions")).toBeVisible();

    // 문제와 참여자가 둘 다 있으면 시작하기 대신 채점 카드다 — 키가 없으니 연결 없음과 갈 곳.
    expect(screen.queryByTestId("getting-started")).toBeNull();
    expect(await screen.findByTestId("recent-attempts-empty")).toHaveTextContent("아직 제출이 없습니다.");
    expect(screen.getByTestId("classroom-missing-api-key-banner")).toHaveTextContent("연결 없음");
    expect(screen.getByTestId("classroom-missing-api-key-settings-link")).toHaveAttribute(
      "href",
      "/classes/7/settings#scoring-key",
    );
  });

  it("문제 표의 「편집」「제출 현황」 링크는 대상을 이름에 담고 보이는 글자는 그대로다", async () => {
    openDetail({ problem_count: 2 }, [
      problemOut({ id: 21, title: "첫째 문제", status: "open" }),
      problemOut({ id: 22, title: "둘째 문제", status: "open", order: 1 }),
    ]);

    for (const title of ["첫째 문제", "둘째 문제"]) {
      expect(await screen.findByRole("link", { name: `편집 ${title}` })).toBeVisible();
      expect(screen.getByRole("link", { name: `제출 현황 ${title}` })).toBeVisible();
    }
    // 보이는 글자는 그대로다.
    expect(screen.getByRole("link", { name: "편집 첫째 문제" })).toHaveTextContent(/^편집$/);
  });
});

describe("보관된 클래스는 읽기 전용이다", () => {
  it("강사 화면에서 새 문제 만들기가 막힌 것으로 보인다", async () => {
    openDetail({ archived: true });

    expect(await screen.findByTestId("classroom-archived-banner")).toBeVisible();
    expect(await screen.findByTestId("new-problem-blocked")).toBeVisible();
    // 「새 문제」가 눌러도 아무 일도 하지 않는 자리로 바뀐다 — 링크가 사라지고 감춰진 이유가 남는다.
    expect(screen.queryByTestId("new-problem-link")).toBeNull();
  });

  it("직접 주소로 새 문제 화면에 들어가도 폼 대신 이유가 뜬다", async () => {
    const bff: BffMock = mockBff();
    bff.on("get", "/api/classroom/classes/{class_id}", classOut({ archived: true }));
    bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
    bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
    renderScreen(<NewProblemPage />, { bff, route: { pathname: "/classes/7/problems/new", params: { id: "7" } } });

    expect(await screen.findByTestId("new-problem-archived-note")).toHaveTextContent("보관되어 새 문제를 만들 수 없습니다");
  });
});
