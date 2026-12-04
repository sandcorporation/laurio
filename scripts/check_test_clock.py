#!/usr/bin/env python3
"""시험이 현재 시각에 기대지 못하게 막는다 — 백엔드(#1550)와 프런트(#1639).

시험이 오늘 날짜·지금 시각을 직접 부르면 그 시험은 날짜 폭탄이 된다 — 짠 날에는 초록이다가
어느 날(UTC 자정·KST 23시·고정 시각 + N일)을 넘으면 빨개지고, 고칠 때마다 한 시험씩이라 다음
것이 또 나온다(11-19·11-21·11-25~12-01 의 PR 검사 빨강, #1549). 시험은 시각을 시험 시계
fixture `clock`(`backend/conftest.py`)에서 얻는다 — 그 fixture 가 앱의 시계 주입점
`core.clock.Clock`(`ClockOverride` 행, ADR-0003)을 같은 시각으로 맞춘다.

이 저장소에는 파이썬 린터(ruff)가 없다. `check_test_waits.py` 와 같은 방식으로 파이썬 하나가
시험 파일을 훑는다 — 다만 이쪽은 AST 로 본다(import 별칭을 따라가야 `now()`·`dt.datetime.now()`
를 잡는다). 커밋 훅과 PR CI(`scripts/ci/sub-checks-inside.sh` static)가 부른다.

훑는 곳: `backend/` 아래 시험 경로 — `tests/` 디렉터리 안, `test_*.py`, `conftest.py`. 앱 코드는
보지 않는다(앱의 시각은 `core.clock.Clock` 규칙, ADR-0003 이 따로 다룬다).

막는 것(호출만 — `default=timezone.now` 처럼 함수를 넘기는 것은 아니다)
- `datetime.now`·`datetime.utcnow`·`datetime.today`·`date.today`
- `django.utils.timezone.now`, 인자 없는 `timezone.localtime()`·`timezone.localdate()`
- `time.time`

바꿀 수 없는 것(실제 시각과 비교하는 외부 라이브러리 — JWT `exp`·서명 만료 등)은 그 줄 끝에
`# noqa: TID251 - <까닭>` 을 남긴다(ruff banned-api 의 코드를 빌렸다). 까닭이 비어 있으면 실패한다.

프런트(#1639)
- 훑는 곳: `*.test.ts(x)`·`*.spec.ts(x)` 와 `e2e/`·`test/` 아래 지원 파일. 앱 코드는 보지 않는다.
- 막는 것: 인자 없는 `new Date()`(`new Date` 포함)·`Date()`·`Date.now()`.
- 막지 않는 것: 템플릿의 `${Date.now()}`(겹치지 않는 이름의 접미사).
- 고정으로 치는 것: `vi.useFakeTimers`·`vi.setSystemTime`·`page.clock.*`(`context.clock.*`).
- 판정 단위는 **파일**이다 — AST 파서 없이 시험 블록의 경계(`beforeEach`·fixture 가 어느 시험에 닿는지)를
  믿을 만하게 가를 수 없다. 파일 안에 고정 호출이 하나라도 있으면 그 파일은 통과한다.
- 고정 없이 실제 시각을 쓰는 파일은 `FRONTEND_ALLOWED` 에 (건수, 까닭)으로 적는다. 건수가 늘면 실패하고,
  줄었는데 표를 안 고쳐도 실패한다(표는 줄기만 한다).
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_test_waits  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"

BANNED = {
    "datetime.datetime.now": "datetime.now()",
    "datetime.datetime.utcnow": "datetime.utcnow()",
    "datetime.datetime.today": "datetime.today()",
    "datetime.date.today": "date.today()",
    "django.utils.timezone.now": "timezone.now()",
    "time.time": "time.time()",
}
# 인자가 없을 때만 「지금」이다 — `timezone.localtime(x)` 는 주어진 시각을 바꿀 뿐이다.
BANNED_WITHOUT_ARGS = {
    "django.utils.timezone.localtime": "timezone.localtime()",
    "django.utils.timezone.localdate": "timezone.localdate()",
}

NOQA_RE = re.compile(r"#\s*noqa:\s*TID251\b(.*)$")
SKIP_DIRS = {".venv", "__pycache__", "node_modules", ".pytest_cache", "test-results"}


def is_test_path(rel: str) -> bool:
    """backend 기준 상대 경로가 시험 경로인가."""
    parts = rel.split("/")
    name = parts[-1]
    return "tests" in parts[:-1] or name.startswith("test_") or name == "conftest.py"


def test_files() -> list[Path]:
    """git 없이 훑는다 — CI 이미지에는 .git 이 없다."""
    keep: list[Path] = []
    stack = [BACKEND]
    while stack:
        directory = stack.pop()
        for entry in directory.iterdir():
            if entry.is_dir():
                if entry.name not in SKIP_DIRS and not entry.name.startswith("."):
                    stack.append(entry)
                continue
            if entry.suffix == ".py" and is_test_path(entry.relative_to(BACKEND).as_posix()):
                keep.append(entry)
    return sorted(keep)


def import_aliases(tree: ast.AST) -> dict[str, str]:
    """이 모듈 안의 이름 → 완전한 이름. 함수 안의 import 도 모은다(이름이 겹치는 일은 드물다)."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    aliases[a.asname] = a.name
                else:
                    head = a.name.split(".")[0]
                    aliases[head] = head
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                aliases[a.asname or a.name] = f"{node.module}.{a.name}"
    return aliases


