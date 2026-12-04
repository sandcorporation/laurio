// 채팅 입력의 Enter 전송(#1638) — 한글 조합 중의 Enter 로 보내고 칸을 비우면 마지막 글자가 칸에 다시 남는다.
import { describe, expect, test } from "vitest";

import { isSendKey } from "./send-key";

const press = (key: string, { shiftKey = false, isComposing = false, keyCode = 13 } = {}) => ({
  key,
  shiftKey,
  nativeEvent: { isComposing, keyCode },
});

describe("isSendKey", () => {
  test("Enter 는 보낸다", () => {
    expect(isSendKey(press("Enter"))).toBe(true);
  });

  test.each([
    ["Shift+Enter(줄바꿈)", press("Enter", { shiftKey: true })],
    ["조합 중 Enter", press("Enter", { isComposing: true, keyCode: 229 })],
    ["Safari 의 조합 끝 Enter(keyCode 229)", press("Enter", { keyCode: 229 })],
    ["다른 키", press("a", { keyCode: 65 })],
  ])("%s 는 보내지 않는다", (_label, event) => {
    expect(isSendKey(event)).toBe(false);
  });
});
