// e2e `class-settings.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 채점 연결 구획(키 저장·벤더 스위치·키 지우기·호환 서버).
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import ClassSettingsPage from "@/app/classes/[id]/settings/page";

import { alertContaining, expectDisabled, statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { renderScreen } from "../render";

function openSettings(initial = {}) {
  const bff = mockBff();
  const server = fakeClassServer(bff, initial);
  renderScreen(<ClassSettingsPage />, {
    bff,
    route: { pathname: "/classes/7/settings", params: { id: "7" } },
  });
  return { bff, server };
}

describe("채점 연결 — OpenAI 키", () => {
  it("연결 없음에서 시작해 키를 넣으면 상태 줄이 연결됨이 되고 폼이 닫히며 초점은 「바꾸기」로 간다", async () => {
    const user = userEvent.setup();
    openSettings();

    expect(await screen.findByTestId("openai-key-status")).toHaveTextContent("연결 없음");
    expectDisabled(screen.getByTestId("scoring-connection-kind-openai_key"));
    // 꺼진 선택지는 이유가 설명으로 읽히고 Tab 이 닿는다. 「넣기」 단추 이름에는 어느 키인지가 있다.
    const openaiRadio = screen.getByRole("radio", { name: "OpenAI" });
    expect(openaiRadio).toHaveAccessibleDescription("키 없음");
    expect(screen.getByTestId("scoring-connection-kind-openai_key-reason")).toHaveTextContent("키 없음");
    openaiRadio.focus();
    expect(openaiRadio).toHaveFocus();
    expect(screen.getByRole("button", { name: "OpenAI 키 넣기" })).toBeVisible();
    await user.click(screen.getByTestId("vendor-key-openai-change"));
    expect(screen.getByRole("button", { name: "OpenAI 키 닫기" })).toBeVisible();
    await user.type(screen.getByTestId("openai-key-input"), "sk-e2e-test-key-7f2a");
    await user.click(screen.getByTestId("openai-key-submit"));

    await waitFor(() => expect(screen.getByTestId("openai-key-status")).toHaveTextContent("연결됨"));
    expect(screen.getByTestId("openai-key-status")).toHaveTextContent("7f2a");
    expect(screen.getByTestId("scoring-connection-verified")).toHaveTextContent(/^\d{1,2}\/\d{1,2} 확인$/);
    expect(screen.queryByTestId("openai-key-input")).toBeNull();
    // 저장하면 폼이 사라진다 — 초점은 「바꾸기」로, 결과는 상태 영역으로.
    expect(screen.getByTestId("vendor-key-openai-change")).toHaveFocus();
    expect(statusContaining("OpenAI 키를 저장했습니다.")).toBeVisible();
    expect(screen.getByTestId("vendor-key-openai-masked")).toHaveTextContent("7f2a");
    expect(screen.getByTestId("scoring-connection-kind-openai_key")).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByTestId("scoring-connection-kind-openai_key-reason")).toBeNull();
    expect(screen.getByRole("radio", { name: "OpenAI" })).not.toHaveAccessibleDescription("키 없음");
    expect(screen.getByRole("button", { name: "OpenAI 키 바꾸기" })).toBeVisible();
  });
});

describe("채점 연결 — Claude 키와 벤더 스위치", () => {
  it("OpenAI 키가 있는 클래스에 Claude 키를 넣어 두고 스위치로 채점 벤더를 바꾸면 상태 줄이 따라간다", async () => {
    const user = userEvent.setup();
    const { server } = openSettings({
      anthropic_key_selectable: true,
      has_openai_key: true,
      openai_key: { masked: "…7f2a", status: "verified", switchable: true },
      openai_key_masked: "…7f2a",
      openai_key_status: "verified",
      scoring_connection_kind: "openai_key",
    });

    expect(await screen.findByTestId("vendor-key-openai")).toBeVisible();
    expectDisabled(screen.getByTestId("scoring-connection-kind-anthropic_key"));
    expect(screen.getByRole("radio", { name: "Claude" })).toHaveAccessibleDescription("키 없음");
    expect(screen.getByRole("button", { name: "Claude(Anthropic) 키 넣기" })).toBeVisible();
    await user.click(screen.getByTestId("vendor-key-anthropic-change"));
    await user.type(screen.getByTestId("anthropic-key-input"), "sk-ant-e2e-test-key-9c1d");
    await user.click(screen.getByTestId("anthropic-key-submit"));

    // 쉬는 쪽 키를 넣어도 채점은 OpenAI 그대로다.
    await waitFor(() => expect(screen.getByTestId("vendor-key-anthropic-masked")).toHaveTextContent("9c1d"));
    expect(screen.getByTestId("openai-key-status")).toHaveTextContent("7f2a");

    await user.click(screen.getByTestId("scoring-connection-kind-anthropic_key"));
    await waitFor(() => expect(screen.getByTestId("anthropic-key-status")).toHaveTextContent("Claude(Anthropic) 키"));
    expect(screen.getByTestId("anthropic-key-status")).toHaveTextContent("9c1d");
    expect(screen.getByTestId("vendor-key-openai-masked")).toHaveTextContent("7f2a");
    expect(server.klass.scoring_connection_kind).toBe("anthropic_key");
  });
});

