"""승격 흐름(#938, ADR-0077)의 배선 — 호스트에서 돈다(CI 이미지에는 `.github/` 가 없다).

    python3 scripts/test_release_flow.py

PR → 병합 대기열(pr-check.yml, 배포 가능 판정 한 번) → main push → release.yml: image(image.yml) → promote(promote.sh) →
production. Jenkins 는 production 머리의 이미지를 받아 배포한다(Jenkinsfile 의 `deployFrom`). 셋이 어긋나면 조용히 깨진다:
- 이미지 목록이 다르면 Jenkins 가 오지 않을 이미지를 기다리거나(배포 실패), 굽지 않은 이미지를 compose 가 찾는다.
- pr-check.yml 이 main push 나 release 에서도 돌면 같은 커밋을 두 번 검사한다(#1090). 대기열 밖 main 커밋(핫픽스 길,
  #1325)만 after-push.yml 이 workflow_call 로 뒤따라 돌리고, 대기열 커밋은 kind 잡이 가려 다시 돌지 않는다.
- promote 가 image 를 기다리지 않으면 production 이 이미지보다 먼저 움직인다.
- release 의 cache 잡 키가 pr-check.yml 의 복원 키와 다르면 PR 이 늘 차가운 캐시로 굽는다.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts" / "ci"))

from image_context import SERVICES  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"


def read(path: Path) -> str:
    return "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in path.read_text(encoding="utf-8").splitlines())


def job_block(code: str, job: str) -> str:
    match = re.search(rf"(?ms)^  {re.escape(job)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", code)
    assert match, f"잡 {job} 이 없다"
    return match.group(1)


def resolve(key: str, name: str) -> str:
    """캐시 키 식을 한 이름(matrix.app·matrix.name)으로 풀고 공백을 걷는다."""
    key = re.sub(r"format\('docker/\{0\}\.Dockerfile', matrix\.(?:app|name)\)", f"'docker/{name}.Dockerfile'", key)
    return re.sub(r"\s+", "", key.replace("${{ matrix.app }}", name))


APPS = ("frontend", "operator", "classroom")
BK_KEYS_STEP = 'run: bash scripts/ci/bk-keys.sh >>"$GITHUB_OUTPUT"'


def release_key(expr: str, name: str) -> str:
    """release-cache.yml cache 잡의 KEY 식에서 ci·backend 가 고르는 키를 pr-check.yml 꼴로 쓴다(세 앱은 bk-keys.sh, #1137)."""
    special = dict(re.findall(r"format\('bk-(\w+)-\{0\}', (hashFiles\([^)]*\))\)", expr))
    assert name in special, (name, expr)
    return resolve(f"bk-{name}-${{{{ {special[name]} }}}}", name)


def app_restores(code: str) -> list[tuple[str, str]]:
    """세 앱 층 캐시를 복원하는 단계마다 (path, key)."""
    return re.findall(r"(?m)^          path: (/tmp/bk/(?:frontend|operator|classroom|\$\{\{ matrix\.app \}\}))\n          key: (.+)$", code)


class ReleaseFlowTest(unittest.TestCase):
    def test_image_lists_agree(self) -> None:
        image = read(WORKFLOWS / "image.yml")
        matrix = re.search(r"service:\s*\[([^\]]*)\]", image)
        assert matrix
        in_matrix = [s.strip() for s in matrix.group(1).split(",")]
        jenkins = re.findall(
            r"repo:\s*'ghcr\.io/sandcorporation/codemit-([\w-]+)'", (ROOT / "Jenkinsfile").read_text(encoding="utf-8")
        )
        self.assertEqual(sorted(in_matrix), sorted(SERVICES))
        self.assertEqual(sorted(jenkins), sorted(SERVICES))

    def test_pr_check_runs_on_pr_queue_and_after_push_only(self) -> None:
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", read(WORKFLOWS / "pr-check.yml"))
        assert on
        self.assertEqual(sorted(re.findall(r"(?m)^  ([\w-]+):", on.group(1))), ["merge_group", "pull_request", "workflow_call"])
        # workflow_call 을 부르는 곳은 after-push.yml 하나다(#1325) — release 등에서 다시 돌면 같은 커밋을 두 번 검사한다(#1090)
        callers = sorted(w.name for w in WORKFLOWS.glob("*.yml") if "./.github/workflows/pr-check.yml" in read(w))
        self.assertEqual(callers, ["after-push.yml"])

    def test_after_push_skips_queue_commits(self) -> None:
        """main push 뒤따른 검사(#1325) — 대기열 커밋에는 pr-check 를 다시 돌리지 않고, 그 밖이면 돌리고 알린다."""
        code = read(WORKFLOWS / "after-push.yml")
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", code)
        assert on
        self.assertEqual(re.sub(r"\s+", " ", on.group(1)).strip(), "push: branches: [main]")
        self.assertIn("scripts/ci/push_kind.py", job_block(code, "kind"))
        check = job_block(code, "check")
        self.assertIn("uses: ./.github/workflows/pr-check.yml", check)
        self.assertIn("needs.kind.outputs.kind == 'hotfix' || needs.kind.outputs.kind == 'direct'", check)
        self.assertNotIn("queue", check)
        self.assertIn("after-push-notify.sh direct", job_block(code, "alert"))
        notify = job_block(code, "notify")
        self.assertIn("after-push-notify.sh result", notify)
        self.assertIn("always()", notify)

    def test_release_builds_and_promotes_without_checking(self) -> None:
        code = read(WORKFLOWS / "release.yml")
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", code)
        assert on
        self.assertEqual(re.sub(r"\s+", " ", on.group(1)).strip(), "push: branches: [main] workflow_dispatch:")
        # 판정은 대기열 한 번(#1090) — release 는 PR 검사를 부르지도, 이미 검사했는지 따지지도 않는다
        self.assertNotIn("pr-check.yml", code)
        self.assertNotIn("verified_tree", code)
        jobs = re.findall(r"(?m)^  ([\w-]+):\n", code.split("\njobs:\n", 1)[1])
        self.assertEqual(sorted(jobs), ["cpu_reference_watch", "e2e_dispatch", "e2e_watch", "image", "main_only", "notify", "promote"])
        self.assertFalse((ROOT / "scripts" / "ci" / "verified_tree.py").exists())
        image = job_block(code, "image")
        self.assertIn("uses: ./.github/workflows/image.yml", image)
        self.assertRegex(image, r"needs:\s*main_only\s*\n")
        promote = job_block(code, "promote")
        self.assertRegex(promote, r"needs:\s*\[main_only, image\]")
        self.assertIn("needs.image.result == 'success'", promote)
        self.assertIn('bash scripts/ci/promote.sh ff "$SHA"', promote)
        self.assertIn("fetch-depth: 0", promote)
        # 캐시를 못 채워도 배포는 간다
        self.assertNotIn("cache", re.search(r"needs:\s*(\[[^\]]*\]|\S+)", promote).group(1))

    def test_release_fills_the_pgtpl_key_the_pytest_shards_restore(self) -> None:
        """시험 DB 템플릿 덤프(#1575) — PR 검사 pytest 조각 잡의 키와 main 에서 채우는 키가 글자까지 같다."""

        pr = read(WORKFLOWS / "pr-check.yml")
        release = read(WORKFLOWS / "release-cache.yml")
        pr_keys = set(re.findall(r"(?m)^          key: (pgtpl-.+)$", pr))
        self.assertEqual(len(pr_keys), 1, pr_keys)
        block = job_block(release, "pgtpl")
        self.assertIn("if: github.ref == 'refs/heads/main'", block)
        self.assertEqual(set(re.findall(r"(?m)^          key: (pgtpl-.+)$", block)), pr_keys)
        # 이미 있으면 굽지 않고, 덤프가 생긴 뒤에만 저장한다
        self.assertIn("lookup-only: true", block)
        self.assertLess(block.index("template.dump"), block.index("actions/cache/save"))

    def test_pgtpl_job_builds_the_template_without_relying_on_a_test_file(self) -> None:
        """#1609 — 시험 파일을 골라 돌려 템플릿이 생기기를 바라면, 그 파일이 DB 를 안 쓰는 순간 덤프가 없다(xdist 를 걷은 #1573 뒤).
        pgtpl 잡은 템플릿을 직접 만드는 `sub-checks.sh pgtpl` 을 부르고, 그 묶음은 덤프를 되살리고 남기는 길을 pytest 와 같이 탄다."""

        block = job_block(read(WORKFLOWS / "release-cache.yml"), "pgtpl")
        self.assertEqual(re.findall(r"sub-checks\.sh (.+)", block), ["pgtpl"])
        self.assertNotIn("CODEMIT_PYTEST_FILES", block)
        outer = read(ROOT / "scripts/ci/sub-checks.sh")
        self.assertIn('case "${1:-all}" in all|pytest|pgtpl) ;; *) pgtpl="" ;; esac', outer)
        inside = read(ROOT / "scripts/ci/sub-checks-inside.sh")
        self.assertRegex(inside, r'case "\$group" in all\|static\|pytest\|web\|pgtpl\)')
        # all 에는 넣지 않는다 — pytest 묶음이 이미 템플릿을 만든다
        self.assertRegex(
            inside,
            r'if \[ "\$group" = pgtpl \]; then\s+step "[^"]+" bash -c \'cd backend && uv run python \.\./scripts/ci/pgtpl_build\.py\'\s+fi',
        )

    def test_release_saves_the_cache_keys_pr_check_restores(self) -> None:
        pr = read(WORKFLOWS / "pr-check.yml")
        self.assertNotIn("actions/cache/save", pr, "PR·대기열 ref 에서 저장한 캐시는 다른 PR 이 못 읽는다 — 저장은 release 에서만")
        restored = set(re.findall(r"(?m)^          key: (bk-.+)$", pr))
        release = read(WORKFLOWS / "release-cache.yml")
        cache = job_block(release, "cache")
        names = re.findall(r"(?m)^          - \{ name: (\w+), target: [^}]*\}", cache)
        self.assertEqual(sorted(names), ["backend", "ci", "classroom", "frontend", "operator"])
        key_expr = re.sub(r"\s+", " ", re.search(r"(?ms)KEY: >-\n(.*?)\n        run:", cache).group(1)).strip()
        for name in ("ci", "backend"):
            with self.subTest(cache=name):
                self.assertIn(release_key(key_expr, name), {resolve(k, name) for k in restored})
        node = job_block(release, "cache-node")
        for key in ("pnpm-store-${{ hashFiles('pnpm-lock.yaml') }}",):
            with self.subTest(cache=key):
                self.assertIn(f"key: {key}", read(WORKFLOWS / "e2e-app.yml"))  # pnpm 저장소는 e2e 앱 잡(e2e-app.yml)이 복원한다
                self.assertIn(f"key: {key}", node)

    def test_app_layer_cache_keys_come_from_one_script(self) -> None:
        """세 앱의 층 캐시 키는 저장·복원 모두 bk-keys.sh(앱 빌드 문맥 해시)에서 온다(#1137)."""
        cache = job_block(read(WORKFLOWS / "release-cache.yml"), "cache")
        self.assertIn('bash scripts/ci/bk-keys.sh "$NAME"', cache)
        self.assertRegex(re.search(r"(?ms)KEY: >-\n(.*?)\n        run:", cache).group(1), r"\|\| ''\s*\}\}$")
        for workflow in ("pr-check.yml", "e2e-app.yml"):
            code = read(WORKFLOWS / workflow)
            restores = app_restores(code)
            self.assertTrue(restores, workflow)
            for path, key in restores:
                with self.subTest(workflow=workflow, path=path):
                    app = path.rsplit("/", 1)[1]
                    want = "${{ steps.bk-keys.outputs[matrix.app] }}" if "matrix" in app else f"${{{{ steps.bk-keys.outputs.{app} }}}}"
                    self.assertEqual(key, want)
            for job in re.findall(r"(?ms)^  [\w-]+:\n.*?(?=^  [\w-]+:\n|\Z)", code.split("\njobs:\n", 1)[1]):
                if "steps.bk-keys.outputs" in job:
                    self.assertIn(BK_KEYS_STEP, job, workflow)
                    self.assertLess(job.index(BK_KEYS_STEP), job.index("steps.bk-keys.outputs"))

    def test_bk_keys_prints_one_key_per_app(self) -> None:
        out = subprocess.run(["bash", str(ROOT / "scripts/ci/bk-keys.sh")], check=True, capture_output=True, text=True).stdout
        keys = dict(line.split("=", 1) for line in out.splitlines())
        self.assertEqual(sorted(keys), sorted(APPS))
        for app, key in keys.items():
            self.assertRegex(key, rf"^bk-{app}-[0-9a-f]{{16,}}$")

    def test_cache_saves_live_outside_release_so_a_queued_cancel_cannot_fail_the_deploy_verdict(self) -> None:
        """#1151 — cache 잡의 이름별 concurrency 대기열은 밀린 잡을 취소한다. 같은 실행 안에 있으면 release 결론이 cancelled 가 돼
        배포된 실행이 거짓 실패로 읽혔다. 취소될 수 있는 잡은 release 실행 밖(release-cache.yml)에 있어야 한다."""
        release = read(WORKFLOWS / "release.yml")
        self.assertNotIn("concurrency:", release.replace("group: production-branch", "").split("promote:", 1)[0])
        self.assertNotIn("release-cache-", release)
        self.assertNotIn("actions/cache", release)
        for job in re.findall(r"(?m)^  ([\w-]+):\n", release.split("\njobs:\n", 1)[1]):
            with self.subTest(job=job):
                # release 의 잡 가운데 concurrency 로 줄 서는 것은 promote 하나뿐이다(production 은 하나씩 앞으로 간다)
                if job != "promote":
                    self.assertNotIn("concurrency:", job_block(release, job))
        cache_wf = read(WORKFLOWS / "release-cache.yml")
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", cache_wf)
        self.assertEqual(re.sub(r"\s+", " ", on.group(1)).strip(), "push: branches: [main] workflow_dispatch:")
        self.assertEqual(re.findall(r"(?m)^  ([\w-]+):\n", cache_wf.split("\njobs:\n", 1)[1]), ["cache", "pgtpl", "cache-node"])
        # 같은 이름끼리는 여전히 한 줄로 선다(#1137) — 옛 커밋이 새 세대를 지우지 않게
        self.assertIn("group: release-cache-${{ matrix.name }}", cache_wf)

    def test_release_cache_prunes_older_generations_one_name_at_a_time(self) -> None:
        cache = job_block(read(WORKFLOWS / "release-cache.yml"), "cache")
        self.assertRegex(cache, r"permissions:\n\s+contents: read\n\s+actions: write\n")
        self.assertIn("group: release-cache-${{ matrix.name }}", cache)
        self.assertIn('gh cache list --ref refs/heads/main --key "bk-$NAME-"', cache)
        self.assertIn('gh cache delete "$id"', cache)
        # PR 이 자기 해시의 세대를 정확히 찾도록 여러 세대를 남긴다 — 새것부터 세어 KEEP 개 뒤만 지운다
        self.assertIn("--sort created_at --order desc", cache)
        self.assertIn('tail -n +"$((KEEP + 1))"', cache)
        self.assertRegex(cache, r"KEEP: \$\{\{ \(matrix\.name == 'ci' \|\| matrix\.name == 'backend'\) && 2 \|\| 3 \}\}")

    def test_fork_does_not_publish_promote_schedule_or_open_issues(self) -> None:
        # 포크(#1084)에는 비밀값이 없지만 GITHUB_TOKEN 으로 운영 이미지 저장소에 올리고 production 을 옮기고 이슈를 열 수 있다.
        # 본 저장소에서만 도는 조건이 그 잡들 머리에 있어야 한다(본 저장소에서는 늘 참).
        only_upstream = "github.repository == 'sandcorporation/laurio'"
        release = read(WORKFLOWS / "release.yml")
        # 승격·이미지·알림은 모두 main_only success 를 기다린다 — main_only 하나를 막으면 다 멈춘다.
        self.assertIn(f"if: {only_upstream}", job_block(release, "main_only"))
        for job in ("image", "notify", "promote", "e2e_dispatch", "e2e_watch"):
            self.assertRegex(job_block(release, job), r"needs:\s*(main_only|\[main_only)")
        self.assertIn(f"if: {only_upstream}", job_block(read(WORKFLOWS / "image.yml"), "build"))
        # 캐시 잡만은 포크 main 에서도 돈다(#1116) — 포크 PR 검사의 층 캐시가 비어 e2e 조각마다 처음부터 굽던 것.
        # 저장하는 것은 Actions 캐시뿐이고, release-cache.yml(#1151)에서 main ref 만 요구한다 — 본 저장소 조건이 따로 없다.
        cache_wf = read(WORKFLOWS / "release-cache.yml")
        for job in ("cache", "cache-node"):
            with self.subTest(fork_cache=job):
                block = job_block(cache_wf, job)
                self.assertIn("if: github.ref == 'refs/heads/main'", block)
                self.assertNotIn("needs:", block)
                # 넓히는 권한은 cache 잡의 actions: write(제 저장소의 앞 세대 캐시 지우기, #1137) 하나뿐이다
                perms = re.findall(r"(?m)^    permissions:\n((?:      \w+: \w+\n)+)", block)
                self.assertEqual(perms, ["      contents: read\n      actions: write\n"] if job == "cache" else [])
        for job in ("image", "notify", "promote"):
            with self.subTest(upstream_only=job):
                self.assertNotIn("result == 'skipped'", job_block(release, job))
        # 매시 e2e(#1111): 실제 실패 이슈는 본 저장소에서만 — 포크는 알림 시험만
        self.assertIn("github.repository == 'sandcorporation/laurio'", job_block(read(WORKFLOWS / "e2e.yml"), "notify"))

    def test_e2e_runs_on_prs_and_hourly_on_main_not_in_the_merge_queue(self) -> None:
        # 대표 결정(#1111): PR 은 바뀐 앱의 e2e 가 「결과」 필수, 대기열은 e2e 없음, 전부는 매시 main
        pr = read(WORKFLOWS / "pr-check.yml")
        plan = job_block(pr, "plan")
        self.assertIn("pull_request) e2e_plan=$(python3 scripts/ci/e2e_plan.py --base", plan)
        self.assertNotIn("merge_group) e2e_plan", plan)
        for app in ("public", "operator", "classroom"):
            self.assertIn(f'"e2e-{app}:$E2E_{app.upper()}:$want_e2e_{app}"', job_block(pr, "result"))
            # 시험을 쪼개 나누지 않는다 — 앱마다 잡 하나(e2e-app.yml)
            self.assertIn("uses: ./.github/workflows/e2e-app.yml", job_block(pr, f"e2e-{app}"))
            self.assertIn("uses: ./.github/workflows/e2e-app.yml", job_block(read(WORKFLOWS / "e2e.yml"), f"e2e-{app}"))
        hourly = read(WORKFLOWS / "e2e.yml")
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", hourly)
        assert on
        self.assertRegex(on.group(1), r"(?m)^  schedule:")
        self.assertRegex(on.group(1), r"(?m)^  workflow_dispatch:")
        self.assertIn("CODEMIT_E2E_PLAYWRIGHT_IMAGE: 1", read(WORKFLOWS / "e2e-app.yml"))
        # 조율자 점검(stall-check.sh)이 이 제목으로 찾는다 — 바꾸지 않는다
        self.assertIn('title="e2e 실패 — main 의 화면이 깨졌을 수 있다"', job_block(hourly, "notify"))
        # 이미지 층·pnpm 저장소 캐시 저장은 release 에서만 — 매시 e2e 는 이들을 저장하지 않는다(시간 기록은 조각을 없애며 걷었다). pnpm 본체(corepack)
        # 캐시만 예외다(#1606): 작고, PR 이 main 보다 먼저 자기 ref 에 채워야 해서 `actions/cache` 로 복원·저장한다
        self.assertNotIn("actions/cache/save", hourly)
        self.assertNotIn("actions/cache/save", read(WORKFLOWS / "e2e-app.yml"))

    def test_main_merge_calls_the_full_e2e_instead_of_trusting_the_schedule(self) -> None:
        # #1154: GitHub 예약이 29시간에 4번만 왔다 — main 병합 사건(release)이 e2e 를 부르고, 예약은 보조다.
        release = read(WORKFLOWS / "release.yml")
        dispatch = job_block(release, "e2e_dispatch")
        self.assertIn("gh workflow run e2e.yml --ref main -f source=merge", dispatch)
        self.assertIn("scripts/ci/e2e-gate.sh", dispatch)  # 50분 안이면 부르지 않는다 — gate 와 같은 판정
        self.assertRegex(dispatch, r"permissions:\n      contents: read\n      actions: write\n")
        self.assertNotIn("secrets.", release)
        # 감시는 부른 뒤에 본다
        self.assertRegex(job_block(release, "e2e_watch"), r"needs:\s*\[main_only, e2e_dispatch\]")
        hourly = read(WORKFLOWS / "e2e.yml")
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", hourly)
        assert on
        self.assertRegex(on.group(1), r"(?m)^  schedule:")  # 보조로 남긴다
        self.assertRegex(on.group(1), r"(?ms)^      source:\n.*?options: \[manual, merge\]")
        # 실행 이름이 전체 실행(예약·병합)과 수동·알림 시험을 가른다 — gate·notify·감시가 이 앞부분으로 거른다
        self.assertRegex(hourly, r"(?m)^run-name: e2e \[\$\{\{ github.event_name == 'schedule' && 'schedule' \|\| inputs.simulate != 'none' && 'sim' \|\| inputs.source == 'merge' && 'merge' \|\| 'manual' \}\}\]$")
        gate = job_block(hourly, "gate")
        self.assertIn("scripts/ci/e2e-gate.sh", gate)
        self.assertIn("SOURCE: ${{ inputs.source || '' }}", gate)
        # 실제 실패 이슈는 전체 실행만 만든다 — 수동 dispatch 와 알림 시험이 판정·이슈를 흐리지 않는다
        notify = job_block(hourly, "notify")
        self.assertIn("(github.event_name == 'schedule' || inputs.source == 'merge')", notify)
        self.assertIn('displayTitle|test(\\"^e2e \\\\\\\\[(schedule|merge)', notify)
        gate_sh = read(ROOT / "scripts" / "ci" / "e2e-gate.sh")
        stale_sh = read(ROOT / "scripts" / "ci" / "e2e-stale.sh")
        for script in (gate_sh, stale_sh):
            self.assertIn("(schedule|merge)", script)
            self.assertNotIn("--event schedule", script)
        self.assertIn("E2E_WINDOW_MINUTES:-50", gate_sh)

    def test_draft_pr_runs_light_cells_and_never_satisfies_the_required_check(self) -> None:
        # #1636: 초안은 가벼운 칸만. 집계 잡 이름이 달라 필수 검사 「결과」를 채우지 않는다(대기열은 e2e 를 안 돌아 새면 안 된다)
        pr = read(WORKFLOWS / "pr-check.yml")
        self.assertIn("types: [opened, synchronize, reopened, ready_for_review]", pr)
        plan = job_block(pr, "plan")
        self.assertIn('if [ "$DRAFT" = true ]; then e2e_plan=""; fi', plan)
        self.assertIn("heavy: ${{ github.event.pull_request.draft != true && '1' || '' }}", plan)
        for job in ("celery", "agent-grader"):
            self.assertIn("needs.plan.outputs.heavy == '1'", job_block(pr, job))
        for job in ("repo-checks", "static", "pytest", "web"):
            self.assertNotIn("heavy", job_block(pr, job))
        self.assertIn("name: ${{ github.event.pull_request.draft == true && '결과(초안)' || '결과' }}", job_block(pr, "result"))

    def test_pr_check_also_judges_the_merge_queue(self) -> None:
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", read(WORKFLOWS / "pr-check.yml"))
        assert on
        self.assertRegex(on.group(1), r"(?m)^  merge_group:")

    def test_one_failed_job_stops_the_run_and_result_still_judges(self) -> None:
        """잡 하나가 실패하면 실행을 멈추고 「결과」가 곧바로 실패로 난다(#1139, 방식은 #1638).

        - matrix 안은 GitHub 의 fail-fast, 잡 사이는 잡마다 뒤따르는 작은 취소 잡이 이 실행을 취소한다 — 감시 잡은 없다.
        - 취소를 실패한 잡 안의 단계로 넣지 않는다: 그 잡 자신이 cancelled 로 닫혀 `--log-failed`·실패 요약이 그 잡을 놓친다(run 47248828274).
        - 「결과」는 취소돼도 돈다(잡·단계 모두 always()) — 필수 검사가 기다리는 중으로 남지 않고 거짓 초록도 없다.
        - merge_group 실행마다 따로: 취소 대상은 github.run_id 하나다.
        """
        pr = read(WORKFLOWS / "pr-check.yml")
        code = "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in pr.splitlines())
        self.assertNotIn("fail-fast: false", code)
        for workflow in sorted(WORKFLOWS.glob("*.yml")):
            with self.subTest(workflow=workflow.name):
                self.assertNotIn("fail_fast.py watch", read(workflow))
        jobs = jobs_of("pr-check.yml")
        self.assertNotIn("fail-fast", jobs)
        self.assertNotIn("gh run cancel", read(WORKFLOWS / "e2e-app.yml"))
        watched = [n for n in jobs if n != "result" and not n.startswith("cancel-")]
        self.assertEqual(sorted(n for n in jobs if n.startswith("cancel-")), sorted(f"cancel-{n}" for n in watched))
        for name in watched:
            with self.subTest(job=name):
                self.assertNotIn("gh run cancel", jobs[name])
                self.assertNotIn("actions: write", jobs[name])
                cancel = jobs[f"cancel-{name}"]
                self.assertRegex(cancel, rf"(?m)^    needs: {name}$")
                self.assertIn(f"    if: ${{{{ always() && needs.{name}.result == 'failure' }}}}\n", cancel)
                self.assertRegex(cancel, r"(?m)^    permissions:\n      actions: write$")
                self.assertNotIn("uses:", cancel)
                self.assertIn("gh run cancel ${{ github.run_id }} -R ${{ github.repository }}", cancel)
        result = job_block(code, "result")
        self.assertIn("&& '결과(초안)' || '결과' }}", result)
        needs = re.search(r"needs: \[([^\]]*)\]", result)
        assert needs
        self.assertEqual([n.strip() for n in needs.group(1).split(",")], ["plan", "repo-checks", "static", "pytest", "web", "guard", "celery", "agent-grader", "e2e-public", "e2e-operator", "e2e-classroom"])
        self.assertRegex(result, r"(?m)^    if: always\(\)$")
        steps = result.split("    steps:\n", 1)[1]
        self.assertEqual(len(re.findall(r"(?m)^      - ", steps)), len(re.findall(r"(?m)^        if: always\(\)$|^      - if: always\(\)$", steps)))
        self.assertNotIn("write", result)
        self.assertIn("fail_fast.py summary", result)

    def test_result_fails_pull_requests_from_exp_branches(self) -> None:
        """exp/ 갈래에서 온 PR 은 「결과」가 실패한다(#1361) — 실험 갈래는 병합하지 않는다.

        - 갈래 이름은 PR 을 낸 쪽이 정하는 값이라 run 에 `${{ }}` 로 넣지 않고 env 로 넘긴다.
        - merge_group·workflow_call(after-push 의 push)에서는 head_ref 가 비거나 다르다 — PR 일 때만 본다.
        """
        result = job_block(read(WORKFLOWS / "pr-check.yml"), "result")
        step = re.search(r"(?ms)^      - name: 실험 갈래가 아닌가\n(.*?)(?=^      - |\Z)", result)
        assert step, "「결과」에 실험 갈래 단계가 없다"
        body = step.group(1)
        self.assertRegex(body, r"(?m)^        if: always\(\)$")
        self.assertIn("HEAD_REF: ${{ github.head_ref }}", body)
        self.assertIn("EVENT: ${{ github.event_name }}", body)
        script = body.split("        run: |\n", 1)[1]
        self.assertNotIn("${{", script)
        script = "\n".join(line[10:] for line in script.splitlines())
        cases = [
            ("pull_request", "exp/check-1", 1),
            ("pull_request", "exp/", 1),
            ("pull_request", "t1361", 0),
            ("pull_request", "spec/exp/x", 0),
            ("pull_request", "dependabot/pip/exp/x", 0),
            ("merge_group", "", 0),
            ("merge_group", "exp/x", 0),
            ("push", "", 0),
        ]
        for event, ref, want in cases:
            with self.subTest(event=event, ref=ref):
                run = subprocess.run(
                    ["bash", "-c", script],
                    env={"EVENT": event, "HEAD_REF": ref, "PATH": "/usr/bin:/bin"},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(run.returncode, want, run.stdout + run.stderr)
                if want:
                    self.assertRegex(run.stdout, r"(?m)^::error::exp/ 갈래는 실험용이라 병합하지 않는다 — .*평소 갈래에서 PR 을 다시 낸다")

    def test_image_is_only_built_from_main_or_by_hand(self) -> None:
        on = re.search(r"(?ms)^on:\n(.*?)(?=^\S)", read(WORKFLOWS / "image.yml"))
        assert on
        self.assertEqual(sorted(re.findall(r"(?m)^  ([\w-]+):", on.group(1))), ["workflow_call", "workflow_dispatch"])

    def test_image_tags_what_jenkins_waits_for_and_what_compose_pulls(self) -> None:
        image = read(WORKFLOWS / "image.yml")
        self.assertIn("runs-on: ubuntu-24.04-arm", image)
        self.assertIn("bash scripts/ci/images.sh arm64", image)
        self.assertIn('--tag "$REPO:$SHA" "$REPO:$SHA-arm64"', image)
        compose = (ROOT / "docker" / "compose.prod.yaml").read_text(encoding="utf-8")
        for name in SERVICES:
            with self.subTest(service=name):
                self.assertIn(f"/codemit-{name}:${{CODEMIT_IMAGE_TAG:-local}}-arm64", compose)

    def test_jenkins_deploys_production_only(self) -> None:
        jenkinsfile = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")
        self.assertIn("deployFrom: 'production'", jenkinsfile)
        self.assertNotRegex(jenkinsfile, r"(?m)\b(?:BUILD_ON|BUILDER|MAC_WAIT_SECONDS|buildScript|macWaitSeconds)\b")
        self.assertNotIn("buildCredentials", jenkinsfile, "빌드 노드 자격은 비상 길에도 쓰지 않는다 — GlitchTip 은 배포 단계")
        deploy = (ROOT / "scripts" / "ci" / "deploy-prod.sh").read_text(encoding="utf-8")
        self.assertIn("unset DEPLOY_IMAGE_SOURCE", deploy, "Jenkins 배포는 Actions 가 올린 GHCR 이미지만 받는다")

    def test_jenkins_image_build_emergency_path_is_retired(self) -> None:
        self.assertFalse((ROOT / "scripts" / "ci" / "build-images.sh").exists())


# 기반 이미지는 digest 로만(#945) — 떠다니는 태그는 상류가 옮기면 다음 배포가 상태 있는 컨테이너를 다시 만든다(#790).
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}(?:\s|$)")
def unpinned_external_froms(dockerfile_texts: dict[str, str]) -> list[str]:
    bad: list[str] = []
    for name, text in sorted(dockerfile_texts.items()):
        stages: set[str] = set()
        args: dict[str, str] = {}
        for lineno, line in enumerate(text.splitlines(), 1):
            arg = re.match(r"^ARG\s+(\w+)=(\S+)\s*$", line)
            if arg:
                args[arg.group(1)] = arg.group(2)
            m = re.match(r"^FROM\s+(?:--\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line, re.I)
            if not m:
                continue
            image, stage = m.groups()
            # `FROM ${CI_DEPS}` — ARG 의 기본값이 앞 단계 이름이면 외부 이미지가 아니다(ci.Dockerfile, #1572)
            ref = re.fullmatch(r"\$\{(\w+)\}", image)
            if ref and args.get(ref.group(1)) in stages:
                image = args[ref.group(1)]
            if image not in stages and not DIGEST.search(image + " "):
                bad.append(f"{name}:{lineno}: {image}")
            if stage:
                stages.add(stage)
    return bad


COREPACK_KEY = "corepack-${{ runner.os }}-${{ runner.arch }}-${{ hashFiles('package.json') }}"
PNPM_READY = "bash scripts/ci/pnpm-ready.sh"
# 캐시에 없고(1) 받기가 되는/멈추는 corepack 흉내 — 부른 것을 CALLS 에 적는다. 멈춤은 끝나지 않는 tail 이다.
FAKE_COREPACK = """#!/bin/sh
echo "$* network=${COREPACK_ENABLE_NETWORK-}" >>"$CALLS"
[ "$1" = install ] || exit 0
[ -e "$CACHED" ] && exit 0
[ "${COREPACK_ENABLE_NETWORK-}" = 0 ] && exit 1
[ "$FETCH" = hang ] && exec tail -f /dev/null
: >"$CACHED"
"""


class PnpmFetchTest(unittest.TestCase):
    """#1606 — pnpm 본체는 캐시에서 오고, 받아야 할 때는 시간 제한 안에 끝난다. 몸통이 멈춘 레지스트리가 잡을 5분 붙잡았다."""

    def run_ready(self, *, cached: bool, fetch: str = "ok") -> tuple[subprocess.CompletedProcess[str], list[str], str]:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            for name, body in (("corepack", FAKE_COREPACK), ("pnpm", "#!/bin/sh\necho 0.0.0\n")):
                (bin_dir / name).write_text(body)
                (bin_dir / name).chmod(0o755)
            if cached:
                (bin_dir / "cached").touch()
            env = {
                "PATH": f"{tmp}:{os.environ['PATH']}",
                "CALLS": str(bin_dir / "calls"),
                "CACHED": str(bin_dir / "cached"),
                "FETCH": fetch,
                "GITHUB_ENV": str(bin_dir / "github_env"),
                "CODEMIT_PNPM_FETCH_LIMIT": "1",
            }
            done = subprocess.run(
                ["bash", str(ROOT / "scripts" / "ci" / "pnpm-ready.sh")], env=env, capture_output=True, text=True, timeout=10
            )
            calls = (bin_dir / "calls").read_text().splitlines()
            github_env = (bin_dir / "github_env").read_text() if (bin_dir / "github_env").exists() else ""
        return done, calls, github_env

    def test_cached_pnpm_is_used_without_network(self) -> None:
        done, calls, github_env = self.run_ready(cached=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c for c in calls if c.startswith("install")], ["install network=0"])
        self.assertIn("COREPACK_ENABLE_NETWORK=0", github_env)

    def test_missing_pnpm_is_fetched_once_and_later_steps_are_offline(self) -> None:
        done, calls, github_env = self.run_ready(cached=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c for c in calls if c.startswith("install")], ["install network=0", "install network="])
        self.assertIn("COREPACK_ENABLE_NETWORK=0", github_env)

    def test_a_stalled_fetch_fails_within_the_limit(self) -> None:
        done, _, github_env = self.run_ready(cached=False, fetch="hang")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("::error::", done.stdout)
        self.assertEqual(github_env, "")

    def test_workflows_get_pnpm_only_through_the_cached_script(self) -> None:
        users = {}
        for workflow in WORKFLOWS.glob("*.yml"):
            code = read(workflow)
            self.assertNotIn("corepack enable", code, f"{workflow.name}: {PNPM_READY} 를 쓴다")
            if re.search(r"(?m)\bpnpm (store|install)\b", code):
                users[workflow.name] = code
        self.assertEqual(sorted(users), ["e2e-app.yml", "release-cache.yml"])
        for name, code in users.items():
            with self.subTest(workflow=name):
                self.assertIn(f"key: {COREPACK_KEY}", code)
                self.assertLess(code.index(COREPACK_KEY), code.index(PNPM_READY), "캐시를 먼저 되살린다")
                self.assertLess(code.index(PNPM_READY), code.index("pnpm store path"))
                # `echo "x=$(pnpm …)"` 는 pnpm 이 죽어도 초록이다 — 그 뒤 단계가 엉뚱한 오류로 끝났다
                self.assertNotRegex(code, r'echo "[^"\n]*\$\(pnpm ')

    def test_image_builds_fetch_pnpm_in_its_own_bounded_layer(self) -> None:
        dockerfiles = [p for p in (ROOT / "docker").glob("*.Dockerfile") if "corepack enable" in read(p)]
        self.assertEqual(sorted(p.name.split(".")[0] for p in dockerfiles), ["ci", "classroom", "frontend", "operator"])
        for path in dockerfiles:
            with self.subTest(dockerfile=path.name):
                code = read(path)
                fetch = re.search(r"(?m)^RUN timeout \d+ corepack install$", code)
                assert fetch, "pnpm 본체는 시간 제한이 있는 자기 층에서 받는다"
                self.assertLess(fetch.start(), code.index("pnpm install"))
        # 시험이 도는 CI 이미지는 실행 중에 pnpm 을 받지 않는다
        self.assertIn("ENV COREPACK_ENABLE_NETWORK=0", read(ROOT / "docker" / "ci.Dockerfile").split("FROM ${CI_DEPS}")[1])


