#!/usr/bin/env python3
"""백엔드 시험이 현재 시각을 직접 부르지 못하게 막는다(#1550).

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
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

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


def main() -> int:
    problems: list[str] = []
    files = test_files()
    for f in files:
        problems += check_text(f.relative_to(ROOT).as_posix(), f.read_text(encoding="utf-8"))
    if problems:
        print("시험의 현재 시각 검사 실패 (#1550) — 시험 시계 fixture `clock`(backend/conftest.py)으로 옮기거나,")
        print("정말 실제 시각이어야 하면 그 줄 끝에 `# noqa: TID251 - <까닭>` 을 남긴다:")
        for p in problems:
            print("  " + p)
        print(f"{len(problems)}건")
        return 1
    print(f"시험의 현재 시각 검사 통과 ({len(files)}개 시험 파일)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
