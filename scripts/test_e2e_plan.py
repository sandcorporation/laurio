"""e2e 계획(scripts/ci/e2e_plan.py, #1089) — 폴더 이름이 앱 표시이고, 바뀐 파일이 맞는 시험을 고른다. 시험을 쪼개 나누지 않는다 — 강의실만 조각(쪼개기 예외)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "ci"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import e2e_classroom_shards  # noqa: E402
import e2e_plan  # noqa: E402
from app_deps import load_table  # noqa: E402

TABLE = load_table()


def picked(*changed: str) -> set[str]:
    return {f for files in e2e_plan.plan(list(changed)).values() for f in (files or [])}


class FolderNamesAreAppMarks(unittest.TestCase):
    def test_every_folder_is_a_declared_app_or_frontend(self) -> None:
        for project, apps in e2e_plan.folders().items():
            for app in apps:
                self.assertIn(app, {*TABLE, e2e_plan.PSEUDO_APP}, f"{project}: e2e 폴더 {app} 는 app_deps.toml 의 앱도 frontend 도 아니다")

    def test_no_spec_sits_outside_an_app_folder(self) -> None:
        for spec in e2e_plan.E2E.glob("*.spec.ts"):
            self.fail(f"{spec.name} — 시험은 앱 폴더 안에 둔다")
        for spec in (e2e_plan.E2E / "operator").glob("*.spec.ts"):
            self.fail(f"operator/{spec.name} — 시험은 앱 폴더 안에 둔다")


class Selection(unittest.TestCase):
    def test_docs_only_runs_nothing(self) -> None:
        self.assertEqual(picked("docs/ops/ci.md"), set())

    def test_backend_app_runs_its_folders_and_users(self) -> None:
        got = picked("backend/payments/api.py")
        self.assertTrue(any(f.startswith("e2e/payments/") for f in got))
        self.assertFalse(any(f.startswith("e2e/frontend/") for f in got))

    def test_unattributed_backend_file_runs_everything(self) -> None:
        self.assertEqual(picked("backend/config/settings.py"), picked("scripts/ci/e2e.sh"))

    def test_backend_test_files_alone_run_nothing(self) -> None:
        self.assertEqual(picked("backend/tests/integration/test_classroom_hidden_items.py"), set())
        self.assertEqual(picked("backend/classroom/tests/test_api.py", "backend/tests/conftest.py"), set())

    def test_backend_test_files_do_not_widen_a_code_change(self) -> None:
        self.assertEqual(picked("backend/payments/api.py", "backend/tests/integration/test_x.py"), picked("backend/payments/api.py"))

    def test_classroom_front_runs_only_classroom(self) -> None:
        got = picked("classroom/app/page.tsx")
        self.assertTrue(got and all(f.startswith("e2e/classroom/") for f in got))

    def test_a_spec_folder_change_runs_that_folder(self) -> None:
        got = picked("frontend/e2e/contests/contests-list.spec.ts")
        self.assertTrue(got and all(f.startswith("e2e/contests/") for f in got))

    def test_shared_helper_runs_everything(self) -> None:
        self.assertEqual(picked("frontend/e2e/lib/seed.ts"), picked("scripts/ci/e2e.sh"))

    def test_all_runs_each_project_whole(self) -> None:
        # --all 은 파일 목록 없이 프로젝트 전부(None)다 — 프로젝트마다 잡 하나
        self.assertEqual(e2e_plan.plan(None), {p: None for p in e2e_plan.PROJECTS})

    def test_one_job_per_project_never_a_split_of_one_project(self) -> None:
        got = e2e_plan.plan(["scripts/ci/e2e.sh"])
        self.assertEqual(set(got), set(e2e_plan.PROJECTS))
        for project, files in got.items():
            self.assertEqual(len(files or []), len(set(files or [])), project)
            self.assertEqual(len(files or []), sum(len(v) for v in e2e_plan.folders()[project].values()), project)


class ClassroomShards(unittest.TestCase):
    """강의실만 조각이다(쪼개기 예외) — 파일 단위, 기록된 시간으로 고르게, 같은 입력이면 같은 조각."""

    FILES = [f"e2e/classroom/{n}.spec.ts" for n in "abcdefgh"]
    RECORD = {"e2e/classroom/a.spec.ts": 60.0, "e2e/classroom/b.spec.ts": 50.0, "e2e/classroom/c.spec.ts": 40.0, "e2e/classroom/d.spec.ts": 30.0,
              "e2e/classroom/e.spec.ts": 20.0, "e2e/classroom/f.spec.ts": 10.0, "e2e/classroom/g.spec.ts": 10.0, "e2e/classroom/h.spec.ts": 10.0}

    def test_every_file_lands_in_exactly_one_shard(self) -> None:
        got = e2e_classroom_shards.shards(self.FILES, self.RECORD)
        self.assertEqual(sorted(f for s in got for f in s), sorted(self.FILES))

    def test_count_follows_recorded_time_and_is_capped(self) -> None:
        # 합 230초 → 100초 몫이면 3조각, 같은 파일이 입력 순서와 상관없이 같은 조각
        got = e2e_classroom_shards.shards(self.FILES, self.RECORD)
        self.assertEqual(len(got), 3)
        self.assertEqual(got, e2e_classroom_shards.shards(reversed(self.FILES), self.RECORD))
        big = {f: 500.0 for f in self.FILES}
        self.assertEqual(len(e2e_classroom_shards.shards(self.FILES, big)), e2e_classroom_shards.MAX_SHARDS)

    def test_few_files_make_few_shards_and_none_make_none(self) -> None:
        self.assertEqual(e2e_classroom_shards.shards(self.FILES[:1], {self.FILES[0]: 900.0}), [self.FILES[:1]])
        self.assertEqual(e2e_classroom_shards.shards([], self.RECORD), [])

    def test_unknown_file_counts_as_the_recorded_average(self) -> None:
        cost = e2e_classroom_shards.costs(["e2e/classroom/a.spec.ts", "e2e/classroom/new.spec.ts"], {"e2e/classroom/a.spec.ts": 12.0})
        self.assertEqual(cost["e2e/classroom/new.spec.ts"], 12.0)

    def test_the_record_matches_the_specs_on_disk(self) -> None:
        on_disk = {f for files in e2e_plan.folders()["classroom"].values() for f in files}
        record = e2e_classroom_shards.read_record()
        self.assertEqual(set(record) - on_disk, set(), "기록에 있고 디스크에 없는 시험 파일 — 기록을 다시 쓴다")
        # 새 시험 파일은 평균으로 센다 — 기록이 크게 뒤처지면 조각이 기운다
        self.assertLessEqual(len(on_disk - set(record)), 5, "기록에 없는 시험 파일이 많다 — scripts/ci/e2e_classroom_shards.py update 로 다시 쓴다")

    def test_the_plan_prints_one_matrix_item_per_shard(self) -> None:
        got = e2e_plan.classroom_matrix(None)
        self.assertEqual([m["shard"] for m in got], [str(i) for i in range(1, len(got) + 1)])
        self.assertEqual(sorted(f for m in got for f in m["paths"].split()), sorted(f for files in e2e_plan.folders()["classroom"].values() for f in files))

    def test_a_selection_is_sharded_by_its_own_files(self) -> None:
        one = ["e2e/classroom/auth.spec.ts"]
        self.assertEqual(e2e_plan.classroom_matrix(one), [{"shard": "1", "paths": one[0]}])


if __name__ == "__main__":
    unittest.main()