class BaseImagePinTest(unittest.TestCase):
    def test_dockerfile_external_from_has_digest(self) -> None:
        texts = {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "docker").glob("*.Dockerfile")}
        self.assertEqual(unpinned_external_froms(texts), [], "외부 FROM 은 이름:태그@sha256:<digest>")

    def test_prod_compose_external_image_has_digest(self) -> None:
        text = (ROOT / "docker" / "compose.prod.yaml").read_text(encoding="utf-8")
        bad = []
        for lineno, line in enumerate(text.splitlines(), 1):
            m = re.match(r"^\s+image:\s*(\S+)", line)
            if m and not m.group(1).startswith("${CODEMIT_IMAGE_REPO") and not DIGEST.search(m.group(1) + " "):
                bad.append(f"compose.prod.yaml:{lineno}: {m.group(1)}")
        self.assertEqual(bad, [], "자체 이미지가 아닌 image: 는 @sha256:<digest>")

    def test_checker_rejects_tag_only_and_allows_stage_refs(self) -> None:
        digest = "a" * 64
        ok = f"FROM node:22@sha256:{digest} AS base\nFROM base AS dev\n"
        self.assertEqual(unpinned_external_froms({"x.Dockerfile": ok}), [])
        self.assertEqual(
            unpinned_external_froms({"x.Dockerfile": "FROM node:22 AS base\n"}),
            ["x.Dockerfile:1: node:22"],
        )

    def test_dependabot_watches_docker_dir(self) -> None:
        text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
        self.assertIn('package-ecosystem: "docker"', text)
        self.assertIn('directory: "/docker"', text)


