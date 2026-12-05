"""e2e 를 무엇을 돌지 — 바뀐 파일 → 앱 폴더 → 프로젝트(#1089, spec #1079). 시험을 쪼개 나누지 않는다 — 앱(프로젝트)마다 잡 하나다. 단 강의실만 조각이다(쪼개기 예외, 아래).

    python3 scripts/ci/e2e_plan.py --base <기준 커밋>   # PR: 바뀐 앱의 시험만
    python3 scripts/ci/e2e_plan.py --all                # 매시 main(e2e.yml): 전부 — main 뒤따른 검사는 e2e 를 돌지 않는다(#1111)

시험 파일은 `frontend/e2e/<앱>/`(공개), `frontend/e2e/operator/<앱>/`(운영자), `frontend/e2e/classroom/`(강의실, 앱 `classroom`)에
둔다. 폴더 이름이 앱 표시다 — `backend/app_deps.toml` 의 앱 이름이거나 `frontend`(백엔드 앱이 없는 화면·BFF 시험).
`backend/**/tests/**` 는 e2e 를 고르지 않는다(#1110). 바뀐 백엔드 앱 → `scripts/app_deps.py` 의 `affected` 가 고른 앱들의 폴더. 앞단(frontend/·operator/·classroom/)이 바뀌면 그
앱의 시험 전부, 시험 폴더만 바뀌면 그 폴더만, 그 밖(공유 시험 도우미·설정·워크플로·packages·루트)은 전부.

출력(줄마다 `KEY=값`): `E2E=0|1`, 그리고 프로젝트마다(`PUBLIC`·`OPERATOR`·`CLASSROOM`) `<프로젝트>=0|1`(그 프로젝트 잡을 도는가)과
`<프로젝트>_PATHS=<frontend 기준 시험 파일, 빈칸으로>`(그 프로젝트의 고른 폴더의 시험 파일 전부 — `--all` 이면 비운다 = 프로젝트 전부).
같은 시험 묶음을 잡 여러 개로 나누지 않는다 — 나누는 것은 앱(프로젝트)뿐이다. 서로 다른 앱의 시험이다.

**예외 하나**: 강의실(`classroom`)은 한 잡(~410초)이 당시 한도(4분)를 넘어 조각으로 맞췄다(docs/ops/ci-speed.md, #1584 가 줄이면 걷는다) —
`CLASSROOM_SHARDS=[{"shard","paths"}…]`(JSON, 잡 matrix 의 항목). 조각은 시험 파일을 기록된 시간으로 나눈 것이고(`e2e_classroom_shards.py`),
조각마다 Playwright 일꾼은 하나다.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import e2e_classroom_shards as shards  # noqa: E402
from app_deps import affected, load_table  # noqa: E402
from paths import kind  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "frontend" / "e2e"
PSEUDO_APP = "frontend"  # 백엔드 앱이 없는 시험 — 앞단이 바뀔 때만 돈다
PROJECTS = ("public", "operator", "classroom")
TEST_CALL = re.compile(r"^\s*test(?:\.[a-z]+)*\(", re.MULTILINE)



def folders() -> dict[str, dict[str, dict[str, int]]]:
    """project → {앱: {시험 파일(frontend 기준): 시험 수}}. 시험 파일이 있는 폴더만."""

    out: dict[str, dict[str, dict[str, int]]] = {"public": {}, "operator": {}, "classroom": {}}
    for spec in sorted(E2E.rglob("*.spec.ts")):
        rel = spec.relative_to(E2E).parts
        count = len(TEST_CALL.findall(spec.read_text(encoding="utf-8")))
        project, app = ("classroom", "classroom") if rel[0] == "classroom" else ("operator", rel[1]) if rel[0] == "operator" else ("public", rel[0])
        out[project].setdefault(app, {})[spec.relative_to(ROOT / "frontend").as_posix()] = count
    return out


def select(changed: list[str], table: dict, present: dict[str, dict[str, dict[str, int]]]) -> dict[str, set[str]]:
    """바뀐 파일 → project → 돌 앱 폴더 집합."""

    everything = {p: set(apps) for p, apps in present.items()}
    picked: dict[str, set[str]] = {p: set() for p in present}
    backend: list[str] = []
    for f in changed:
        if kind(f) == "docs":
            continue
        if kind(f) == "backend":
            if "tests" not in f.split("/")[1:-1]:  # 백엔드 시험 파일은 화면 시험이 기대지 않는다 — 건너뛴다
                backend.append(f)
        elif f.startswith("frontend/e2e/classroom/") and not f.startswith("frontend/e2e/classroom/lib/"):
            picked["classroom"].add("classroom")
        elif f.startswith("frontend/e2e/operator/"):
            rest = f.split("/")[3:]
            if len(rest) > 1 and rest[0] in present["operator"]:
                picked["operator"].add(rest[0])
            else:
                return everything
        elif f.startswith("frontend/e2e/") and f.count("/") >= 3 and f.split("/")[2] in present["public"]:
            picked["public"].add(f.split("/")[2])
        elif f.startswith("frontend/") and not f.startswith("frontend/e2e/"):
            picked["public"] |= everything["public"]
        elif f.startswith("operator/"):
            picked["operator"] |= everything["operator"]
        elif f.startswith("classroom/"):
            picked["classroom"] |= everything["classroom"]
        else:  # 공유 시험 도우미·설정·워크플로·packages·루트
            return everything
    if backend:
        apps = affected(backend, table)
        if apps is None:
            return everything
        for project, names in present.items():
            picked[project] |= {a for a in names if a in apps}
    return picked


def plan(changed: list[str] | None) -> dict[str, list[str] | None]:
    """프로젝트 → 돌 시험 파일(frontend 기준). `None` 이면 그 프로젝트 전부, 키가 없으면 안 돈다."""

    present = folders()
    if changed is None:
        return {p: None for p in PROJECTS if present[p]}
    chosen = select(changed, load_table(), present)
    out: dict[str, list[str] | None] = {}
    for p in PROJECTS:
        files = sorted(f for a in chosen[p] for f in present[p][a])
        if files:
            out[p] = files
    return out


def classroom_matrix(files: list[str] | None) -> list[dict[str, str]]:
    """강의실 잡의 조각 — files 가 None 이면 강의실 전부. 돌지 않으면 쪼개지 않는 한 항목(빈 경로)."""

    every = sorted(f for files_ in folders()["classroom"].values() for f in files_)
    return shards.matrix(every if files is None else files, shards.read_record())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="기준 커밋 — 이 뒤로 바뀐 파일만 본다")
    parser.add_argument("--all", action="store_true", help="전부(매시 main, e2e.yml)")
    args = parser.parse_args()
    if args.all or not args.base:
        chosen = plan(None)
    else:
        diff = subprocess.run(["git", "diff", "--name-only", args.base, "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True)
        chosen = plan(diff.stdout.split())
    print(f"E2E={1 if chosen else 0}")
    for p in PROJECTS:
        files = chosen.get(p)
        print(f"{p.upper()}={1 if p in chosen else 0}")
        print(f"{p.upper()}_PATHS={'' if files is None else ' '.join(files)}")
        if p == "classroom":
            print(f"CLASSROOM_SHARDS={json.dumps(classroom_matrix(files) if p in chosen else [{'shard': '1', 'paths': ''}], separators=(',', ':'), ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
