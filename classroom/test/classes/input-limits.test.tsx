// e2e `input-limits.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 입력칸의 상한과 글자 수.
// 붙여넣기(`paste`)는 `maxLength` 를 브라우저처럼 지킨다 — `fireEvent.change` 는 지키지 않아 쓰지 않는다.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import NewClassPage from "@/app/classes/new/page";

const LONG = "가".repeat(600);

async function fill(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, text: string) {
  await user.clear(input);
  await user.click(input);
  await user.paste(text);
}

describe("새 클래스 칸", () => {
  it("상한에서 멈추고 글자 수는 90% 부터 보인다", async () => {
    const user = userEvent.setup();
    render(<NewClassPage />);
    const name = screen.getByTestId("new-class-name-input");

    await fill(user, name, "가".repeat(179));
    expect(screen.queryByTestId("new-class-name-count")).toBeNull();
    await fill(user, name, "가".repeat(180));
    expect(screen.getByTestId("new-class-name-count")).toHaveTextContent("180/200");
    await fill(user, name, "가".repeat(300));
    expect(name).toHaveValue("가".repeat(200));
    expect(screen.getByTestId("new-class-name-count")).toHaveTextContent("200/200");

    const instructor = screen.getByTestId("new-class-instructor-display-name-input");
    await fill(user, instructor, LONG);
    expect(instructor).toHaveValue(LONG.slice(0, 100));
    expect(screen.getByTestId("new-class-instructor-display-name-count")).toHaveTextContent("100/100");
  });
});
