// e2e `class-access-notice.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 제출 화면(참여자·강사가 학생 화면으로 볼 때).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ProblemSubmitPage from "@/app/classes/[id]/problems/[problemId]/submit/page";

import { failure, mockBff, type BffMock } from "../bff";
import { checklistItem, myProblem, problemSubmissions } from "../fixtures";
import { renderScreen } from "../render";

const EMPTY_REPOSITORY = "GitHub 저장소 주소를 넣어 주세요.";
const INSTRUCTOR_WARNING = "여기서 낸 시도는 강사 본인 시도로 남고 달성률·제출 현황에 들지 않습니다.";

function openSubmit(data = problemSubmissions(), bff: BffMock = mockBff()) {
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () => data);
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/quality/mine", () => failure(404, "없음"));
  renderScreen(<ProblemSubmitPage />, {
    bff,
    route: { pathname: "/classes/7/problems/21/submit", params: { id: "7", problemId: "21" } },
  });
  return bff;
}

const submissionPosts = (bff: BffMock) => bff.bodiesOf("post", "/submissions");

describe("강사가 학생 화면으로 볼 때", () => {
  it("결과 경고와 갈 곳을 말하고 빈 저장소 제출에는 안내가 뜬다", async () => {
    const user = userEvent.setup();
    const bff = openSubmit(
      problemSubmissions({ viewing_as_instructor: true, viewer_role: "owner", instructor_problem_status: "open" }),
    );

    const banner = await screen.findByTestId("instructor-viewing-banner");
    expect(banner).toHaveTextContent(INSTRUCTOR_WARNING);
    expect(within(banner).getByRole("link", { name: "문제 편집" })).toHaveAttribute("href", "/classes/7/problems/21");
    expect(screen.getAllByRole("link", { name: "제출 현황" })).toHaveLength(1);
    expect(within(banner).getByRole("link", { name: "제출 현황" })).toHaveAttribute("href", "/classes/7/problems/21/submissions");
    const back = screen.getByTestId("my-problem-back-link");
    expect(back).toHaveTextContent("클래스로");
    expect(back).toHaveAttribute("href", "/classes/7");
    expect(screen.getByRole("heading", { name: "강사 본인 시도" })).toBeVisible();
    expect(screen.getByTestId("submissions-empty-state")).toHaveTextContent("강사 본인이 낸 시도가 없습니다.");

    expect(screen.getByTestId("repository-url-input")).toBeVisible();
    await user.click(screen.getByTestId("submit-repository"));
    expect(screen.getByTestId("repository-url-invalid")).toHaveTextContent(EMPTY_REPOSITORY);
    expect(submissionPosts(bff)).toHaveLength(0);
  });

  it("보관한 클래스의 학생 화면에는 띠에 보관 한 줄이 있고 결과 경고는 없다", async () => {
    openSubmit(
      problemSubmissions({
        viewing_as_instructor: true,
        viewer_role: "owner",
        instructor_problem_status: "open",
        submit_blocked_reason: "archived",
      }),
    );

    const banner = await screen.findByTestId("instructor-viewing-banner");
    expect(within(banner).getByTestId("class-archived-note")).toHaveTextContent("이 클래스는 보관되어 새 제출을 받지 않습니다.");
    expect(screen.getAllByTestId("class-archived-note")).toHaveLength(1);
    expect(screen.queryByText(INSTRUCTOR_WARNING)).toBeNull();
    expect(within(banner).getByRole("link", { name: "문제 편집" })).toBeVisible();
    expect(within(banner).getByRole("link", { name: "제출 현황" })).toBeVisible();
    expect(screen.queryByTestId("submit-form-area")).toBeNull();
  });
});

