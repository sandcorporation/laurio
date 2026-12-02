// e2e `template-a11y.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 템플릿 공개·신고의 초점과 읽힘, 이름 저장.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassSettingsPage from "@/app/classes/[id]/settings/page";
import TemplatePreviewPage from "@/app/templates/[shareCode]/page";

import { statusContaining } from "../aria";
import { failure, mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { classOut, problemTemplate } from "../fixtures";
import { renderScreen } from "../render";

function openSettings(initial = {}) {
  const bff = mockBff();
  const server = fakeClassServer(bff, initial);
  renderScreen(<ClassSettingsPage />, { bff, route: { pathname: "/classes/7/settings", search: "", params: { id: "7" } } });
  return { bff, server };
}

describe("클래스 템플릿 공개", () => {
  it("공개하면 공유 링크로, 내리면 이름 칸으로 초점이 가고 결과가 읽힌다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings();
    bff.on(
      "post",
      "/api/classroom/classes/{class_id}/publish-template",
      () => {
        server.set({
          published_template: { can_take_down: true, created_at: "2026-12-03T00:00:00Z", publisher_display_name: "김강사", share_code: "clsabc12" },
        });
        return {
          created_at: "2026-12-03T00:00:00Z",
          id: 1,
          is_mine: true,
          name: "공개 초점",
          problem_count: 0,
          problems: [],
          publisher_display_name: "김강사",
          share_code: "clsabc12",
          taken_down: false,
        };
      },
      200,
    );
    bff.on(
      "post",
      "/api/classroom/class-templates/{share_code}/takedown",
      () => {
        server.set({ published_template: null });
        return {
          created_at: "2026-12-03T00:00:00Z",
          id: 1,
          is_mine: true,
          name: "공개 초점",
          problem_count: 0,
          problems: [],
          publisher_display_name: "김강사",
          share_code: "clsabc12",
          taken_down: true,
        };
      },
      200,
    );

    await user.type(await screen.findByLabelText("공개할 때 보일 이름"), "김강사");
    await user.click(screen.getByRole("button", { name: "클래스를 템플릿으로 공개" }));
    await waitFor(() => expect(screen.getByTestId("publish-class-template-share-link")).toHaveFocus());
    expect(screen.getByTestId("publish-class-template-result")).toHaveTextContent(/^템플릿으로 공개했습니다\.$/);
    expect(screen.getByTestId("publish-class-template-result")).toHaveAttribute("role", "status");

    await user.click(screen.getByRole("button", { name: "내리기" }));
    await waitFor(() => expect(screen.getByLabelText("공개할 때 보일 이름")).toHaveFocus());
    expect(screen.getByTestId("publish-class-template-result")).toHaveTextContent(/^템플릿을 내렸습니다\.$/);
  });
});

describe("이름 저장", () => {
  it("저장하면 「저장했습니다」가 상태로 읽히고, 다시 고치면 사라진다", async () => {
    const user = userEvent.setup();
    openSettings();

    const name = await screen.findByLabelText("클래스 이름");
    await user.clear(name);
    await user.type(name, "새 이름");
    await user.click(screen.getByTestId("class-instructor-display-name-submit"));
    await waitFor(() => expect(statusContaining("저장했습니다.")).toBeVisible());

    await user.clear(screen.getByLabelText("클래스 이름"));
    await user.type(screen.getByLabelText("클래스 이름"), "또 고침");
    expect(screen.queryAllByRole("status").filter((el) => el.textContent?.includes("저장했습니다."))).toHaveLength(0);
  });

  it("저장이 접근 상실로 실패하면 안내 곁에 저장되지 않은 값이 남는다", async () => {
    const user = userEvent.setup();
    const { bff } = openSettings();
    // 소유자가 내보낸 것과 같다 — 저장은 404 로 실패하고, 이어 읽기도 404 다.
    let revoked = false;
    bff.on("patch", "/api/classroom/classes/{class_id}", () => {
      revoked = true;
      return failure(404, "클래스를 찾을 수 없습니다.");
    });
    bff.on("get", "/api/classroom/classes/{class_id}", () => (revoked ? failure(404, "클래스를 찾을 수 없습니다.") : classOut()));
    bff.on("get", "/api/classroom/classes", [classOut()]);
    bff.on("get", "/api/classroom/classes/joined", []);
    bff.on("get", "/api/classroom/classes/former-instructor", []);

    const name = await screen.findByLabelText("클래스 이름");
    await user.clear(name);
    await user.type(name, "새 이름 초안");
    await user.click(screen.getByTestId("class-instructor-display-name-submit"));

    await waitFor(() => expect(screen.getByTestId("class-settings-not-found")).toHaveFocus());
    expect(screen.getByLabelText("클래스 이름")).toHaveValue("새 이름 초안");
    expect(screen.getByTestId("class-unsaved-error")).toHaveTextContent(/^클래스를 찾을 수 없습니다\.$/);
    expect(screen.getByRole("button", { name: "복사" })).toBeVisible();
  });
});

describe("템플릿 신고", () => {
  function openTemplate() {
    const bff = mockBff();
    bff.on("get", "/api/classroom/problem-templates/{share_code}", problemTemplate());
    bff.on("get", "/api/classroom/classes", []);
    renderScreen(<TemplatePreviewPage />, { bff, route: { pathname: "/templates/tplcode1", params: { shareCode: "tplcode1" } } });
    return bff;
  }

  it("신고를 접수하면 접수 안내로 초점이 가고 상태로 읽힌다", async () => {
    const user = userEvent.setup();
    const bff = openTemplate();
    bff.on("post", "/api/classroom/problem-templates/{share_code}/report", () => problemTemplate(), 200);

    await user.click(await screen.findByRole("button", { name: "부적절한 템플릿 신고" }));
    await user.type(screen.getByLabelText("신고 사유"), "부적절합니다");
    await user.click(screen.getByRole("button", { name: "신고하기" }));

    const done = await waitFor(() => statusContaining("신고가 접수되었습니다"));
    expect(done).toBeVisible();
    expect(done).toHaveFocus();
  });

  it("신고 칸을 열면 사유 칸으로, 취소하면 신고 단추로 초점이 돌아온다", async () => {
    const user = userEvent.setup();
    openTemplate();

    await user.click(await screen.findByRole("button", { name: "부적절한 템플릿 신고" }));
    expect(screen.getByLabelText("신고 사유")).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "취소" }));
    expect(screen.getByRole("button", { name: "부적절한 템플릿 신고" })).toHaveFocus();
  });
});