describe("채점 키 지우기", () => {
  it("줄 안에서 한 번 더 묻고, 브라우저 확인 창이 아니며, Esc 로 닫힌다", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.fn(() => false);
    vi.stubGlobal("confirm", confirmSpy);
    openSettings({
      has_openai_key: true,
      openai_key: { masked: "…7f2a", status: "verified", switchable: true },
      openai_key_masked: "…7f2a",
      openai_key_status: "verified",
      scoring_connection_kind: "openai_key",
    });

    const trigger = await screen.findByTestId("vendor-key-openai-delete");
    await user.click(trigger);
    const confirm = screen.getByTestId("vendor-key-openai-delete-confirm");
    expect(confirm).toHaveTextContent("채점이 멈춥니다");
    expect(within(confirm).getByRole("button", { name: "그대로 두기" })).toHaveFocus();
    // 초점이 들어갈 때 낭독기가 질문을 함께 읽도록 묶음이 질문 문장을 설명으로 갖는다.
    expect(confirm).toHaveAttribute("role", "group");
    expect(confirm).toHaveAccessibleDescription(/채점이 멈춥니다/);
    await user.keyboard("{Escape}");
    expect(screen.queryByTestId("vendor-key-openai-delete-confirm")).toBeNull();
    expect(screen.getByTestId("vendor-key-openai-delete")).toHaveFocus();

    await user.click(screen.getByTestId("vendor-key-openai-delete"));
    await user.click(screen.getByTestId("vendor-key-openai-delete-confirm-button"));
    await waitFor(() => expect(screen.getByTestId("openai-key-status")).toHaveTextContent("연결 없음"));
    expect(screen.queryByTestId("vendor-key-openai-delete")).toBeNull();
    expect(screen.getByTestId("vendor-key-openai-change")).toHaveFocus();
    expect(confirmSpy).not.toHaveBeenCalled();
  });
});

describe("채점 키 입력칸", () => {
  it("확인 결과가 칸에 연결되고 확정 오류에만 aria-invalid 가 붙는다", async () => {
    const user = userEvent.setup();
    const { bff } = openSettings();
    bff.external("get", "https://api.openai.com/v1/models", () => new Response("{}", { status: 401 }));

    await user.click(await screen.findByTestId("vendor-key-openai-change"));
    const input = screen.getByTestId("openai-key-input");
    expect(input).not.toHaveAttribute("aria-invalid", "true");
    await user.type(input, "sk-e2e-bad-key-0000");

    await waitFor(() => expect(statusContaining("이 키는 쓸 수 없습니다")).toBeVisible());
    expect(input).toHaveAccessibleDescription(/이 키는 쓸 수 없습니다/);
    expect(input).toHaveAttribute("aria-invalid", "true");
  });
});

describe("채점 키 입력칸 — 빠른 입력", () => {
  it("긴 키를 지연 없이 한 글자씩 넣어도 오류 없이 칸에 끝까지 남는다(#1668)", async () => {
    const user = userEvent.setup({ delay: null });
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const { bff } = openSettings();
    const vendor = vi.fn(() => new Response("{}", { status: 200 }));
    bff.external("get", "https://api.openai.com/v1/models", vendor);

    await user.click(await screen.findByTestId("vendor-key-openai-change"));
    const input = screen.getByTestId("openai-key-input") as HTMLInputElement;
    const key = `sk-proj-${"a1B2c3D4e5".repeat(15)}`;
    await user.type(input, key);

    expect(errors).not.toHaveBeenCalled();
    expect(input.value).toBe(key);
    expect(screen.getByTestId("openai-key-live-check")).toHaveTextContent("확인하는 중");
    // 멎은 뒤 한 번만 묻는다.
    await waitFor(() => expect(statusContaining("이 키를 쓸 수 있습니다")).toBeVisible());
    expect(vendor).toHaveBeenCalledTimes(1);
    errors.mockRestore();
  });
});