# PR 검사·매시 e2e·main 의 캐시 채우기 — run 마다 도는 시험·시험 준비의 워크플로(#1615)
TEST_WORKFLOWS = ("pr-check.yml", "e2e-app.yml", "e2e.yml", "release-cache.yml")
DOCKER_READY = "bash scripts/ci/docker-ready.sh"
# 이 줄이 있는 잡은 바깥 이미지를 받거나 굽는다
NEEDS_DOCKER = re.compile(
    r"docker buildx build|docker build |scripts/ci/(?:ci-image|e2e-images|sub-checks|celery-broker|agent-grader-check|deploy-guard|e2e)\.sh"
)


def jobs_of(workflow: str) -> dict[str, str]:
    code = read(WORKFLOWS / workflow).split("\njobs:\n", 1)[1]
    return dict(re.findall(r"(?ms)^  ([\w-]+):\n(.*?)(?=^  [\w-]+:\n|\Z)", code))


class BackendImageHasNoDevDependenciesTest(unittest.TestCase):
    def test_backend_image_installs_without_the_dev_group(self) -> None:
        text = (ROOT / "docker" / "backend.Dockerfile").read_text(encoding="utf-8")
        self.assertIn("UV_NO_DEV=1", text)
        syncs = [line for line in text.splitlines() if "uv sync" in line and not line.lstrip().startswith("#")]
        self.assertEqual([line.strip() for line in syncs], ["uv sync --locked --no-dev"])


