"""scripts/ci/fail_fast.py — 「처음 실패한 잡」 요약(#1139).

    python3 scripts/test_fail_fast.py
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))

from fail_fast import Job, summary  # noqa: E402

SKIP = ("결과", "결과(초안)")


def job(name: str, status: str = "completed", conclusion: str | None = "success", at: str | None = "2026-11-21T00:00:10Z") -> Job:
    return Job(name=name, status=status, conclusion=conclusion if status == "completed" else None, completed_at=at)


class Summary(unittest.TestCase):
    def test_first_line_is_the_earliest_failure_not_the_cancelled(self) -> None:
        jobs = [
            job("checks pytest-1", conclusion="cancelled", at="2026-11-21T00:00:05Z"),
            job("e2e web-2", conclusion="failure", at="2026-11-21T00:03:00Z"),
            job("agent-grader", conclusion="failure", at="2026-11-21T00:01:00Z"),
            job("celery", conclusion="cancelled", at="2026-11-21T00:01:20Z"),
            job("결과", conclusion="failure", at="2026-11-21T00:03:30Z"),
        ]
        lines = summary(jobs, SKIP)
        self.assertEqual(lines[0], "처음 실패: agent-grader (failure, 2026-11-21T00:01:00Z)")
        self.assertEqual(lines[1], "그 밖의 실패: e2e web-2")
        self.assertEqual(lines[2], "취소된 잡 2개(처음 실패로 멈춤): celery, checks pytest-1")

    def test_nothing_when_no_job_failed(self) -> None:
        self.assertEqual(summary([job("plan"), job("celery", conclusion="cancelled")], SKIP), [])


class CancelJobs(unittest.TestCase):
    def test_cancel_jobs_are_not_listed(self) -> None:
        """첫 실패 취소 잡(「취소: <잡>」, #1638)은 같이 닫혀 cancelled 가 된다 — 취소된 시험 잡 목록에 섞지 않는다."""
        jobs = [job("check / plan"), job("check / static", conclusion="failure"), job("check / web", conclusion="cancelled"),
                job("check / 취소: web", conclusion="cancelled"), job("check / 결과", conclusion="failure")]
        self.assertEqual(summary(jobs, SKIP)[1:], ["취소된 잡 1개(처음 실패로 멈춤): check / web"])


class CalledWorkflow(unittest.TestCase):
    def test_summary_reads_only_its_own_jobs(self) -> None:
        """after-push.yml 이 workflow_call 로 부르면(#1325) 잡 이름에 「check / 」 머리가 붙는다 — 「결과」는 머리를 떼고
        거르고, 부른 쪽의 잡(먼저 끝난 alert 의 실패)은 보지 않는다."""
        jobs = [job("alert", conclusion="failure"), job("check / plan"), job("check / 결과", conclusion="failure")]
        self.assertEqual(summary(jobs, SKIP), [])
        jobs.append(job("check / static", conclusion="failure"))
        self.assertEqual(summary(jobs, SKIP)[0], "처음 실패: check / static (failure, 2026-11-21T00:00:10Z)")


if __name__ == "__main__":
    unittest.main()
