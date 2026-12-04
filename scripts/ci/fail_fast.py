"""「처음 실패한 잡 · 취소된 잡」 요약(#1139) — pr-check.yml 의 「결과」가 부른다.

    python3 scripts/ci/fail_fast.py summary --skip 결과 --skip "결과(초안)"

실행을 멈추는 일은 잡마다 뒤따르는 `cancel-<잡>` 이 한다(`gh run cancel`, #1638) — 취소된 잡들에 처음 실패가 묻히지 않게
이 스크립트가 이름을 앞에 적는다. 판정하지 않는다 — 판정은 「결과」가 needs 로만 한다.
토큰은 `GITHUB_TOKEN`(`actions: read`). 조회가 실패하면 경고로 끝낸다.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Iterable, Sequence
from typing import TypedDict

#: 「처음 실패」로 세는 결론 — cancelled 는 실패의 결과(취소)라 세지 않는다
FAILED = ("failure", "timed_out")

class Job(TypedDict):
    name: str
    status: str  # queued · in_progress · completed …
    conclusion: str | None  # success · failure · cancelled · skipped · timed_out …
    completed_at: str | None


def call_prefix(jobs: Iterable[Job], skip: Sequence[str]) -> str:
    """workflow_call 로 불렸으면(after-push.yml, #1325) 잡 이름이 「<부른 잡> / <이름>」이다 — skip 이름에 붙은 그 머리.

    머리가 있으면 그 머리의 잡만 본다: 부른 쪽의 잡(뒤따른 알림 등)은 이 실행이 끝나야 도므로 기다리면 끝나지 않는다.
    """
    for j in jobs:
        for s in skip:
            if j["name"].endswith(" / " + s):
                return j["name"][: -len(s)]
    return ""


def watched(jobs: Iterable[Job], skip: Sequence[str]) -> list[Job]:
    """요약이 보는 잡 — skip 과 첫 실패 취소 잡(「취소: <잡>」, pr-check.yml)을 뺀다."""
    jobs = list(jobs)
    prefix = call_prefix(jobs, skip)
    return [j for j in jobs if j["name"].startswith(prefix)
            and (name := j["name"][len(prefix):]) not in skip and not name.startswith("취소: ")]


def first_failure(jobs: Iterable[Job], skip: Sequence[str]) -> Job | None:
    failed = [j for j in watched(jobs, skip) if j["conclusion"] in FAILED]
    return min(failed, key=lambda j: j["completed_at"] or "~") if failed else None


def summary(jobs: Sequence[Job], skip: Sequence[str]) -> list[str]:
    """첫 줄이 처음 실패한 잡이다 — 취소된 잡들에 묻히지 않게."""

    first = first_failure(jobs, skip)
    if first is None:
        return []
    lines = [f"처음 실패: {first['name']} ({first['conclusion']}, {first['completed_at'] or '?'})"]
    others = sorted(j["name"] for j in watched(jobs, skip) if j["conclusion"] in FAILED and j is not first)
    if others:
        lines.append(f"그 밖의 실패: {', '.join(others)}")
    cancelled = sorted(j["name"] for j in watched(jobs, skip) if j["conclusion"] == "cancelled")
    if cancelled:
        lines.append(f"취소된 잡 {len(cancelled)}개(처음 실패로 멈춤): {', '.join(cancelled)}")
    return lines


class GitHub:
    def __init__(self, env: dict[str, str]) -> None:
        api = env.get("GITHUB_API_URL", "https://api.github.com")
        self.run = f"{api}/repos/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
        self.token = env["GITHUB_TOKEN"]

    def _request(self, url: str) -> bytes:
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.read()

    def jobs(self) -> list[Job]:
        body = self._request(f"{self.run}/jobs?filter=latest&per_page=100")
        data: dict[str, list[dict[str, object]]] = json.loads(body)  # 응답 JSON — 쓰는 열만 아래에서 고른다
        return [
            Job(name=str(j["name"]), status=str(j["status"]),
                conclusion=None if j.get("conclusion") is None else str(j["conclusion"]),
                completed_at=None if j.get("completed_at") is None else str(j["completed_at"]))
            for j in data["jobs"]
        ]


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("summary",))
    parser.add_argument("--skip", action="append", default=[], help="보지 않을 잡 이름(「결과」)")
    args = parser.parse_args(argv)
    api = GitHub(dict(os.environ))
    try:
        lines = summary(api.jobs(), args.skip)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"::warning::잡 목록을 못 읽었다: {exc}")
        return 0
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