def qualified(node: ast.expr, aliases: dict[str, str]) -> str | None:
    if isinstance(node, ast.Name):
        return aliases.get(node.id)
    if isinstance(node, ast.Attribute):
        base = qualified(node.value, aliases)
        return f"{base}.{node.attr}" if base else None
    return None


def banned_call(node: ast.Call, aliases: dict[str, str]) -> str | None:
    name = qualified(node.func, aliases)
    if name in BANNED:
        return BANNED[name]
    if name in BANNED_WITHOUT_ARGS and not node.args and not node.keywords:
        return BANNED_WITHOUT_ARGS[name]
    return None


def check_text(path: str, text: str) -> list[str]:
    try:
        tree = ast.parse(text, filename=path)
    except SyntaxError as e:
        return [f"{path}:{e.lineno}: 파이썬으로 읽히지 않는다 — {e.msg}"]
    aliases = import_aliases(tree)
    lines = text.splitlines()
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        what = banned_call(node, aliases)
        if what is None:
            continue
        # 여러 줄에 걸친 호출이면 그 호출이 차지한 줄 어디에든 표시가 있으면 된다
        marks = [
            NOQA_RE.search(lines[i - 1])
            for i in range(node.lineno, (node.end_lineno or node.lineno) + 1)
            if i - 1 < len(lines)
        ]
        mark = next((m for m in marks if m), None)
        if mark is None:
            problems.append(f"{path}:{node.lineno}: {what} — 시험 시계 fixture `clock` 에서 시각을 얻는다")
        elif not mark.group(1).strip(" -—:"):
            problems.append(f"{path}:{node.lineno}: `# noqa: TID251` 에 까닭이 없다 — 왜 실제 시각이어야 하는지 적는다")
    return sorted(problems, key=lambda p: int(p.split(":")[1]))


# --- 프런트(#1639) ---

FRONTEND_NOW_RE = re.compile(
    r"\bnew\s+Date\b(?!\s*\(\s*[^\s)])(?!\s*[.\w])|(?<![\w.])Date\s*\.\s*now\s*\(|(?<![\w.])(?<!new )Date\s*\(\s*\)"
)
FRONTEND_FIXED_RE = re.compile(r"\bvi\s*\.\s*(?:useFakeTimers|setSystemTime)\s*\(|\b(?:page|context)\s*\.\s*clock\s*\.\s*\w+\s*\(")

# 경로 → (현재 시각 호출 수, 까닭). 늘리지 않는다 — 새 시험은 시각을 고정한다. 줄이기는 후속 이슈.
_RELATIVE = "지금 기준 상대 마감(앱이 보는 시각도 실제 시각) — 후속 이슈에서 고정"
_MOCK_VALUE = "흉내 응답의 created_at 값 — 단언이 날짜에 기대지 않는다"
_TOKEN_EXP = "토큰 exp 를 지금 기준으로 만든다 — 검증 쪽도 실제 시각을 본다"
_DEADLINE = "공모전·문제 마감을 지금+N 으로 만든다 — 서버가 실제 시각과 견주므로 고정 날짜면 날짜 폭탄이 된다"
FRONTEND_ALLOWED: dict[str, tuple[int, str]] = {
    "classroom/lib/auth/cookies.test.ts": (1, _TOKEN_EXP),
    "classroom/lib/auth/session-endpoint.test.ts": (1, _TOKEN_EXP),
    "classroom/test/my-problems/my-problems.test.tsx": (3, _RELATIVE),
    "classroom/test/submit/submit-screen.test.tsx": (3, _RELATIVE),
    "frontend/e2e/accounts/profile-save-focus.spec.ts": (1, "겹치지 않는 이름의 접미사 — 날짜로 쓰지 않는다"),
    "frontend/e2e/classroom/participant-archived-list.spec.ts": (1, _DEADLINE),
    "frontend/e2e/classroom/participant-problem-list.spec.ts": (2, _DEADLINE),
    "frontend/e2e/contests/certificates.spec.ts": (1, "UTC 오늘과 서버의 상한 중 이른 날을 시상일로 보낸다 — 언제나 상한 이하다"),
    "frontend/e2e/contests/contest-images.spec.ts": (1, _DEADLINE),
    "frontend/e2e/frontend/notifications-mark-all-read.spec.ts": (1, _MOCK_VALUE),
    "frontend/e2e/global-setup.ts": (2, "예열에 걸린 시간 로그 — 시험 결과에 닿지 않는다"),
    "frontend/e2e/lib/contests-api.ts": (1, _DEADLINE),
    "frontend/e2e/operator/payouts/payouts.spec.ts": (2, _MOCK_VALUE),
    "frontend/e2e/payments/payment.spec.ts": (1, _DEADLINE),
    "frontend/e2e/payouts/payout.spec.ts": (1, _MOCK_VALUE),
    "frontend/e2e/storage/upload.spec.ts": (1, _DEADLINE),
    "frontend/e2e/submissions/submit.spec.ts": (3, _DEADLINE),
    "frontend/lib/auth/cookies.test.ts": (1, _TOKEN_EXP),
}

