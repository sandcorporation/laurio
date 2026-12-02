// e2e 에서 옮긴 화면 단언(ADR-0086) — 문제 편집 화면: 입력칸 상한, 삭제 확인, 숨기기·열기 확인의 초점, 미리보기.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import EditProblemPage from "@/app/classes/[id]/problems/[problemId]/page";

import { expectDisabled, expectEnabled } from "../aria";
import { mockBff, type BffMock } from "../bff";
import { checklistItem, classOut, problemOut, scoringCost, scoringModels } from "../fixtures";
import { renderScreen } from "../render";

type Problem = ReturnType<typeof problemOut>;

function openEdit(problem: Problem, bff: BffMock = mockBff()) {
  bff.on("get", "/api/classroom/classes/{class_id}", classOut());
  bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", problem);
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-cost", scoringCost());
  bff.on("get", "/api/classroom/classes/{class_id}/scoring-models", scoringModels());
  renderScreen(<EditProblemPage />, {
    bff,
    route: { pathname: `/classes/7/problems/${problem.id}`, params: { id: "7", problemId: String(problem.id) } },
  });
  return bff;
}

const OPEN_TRANSITIONS = [{ name: "hide", to_state: "hidden" }];
const HIDDEN_TRANSITIONS = [{ name: "reopen", to_state: "open" }];
const DRAFT_TRANSITIONS = [{ name: "open", to_state: "open" }];

describe("문제 편집 — 입력칸 상한", () => {
  it("제목·새 항목·기존 항목은 200자에서 멈춘다", async () => {
    const user = userEvent.setup();
    openEdit(problemOut({ checklist_items: [checklistItem({ id: 41, label: "목록을 그린다" })] }));
    const long = "가".repeat(600);

    for (const [input, count] of [
      ["edit-problem-title-input", "edit-problem-title-count"],
      ["new-checklist-item-label-input", "new-checklist-item-label-count"],
      ["checklist-item-41-label-input", "checklist-item-41-label-count"],
    ]) {
      const field = await screen.findByTestId(input);
      await user.clear(field);
      await user.click(field);
      await user.paste(long);
      expect(field).toHaveValue("가".repeat(200));
      expect(screen.getByTestId(count)).toHaveTextContent("200/200");
    }
  });
});

describe("문제 삭제 확인", () => {
  it("지워질 것을 먼저 보이고, 되돌릴 수 없다는 경고를 입력칸 설명으로 읽히며, 제목을 다시 쳐야 눌린다", async () => {
    const user = userEvent.setup();
    openEdit(problemOut({ title: "지울 문제", checklist_items: [checklistItem()] }));

    await user.click(await screen.findByTestId("delete-problem-open"));

    expect(screen.getByTestId("delete-problem-warning")).toHaveTextContent("체크리스트 항목 1개");
    expect(screen.getByTestId("delete-problem-confirm-input")).toHaveAccessibleDescription(/되돌릴 수 없습니다/);
    await user.type(screen.getByTestId("delete-problem-confirm-input"), "아무 제목");
    expectDisabled(screen.getByTestId("delete-problem-confirm"));
    await user.clear(screen.getByTestId("delete-problem-confirm-input"));
    await user.type(screen.getByTestId("delete-problem-confirm-input"), "지울 문제");
    expectEnabled(screen.getByTestId("delete-problem-confirm"));
  });

  it("시도가 있는 문제는 삭제 버튼 대신 숨기기 안내가 뜬다", async () => {
    openEdit(problemOut({ deletable: false, participant_attempt_count: 1 }));

    expect(await screen.findByTestId("delete-problem-blocked")).toHaveTextContent("지울 수 없습니다");
    expect(screen.queryByTestId("delete-problem-open")).toBeNull();
  });

  it("확인을 열면 제목 입력칸으로, 취소하면 「문제 삭제」 단추로 초점이 간다", async () => {
    const user = userEvent.setup();
    openEdit(problemOut());

    const open = await screen.findByRole("button", { name: "문제 삭제" });
    open.focus();
    await user.keyboard("{Enter}");

    const input = screen.getByTestId("delete-problem-confirm-input");
    expect(input).toHaveFocus();
    expect(input).toHaveAccessibleDescription(/되돌릴 수 없습니다/);

    screen.getByTestId("delete-problem-cancel").focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "문제 삭제" })).toHaveFocus();
  });

  it("지우는 중에도 눌린 「정말 삭제」가 초점을 지키고 aria-disabled 로 알린다", async () => {
    const user = userEvent.setup();
    const bff = openEdit(problemOut({ title: "지울 문제" }));
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    bff.on("delete", "/api/classroom/classes/{class_id}/problems/{problem_id}", async () => {
      await gate;
      return new Response(null, { status: 204 });
    });

    await user.click(await screen.findByTestId("delete-problem-open"));
    await user.type(screen.getByTestId("delete-problem-confirm-input"), "지울 문제");
    screen.getByTestId("delete-problem-confirm").focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(screen.getByTestId("delete-problem-confirm")).toHaveAttribute("aria-disabled", "true"));
    expect(screen.getByTestId("delete-problem-confirm")).toHaveFocus();
    await act(async () => release());
  });
});