describe("참여자의 제출", () => {
  it("빈 저장소 제출에도 안내가 뜨고 화면 말은 참여자의 것이다", async () => {
    const user = userEvent.setup();
    const bff = openSubmit();

    await user.click(await screen.findByTestId("submit-repository"));

    expect(screen.getByTestId("repository-url-invalid")).toHaveTextContent(EMPTY_REPOSITORY);
    // 빈 칸 오류도 칸에 무효로 알리고 문구와 이어진다.
    const urlInput = screen.getByTestId("repository-url-input");
    expect(urlInput).toHaveAttribute("aria-invalid", "true");
    expect(urlInput).toHaveAttribute("aria-describedby", "repository-url-error");
    expect(document.getElementById("repository-url-error")).toHaveTextContent(EMPTY_REPOSITORY);
    expect(screen.getByTestId("my-problem-back-link")).toHaveTextContent("문제 목록으로");
    expect(screen.getByRole("heading", { name: "내 시도" })).toBeVisible();
    expect(screen.queryByTestId("instructor-viewing-banner")).toBeNull();
    expect(submissionPosts(bff)).toHaveLength(0);
  });

  it("잘못된 주소로 blur·제출한 뒤 다시 적기 시작하면 오류가 걷히고 다음 blur 에 돌아온다", async () => {
    const user = userEvent.setup();
    openSubmit();
    const input = await screen.findByTestId("repository-url-input");

    await user.type(input, "not a url");
    await user.tab();
    expect(screen.getByTestId("repository-url-invalid")).toBeVisible();
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(/GitHub/);

    // 다시 적기 시작 — 첫 글자부터 오류·aria-invalid·설명 연결이 없다.
    await user.click(input);
    await user.keyboard("h");
    expect(screen.queryByTestId("repository-url-invalid")).toBeNull();
    expect(input).toHaveAttribute("aria-invalid", "false");
    expect(input).not.toHaveAttribute("aria-describedby");

    // 다음 blur 에서 다시 판정한다.
    await user.tab();
    expect(screen.getByTestId("repository-url-invalid")).toBeVisible();
    expect(input).toHaveAttribute("aria-invalid", "true");

    // 제출에서도 다시 판정한다.
    await user.click(input);
    await user.keyboard("x");
    expect(screen.queryByTestId("repository-url-invalid")).toBeNull();
    await user.click(screen.getByTestId("submit-repository"));
    expect(screen.getByTestId("repository-url-invalid")).toBeVisible();
    expect(input).toHaveAttribute("aria-invalid", "true");
  });

  it("제출 중에 거듭 내도 누른 시점의 주소로 한 번만 간다", async () => {
    const user = userEvent.setup();
    const bff = openSubmit();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", async () => {
      await gate;
      return problemSubmissions().submissions[0] ?? ({} as never);
    });
    const input = await screen.findByTestId("repository-url-input");
    await user.type(input, "https://github.com/octocat/Hello-World");

    await user.click(screen.getByTestId("submit-repository"));
    await user.click(screen.getByTestId("submit-repository"));
    await waitFor(() => expect(screen.getByTestId("submit-repository")).toHaveAttribute("aria-disabled", "true"));
    expect(input).toHaveAttribute("readonly");
    release();

    await waitFor(() => expect(input).toHaveValue(""));
    expect(input).not.toHaveAttribute("readonly");
    expect(submissionPosts(bff).map((body) => (body as { value: string }).value)).toEqual([
      "https://github.com/octocat/Hello-World",
    ]);
  });

  it("제출 중 내보내짐(403)을 받으면 새로 고친 뒤처럼 폼이 사라진다", async () => {
    const user = userEvent.setup();
    const bff = openSubmit();
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", () => failure(403, "내보내진 참여자입니다"));
    const input = await screen.findByTestId("repository-url-input");
    await user.type(input, "https://github.com/octocat/Hello-World");
    // 내보내진 뒤 다시 읽은 화면이 돌려줄 값
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () => problemSubmissions({ submit_blocked_reason: "expelled" }));

    await user.click(screen.getByTestId("submit-repository"));

    await waitFor(() =>
      expect(screen.getByTestId("member-expelled-note")).toHaveTextContent("이 클래스에서 내보내져 새로 제출할 수 없습니다."),
    );
    expect(screen.queryByTestId("submit-repository")).toBeNull();
    expect(screen.getByTestId("member-expelled-note")).toHaveAttribute("role", "alert");
    expect(screen.getByTestId("member-expelled-note")).toHaveFocus();
  });

  it("내보내짐 안내는 DOM 에 생기는 그 순간 이미 초점을 가진다 — 보는 쪽이 어느 틈에 읽어도", async () => {
    const user = userEvent.setup();
    const bff = openSubmit();
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/submissions", () => failure(403, "내보내진 참여자입니다"));
    const input = await screen.findByTestId("repository-url-input");
    await user.type(input, "https://github.com/octocat/Hello-World");
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}/mine", () => problemSubmissions({ submit_blocked_reason: "expelled" }));

    // 안내가 DOM 에 붙은 직후(마이크로태스크)의 초점 — 렌더 뒤 passive effect 를 기다리지 않은 시점이다.
    // waitFor 의 MutationObserver 도 같은 틈에 단언을 읽는다.
    let focusedAtAttach: boolean | null = null;
    const watcher = new MutationObserver(() => {
      const note = document.querySelector("[data-testid=member-expelled-note]");
      if (note !== null && focusedAtAttach === null) focusedAtAttach = document.activeElement === note;
    });
    watcher.observe(document.body, { childList: true, subtree: true });

    await user.click(screen.getByTestId("submit-repository"));
    await waitFor(() => expect(focusedAtAttach).not.toBeNull());
    watcher.disconnect();

    expect(focusedAtAttach).toBe(true);
  });
});