class EveryJobHasTimeoutTest(unittest.TestCase):
    def test_every_job_with_a_runner_has_timeout_minutes(self) -> None:
        missing = [
            f"{path.name}:{name}"
            for path in sorted(WORKFLOWS.glob("*.yml"))
            for name, block in jobs_of(path.name).items()
            if re.search(r"(?m)^    runs-on:", block) and not re.search(r"(?m)^    timeout-minutes:", block)
        ]
        self.assertEqual(missing, [])


# 잡의 마지막 단계 — 첫 실패면 이 실행의 나머지를 멈춘다(#1638)
class JobTimeoutTest(unittest.TestCase):
    """PR 검사의 시험 잡 한도는 4분이다(대표 2026-12-04, #1638). main 전체 e2e(`e2e.yml`)는 PR 검사가 아니라 그 규칙 대상이 아니다 —
    잡 안에서 이미지를 굽는 식은 캐시 실행까지 들어가게 public 7 · operator 5 · classroom 11."""

    PR_TEST_JOBS = ("repo-checks", "static", "pytest", "web", "guard", "celery", "agent-grader")

    def test_pr_check_test_jobs_are_limited_to_four_minutes(self) -> None:
        jobs = jobs_of("pr-check.yml")
        for name in self.PR_TEST_JOBS:
            with self.subTest(job=name):
                self.assertRegex(jobs[name], r"(?m)^    timeout-minutes: 4$")
        for app in ("public", "operator", "classroom"):
            with self.subTest(job=f"e2e-{app}"):
                self.assertRegex(jobs[f"e2e-{app}"], r"(?m)^      timeout: 4$")

    def test_main_e2e_limits_leave_room_for_building_images_in_the_job(self) -> None:
        self.assertIn("timeout-minutes: ${{ inputs.timeout }}", read(WORKFLOWS / "e2e-app.yml"))
        jobs = jobs_of("e2e.yml")
        for app, limit in (("public", 7), ("operator", 5), ("classroom", 11)):
            with self.subTest(app=app):
                self.assertRegex(jobs[f"e2e-{app}"], rf"(?m)^      timeout: {limit}$")

    def test_a_job_cut_off_by_its_limit_still_raises_the_main_e2e_alert(self) -> None:
        # 잡 timeout 의 결론은 failure 가 아니라 cancelled 다 — failure 만 보면 알림 없이 지나간다(run 47256240175)
        notify = job_block(read(WORKFLOWS / "e2e.yml"), "notify")
        either = "contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')"
        self.assertRegex(notify, r"(?m)^    if: .*!cancelled\(\)")  # 사람이 run 을 취소하면 알리지 않는다
        self.assertRegex(notify, rf"(?m)^    if: .*{re.escape(either)}")
        self.assertIn(f"RESULT: ${{{{ ({either}) && 'failure' || 'success' }}}}", notify)
        self.assertIn('select(.conclusion=="failure" or .conclusion=="cancelled")', notify)