describe("숨기기 확인과 상태 전이의 초점", () => {
  it("숨기기 확인을 열면 「취소」가 초점을 받아 안내를 읽고, 취소하면 「숨기기」 단추로 돌아간다", async () => {
    const user = userEvent.setup();
    openEdit(problemOut({ status: "open", available_transitions: OPEN_TRANSITIONS }));

    const hide = await screen.findByTestId("hide-problem-button");
    hide.focus();
    await user.keyboard("{Enter}");

    const cancel = screen.getByTestId("hide-problem-cancel");
    expect(cancel).toHaveFocus();
    expect(cancel).toHaveAccessibleDescription(/숨기면 참여자 목록에서 빠지고/);
    expect(screen.getByTestId("hide-problem-confirm")).toHaveAccessibleDescription(/숨기면 참여자 목록에서 빠지고/);

    await user.keyboard("{Enter}");
    expect(screen.getByTestId("hide-problem-button")).toHaveFocus();
  });

  it("열기가 끝나면 초점이 body 로 빠지지 않고 새로 생긴 「숨기기」 단추가 받는다", async () => {
    const user = userEvent.setup();
    const bff = openEdit(problemOut({ status: "draft", available_transitions: DRAFT_TRANSITIONS, checklist_items: [checklistItem()] }));
    let current = problemOut({ status: "draft", available_transitions: DRAFT_TRANSITIONS, checklist_items: [checklistItem()] });
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", () => current);
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/open", () => {
      current = problemOut({ status: "open", available_transitions: OPEN_TRANSITIONS, checklist_items: [checklistItem()] });
      return current;
    }, 200);

    const open = await screen.findByTestId("open-problem-button");
    open.focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(screen.getByTestId("edit-problem-status-badge")).toHaveTextContent("열림"));
    expect(screen.getAllByRole("button", { name: "숨기기" })[0]).toHaveFocus();
  });

  it("숨기고 다시 열면 초점이 새 단추로 가고, 다른 곳의 초점은 뺏지 않는다", async () => {
    const user = userEvent.setup();
    let current = problemOut({ status: "open", available_transitions: OPEN_TRANSITIONS, checklist_items: [checklistItem()] });
    const bff = openEdit(current);
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", () => current);
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/hide", () => {
      current = problemOut({ status: "hidden", available_transitions: HIDDEN_TRANSITIONS, checklist_items: [checklistItem()] });
      return current;
    }, 200);
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/reopen", () => {
      current = problemOut({ status: "open", available_transitions: OPEN_TRANSITIONS, checklist_items: [checklistItem()] });
      return current;
    }, 200);

    (await screen.findByTestId("hide-problem-button")).focus();
    await user.keyboard("{Enter}");
    screen.getByTestId("hide-problem-confirm").focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByTestId("edit-problem-status-badge")).toHaveTextContent("숨김"));
    expect(screen.getByRole("button", { name: "다시 열기" })).toHaveFocus();

    // 다른 곳에 초점이 있으면 뺏지 않는다.
    screen.getByTestId("edit-problem-title-input").focus();
    await user.click(screen.getByRole("button", { name: "다시 열기" }));
    await waitFor(() => expect(screen.getByTestId("edit-problem-status-badge")).toHaveTextContent("열림"));
    expect(screen.getAllByRole("button", { name: "숨기기" })[0]).toHaveFocus();
  });
});

describe("미리보기 탭", () => {
  it("지금 입력한 제목을 참여자 화면으로 비춘다", async () => {
    const user = userEvent.setup();
    openEdit(problemOut({ checklist_items: [checklistItem({ label: "통과 조건" })] }));

    const title = await screen.findByTestId("edit-problem-title-input");
    await user.clear(title);
    await user.type(title, "저장 전 제목");
    await user.click(screen.getByTestId("edit-problem-tab-preview"));

    expect(screen.getByTestId("edit-problem-preview-panel")).toHaveTextContent("저장 전 제목");
    expect(screen.getByTestId("edit-problem-preview-panel")).toHaveTextContent("통과 조건");
  });
});

