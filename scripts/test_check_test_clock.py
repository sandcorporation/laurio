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


if __name__ == "__main__":
    unittest.main()