describe("호환 서버", () => {
  async function chooseCompatible(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByTestId("scoring-connection-kind-compatible_server"));
  }

  it("저장하면 초점이 연결 상태로 가고 결과가 상태 영역에 읽히며, 다시 열면 옛 결과가 비워진다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings();
    bff.on("put", "/api/classroom/classes/{class_id}/compatible-server", () => server.klass, 200);

    await chooseCompatible(user);
    await user.type(screen.getByTestId("scoring-server-url-input"), "https://llm.example.test/v1");
    await user.click(screen.getByTestId("scoring-server-submit"));

    await waitFor(() => expect(screen.queryByTestId("scoring-server-url-input")).toBeNull());
    expect(statusContaining("호환 서버를 저장했습니다.")).toBeVisible();
    expect(screen.getByTestId("scoring-connection-focus")).toHaveFocus();

    // 다른 동작을 시작하면 옛 결과를 비운다 — 낭독기가 다시 읽지 않게.
    await user.click(screen.getByTestId("vendor-key-openai-change"));
    expect(screen.getByTestId("scoring-connection-notice")).toBeEmptyDOMElement();
  });

  it("주소가 틀리면 브라우저 풍선 없이 앱 문장으로 거절하고 칸에 연결하며, 빠진 https:// 는 채워 보낸다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings();
    let sentUrl = "";
    bff.on(
      "put",
      "/api/classroom/classes/{class_id}/compatible-server",
      (call) => {
        sentUrl = (call.body as { server_url: string }).server_url;
        return server.klass;
      },
      200,
    );

    await chooseCompatible(user);
    const url = screen.getByTestId("scoring-server-url-input");
    await user.type(url, "not a url");
    await user.click(screen.getByTestId("scoring-server-submit"));
    expect(alertContaining("https://llm.example.com/v1 꼴로")).toBeVisible();
    expect(url).toHaveAttribute("aria-invalid", "true");
    expect(url).toHaveAccessibleDescription(/꼴로 넣어 주세요/);
    expect(sentUrl).toBe("");

    await user.clear(url);
    await user.type(url, "llm.example.test/v1");
    await user.click(screen.getByTestId("scoring-server-submit"));
    await waitFor(() => expect(statusContaining("호환 서버를 저장했습니다.")).toBeVisible());
    expect(sentUrl).toBe("https://llm.example.test/v1");
  });

  it("저장 뒤 클래스 재조회로 연결 종류가 바뀌어도 초점과 저장 확인이 남는다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings();
    bff.on(
      "put",
      "/api/classroom/classes/{class_id}/compatible-server",
      () => {
        server.set({ has_openai_key: true, scoring_connection_kind: "compatible_server", scoring_server_url: "https://llm.example.test/v1" });
        return server.klass;
      },
      200,
    );

    await chooseCompatible(user);
    await user.type(screen.getByTestId("scoring-server-url-input"), "https://llm.example.test/v1");
    await user.click(screen.getByTestId("scoring-server-submit"));

    await waitFor(() => expect(screen.getByTestId("scoring-connection-change")).toBeVisible());
    expect(screen.getByTestId("scoring-connection-notice")).toHaveTextContent("호환 서버를 저장했습니다.");
    expect(screen.getByTestId("scoring-connection-focus")).toHaveFocus();
  });

  it("열어 둔 호환 서버 폼은 재조회로 연결이 바뀌면 새 주소로 맞춰진다", async () => {
    const user = userEvent.setup();
    const { server } = openSettings();

    await chooseCompatible(user);
    await user.type(screen.getByTestId("scoring-server-url-input"), "https://draft.example.test/v1");
    // 다른 탭이 연결을 바꾼 뒤, 이 탭의 다른 저장이 클래스를 다시 읽는다.
    server.set({ has_openai_key: true, scoring_connection_kind: "compatible_server", scoring_server_url: "https://other-tab.example.test/v1" });
    await user.click(screen.getByTestId("vendor-key-openai-change"));
    await user.type(screen.getByTestId("openai-key-input"), "sk-e2e-test-key-7f2a");
    await user.click(screen.getByTestId("openai-key-submit"));

    await waitFor(() => expect(screen.getByTestId("scoring-server-url-input")).toHaveValue("https://other-tab.example.test/v1"));
  });
});

describe("키 저장 뒤 재조회", () => {
  it("OpenAI 키 저장 뒤 연결 종류가 바뀐 재조회에도 초점과 저장 확인이 남는다", async () => {
    const user = userEvent.setup();
    const { bff, server } = openSettings({ anthropic_key_selectable: true });
    // 저장 뒤 재조회가 연결 종류가 바뀐 클래스를 돌려준다 — 부모의 key 가 바뀌는 길.
    let saved = false;
    bff.on("get", "/api/classroom/classes/{class_id}", () => (saved ? { ...server.klass, scoring_connection_kind: "anthropic_key" } : server.klass));

    await user.click(await screen.findByTestId("vendor-key-openai-change"));
    await user.type(screen.getByTestId("openai-key-input"), "sk-e2e-test-key-7f2a");
    saved = true;
    await user.click(screen.getByTestId("openai-key-submit"));

    await waitFor(() => expect(screen.getByTestId("vendor-key-openai-masked")).toBeVisible());
    expect(screen.getByTestId("scoring-connection-notice")).toHaveTextContent("OpenAI 키를 저장했습니다.");
    expect(screen.getByTestId("vendor-key-openai-change")).toHaveFocus();
  });
});
