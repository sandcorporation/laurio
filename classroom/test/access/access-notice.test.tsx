// e2e `class-access-notice.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 없는 문제·내 문제 화면에서 역할마다 제 갈 곳을 받는다.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import MyProblemsPage from "@/app/classes/[id]/problems/mine/page";
import ProblemSubmitPage from "@/app/classes/[id]/problems/[problemId]/submit/page";

import { failure, mockBff, type BffMock } from "../bff";
import { classOut, joinedClass, problemSubmissions } from "../fixtures";
import { renderScreen } from "../render";

function lists(bff: BffMock, { taught = false, joined = false }: { taught?: boolean; joined?: boolean }) {
  bff.on("get", "/api/classroom/classes", taught ? [classOut({ id: 7 })] : []);
  bff.on("get", "/api/classroom/classes/joined", joined ? [joinedClass({ id: 7 })] : []);
  bff.on("get", "/api/classroom/classes/former-instructor", []);
}

async function expectNotice(testId: string, title: string, label: string, href: string) {
  await waitFor(() => expect(screen.getByTestId(testId)).toHaveTextContent(title));
  // 안내 화면의 탭 제목은 어느 주소든 안내 제목이다.
  await waitFor(() => expect(document.title).toBe(`${title} · Codemit`));
  const link = screen.getByTestId("access-notice-link");
  expect(link).toHaveTextContent(label);
  expect(link).toHaveAttribute("href", href);
}

describe("강사와 참여자는 없는 문제·내 문제 화면에서 제 갈 곳을 받는다", () => {
  it("강사가 내 문제 목록을 열면 참여자로 가입하지 않은 클래스라고 말하고 클래스로 보낸다", async () => {
    const bff = mockBff();
    lists(bff, { taught: true });
    bff.on("get", "/api/classroom/classes/{class_id}/problems/mine", () => failure(404, "Not Found"));
    renderScreen(<MyProblemsPage />, { bff, route: { pathname: "/classes/7/problems/mine", params: { id: "7" } } });

    await expectNotice("my-problems-not-found", "참여자로 가입하지 않은 클래스입니다", "클래스로", "/classes/7");
  });

  it("강사가 없는 문제의 제출 화면을 열면 문제를 찾을 수 없다고 말하고 클래스로 보낸다", async () => {
    const bff = mockBff();
    lists(bff, { taught: true });
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () => failure(404, "Not Found"));
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/mine", () => failure(404, "없음"));
    renderScreen(<ProblemSubmitPage />, {
      bff,
      route: { pathname: "/classes/7/problems/999999/submit", params: { id: "7", problemId: "999999" } },
    });

    await expectNotice("my-problem-not-found", "문제를 찾을 수 없습니다", "클래스로", "/classes/7");
  });

  it("참여자가 초안 문제의 제출 화면을 열면 문제 목록으로 보낸다", async () => {
    const bff = mockBff();
    lists(bff, { joined: true });
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () => failure(404, "Not Found"));
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/mine", () => failure(404, "없음"));
    renderScreen(<ProblemSubmitPage />, {
      bff,
      route: { pathname: "/classes/7/problems/22/submit", params: { id: "7", problemId: "22" } },
    });

    await expectNotice("my-problem-not-found", "문제를 찾을 수 없습니다", "문제 목록으로", "/classes/7/problems/mine");
  });
});

describe("폼을 연 채 문제가 숨겨지면", () => {
  it("적던 저장소 주소를 안내 아래에 남긴다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    lists(bff, { joined: true });
    let hidden = false;
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () =>
      hidden ? failure(404, "Not Found") : problemSubmissions(),
    );
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/mine", () => failure(404, "없음"));
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", () => failure(404, "Not Found"));
    renderScreen(<ProblemSubmitPage />, {
      bff,
      route: { pathname: "/classes/7/problems/21/submit", params: { id: "7", problemId: "21" } },
    });

    await user.type(await screen.findByTestId("repository-url-input"), "https://github.com/owner/repo");
    hidden = true;
    await user.click(screen.getByTestId("submit-repository"));

    await waitFor(() => expect(screen.getByTestId("my-problem-not-found")).toBeVisible());
    expect(screen.getByTestId("my-problem-lost-draft")).toHaveTextContent("https://github.com/owner/repo");
  });
});
