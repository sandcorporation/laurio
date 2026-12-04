#!/bin/bash
# CI 이미지 안에서 도는 home 쪽 검사 전부 — `scripts/ci/sub-checks.sh` 가 부른다.
#
# 하나가 실패해도 나머지는 끝까지 돈다(어디가 깨졌는지 한 번에 본다). 단계마다 결과와 걸린
# 시간을 test-results/summary.txt 에 적고, 하나라도 실패하면 1 로 끝난다.
set -uo pipefail
cd /repo
mkdir -p test-results
summary=test-results/summary.txt
: >"$summary"
failed=0

step() {
  local name="$1"
  shift
  local started=$SECONDS
  echo "::: $name"
  if ( "$@" ); then
    echo "통과  $name ($((SECONDS - started))초)" | tee -a "$summary"
  else
    echo "실패  $name ($((SECONDS - started))초)" | tee -a "$summary"
    failed=1
  fi
}

# 생성물이 커밋된 것과 같은가 — 다시 만들어 비교한다(이미지에는 .git 이 없다).
same_after() {
  local file="$1"
  shift
  cp "$file" /tmp/before
  "$@" >/dev/null && cmp -s /tmp/before "$file" || {
    echo "$file 이 최신이 아니다 — 다시 생성해 함께 커밋한다."
    diff /tmp/before "$file" | head -20
    return 1
  }
}

deploy_check() {
  set -a
  # shellcheck disable=SC1091
  . scripts/ci/deploy-check.env
  set +a
  cd backend && uv run python manage.py check --deploy --fail-level WARNING
}

# 어느 묶음을 돌릴지 — 인자 없이는 전부(로컬·한 번에 도는 길). GitHub Actions 는 묶음마다 잡 하나로 부르되 pytest 만 조각이다(#932):
#   static          Django 검사·배포 구성 검사·마이그레이션 호환·생성물 최신성·문서/언어/고정 대기/시험 시각 검사(파이썬 스크립트)
#   pytest [I/N]   백엔드 pytest — I/N 이면 시험 파일을 기록된 시간으로 고르게 N 개로 나눈 I번째(1부터) 조각(pytest_shards.py, 쪼개기 예외 — docs/ops/ci-speed.md).
#                   조각마다 프로세스 하나(xdist 없음). CODEMIT_PYTEST_FILES 가 있으면 그 파일들만 나눈다(PR 선택 실행, #1088 — pytest_plan.py)
#   web             단위 시험(packages·세 앱)과 세 앱 타입 검사
#   pgtpl           시험 DB 템플릿만 만든다(pgtpl_build.py, #1609) — release-cache.yml 이 덤프를 채울 때. all 에는 없다(pytest 가 만든다)
group="${1:-all}"
shard="${2:-}"
case "$group" in all|static|pytest|web|pgtpl) ;; *) echo "알 수 없는 묶음: $group (static|pytest [I/N]|web|pgtpl)" >&2; exit 2 ;; esac
want() { [ "$group" = all ] || [ "$group" = "$1" ]; }

pytest_run() {
  # `--durations=10` — 느린 시험 상위 10(줄일 몫을 가리는 데 쓴다, docs/ops/ci-speed.md).
  local idx total files
  if [ -z "$shard" ]; then
    # 나누지 않는 길(로컬·전체 한 번) — 한 프로세스. CODEMIT_PYTEST_FILES 가 있으면 그 파일만, 없으면 전부.
    files="${CODEMIT_PYTEST_FILES:-}"
    # shellcheck disable=SC2086
    ( cd backend && CODEMIT_TEST_CPU_LIMIT=1.5 uv run pytest -p no:cacheprovider --durations=10 --assert=plain \
        --junitxml=/repo/test-results/backend-junit.xml $files )
    return
  fi
  idx="${shard%/*}"; total="${shard#*/}"
  # 시험 시간 기록(scripts/ci/pytest-durations.json)으로 고르게 나눈다(#1083) — 기록 없는 새 파일은 평균값
  files=$(python3 scripts/ci/pytest_shards.py pick "$idx" "$total")
  [ -n "$files" ] || { echo "조각 $shard 에 시험 파일이 없다"; return 1; }
  # 첫 조각만 순서를 섞는다 — 시험끼리의 순서 의존을 드러낸다. `-q` 는 플러그인 머리말을 감추므로 시드를 여기서 정해 적는다
  local order=""
  if [ "$idx" = 1 ]; then
    order="--random-order --random-order-seed=$RANDOM"
    echo "시험 순서: $order"
  fi
  # shellcheck disable=SC2086
  ( cd backend && CODEMIT_TEST_CPU_LIMIT=1.5 uv run pytest -p no:cacheprovider --durations=10 --assert=plain $order \
      --junitxml="/repo/test-results/backend-junit-${idx}of${total}.xml" $files )
}

