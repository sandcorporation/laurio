// Playwright 의 `toBeDisabled`·`toBeEnabled` 와 같은 뜻 — 네이티브 `disabled` 뿐 아니라 `aria-disabled="true"` 도 꺼진 것이다.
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
