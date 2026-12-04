// 채팅 입력에서 「보내기」인 키 — Enter, 단 Shift+Enter(줄바꿈)와 한글 조합 중의 Enter 는 아니다(#1638).
// 조합 중에 보내고 칸을 비우면 조합이 끝나며 마지막 글자가 빈 칸에 다시 들어간다. Safari 는 조합을 끝낸
// 뒤에 keydown 을 쏘아 `isComposing` 이 false 이고 `keyCode` 만 229 다.
export interface SendKeyEvent {
  key: string;
  shiftKey: boolean;
  nativeEvent: { isComposing: boolean; keyCode: number };
}

export function isSendKey(event: SendKeyEvent): boolean {
  if (event.key !== "Enter" || event.shiftKey) return false;
  return !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229;
}
