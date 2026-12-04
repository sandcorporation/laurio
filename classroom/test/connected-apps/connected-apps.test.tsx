// e2e `focus-after-action.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 연결 주소 복사, 가입 링크 복사, 연결된 앱 끊기의 초점.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import ConnectedAppsPage from "@/app/connected-apps/page";
import ClassDetailPage from "@/app/classes/[id]/page";

import { statusContaining } from "../aria";
import { mockBff } from "../bff";
import { fakeClassServer } from "../class-server";
import { renderScreen } from "../render";

function stubClipboard() {
  const writeText = vi.fn(async () => undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  return writeText;
}

// HTTP(비보안 문맥)에는 `navigator.clipboard` 가 없다(#1638).
function stubInsecureContext() {
  Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
  const execCommand = vi.fn(() => true);
  Object.defineProperty(document, "execCommand", { value: execCommand, configurable: true });
  return execCommand;
}

const app = (id: number, name: string) => ({ connected_at: "2026-12-03T00:00:00Z", id, last_used_at: null, name });

describe("연결 주소 복사", () => {
  it("상태 영역이 알린다", async () => {
    const user = userEvent.setup();
    stubClipboard();
    const bff = mockBff();
    bff.on("get", "/api/classroom/connected-apps", []);
    renderScreen(<ConnectedAppsPage />, { bff, route: { pathname: "/connected-apps" } });

    const copied = await screen.findByTestId("connected-apps-mcp-url-copied");
    expect(copied).toHaveAttribute("role", "status");
    expect(copied).toBeEmptyDOMElement();
    await user.click(screen.getByTestId("connected-apps-mcp-url-copy"));
    await waitFor(() => expect(statusContaining("복사됨")).toBeInTheDocument());
  });

  it("navigator.clipboard 가 없어도 복사하고 초점은 단추에 남는다", async () => {
    const user = userEvent.setup();
    const execCommand = stubInsecureContext();
    const bff = mockBff();
    bff.on("get", "/api/classroom/connected-apps", []);
    renderScreen(<ConnectedAppsPage />, { bff, route: { pathname: "/connected-apps" } });

    const button = await screen.findByTestId("connected-apps-mcp-url-copy");
    await user.click(button);

    await waitFor(() => expect(statusContaining("복사됨")).toBeInTheDocument());
    expect(execCommand).toHaveBeenCalledWith("copy");
    expect(button).toHaveFocus();
  });
});

describe("가입 링크 복사", () => {
  it("상태 영역이 알린다", async () => {
    const user = userEvent.setup();
    stubClipboard();
    const bff = mockBff();
    fakeClassServer(bff);
    bff.on("get", "/api/classroom/classes/{class_id}/recent-attempts", []);
    bff.on("get", "/api/classroom/classes/{class_id}/roster-grid", { members: [], problems: [] });
    renderScreen(<ClassDetailPage />, { bff, route: { pathname: "/classes/7", params: { id: "7" } } });

    const copied = await screen.findByTestId("join-link-copied");
    expect(copied).toHaveAttribute("role", "status");
    expect(copied).toBeEmptyDOMElement();
    await user.click(screen.getByTestId("join-link-copy"));
    await waitFor(() => expect(copied).toHaveTextContent(/^복사됨$/));
  });
});

describe("연결된 앱 끊기", () => {
  it("확인이 열리면 「그대로 두기」가 초점을 받고, 끊으면 다음 앱의 단추로, 마지막이면 제목으로 초점이 간다", async () => {
    const user = userEvent.setup();
    const bff = mockBff();
    let apps = [app(1, "앱가"), app(2, "앱나")];
    bff.on("get", "/api/classroom/connected-apps", () => apps);
    bff.on(
      "delete",
      "/api/classroom/connected-apps/{connected_app_id}",
      (call) => {
        const id = Number(call.path.split("/").at(-1));
        apps = apps.filter((a) => a.id !== id);
        return new Response(null, { status: 204 });
      },
      204,
    );
    renderScreen(<ConnectedAppsPage />, { bff, route: { pathname: "/connected-apps" } });

    await waitFor(() => expect(screen.getAllByTestId("connected-app-row")).toHaveLength(2));
    const rows = () => screen.getAllByTestId("connected-app-row");

    await user.click(within(rows()[0]).getByTestId("connected-app-disconnect"));
    expect(within(rows()[0]).getByRole("button", { name: "그대로 두기" })).toHaveFocus();
    expect(within(rows()[0]).getByRole("group")).toHaveAccessibleDescription(/다시 허락받기 전까지/);
    await user.click(within(rows()[0]).getByTestId("connected-app-disconnect-confirm"));
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(within(rows()[0]).getByTestId("connected-app-disconnect")).toHaveFocus();

    await user.click(within(rows()[0]).getByTestId("connected-app-disconnect"));
    await user.click(within(rows()[0]).getByTestId("connected-app-disconnect-confirm"));
    await waitFor(() => expect(screen.getByTestId("connected-apps-empty")).toBeVisible());
    const heading = screen.getByRole("heading", { name: "허락한 앱" });
    expect(heading).toBeVisible();
    expect(heading.closest("div[tabindex]")).toHaveFocus();
  });
});