describe("모델 거부의 접근성 설명", () => {
  it("거부된 모델의 select 는 배지만 설명으로 읽고 다시 시도 단추 글자는 섞이지 않는다", async () => {
    openEdit(problemOut({ scoring_model_rejected: true }));

    const target = await screen.findByRole("combobox", { name: "채점 모델" });
    expect(target).toHaveAccessibleDescription("모델 거부");
    expect(screen.getByRole("button", { name: "이 모델로 다시 시도" })).toBeVisible();
    expect(target).not.toHaveAccessibleDescription(/다시 시도/);
  });
});

describe("zip 에는 Git 기록이 없다 — 편집 화면", () => {
  it("커밋을 묻는 항목이 있으면 경고가 서고, 묻지 않는 문제에는 없다", async () => {
    openEdit(problemOut({ id: 21, checklist_items: [checklistItem({ id: 51, label: "합을 출력한다" })] }));
    expect(await screen.findByTestId("checklist-items")).toBeVisible();
    expect(screen.queryByTestId("zip-git-history-warning")).toBeNull();
  });

  it("경고는 zip 에 기록이 없다는 문장과 걸린 항목만 보인다", async () => {
    const first = checklistItem({ id: 51, label: "합을 출력한다" });
    const asked = checklistItem({ id: 52, label: "커밋 메시지를 남겼다", order: 1 });
    openEdit(
      problemOut({
        submission_formats: ["source", "repository"],
        checklist_items: [first, asked],
        zip_git_history_warning: { checklist_item_ids: [52] },
      }),
    );

    const warning = await screen.findByTestId("zip-git-history-warning");
    expect(warning).toHaveTextContent("zip 제출에는 Git 기록이 들어가지 않습니다.");
    expect(screen.getByTestId("zip-git-history-item-52")).toHaveTextContent("커밋 메시지를 남겼다");
    expect(screen.queryByTestId("zip-git-history-item-51")).toBeNull();
  });
});

describe("채점이 확인할 수 있는 것을 알리는 한 줄과 경고", () => {
  it("항목을 더하면 걸린 것만 경고가 서고 저장은 막히지 않는다", async () => {
    const user = userEvent.setup();
    const first = checklistItem({ id: 61, label: "합을 출력한다" });
    let current = problemOut({ title: "단축 URL 서비스", submission_formats: ["source"], checklist_items: [first] });
    const bff = openEdit(current);
    bff.on("get", "/api/classroom/classes/{class_id}/problems/{problem_id}", () => current);
    let next = 62;
    bff.on("post", "/api/classroom/classes/{class_id}/problems/{problem_id}/checklist-items", (call) => {
      const label = (call.body as { label: string }).label;
      const saved = checklistItem({ id: next, label, order: current.checklist_items.length });
      next += 1;
      const warns = label.includes("배포 주소");
      current = problemOut({ ...current, checklist_items: [...current.checklist_items, saved] });
      return { ...saved, gradability_warnings: warns ? [{ checklist_item_id: saved.id, reason: "deployed", text: "배포 주소로 접속하면 열린다" }] : [] };
    });

    expect(await screen.findByTestId("checklist-gradability-note")).toHaveTextContent("정적 내용만 확인합니다");
    expect(screen.queryByTestId("checklist-gradability-warnings")).toBeNull();

    await user.type(screen.getByTestId("new-checklist-item-label-input"), "/숫자 경로를 리디렉션 응답으로 처리하는 코드가 있다");
    await user.click(screen.getByTestId("new-checklist-item-submit"));
    await waitFor(() => expect(within(screen.getByTestId("checklist-items")).getAllByRole("listitem")).toHaveLength(2));
    expect(screen.queryByTestId("checklist-gradability-warnings")).toBeNull();
    // 저장이 끝나면 입력칸이 비워진다 — 비워지기 전에 다음 글을 쓰면 이어 붙는다.
    await waitFor(() => expect(screen.getByTestId("new-checklist-item-label-input")).toHaveValue(""));

    await user.type(screen.getByTestId("new-checklist-item-label-input"), "배포 주소로 접속하면 열린다");
    await user.click(screen.getByTestId("new-checklist-item-submit"));
    await waitFor(() =>
      expect(screen.getByTestId("checklist-gradability-warnings")).toHaveTextContent("배포 주소로 접속하면 열린다"),
    );
    await waitFor(() => expect(within(screen.getByTestId("checklist-items")).getAllByRole("listitem")).toHaveLength(3));
  });
});
