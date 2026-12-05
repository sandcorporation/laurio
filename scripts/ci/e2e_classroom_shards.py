#!/usr/bin/env python3
"""강의실 e2e 의 조각 — 시험 파일을 기록된 시간으로 고르게 나눈다(쪼개기 예외, docs/ops/ci-speed.md).

    e2e_classroom_shards.py update PLAYWRIGHT.json...   Playwright JSON 리포트(산출물 `e2e-timings-classroom-*`)로 기록을 다시 쓴다

PR 검사의 강의실 e2e 는 한 잡(~410초)이 당시 한도(4분)를 넘어 조각으로 돈다. 조각은 파일 단위다(Playwright `--shard` 는 시험 수로 연속 구간을 잘라
무거운 `realtime-*` 가 한 조각에 몰린다). 시간이 긴 파일부터 지금까지 가장 가벼운 조각에 넣는다(같으면 앞 조각) — 같은 파일·기록이면
어디서나 같은 조각이 나온다. 기록에 없는 파일(새 시험)은 기록된 파일의 평균으로 센다. 조각 하나는 Playwright 일꾼 하나다.
기록은 `scripts/ci/e2e-classroom-durations.json`(frontend 기준 파일 → 초). 사람이 올리고 커밋한다 — 한 잡이 10분 안에 두 run 연속 들면 이 조각을 걷는다.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

RECORD = Path(__file__).resolve().parent / "e2e-classroom-durations.json"
#: 조각 하나가 맡을 시험 시간(기록 기준, 초). 기록 합 ~249초 → 4조각이면 ~62초. 조각 하나의 시험 밖 준비(이미지 받기 ~18·pnpm·스택 기동·두 패스 시작·체크아웃)가
#: ~85초라 당시 기준 3분(180초) 안에 들려면 시험 몫이 ~90초 이하여야 한다 — 3조각(~99초)은 넘는다(실측 조각 4/4: 시험 93초 → 184초).
SHARD_SECONDS = 80.0
MAX_SHARDS = 4


def read_record(path: Path = RECORD) -> dict[str, float]:
    if not path.exists():
        return {}
    data: dict[str, float] = json.loads(path.read_text())
    return data


def costs(files: Iterable[str], record: Mapping[str, float]) -> dict[str, float]:
    files = sorted(set(files))
    known = [record[f] for f in files if f in record]
    default = sum(known) / len(known) if known else 1.0
    return {f: record.get(f, default) for f in files}


def shard_count(cost: Mapping[str, float]) -> int:
    return max(1, min(MAX_SHARDS, len(cost), math.ceil(sum(cost.values()) / SHARD_SECONDS)))


def shards(files: Iterable[str], record: Mapping[str, float]) -> list[list[str]]:
    """시험 파일 → 조각 목록(비지 않은 것만, 파일은 이름순). 하나도 없으면 빈 목록."""

    cost = costs(files, record)
    if not cost:
        return []
    total = shard_count(cost)
    loads = [0.0] * total
    out: list[list[str]] = [[] for _ in range(total)]
    for f in sorted(cost, key=lambda f: (-cost[f], f)):
        i = min(range(total), key=lambda k: (loads[k], k))
        loads[i] += cost[f]
        out[i].append(f)
    return [sorted(s) for s in out if s]


def matrix(files: Iterable[str], record: Mapping[str, float]) -> list[dict[str, str]]:
    """잡 matrix 의 항목 — `shard` 는 번호, `paths` 는 그 조각의 시험 파일(frontend 기준, 빈칸으로)."""

    return [{"shard": str(i), "paths": " ".join(s)} for i, s in enumerate(shards(files, record), 1)]


def durations_from_reports(paths: Iterable[Path]) -> dict[str, float]:
    totals: dict[str, float] = {}

    def walk(suite: Mapping[str, object]) -> None:
        for spec in suite.get("specs", []):  # type: ignore[attr-defined]
            for test in spec["tests"]:
                for result in test["results"]:
                    totals[spec["file"]] = totals.get(spec["file"], 0.0) + result["duration"] / 1000
        for child in suite.get("suites", []):  # type: ignore[attr-defined]
            walk(child)

    for path in paths:
        for suite in json.loads(path.read_text())["suites"]:
            walk(suite)
    return {f: round(t, 1) for f, t in sorted(totals.items())}


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[0] == "update":
        record = durations_from_reports(Path(p) for p in argv[1:])
        if not record:
            print("리포트에서 시험 시간을 하나도 못 읽었다", file=sys.stderr)
            return 1
        RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=0, sort_keys=True) + "\n")
        print(f"{len(record)}개 파일, 합 {sum(record.values()):.0f}초 → {RECORD.name}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