class OutsideImagesTest(unittest.TestCase):
    """시험 잡이 run 마다 Docker Hub 에 기대지 않는다(#1615) — auth.docker.io 의 TLS 멈춤 하나가 대기열 검사를 통째로 취소시켰다."""

    def test_no_buildkit_container_builder(self) -> None:
        # setup-buildx-action 의 기본 드라이버(docker-container)는 run 마다 moby/buildkit 을 Docker Hub 에서 받는다
        for workflow in TEST_WORKFLOWS:
            with self.subTest(workflow=workflow):
                code = read(WORKFLOWS / workflow)
                self.assertNotIn("docker/setup-buildx-action", code)
                self.assertNotRegex(code, r"buildx create|docker-container")

    def test_dockerfiles_use_builtin_frontend(self) -> None:
        # `# syntax=docker/dockerfile:1` 은 굽기마다 frontend 이미지를 Docker Hub 에서 받는다
        bad = [p.name for p in (ROOT / "docker").glob("*.Dockerfile") if re.search(r"(?m)^#\s*syntax\s*=", p.read_text(encoding="utf-8"))]
        self.assertEqual(bad, [])

    def test_docker_jobs_prepare_mirror_first(self) -> None:
        seen = 0
        for workflow in TEST_WORKFLOWS:
            for job, block in jobs_of(workflow).items():
                used = NEEDS_DOCKER.search(block)
                if not used:
                    continue
                seen += 1
                with self.subTest(workflow=workflow, job=job):
                    self.assertIn(DOCKER_READY, block)
                    self.assertLess(block.index(DOCKER_READY), used.start())
        self.assertGreaterEqual(seen, 10)

    def test_outside_pulls_are_bounded(self) -> None:
        # 바깥에서 받는 곳은 scripts/ci/pull.sh(시간 한도 + 한 번 더)를 지난다
        for script in ("sub-checks.sh", "ci-image.sh", "celery-broker.sh", "e2e.sh", "e2e-images.sh", "deploy-guard.sh"):
            with self.subTest(script=script):
                self.assertIn("scripts/ci/pull.sh", read(ROOT / "scripts" / "ci" / script))
        self.assertIn("scripts/ci/pull.sh", read(WORKFLOWS / "e2e-app.yml"))

    def test_pinned_runner_job_does_not_require_layer_store(self) -> None:
        # ubuntu-24.04-arm 의 docker 는 containerd 저장소가 아니다 — 층 캐시를 안 쓰는 그 잡은 저장소를 요구하지 않는다
        block = jobs_of("pr-check.yml")["agent-grader"]
        self.assertIn(f"{DOCKER_READY} --no-layer-cache", block)

    def run_ready(self, store: str, *args: str) -> int:
        with tempfile.TemporaryDirectory() as tmp:
            fakes = {
                "sudo": 'if [ "$1" = tee ]; then cat >/dev/null; fi',  # 실제 daemon.json·systemctl 에 닿지 않는다
                "docker": f"""case "$*" in *Mirrors*) echo '["https://mirror.gcr.io/"]' ;; *) echo '{store}' ;; esac""",
            }
            for name, body in fakes.items():
                path = Path(tmp) / name
                path.write_text(f"#!/bin/sh\n{body}\n")
                path.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "GITHUB_ACTIONS": "true", "GITHUB_ENV": f"{tmp}/env"}
            return subprocess.run(["bash", str(ROOT / "scripts/ci/docker-ready.sh"), *args], env=env, capture_output=True, timeout=20).returncode

    def test_ready_requires_containerd_store_only_for_layer_cache(self) -> None:
        classic = '[["Backing Filesystem","extfs"]]'
        self.assertEqual(self.run_ready(classic), 1)
        self.assertEqual(self.run_ready(classic, "--no-layer-cache"), 0)
        self.assertEqual(self.run_ready('[["driver-type","io.containerd.snapshotter.v1"]]'), 0)

    def run_pull(self, fake: str, *images: str) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "calls"
            docker = Path(tmp) / "docker"
            docker.write_text(f'#!/bin/sh\necho "$*" >>"{log}"\n{fake}\n')
            docker.chmod(0o755)
            env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}", "CODEMIT_PULL_LIMIT": "1", "FAKE_DIR": tmp}
            got = subprocess.run(["bash", str(ROOT / "scripts/ci/pull.sh"), *images], env=env, capture_output=True, timeout=20)
            return got.returncode, log.read_text().splitlines()

    def test_pull_skips_present_image(self) -> None:
        code, calls = self.run_pull("exit 0", "redis:7")
        self.assertEqual((code, calls), (0, ["image inspect redis:7"]))

    def test_pull_cuts_a_hang_and_tries_once_more(self) -> None:
        # 첫 받기는 멈추고 둘째는 된다
        fake = 'case "$1" in image) exit 1 ;; esac\n[ -e "$FAKE_DIR/tried" ] && exit 0\n: >"$FAKE_DIR/tried"; exec sleep 10'
        code, calls = self.run_pull(fake, "redis:7")
        self.assertEqual(code, 0)
        self.assertEqual(calls.count("pull -q redis:7"), 2)

    def test_pull_fails_after_two_tries(self) -> None:
        code, calls = self.run_pull("exit 1", "redis:7", "postgres:17")
        self.assertEqual(code, 1)
        for image in ("redis:7", "postgres:17"):
            self.assertEqual(calls.count(f"pull -q {image}"), 2)


if __name__ == "__main__":
    unittest.main()