describe("보관된 클래스", () => {
  it("참여자의 제출은 폼 대신 이유와 함께 막힌다", async () => {
    openSubmit(problemSubmissions({ submit_blocked_reason: "archived" }));

    expect(await screen.findByTestId("class-archived-note")).toHaveTextContent("보관되어 새 제출을 받지 않습니다");
    expect(screen.queryByTestId("repository-url-input")).toBeNull();
  });

  it("마감 지남 배지와 주의색 없이 흐린 마감만 보인다", async () => {
    openSubmit(
      problemSubmissions({
        problem: myProblem({ due_at: new Date(Date.now() - 36 * 3600_000).toISOString() }),
        submit_blocked_reason: "archived",
      }),
    );

    expect(await screen.findByTestId("class-archived-note")).toBeVisible();
    expect(screen.queryByTestId("submit-deadline-passed")).toBeNull();
    expect(screen.queryByTestId("submit-deadline-note")).toBeNull();
    const due = screen.getByTestId("submit-due-rows-due");
    expect(due).toBeVisible();
    expect(due).not.toHaveTextContent("마감 지남");
    expect(due).toHaveAttribute("data-tone", "faint");
  });
});

describe("제출 화면 — 문제와 형식 고르기", () => {
  it("강사가 초안 문제를 학생 화면으로 열면 띠가 배지 둘이다", async () => {
    openSubmit(
      problemSubmissions({ viewing_as_instructor: true, viewer_role: "owner", instructor_problem_status: "draft" }),
    );

    const banner = await screen.findByTestId("instructor-viewing-banner");
    expect(banner).toHaveTextContent("강사로 보는 중");
    expect(screen.getByTestId("instructor-viewing-banner-draft")).toHaveTextContent(/^초안$/);
  });

  it("문제 이름·미제출 상태·돌아가는 길·빈 시도·체크리스트를 보이고, 둘 다 열린 문제는 형식을 먼저 고른다", async () => {
    const user = userEvent.setup();
    openSubmit(
      problemSubmissions({
        problem: myProblem({ title: "목록 그리기", submission_formats: ["source", "repository"] }),
      }),
    );

    expect(await screen.findByTestId("my-problem-title")).toHaveTextContent(/^목록 그리기$/);
    expect(screen.getByTestId("my-problem-passed-status")).toHaveTextContent(/^미제출$/);
    expect(screen.getByTestId("my-problem-back-link")).toHaveAttribute("href", "/classes/7/problems/mine");
    expect(screen.getByTestId("submissions-empty-state")).toBeVisible();
    // 체크리스트는 아직 판정이 없어 항목만 있다.
    expect(screen.queryByTestId("my-problem-checklist-badge")).toBeNull();
    expect(screen.getByTestId("my-problem-checklist")).toHaveTextContent("목록을 그린다");

    // zip 은 드롭 칸, 저장소는 주소 칸이다.
    const side = screen.getByTestId("my-problem-side");
    await user.click(within(side).getByTestId("submission-format-option-source"));
    expect(within(side).getByTestId("source-file-input")).toBeInTheDocument();
    expect(within(side).getByTestId("source-file-input")).toHaveFocus();
    expect(within(side).getByTestId("source-file-max-size")).toHaveTextContent(/^최대 50MB$/);
    await user.click(within(side).getByTestId("submission-format-change"));
    await user.click(within(side).getByTestId("submission-format-option-repository"));
    expect(within(side).getByTestId("repository-url-input")).toHaveFocus();
  });
});

