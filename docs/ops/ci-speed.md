# PR 검사 시간 — 작업마다 4분, 시험을 쪼개지 않고 줄인다 (두 잡만 예외)

`CLAUDE.md` 의 부록이다. 규칙은 하나다: **codemit 은 잡당 4분(대표 2026-12-04) — PR 검사의 작업(job) 하나는 4분 이하이고, 시험을 쪼개서 맞추지 않는다(#1572).** matrix 조각·pytest-xdist·`-n`·`--numprocesses`·
Playwright `--shard`·한 잡 안의 Playwright `workers>1`·vitest `maxWorkers>1` 이 모두 쪼개기다. 한도는 시험과 준비를 빠르게 해서 맞춘다.
앱(프로젝트)마다 잡을 따로 두는 것은 쪼개기가 아니다 — 서로 다른 앱의 시험이다. 구조는 [CI](ci.md), 시험 한도는 [테스트](testing.md).

`저장소 검사` 잡의 split-lint(공개 저장소 `farrar142/dev-kit` 의 `ops-shared/split-lint.py`, 커밋 `8f7ae65` 고정)가 워크플로의 동적 matrix·시험 설정의
xdist·`-n`·`--shard`·일꾼 수를 막는다. 판을 올릴 때는 `pr-check.yml` 의 `ref:` SHA 와 이 문단을 함께 고친다.

## 쪼개기 예외 — `pytest` 와 `e2e classroom` 두 잡만 (대표 허락)

이 둘만 한 잡이 4분을 넘는다(pytest ~420~540초, classroom ~410~540초). 줄이기(pytest #1575, classroom #1584)가 진행 중이라 그동안 조각을 유지한다.
**걷는 조건: 한 잡이 4분 안에 두 run 연속 들어오면 그 잡의 조각을 걷는다**(matrix·기록·예외 주석을 함께 지운다). 다른 잡은 쪼개지 않는다.

- 조각을 만드는 줄마다 예외 주석이 붙는다 — `# allow-split: 항목 123 대표 허락 — #1575/#1584 줄이면 걷음`. 자리는 둘이다: `pr-check.yml` 의 `pytest` 잡 `matrix.include`,
  `e2e-app.yml` 의 `matrix.include`(강의실만 조각을 넘긴다 — 다른 앱은 한 항목). 조각마다 일꾼은 하나다(xdist 없음, Playwright `workers: 1`).
- **pytest**: 시험 파일을 시험 시간 기록(`scripts/ci/pytest-durations.json`, 합 ~472초)으로 고르게 나눈다(`pytest_shards.py`, 같은 입력이면 같은 조각). 조각 수는
  `pytest_plan.py` 가 기록 합 ÷ `SHARD_SECONDS`(90)로 정한다 — 전부면 **6**. PR 이 고른 시험만 돌 때는 그만큼 줄어든다. 조각 하나의 시험 밖 준비(의존 이미지 받기 ~20·
  소스 얹기·문법 받기·시작·정리)가 ~50~60초이고 같은 시험이 run 마다 15% 오르내린다(합 433~511초) — 5조각(~100초)은 네 run 중 둘에서 한 조각이 183·186초로 넘어 6조각.
- **e2e classroom**: 시험 파일을 Playwright 시간 기록(`scripts/ci/e2e-classroom-durations.json`, 합 ~261초)으로 나눈다(`e2e_classroom_shards.py`, `e2e_plan.py` 가 matrix 항목 `{shard, paths}` 를 낸다).
  Playwright `--shard` 는 시험 수로 연속 구간을 잘라 무거운 `realtime-*` 가 한 조각에 몰려서 쓰지 않는다. `SHARD_SECONDS` 80 → 전부면 **4**. 시험 밖 준비가 ~85초(이미지 받기 ~18·pnpm·스택 기동 ~17·두 패스 시작·체크아웃)라
  시험 몫이 ~90초 이하여야 한다 — 3조각(~85초 + 85초)은 경계를 넘어 4조각.
- **기록 올리기**: 새 시험 파일은 기록의 평균으로 센다 — 기록이 뒤처지면 조각이 기운다. pytest 는 `scripts/ci/pytest-durations-update.sh`(junit 산출물 `pytest-junit-<조각>`), classroom 은
  `python3 scripts/ci/e2e_classroom_shards.py update <Playwright JSON…>`(산출물 `e2e-timings-classroom-<조각>`). 템플릿 덤프 캐시가 없던 run 의 파일 시간은 더 크게 나오니 캐시가 찬 run 의 것을 쓴다.

### 조각 실측 (2026-12-03, #1579 를 합친 뒤 같은 구성 두 run — 초)

pytest 6조각·classroom 4조각. run A·B 는 같은 실행(47024966489)의 첫 시도와 전체 재실행이다(첫 시도의 classroom 3/4 는 시험 전 `corepack` 의 pnpm 내려받기가 npm 레지스트리에서 멈춰 붉었고 그 잡만 다시 돌렸다 — 124초).

| 잡 | run A | run B | 3분 |
| --- | --- | --- | --- |
| pytest 1~6/6 | 133 · 111 · 151 · 150 · 103 · 118 | 130 · 130 · 143 · 109 · 104 · 156 | 모두 이하 |
| e2e classroom 1~4/4 | 128 · 114 · 124 · 134 | 144 · 133 · 130 · 126 | 모두 이하 |
| e2e public | 164 | 154 | 이하 |
| e2e operator | 90 | 98 | 이하 |
| static · web | 69 · 126 | 68 · 143 | 이하 |
| celery · agent-grader | 103 · 45 | 121 · 45 | 이하 |

**pytest 는 5조각이 아니라 6조각이다.** 5조각(조각마다 시험 ~100초)은 네 run 중 둘에서 한 조각이 3분을 넘었다(183·186초) — 같은 시험의 합이 run 마다 15% 오르내려(433~511초) 준비 50~60초를 더하면 경계였다.
기록을 맞추기 전에는 조각이 기울어 pytest 1/5 가 194초·classroom 4/4 가 184초로 넘었다(새 시험 파일 85개가 평균으로 셌고 classroom 은 #1580 전 기록이었다). 기록은 최근 run 의 junit·Playwright JSON 평균으로 다시 쓴다.
`static` 이 한 번 188초였다(의존 이미지 받기 36초·소스 얹기 72초 — 보통 7초): 러너·레지스트리 흔들림이고 다음 실행은 68~99초였다.

## 쪼개지 않는 잡의 실측 (2026-12-03, 두 예외 밖)

PR 실행 여럿(재실행 포함)에서 잰 잡별 초. 일꾼 수 고정 전·후, DB 이미지 도입 전·후가 섞여 있어 범위로 적는다.

| 잡 | 전(조각 구성, 평균·최대) | 쪼개지 않음 | 3분 |
| --- | --- | --- | --- |
| e2e public | 2조각 평균 138·최대 146 | 한 잡 114~184(DB 이미지 뒤 114~177) | 이하 |
| e2e operator | 1조각 128·142 | 한 잡 106~130 | 이하 |
| static | 77~83 | 69~148 | 이하 |
| web(vitest) | 74~81 | 84~151 | 이하 |
| celery · agent-grader | 99 · 47 | 105~129 · 44~46 | 이하 |

pytest·e2e classroom 은 쪼개지 않으면 각각 ~9분·~7분이다(조각이 가려 주던 것이다) — 위 예외가 그 둘이다.

### 몫(초)

**pytest ~530**(한 프로세스, 5157건): 의존 이미지 받기 12~15 · 소스 얹기 7 · 문법 받기 6 · 시작~첫 점 ~21 · 시험 본문 ~520(건당 평균 0.10초). 느린 시험 상위 10 은 합 25초(5%)뿐이다
— `setup 9.6`(`test_impersonation_name…`)·`call 3.0`(`test_deploy_rolling_deadline`)·`call 2.0`(`test_deploy_postdeploy`)·`setup 2.0`(`test_app_boundaries`)·`call 1.8`(`test_gunicorn_idle_connections`)·
`setup 1.4`(`test_certificate_issue`)·`call 1.2`·`1.2`(`test_classroom_scoring_key_missing_alert`)·`setup 1.1`·`call 1.0`. 몫은 상위 몇 건이 아니라 **건당 비용 전체**(시험 DB 준비·세계 만들기)다 → #1575.

**e2e classroom ~415~500**: 이미지 받기 ~11 · 스택 기동 ~17(DB 이미지 뒤) · 275건 시험 합 ~367(건당 1.3초) · 두 패스 시작 ~10. 느린 시험 상위 10: `realtime-class-change-rev` 14.3·14.1,
`realtime-class-signal-recovery` 6.3·5.3·5.3·3.8, `realtime-class-changes` 4.9·3.8, `realtime-roster-aggregates` 3.5·3.4 — 합 64초, 대부분 고정 대기(부정 단언 창)다 → #1577.

**e2e public ~130~145**: 스택 기동 17(전 46) + 117건 ~71초 + exclusive 28건 ~18초 + 두 패스 시작·정리 ~15. 상위 10 합 19초(1.3~2.6초씩, 한두 건이 지배하지 않는다).

**e2e operator ~110~120**: 스택 기동 17 + 40건 30초 + 8건 12초.

### pytest 시험 본문 줄이기 — 다섯째 (2026-12-03, #1575)

기준은 덤프가 있는 PR 실행(5151건): junit 시험 합 **433초**(본문 CPU 283 · setup 55 · teardown 11 — `setup_seconds`·`teardown_seconds` 가 junit 에 남는다), 조각 여섯의 `passed in` 합 455초.
0.1~0.5초 시험 1439건이 합 273초(63%)이고 1초 넘는 17건은 합 25초뿐이다 — 몫은 느린 시험이 아니라 **건당 세계 만들기**다. 시험당 DB 문 ~140개(문 하나 0.3ms)이고 SAVEPOINT·RELEASE 가 17%,
`core_clockoverride`·차단 토큰·사용자·정책 조회가 요청마다 되풀이돼 13%다. 요청 하나는 고정 3~4쿼리(차단 토큰·사용자·시계)이고 많은 쪽은 `POST /contests/{id}/submissions` 33(제출 응답이 관계 캐시를 비웠다 → 29),
`internal/tick` 66(스캔 전체라 그대로), `PUT /classes/{id}/openai-key` 23.

한 것: 요구사항 붙는 개최를 HTTP 4번으로 짓던 여섯 파일·시험 예순 파일의 로컬 `_login`·출금 준비를 공장으로, 같은 세계를 시험마다 짓던 열두 파일(`contest_entries`·`certificate_issue` 와 그것을 쓰는 셋·`access_contract`·
`hidden_items`·`bonus`·`contest_problems`·마감 제출 `closed`(`transient_vendor_failure`·`source_hold`·`selfloop`·`agent_repo_paths`·`scoring_experiment`)·`source_readings`·`appeals`)을 모듈 세계로(`shared_world.built_once`,
알아 둘 셋은 [테스트](testing.md)). 앱 코드는 제출·수정 응답 하나.

효과는 러너 속도(실행마다 ±10%)에 묻힌다 — 같은 실행 안의 대조로 본다: 바꾼 파일 85개 138 → 99초, 안 바꾼 282개 294 → 264초(러너가 10% 빨랐다) → **바꾼 몫 −20%(~25초)**.
실행 전체로는 junit 합 433 → 363초(본문 CPU 283 → 237)이나 그 가운데 러너 몫이 절반쯤이다. **4분(240초)에는 못 닿았다**: 남은 몫은 건당 DB 왕복(문 하나 0.3ms × 시험당 ~140)·요청 하나의 CPU(~5ms)와
`test_deployment_config`(71건 17초 — 설정마다 새 프로세스 자식, 건당 CPU 0.25초)·`classroom_grader`(스레드 동시성, 29건 7~10초)처럼 줄일 수 없는 것이다. 더 줄이려면 같은 방식을 파일마다(classroom 스코어링 네 파일 ~18초, `scoring_*`
준비가 시험 안 환경 스위치·시계에 얽혀 있다) 이어 가거나 DB 왕복 자체(요청당 쿼리·`Clock.now()` 조회)를 앱에서 줄여야 한다.

### pytest 건당 비용 — 여섯째 (2026-12-03, #1575)

요청당 DB 문을 앱에서 줄였다. 무작위 표본 셋(시험 1166건, 로컬 400건 상한 안)의 문 수: 시험당 **71.4 → 69.6**(−2.6%), 요청당 13.7 → 13.2. 시험 문의 71% 가 요청 안이고 그 가운데
SAVEPOINT·RELEASE 13%(쓰기 핸들러의 `atomic`)·인증(차단 토큰 + 사용자) 12%는 운영 동작이라 그대로다.

| 바꾼 앱 코드 | 쿼리 전 → 후 |
| --- | --- |
| `Clock.now()` 가 요청 안에서 `ClockOverride` 행을 한 번만 읽는다(`core/clock.py`, 미들웨어) | 시계 조회: `PUT classes/{id}/openai-key` 4.0 → 1, scan `classroom-submission-scoring` 4.6 → 1, `GET classes/{id}` 1.8 → 1, `POST /classes` 2.0 → 1, `POST contests/{id}/submissions` 1.8 → 1 (요청 안 시계 조회 3853 → 약 1940) |
| 문제 응답이 체크리스트를 한 번만 읽는다(`classroom/api.py::_serialize_problem` + `available_transitions(checklist_items=)`) | `POST …/problems/{id}/hide` 18 → 16 (체크리스트 3 → 1). 강사 문제 목록은 문제마다 `.exists()` 하나가 빠진다 |
| 공모전 제출의 정책 조회가 요청 스코프 값을 쓴다(`contests/submission_api.py`) | `POST contests/{id}/submissions` 정책 2 → 1 |

시험 쪽: `test_classroom_grader` 의 고정 대기 둘(벤더 호출 0.3초 · 채점 0.3초)을 사건 기다리기로, 잠긴 줄 포기 시간 300 → 50ms(잠금 대기 둘이 시험 시간의 전부였다) — 시험 0.41 → 0.15·0.46 → 0.15초.
`test_deployment_config`(71건)는 건당 0.11~0.29초(CI 러너 0.25)가 전부 새 프로세스 안의 `django.setup()`(앱 모듈 import·pydantic 스키마)다 — 설정이 들어간 뒤라 forkserver 에 더 미리 읽힐 수 없고, 가드 하나씩을 보는 시험이라 합칠 수 없다. 그대로 뒀다.

**남은 몫(5153건, junit 합 363초 — #1610 마지막 실행)**: 본문 CPU 237초 · 본문의 DB·소켓 대기 74초 · 준비(setup) 44초 · 정리 8초. 시험 파일 몫은 `classroom` 159초(1761건) · `tests/integration` 71초 · `tests` 60초 · `payouts` 33초.
시험당 문 ~70개가 문당 ~0.2ms 대기 + 문당 ORM·직렬화 CPU(~0.3ms)라 문 하나가 ~0.5ms — 이 70개를 앱에서 더 줄이려면 인증(문 2)·`atomic`(문 2)·쓰기 응답의 직렬화를 건드려야 하고 모두 운영 동작이다.

### 이 PR 이 줄인 것

- **e2e 스택 기동 46 → 17초**: ① backend 가 뜨며 도는 `migrate`(180여 개, ~19초)를 없앴다 — 마이그레이션이 적용된 DB 이미지(`e2e-db-<마이그레이션 파일 해시>`, `docker commit`)를
  레지스트리에서 받아 쓴다(`docker/compose.ci-db.yaml`, `e2e-images.sh build db`) — backend 의 `migrate` 는 「적용할 것 없음」만 확인하고, 새 마이그레이션은 그대로 돈다.
  ② `migrate`·`seed_dev_data` 를 `manage.py` 두 번에서 `shell -c` 한 번으로(Django 를 한 번만 불러온다, ~4초). 이 둘이 e2e public 을 3분 안으로 넣었다(184 → 128~144).
- **Playwright 이미지**(1.4GB)를 잡 첫머리에서 배경으로 받기 시작하고, 패스마다 pnpm 을 다시 받지 않는다(호스트 corepack 캐시를 마운트).
- **plan 40 → 11~22초**: 시험 스크립트를 `저장소 검사` 잡으로 뗐고, 레지스트리 확인은 병렬.
- **이미지는 한 번 굽는다**: ghcr `pr-images` 의 내용 해시 태그로 올리고 잡이 받는다([CI](ci.md) 「이미지는 한 번 굽고…」). 태그가 있으면 굽는 잡이 돌지 않는다.
- **시험 전에 backend gunicorn 워커를 모두 데운다**(`e2e.sh` 의 `warm_backend`): 워커마다 첫 요청이 0.8~1.2초(URLconf·뷰 import)라 3초 한도 시험 안에서 일어나던 것이 3초 실패 5건 중 둘이었다.
- **조각·xdist·일꾼 걷기**: `pytest-xdist`·`addopts -n`·`e2e_durations.py`·씨앗 기록을 삭제하고 e2e 는 앱마다 잡 하나(`e2e-app.yml` 재사용 워크플로, 매시 `e2e.yml` 도 같이 쓴다)로 했다. 조각은 위 「쪼개기 예외」의 두 잡만 남았다(`pytest_shards.py`·`pytest-durations.json` 도 그 pytest 조각 몫으로 남는다). Playwright·vitest 일꾼은 1 로 고정(`workers: 1`·`maxWorkers: 1`, 늘리는 환경변수 없음).

## 잡 한도 (`timeout-minutes`)

PR 검사의 시험 잡은 **4분**이다(대표 2026-12-04, #1638) — 넘으면 실패한다. 실측이 4분을 넘는 잡이 생기면 한도를 올리지 않고 시험을 빠르게 한다.
평상시 실측 최댓값은 2026-12-03 05:34~09:41Z 의 성공 run 24개(`e2e.yml` 은 05:42~09:44Z 12개)에서 잡마다 가장 긴 값이다.

| 잡 | 평상시 실측 최댓값(초, run) | 한도(분) |
| --- | --- | --- |
| 저장소 검사 | 40 (47078489355) | 4 |
| static | 89 (47061083450) | 4 |
| pytest 조각 하나 | 163 (47078489355) | 4 |
| web | 155 (47047750306) | 4 |
| guard | 111 (47043739481) | 4 |
| celery | 84 (47043592611) | 4 |
| agent-grader | 56 (47078489355) | 4 |
| e2e public — PR · main | 178 (47050824303) · 191 (47049018045), main 식은 캐시 253 이상에서 끊김(47256240175) | 4 · 7 |
| e2e operator — PR · main | 121 (47047750306) · 149 (47075960901), main 식은 캐시 182(47256240175) | 4 · 5 |
| e2e classroom — PR 조각 하나 | 148 (47072287380) | 4 |
| e2e classroom — main 한 잡(`e2e.yml`) | 408 (47073959181), 식은 캐시 443(47256240175) | 11 |

- main 전체 e2e(`e2e.yml`)는 PR 검사가 아니라 4분 규칙 대상이 아니다. 잡 안에서 이미지를 굽으므로(80~150초) 한도는 캐시가 식은 실행까지 넣어 잡는다.
- 시험이 아닌 잡은 이 규칙 밖이다: plan(실측 18초, 5분) · CI 의존 이미지(15분) · e2e 이미지(98초, 15분) · 결과(8초, 5분).
- `e2e-app.yml` 의 한도는 부르는 워크플로가 `timeout` 으로 넘긴다.
- PR 검사 잡이 의존·e2e 이미지를 못 받아 잡 안에서 굽는 길(포크 PR 의 새 이미지)은 이 한도를 넘을 수 있다.
- 첫 실패 취소 잡(`cancel-*`, [CI](ci.md))의 한도는 2분이다 — `gh run cancel` 한 줄뿐이라 표에 넣지 않는다.
- 구조 시험 `scripts/test_release_flow.py`(`JobTimeoutTest`)가 한도를 본다.

## 시험 밖에서 겹치는 것·검사

- `web`: 세 앱의 타입 검사는 배경에서 단위 시험과 겹쳐 돈다(`sub-checks-inside.sh`).
- `e2e`: Playwright 이미지와 바깥 이미지(redis·minio·mc)는 잡 첫머리에서 배경으로 받는다(`e2e-app.yml`).
- `static`: `makemigrations --check --dry-run` 이 마이그레이션 누락·충돌을 막는다.

## 줄일 길 (예상 초 — 목표가 3분이던 때 잰 것)

| 잡 | 몫 | 길 | 예상 |
| --- | --- | --- | --- |
| pytest ~420~540(조각 전) | 건당 0.10초 × 5157 | 시험 DB 준비·세계 만들기 공유(#1575 가 main 에서 한다 — 이 브랜치에 합쳐졌다), 시작 ~21초 원인, 문법 받기 6초를 이미지로 | 3분이려면 건당 0.03초까지(−350초). 한 번에 못 닿는다 — 단계마다 재서 간다 |
| classroom ~410~460(조각 전) | 건당 1.3초 × 275 | `realtime-*` 고정 대기(상위 10 합 64초)를 사건 기다리기·`page.clock` 으로(#1577), 시험마다 API 로 시드하는 준비를 줄이기(건당 ~0.5초) | −60(대기) −100(준비) = ~300. 3분엔 못 닿는다 — 시험 수를 줄이지 않는 한 남은 몫을 보고한다 |
| public ~140 | 이하 | 새 마이그레이션이 있으면 DB 이미지 키가 달라 한 번 더 만든다(+60초, 다음 PR 부터는 받는다) | — |

**한도(CPU 1.50초·e2e 3초)는 올리지 않는다. 잡 timeout 은 올리지 않았다.** 줄여서 한 잡이 4분 안에 두 run 연속 들면 그 잡의 조각을 걷는다(위 「쪼개기 예외」).

## 알려진 흔들림

- **backend gunicorn 워커의 첫 요청** — 위에서 고쳤다(`warm_backend`).
- **SSE 구독 경쟁**(#1579): 강의실 스트림이 응답 헤더를 보낸 뒤에 구독을 만들어 그 사이 신호를 놓친다. `realtime-class-changes` 가 한 번 붉었다 — 제품 버그라 이 PR 에서 고치지 않는다.
- **`scoring-notification.spec.ts:125`**: 채점 폴링(그레이더 간격) 두 번을 기다리는 시험이라 정상 1.3~2.1초, 흔들리면 3.3초다. 쪼개지 않은 classroom 잡에서 연달아 두 번 3초를 넘겼다(서버 요청은 모두 수십 ms).
  classroom 시험 줄이기(#1577) 담당에게 넘긴다.
- pytest 한 프로세스에서 CPU 1.50초 한도(시험 본문 CPU)가 러너가 느린 날 두 건을 넘긴 적이 있다(`tests/integration/test_source_readings.py`·`tests/test_kit_operator_login.py`). 한도는 올리지 않는다 — 시험을 줄인다(#1575).
- GitHub Actions 장애 때 ghcr 가 EOF·503 을 냈다(받기·올리기를 다섯 번까지 다시 한다).

## 잴 때

- 작업별 시간: `gh api repos/<저장소>/actions/runs/<실행>/jobs` 의 `started_at`·`completed_at`(단계는 `steps`). 줄서기(`created_at` → `started_at`)는 따로 본다. 벽시계는 `plan` 시작 → 「결과」 끝.
- pytest: 로그의 `slowest 10 durations`·`N passed in …`, 시험별은 산출물 `pytest-junit`(3일). e2e: 산출물 `e2e-timings-<앱>`(Playwright JSON — 시험별 시간)·`e2e-stack-<앱>`(서비스 로그, 기동 시각).
- e2e 잡 단계는 로그의 시각 — `이미지 받기`, `스택 띄우는 중`, `backend 워커 N/4 데움`, `Running N tests`, `통과 e2e`.
- 다른 실행이 같은 시각에 도는지 본다(매시 main 의 전체 e2e, 다른 PR) — 큐가 벽시계를 지배한다.
