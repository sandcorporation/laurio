// 클립보드 쓰기 — 앱의 복사 버튼과 설명의 코드 복사가 같이 쓴다. 이 파일은 아무것도 import 하지 않는다 —
// `@codemit/markdown/clipboard` 로 가져가도 마크다운 렌더러가 첫 번들에 딸려 오지 않는다.

/**
 * 클립보드에 쓴다. 성공하면 true. `navigator.clipboard` 는 보안 컨텍스트(https·
 * localhost)에서만 있으므로, 없으면 숨긴 textarea 와 `execCommand("copy")` 로
 * 한 번 더 시도한다. 그 textarea 가 가져간 초점은 누른 자리에 돌려놓는다.
 */
export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 권한 거부 등 — 아래 대체 경로로 간다.
  }
  const focused = document.activeElement;
  const area = document.createElement("textarea");
  try {
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
    if (focused instanceof HTMLElement) focused.focus({ preventScroll: true });
  }
}
