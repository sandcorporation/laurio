// e2e `input-limits.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 가입 이름 칸은 100자에서 멈춘다.
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { JoinView } from "@/app/join/[code]/join-view";

import { joinPreview } from "../fixtures";
import { renderScreen } from "../render";
import { mockBff } from "../bff";

describe("가입 이름 칸", () => {
  it("100자에서 멈춘다", async () => {
    const bff = mockBff();
    bff.on("get", "/api/classroom/join/{join_code}", joinPreview());
    renderScreen(<JoinView />, { bff, route: { pathname: "/join/abc", params: { code: "abc" } } });

    const input = await screen.findByTestId("join-display-name-input");
    const user = userEvent.setup();
    await user.click(input);
    await user.paste("가".repeat(600));

    expect(input).toHaveValue("가".repeat(100));
    expect(screen.getByTestId("join-display-name-count")).toHaveTextContent("100/100");
  });
});
