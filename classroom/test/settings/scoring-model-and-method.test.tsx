// e2e `class-settings.spec.ts`·`model-rejection-a11y.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 기본 모델 표, 채점·완성도 검사 방식.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import ClassSettingsPage from "@/app/classes/[id]/settings/page";

import { expectDisabled, statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { scoringModels } from "../fixtures";
import { renderScreen } from "../render";

const CONNECTED = {
  has_openai_key: true,
  openai_key: { masked: "…7f2a", status: "verified", switchable: true },
  openai_key_masked: "…7f2a",
  openai_key_status: "verified",
  scoring_connection_kind: "openai_key",
};

function openSettings(initial = {}) {
  const bff = mockBff();
  const server = fakeClassServer(bff, initial);
  renderScreen(<ClassSettingsPage />, {
    bff,
    route: { pathname: "/classes/7/settings", params: { id: "7" } },
  });
  return { bff, server };
}

describe("기본 모델 표", () => {
  it("라디오 표에서 고르고 저장하면 확인 문구가 낭독되고 초점이 저장 단추에 남는다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings(CONNECTED);
    bff.on(
      "get",
      "/api/classroom/classes/{class_id}/scoring-models",
      scoringModels({
        models: [
          { id: "gpt-4.1-mini", is_reasoning_model: false, label: "gpt-4.1-mini" },
          { id: "gpt-5-mini", is_reasoning_model: true, label: "gpt-5-mini" },
          { id: "gpt-5", is_reasoning_model: true, label: "gpt-5" },
        ],
      }),
    );

    const table = await screen.findByTestId("class-default-model-table");
    expect(table).toBeVisible();
    // 고르는 것은 두 번째 줄 — 지금 기본값은 맨 위에 있다.
    const second = within(table).getAllByRole("radio")[1];
    const secondModel = second.getAttribute("value");
    expect(secondModel).toBeTruthy();
    await user.click(second);
    await user.click(screen.getByTestId("class-default-model-submit"));

    // 저장 뒤 확인 문구가 낭독되고(role=status) 초점이 BODY 로 가지 않는다.
    await waitFor(() => expect(statusContaining("기본 모델을 저장했습니다.")).toBeInTheDocument());
    expect(screen.getByTestId("class-default-model-submit")).toHaveFocus();
    expect(server.klass.default_model).toBe(secondModel);
    expect(screen.getByTestId(`scoring-model-option-${secondModel}`)).toBeChecked();
  });
});

describe("채점·완성도 검사 방식", () => {
  it("OpenAI 키 클래스의 기본 모델(gpt-4.1-mini)로는 「에이전트」가 꺼진 채 까닭이 보이는 글이다", async () => {
    openSettings({
      ...CONNECTED,
      grading_method_options: [
        { value: "single", selectable: true },
        { value: "agent", selectable: true },
      ],
    });

    for (const id of ["scoring-method", "quality-method"]) {
      expect(await screen.findByTestId(`${id}-single`)).toHaveAttribute("aria-checked", "true");
      expectDisabled(screen.getByTestId(`${id}-agent`));
      // 까닭은 title 이 아니라 보이는 글이고 선택 그룹이 가리킨다 — 키 까닭이 아니라 모델 까닭이다.
      const note = screen.getByTestId(`${id}-blocked-note`);
      expect(note).toBeVisible();
      expect(note).toHaveAttribute("data-reason", "model");
      expect(note).toHaveTextContent("gpt-5-mini 이상");
      expect(screen.getByTestId(`${id}-agent`)).not.toHaveAttribute("title");
      expect(
        screen.getByRole("radiogroup", { name: id === "scoring-method" ? "채점 방식" : "완성도 검사 방식" }),
      ).toHaveAccessibleDescription(/gpt-5-mini 이상/);
      expect(screen.getByTestId(`${id}-vendor`)).toHaveTextContent("OpenAI");
    }
  });

  it("한 번 호출로 못 담는 제출물 — 정책을 고르고 에이전트용 모델 목록에는 되는 모델만 있다", async () => {
    const user = userEvent.setup();
    openSettings({
      ...CONNECTED,
      agent_models: ["gpt-5-mini", "gpt-5"],
      grading_method_options: [
        { value: "single", selectable: true },
        { value: "agent", selectable: true },
      ],
      oversize_agent_model: "",
    });

    expect(await screen.findByTestId("oversize-policy-reject")).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getByTestId("oversize-policy-partial"));
    await waitFor(() => expect(screen.getByTestId("oversize-policy-partial")).toHaveAttribute("aria-checked", "true"));

    await user.click(screen.getByTestId("oversize-policy-agent"));
    const model = screen.getByTestId("oversize-agent-model");
    expect(model.querySelector("option[value='gpt-5-nano']")).toBeNull();
    await user.selectOptions(model, "gpt-5-mini");
    await waitFor(() => expect(screen.getByTestId("oversize-policy-agent")).toHaveAttribute("aria-checked", "true"));
    await waitFor(() => expect(screen.getByTestId("oversize-agent-model")).toHaveValue("gpt-5-mini"));
  });
});
