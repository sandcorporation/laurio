#!/usr/bin/env python3
"""시험 산출물(pytest junit XML·Playwright JSON)의 느린 시험을 마크다운으로 — 잡 요약(`$GITHUB_STEP_SUMMARY`)용.

    python3 scripts/ci/test_summary.py <파일>…

없는 파일·읽지 못한 파일은 건너뛴다. 보여 주기만 하고 잡을 실패시키지 않는다.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TOP = 10


def junit_rows(path: Path) -> list[tuple[float, str, bool]]:
    rows = []
    for case in ET.parse(path).getroot().iter("testcase"):
        failed = case.find("failure") is not None or case.find("error") is not None
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        rows.append((float(case.get("time") or 0), name, failed))
    return rows


def playwright_rows(path: Path) -> list[tuple[float, str, bool]]:
    rows = []

    def walk(suite: dict) -> None:
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                seconds = sum(r.get("duration", 0) for r in test.get("results", [])) / 1000
                name = f"{spec.get('file', '')} › {spec.get('title', '')}"
                rows.append((seconds, name, test.get("status") == "unexpected"))
        for child in suite.get("suites", []):
            walk(child)

    for suite in json.loads(path.read_text(encoding="utf-8")).get("suites", []):
        walk(suite)
    return rows


def render(rows: list[tuple[float, str, bool]]) -> str:
    def cell(name: str) -> str:
        return name.replace("|", "\\|").replace("\n", " ")

    failed = [name for _, name, bad in rows if bad]
    lines = [f"### 시험 {len(rows)}건 · 합 {sum(r[0] for r in rows):.1f}초 · 실패 {len(failed)}건", ""]
    if failed:
        lines += [f"- 실패: {cell(name)}" for name in failed[:TOP]] + [""]
    lines += [f"| 느린 시험 상위 {TOP} | 초 |", "|---|---|"]
    lines += [f"| {cell(name)} | {seconds:.2f} |" for seconds, name, _ in sorted(rows, reverse=True)[:TOP]]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    rows = []
    for arg in argv:
        path = Path(arg)
        try:
            rows += junit_rows(path) if path.suffix == ".xml" else playwright_rows(path)
        except (OSError, ValueError, ET.ParseError) as error:
            print(f"건너뜀 {arg}: {error}", file=sys.stderr)
    if rows:
        print(render(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