describe("마감 지난 문제의 경고", () => {
  const WARNING = "마감이 지났습니다 — 지금 내면 「마감 기한 뒤 제출」로 표시됩니다";
  const yesterday = new Date(Date.now() - 36 * 3600_000).toISOString();
  const tomorrow = new Date(Date.now() + 36 * 3600_000).toISOString();

  it("저장소 문제는 경고가 입력칸·제출 단추의 설명에 있다", async () => {
    const user = userEvent.setup();
    openSubmit(problemSubmissions({ problem: myProblem({ due_at: yesterday, submission_formats: ["repository"] }) }));

    await user.click(await screen.findByTestId("my-problem-submit-jump"));
    const url = screen.getByTestId("repository-url-input");
    expect(url).toHaveFocus();
    expect(url).toHaveAccessibleDescription(WARNING);
    expect(screen.getByTestId("submit-repository")).toHaveAccessibleDescription(WARNING);
  });

  it("zip 문제는 경고가 파일 칸의 설명에 있다", async () => {
    const user = userEvent.setup();
    openSubmit(problemSubmissions({ problem: myProblem({ due_at: yesterday, submission_formats: ["source"] }) }));

    await user.click(await screen.findByTestId("my-problem-submit-jump"));
    expect(screen.getByTestId("source-file-input")).toHaveAccessibleDescription(WARNING);
  });

  it("마감 전에는 경고도 설명도 없다", async () => {
    openSubmit(problemSubmissions({ problem: myProblem({ due_at: tomorrow, submission_formats: ["repository"] }) }));

    const url = await screen.findByTestId("repository-url-input");
    expect(screen.queryByTestId("submit-deadline-note")).toBeNull();
    expect(url).not.toHaveAttribute("aria-describedby");
    expect(screen.getByTestId("submit-repository")).not.toHaveAttribute("aria-describedby");
  });
});

describe("zip 에는 Git 기록이 없다 — 제출 화면", () => {
  it("zip 만 받는 문제는 Git 기록 안내만 보인다", async () => {
    openSubmit(problemSubmissions({ problem: myProblem({ submission_formats: ["source"] }) }));

    const side = await screen.findByTestId("my-problem-side");
    expect(within(side).getByTestId("zip-git-history-note")).toHaveTextContent(
      /^zip 에는 Git 기록\(\.git\)이 들어가지 않습니다\. 커밋 기록을 보여야 하는 문제는 저장소로 내세요\.$/,
    );
    expect(within(side).queryByTestId("zip-git-history-warning")).toBeNull();
  });

  it("커밋을 묻는 문제에서 zip 을 고르면 경고 띠로 서고 「저장소로」가 주소 칸을 연다", async () => {
    const user = userEvent.setup();
    openSubmit(
      problemSubmissions({
        problem: myProblem({
          submission_formats: ["source", "repository"],
          checklist_items: [checklistItem({ id: 12, label: "커밋 메시지를 남겼다" })],
          zip_git_history_warning: { checklist_item_ids: [12] },
        }),
      }),
    );

    const side = await screen.findByTestId("my-problem-side");
    await user.click(within(side).getByTestId("submission-format-option-source"));
    expect(within(side).getByTestId("zip-git-history-warning")).toHaveTextContent("이 문제는 커밋 기록을 봅니다.");
    await user.click(within(side).getByTestId("zip-git-history-use-repository"));
    expect(within(side).getByTestId("repository-url-input")).toBeVisible();
  });
});
