#!/usr/bin/env python3
"""`check_test_clock.py` 가 시험의 현재 시각 직접 호출을 막고 정당한 것은 통과시키는지 고정한다(#1550).

`python3 scripts/test_check_test_clock.py` 하나로 돈다.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_test_clock as ctc  # noqa: E402

TEST = "backend/x/tests/test_x.py"


def found(source: str, path: str = TEST) -> list[str]:
    return ctc.check_text(path, source)


class CheckTestClock(unittest.TestCase):
    def test_blocks_direct_now_calls_through_any_import(self) -> None:
        for source in [
            "from django.utils import timezone\ntimezone.now()\n",
            "from django.utils.timezone import now\nnow()\n",
            "from django.utils import timezone as dj\ndj.now()\n",
            "import django.utils.timezone\ndjango.utils.timezone.now()\n",
            "from datetime import datetime\ndatetime.now()\n",
            "from datetime import datetime, UTC\ndatetime.now(UTC)\n",
            "from datetime import datetime\ndatetime.utcnow()\n",
            "from datetime import datetime\ndatetime.today()\n",
            "import datetime\ndatetime.datetime.now(datetime.UTC)\n",
            "import datetime as dt\ndt.date.today()\n",
            "from datetime import date\ndate.today()\n",
            "import time\ntime.time()\n",
            "from time import time\ntime()\n",
            "from django.utils import timezone\ntimezone.localdate()\n",
            "from django.utils import timezone\ntimezone.localtime()\n",
            "def f():\n    from django.utils import timezone\n    return timezone.now()\n",
        ]:
            self.assertEqual(len(found(source)), 1, source)

    def test_allows_what_is_not_reading_the_clock(self) -> None:
        for source in [
            "from datetime import timezone\nx = timezone.utc\n",
            "from django.utils import timezone\ntimezone.localdate(value)\n",
            "from django.utils import timezone\ntimezone.localtime(value)\n",
            "from django.utils import timezone\nfield = models.DateTimeField(default=timezone.now)\n",
            "from datetime import datetime\ndatetime(2026, 11, 19)\n",
            "import time\ntime.monotonic()\ntime.perf_counter()\n",
            "from tests import clock\nclock.now()\nclock.today()\n",
            "s = 'timezone.now()'\n# timezone.now()\n",
        ]:
            self.assertEqual(found(source), [], source)

    def test_exception_needs_reason_on_the_call(self) -> None:
        ok = "import time\nx = time.time()  # noqa: TID251 - 기록기가 벽시계로 센다\n"
        empty = "import time\nx = time.time()  # noqa: TID251\n"
        dash_only = "import time\nx = time.time()  # noqa: TID251 -\n"
        multiline = "from django.utils import timezone\nx = timezone.now(\n)  # noqa: TID251 - 까닭\n"
        self.assertEqual(found(ok), [])
        self.assertEqual(len(found(empty)), 1)
        self.assertIn("까닭", found(empty)[0])
        self.assertEqual(len(found(dash_only)), 1)
        self.assertEqual(found(multiline), [])

    def test_only_test_paths_are_checked(self) -> None:
        self.assertTrue(ctc.is_test_path("contests/tests/helpers.py"))
        self.assertTrue(ctc.is_test_path("tests/integration/test_x.py"))
        self.assertTrue(ctc.is_test_path("conftest.py"))
        self.assertTrue(ctc.is_test_path("classroom/conftest.py"))
        self.assertTrue(ctc.is_test_path("payouts/test_x.py"))
        self.assertFalse(ctc.is_test_path("contests/services.py"))
        self.assertFalse(ctc.is_test_path("core/clock.py"))
        self.assertFalse(ctc.is_test_path("tests_support.py"))

    def test_app_code_is_not_scanned(self) -> None:
        scanned = {p.relative_to(ctc.BACKEND).as_posix() for p in ctc.test_files()}
        self.assertIn("conftest.py", scanned)
        self.assertIn("tests/clock.py", scanned)
        self.assertNotIn("core/clock.py", scanned)
        self.assertNotIn("contests/search_opensearch.py", scanned)


FRONT = "classroom/test/x.test.tsx"


def front(source: str, allowed: dict[str, tuple[int, str]] | None = None) -> list[str]:
    return ctc.check_frontend_text(FRONT, source, allowed or {})


class CheckFrontendTestClock(unittest.TestCase):
    def test_unfixed_now_fails(self) -> None:
        for source in [
            "const a = new Date();\n",
            "const a = new Date ( ).toISOString();\n",
            "const a = new Date;\n",
            "const a = Date();\n",
            "const a = Date.now() + 1000;\n",
            "const a = `${new Date().getFullYear()}-01-01`;\n",
            "const a = `${Date.now() + 86400000}`;\n",
            "const re = /'/; const a = Date.now();\n",
            "// vi.useFakeTimers()\nconst a = Date.now();\n",
            'const s = "vi.setSystemTime(x)";\nconst a = Date.now();\n',
        ]:
            self.assertEqual(len(front(source)), 1, source)

    def test_fixed_file_passes(self) -> None:
        for fix in [
            "vi.useFakeTimers();",
            'vi.setSystemTime(new Date("2026-01-01"));',
            "await page.clock.install();",
            'await page.clock.setFixedTime("2026-01-01T00:00:00Z");',
            "await context.clock.install();",
        ]:
            self.assertEqual(front(f"{fix}\nconst a = new Date();\nconst b = Date.now();\n"), [], fix)

    def test_allows_what_is_not_reading_the_clock(self) -> None:
        for source in [
            'new Date("2026-01-01");\nnew Date(ms);\nnew Date(2026, 0, 1);\n',
            'new Intl.DateTimeFormat("ko");\nDate.parse(x);\n',
            "// new Date()\n/* Date.now() */\nconst s = 'Date.now()';\n",
            "const slug = `e2e-${Date.now()}`;\nconst b = `x-${Date.now().toString(36)}`;\n",
            "const f = { now: Date.now };\n",
        ]:
            self.assertEqual(front(source), [], source)

    def test_allow_list_only_shrinks(self) -> None:
        one = "const a = Date.now();\n"
        self.assertEqual(front(one, {FRONT: (1, "까닭")}), [])
        self.assertEqual(len(front(one + one, {FRONT: (1, "까닭")})), 1)
        self.assertIn("줄인다", front("const a = 1;\n", {FRONT: (1, "까닭")})[0])
        self.assertIn("까닭", front(one, {FRONT: (1, " ")})[0])

    def test_line_numbers_survive_blanking(self) -> None:
        source = "/*\n a\n*/\nconst t = `\n${x}\n`;\nconst a = Date.now();\n"
        self.assertEqual(ctc.frontend_calls(source), [7])

    def test_scans_tests_and_support_but_not_app_code(self) -> None:
        scanned = set(ctc.frontend_test_files())
        self.assertIn("operator/lib/payouts/payout-waiting.test.ts", scanned)
        self.assertIn("frontend/e2e/lib/contests-api.ts", scanned)
        self.assertNotIn("operator/lib/payouts/payout-waiting.ts", scanned)


if __name__ == "__main__":
    unittest.main()
