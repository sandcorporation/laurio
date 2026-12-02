// e2e `named-links.spec.ts` 에서 옮긴 화면 단언(ADR-0086) — 템플릿 목록.
import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import TemplatesPage from "@/app/templates/page";

import { mockBff } from "../bff";
import { renderScreen } from "../render";

describe("템플릿 목록", () => {
  it("「미리보기」 링크가 템플릿 이름을 이름에 담고 보이는 글자는 그대로다", async () => {
    const bff = mockBff();
    bff.on("get", "/api/classroom/problem-templates", {
      count: 1,
      items: [{ created_at: "2026-12-03T00:00:00Z", publisher_display_name: "공유하는 강사", share_code: "tplcode1", title: "공개 문제" }],
    });
    bff.on("get", "/api/classroom/class-templates", { count: 0, items: [] });
    renderScreen(<TemplatesPage />, { bff, route: { pathname: "/templates" } });

    const preview = await screen.findByRole("link", { name: "미리보기 공개 문제" });
    expect(preview).toHaveTextContent(/^미리보기$/);
    expect(preview).toHaveAttribute("href", "/templates/tplcode1");
  });
});