# base(병합 대상) 코드가 새 스키마에서 도는가(#1091, docs/ops/migrations.md). base 목록은 sub-checks.sh 가 넣는다.
migration_compat() {
  [ -s /tmp/base-migrations.txt ] || { echo "base 마이그레이션 목록이 없다(/tmp/base-migrations.txt)"; return 1; }
  cd backend && uv run python ../scripts/ci/migration_compat.py --base-list /tmp/base-migrations.txt
}

if [ "$group" = pgtpl ]; then
  step "시험 DB 템플릿 만들기" bash -c 'cd backend && uv run python ../scripts/ci/pgtpl_build.py'
fi
if want static; then
  step "Django 검사" bash -c 'cd backend && uv run python manage.py check --fail-level WARNING'
  step "배포 구성 검사(check --deploy)" deploy_check
  step "마이그레이션 누락·충돌" bash -c 'cd backend && uv run python manage.py makemigrations --check --dry-run'
  step "마이그레이션 호환(base 코드가 새 스키마에서)" migration_compat
fi
if want pytest; then
  step "문법 검사 문법 받기" bash -c 'cd backend && uv run python manage.py prefetch_syntax_grammars --skip-checks'
  step "백엔드 pytest ${shard:-전체}" pytest_run
fi
if want static; then
  step "API 타입 최신성" same_after packages/bff-client/src/schema.gen.ts pnpm --dir frontend generate:api
  step "금칙어 생성물 최신성" same_after packages/banned-words/src/generated/banned-words.gen.ts \
    pnpm --dir packages/banned-words run generate
  step "ADR 상태" python3 scripts/check_adr_status.py
  step "화면 언어" python3 scripts/check_screen_language.py
  step "화면 언어 검사기 자체" python3 scripts/test_check_screen_language.py
  step "이미지 문맥 해시(건너뛰기)" python3 scripts/test_image_context.py
  step "ghcr 정리가 살아 있는 커밋을 남긴다" python3 scripts/test_ghcr_prune.py
  step "배포 이미지 스크립트(건너뛰기·e2e 태그)" python3 scripts/test_ci_images.py
  step "백엔드 오류 문구 언어" python3 scripts/check_backend_error_language.py
  step "시험의 고정 대기 금지" python3 scripts/check_test_waits.py
  step "고정 대기 검사기 자체" python3 scripts/test_check_test_waits.py
  step "시험의 현재 시각 검사(백엔드·프런트)" python3 scripts/check_test_clock.py
  step "현재 시각 검사기 자체" python3 scripts/test_check_test_clock.py
  step "dev-server 메모리 여유 검사" python3 scripts/test_dev_server.py
  step "dev-env 오프셋 지정" python3 scripts/test_dev_env.py
  step "e2e 고아 걷기" python3 scripts/test_e2e_reap.py
  step "워크트리 지우기·dev 고아 걷기" python3 scripts/test_worktree_rm.py
  step "앱 진입점의 backend 대기" python3 scripts/test_wait_for_backend.py
  step "ci-red 알림 담당 지정" python3 scripts/test_ci_issue.py
  step "pytest 조각 나누기" python3 scripts/test_pytest_shards.py
  step "시험 시간 요약" python3 scripts/test_ci_test_summary.py
fi
if want web; then
  for pkg in packages/bff-shared packages/bff-client packages/markdown packages/banned-words; do
    step "단위 시험 $pkg" pnpm --dir "$pkg" run test
  done
  # 타입 검사는 배경에서 단위 시험과 겹쳐 돈다 — 출력은 모았다가 끝에 쏟고, 실패는 종료 코드로 받는다
  (
    failed=0
    for app in frontend operator classroom; do
      step "타입 검사 $app" pnpm --dir "$app" run typecheck
    done
    exit "$failed"
  ) >test-results/typecheck.log 2>&1 &
  typecheck_pid=$!
  for app in frontend operator classroom; do
    step "단위 시험 $app" pnpm --dir "$app" run test:unit
  done
  wait "$typecheck_pid" || failed=1
  cat test-results/typecheck.log
fi

echo
cat "$summary"
exit "$failed"
