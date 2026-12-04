#!/usr/bin/env python3
"""`scripts/ci/test_summary.py` — junit·Playwright 산출물에서 실패와 느린 시험을 뽑는다."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))
import test_summary  # noqa: E402


class TestSummaryTest(unittest.TestCase):
    def test_junit_and_playwright_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp, "a.xml")
            xml.write_text(
                '<testsuites><testsuite><testcase classname="m" name="slow" time="2.5"/>'
                '<testcase classname="m" name="bad" time="0.1"><failure/></testcase></testsuite></testsuites>',
                encoding="utf-8",
            )
            report = Path(tmp, "b.json")
            spec = {"file": "x.spec.ts", "title": "화면", "tests": [{"status": "expected", "results": [{"duration": 1500}]}]}
            report.write_text(json.dumps({"suites": [{"suites": [{"specs": [spec]}]}]}), encoding="utf-8")
            rows = test_summary.junit_rows(xml) + test_summary.playwright_rows(report)
        text = test_summary.render(rows)
        self.assertIn("시험 3건 · 합 4.1초 · 실패 1건", text)
        self.assertIn("- 실패: m::bad", text)
        self.assertLess(text.index("| m::slow |"), text.index("| x.spec.ts › 화면 |"))

    def test_missing_file_does_not_fail(self) -> None:
        self.assertEqual(test_summary.main(["/nonexistent.xml"]), 0)


if __name__ == "__main__":
    unittest.main()