# `${Date.now()}`(`.toString(36)` 포함)만 든 템플릿 자리는 겹치지 않는 이름의 접미사다 — 날짜로 읽히지 않는다.
UNIQUE_SUFFIX_RE = re.compile(r"\$\{\s*Date\.now\(\)(?:\.toString\(\d*\))?\s*\}")

JS_TOKEN_RE = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'"""
    r"""|(?<=[(,=:\[!&|?{};])[ \t]*/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/"""
    r"""|`(?:\\.|[^`\\])*`""",
    re.S,
)
INTERPOLATION_RE = re.compile(r"\$\{((?:[^{}]|\{[^{}]*\})*)\}")


def js_code(text: str) -> str:
    """주석·문자열·정규식 내용을 지우고 줄 번호는 지킨다. 템플릿의 `${…}` 안은 코드라서 남긴다."""

    def blank(m: re.Match[str]) -> str:
        token = m.group(0)
        kept = ""
        if token.startswith("`"):
            kept = " ".join(js_code(code) for code in INTERPOLATION_RE.findall(token))
        return f' "" {kept}' + "\n" * (token.count("\n") - kept.count("\n"))

    return JS_TOKEN_RE.sub(blank, UNIQUE_SUFFIX_RE.sub("", text))


def frontend_calls(text: str) -> list[int]:
    """시각을 고정하지 않은 파일의 현재 시각 호출 줄 번호. 고정하는 파일이면 빈 목록."""
    code = js_code(text)
    if FRONTEND_FIXED_RE.search(code):
        return []
    return [code.count("\n", 0, m.start()) + 1 for m in FRONTEND_NOW_RE.finditer(code)]


def check_frontend_text(path: str, text: str, allowed: dict[str, tuple[int, str]]) -> list[str]:
    lines = frontend_calls(text)
    count, reason = allowed.get(path, (0, ""))
    if path in allowed and not reason.strip():
        return [f"{path}: 허용 목록에 까닭이 없다"]
    if len(lines) > count:
        where = ", ".join(map(str, lines))
        return [
            f"{path}:{lines[0]}: 시각을 고정하지 않고 현재 시각을 쓴다(줄 {where}; 허용 {count}건) — "
            "vi.setSystemTime·page.clock 으로 고정한다"
        ]
    if len(lines) < count:
        return [f"{path}: 허용 {count}건인데 {len(lines)}건이다 — FRONTEND_ALLOWED 를 줄인다"]
    return []


def frontend_test_files() -> list[str]:
    """고정 대기 검사의 파일 목록에 `test/` 지원 파일을 더한다."""
    support = [
        p.relative_to(ROOT).as_posix()
        for app in ("frontend", "operator", "classroom", "packages")
        for p in (ROOT / app).glob("**/*.ts*")
        if "node_modules" not in p.parts and ".next" not in p.parts and "test" in p.relative_to(ROOT).parts[:-1]
    ]
    return sorted(set(check_test_waits.test_files()) | set(support))


def check_frontend() -> tuple[list[str], int]:
    files = frontend_test_files()
    problems: list[str] = []
    for path in files:
        problems += check_frontend_text(path, (ROOT / path).read_text(encoding="utf-8"), FRONTEND_ALLOWED)
    problems += [f"{path}: 허용 목록에 있는데 시험 파일이 없다 — 항목을 지운다" for path in FRONTEND_ALLOWED if path not in files]
    return problems, len(files)


def main() -> int:
    problems: list[str] = []
    files = test_files()
    for f in files:
        problems += check_text(f.relative_to(ROOT).as_posix(), f.read_text(encoding="utf-8"))
    front_problems, front_count = check_frontend()
    if problems:
        print("시험의 현재 시각 검사 실패 (#1550) — 시험 시계 fixture `clock`(backend/conftest.py)으로 옮기거나,")
        print("정말 실제 시각이어야 하면 그 줄 끝에 `# noqa: TID251 - <까닭>` 을 남긴다:")
        for p in problems:
            print("  " + p)
        print(f"{len(problems)}건")
    if front_problems:
        print("프런트 시험의 현재 시각 검사 실패 (#1639) — 시각을 고정하거나, 결과에 영향이 없으면")
        print("scripts/check_test_clock.py 의 FRONTEND_ALLOWED 에 까닭과 함께 적는다:")
        for p in front_problems:
            print("  " + p)
    if problems or front_problems:
        return 1
    print(f"시험의 현재 시각 검사 통과 (백엔드 {len(files)}개 · 프런트 {front_count}개 시험 파일)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
