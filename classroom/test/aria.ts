// Playwright 의 `toBeDisabled`·`toBeEnabled` 와 같은 뜻 — 네이티브 `disabled` 뿐 아니라 `aria-disabled="true"` 도 꺼진 것이다.
import { screen } from "@testing-library/react";
import { expect } from "vitest";

function isDisabled(element: HTMLElement): boolean {
  return element.closest("[disabled], [aria-disabled='true']") !== null;
}

export function expectDisabled(element: HTMLElement) {
  expect(isDisabled(element), "꺼져 있어야 한다").toBe(true);
}

export function expectEnabled(element: HTMLElement) {
  expect(isDisabled(element), "켜져 있어야 한다").toBe(false);
}

/** `getByRole("status").filter({ hasText })` — 그 글을 가진 status 영역이 하나 있다. */
export function statusContaining(text: string | RegExp): HTMLElement {
  const matches = screen
    .queryAllByRole("status")
    .filter((el) => (typeof text === "string" ? (el.textContent ?? "").includes(text) : text.test(el.textContent ?? "")));
  expect(matches, `status 영역 「${String(text)}」`).toHaveLength(1);
  return matches[0];
}

/** `getByRole("alert").filter({ hasText })`. */
export function alertContaining(text: string | RegExp): HTMLElement {
  const matches = screen
    .queryAllByRole("alert")
    .filter((el) => (typeof text === "string" ? (el.textContent ?? "").includes(text) : text.test(el.textContent ?? "")));
  expect(matches, `alert 영역 「${String(text)}」`).toHaveLength(1);
  return matches[0];
}
