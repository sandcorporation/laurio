# 테스트

`CLAUDE.md` 의 부록이다 — 거기서 앵커로 가리키고, 같은 「지금」을 말한다.

운영에서 Operator 세션은 실제 Redis 에 산다(#43, ADR-0018). **다만 테스트는 그렇지
않다** — 세션 캐시가 LocMem 이라 pytest 에는 `db` 하나면 된다(아래 「테스트는 서로를
밟지 않는다」). 인프라는 compose 가 주고 pytest 는 호스트에서 붙는 구조는 그대로다.

**HTTP가 유일한 시임이다.** 테스트는 마운트된 django-ninja API를 전체 요청 스택(URLconf +
미들웨어 + 라우터)을 통해 호출한다. 모델 메서드나 서비스 클래스를 직접 부르지 않고, 라우터를
직접 호출하는 `ninja.testing.TestClient`도 쓰지 않는다 — 미들웨어를 건너뛰기 때문이다.
**시험이 검사하는 요청만 시임이다 — 그 앞의 준비는 공장이 짓는다**(#1575, `tests/world_factory.py`). 시험 본문의 대상 요청은
언제나 HTTP 다. 그 앞의 세계 짓기(가입·본인확인·개최·결제·제출·마감·선정·인수 확인)는 서비스 함수·ORM 으로 짓는다 — HTTP 로 지으면
요청 서른 개 가까이(요청당 7~13ms)가 시험마다 돌았다. 공장이 뷰와 같은 행을 남기는지는 `tests/integration/test_world_factory.py`
가 같은 흐름을 두 길로 지어 모든 테이블을 대조한다 — 뷰가 행을 더하거나 값을 바꾸면 거기서 빨갛고, 그때 공장을 따라 고친다.
요구사항이 붙는 개최도 공장이 같은 행으로 짓는다(`published_contest(requirements=…)`, 대조는 `test_world_factory.py` 의 두 번째 시험 — 요구사항 번호를 읽도록 공개 상세 GET 한 번만 남는다). 서비스 함수가 없고
로직이 뷰 안에만 있는 준비는 HTTP 로 남긴다(자가 응답이 붙는 제출 — `_submit` 이 응답이 있으면 `*_over_http` 로 넘어간다). 공장의 마감은 마감 스캔(`contest-close`)만
돌린다 — 틱 전체가 남기는 부산물(채점 시도·경보 상태·색인 진행 표시)에 기대는 시험은 틱을 직접 쏜다.
강의실도 같다(#1575) — 클래스 만들기·문제 만들기·체크리스트·열기·참여는 `tests/classroom_scenarios.py` 의 `create_class`·`create_open_problem`·`join_class` 가
뷰가 부르는 서비스 함수(`class_authoring.create_class`·`problem_authoring.create_problem`/`add_checklist_item`·`execute_transition`)와 참여 ORM 으로 짓고
(`tests/world_factory.py` 「강의실」, 대조는 `tests/integration/test_classroom_factory.py`), 채점 키 저장(뷰 안의 `_save_vendor_key`)·로그인·공동 강사 초대·
소유권 이전·제출·채점 스캔은 HTTP 로 그대로다. 그 요청 자체를 검사하는 시험(클래스 만들기·가입)은 `client.post` 로 직접 부르거나 `join()` 을 쓴다.

시간은 시임이 아니라 주입 가능한 의존성이다(티켓 02, ADR-0003).

**시험은 지금을 시험 시계에서만 얻는다**(#1550). `from tests import clock` 의 `clock.now()`·`clock.today()`
가 앱이 보는 지금이고, 시각을 정해야 하는 시험은 fixture `clock`(`backend/conftest.py`)을 받아
`clock.set(T0)`·`clock.advance(days=6)` 로 옮긴다 — fixture 가 `django.utils.timezone.now` 를 멈춰 앱의
`Clock.now()`(ClockOverride 가 없을 때)·`timezone.now()`·`auto_now` 가 함께 따라온다(`tests/clock.py`).
`ClockOverride` 만 채우면 `timezone.now()` 를 부르는 앱 코드는 실제 시각에 남는다 — #1549 의 날짜 폭탄이
그 틈이었다. 시험 경로(`tests/` 안·`test_*.py`·`conftest.py`)의 `datetime.now`·`utcnow`·`today`,
`date.today`, `timezone.now`, 인자 없는 `timezone.localdate()`·`localtime()`, `time.time` 직접 호출은
`scripts/check_test_clock.py` 가 커밋 훅과 PR 검사(static)에서 막는다. 실제 시각이어야 하는 것(TLS
인증서 유효기간, 벽시계로 세는 운영 지표 기록기)만 그 줄 끝에 `# noqa: TID251 - <까닭>`.

**프런트 시험도 같은 검사가 본다**(#1639). `*.test.ts(x)`·`*.spec.ts(x)`·`e2e/`·`test/` 에서 인자 없는 `new Date()`·`Date()`·`Date.now()` 를
쓰는데 그 **파일**에 `vi.useFakeTimers`·`vi.setSystemTime`·`page.clock` 이 없으면 실패한다(AST 파서가 없어 판정은 파일 단위다).
템플릿의 `${Date.now()}`(겹치지 않는 이름)는 세지 않는다. 결과에 닿지 않는 사용만 스크립트의 `FRONTEND_ALLOWED` 에 (건수, 까닭)으로 적는다 —
건수는 줄기만 한다.

**요청 안에서 `Clock.now()` 는 `ClockOverride` 행을 한 번만 읽는다**(#1575 여섯째, `core/clock.py` 의 `ClockRequestScopeMiddleware`).
행이 비었거나 값이 없으면 부를 때마다 `timezone.now()` 를 새로 읽고, 값이 있으면 그 값이다 — 시각의 뜻은 그대로다.
요청 밖(시험 본문·스캔)은 부를 때마다 읽는다. 요청 **한가운데서** 행을 `.update()`(신호 없음)로 바꾸면 그 요청은 처음 본
값을 본다 — 모델 `save`·`delete` 는 범위를 비운다. 시험은 요청 사이에서만 시계를 만진다.

**시험은 앱 폴더에 산다**(#1087). 세 자리다:

| 자리 | 무엇 | 주소(`ROOT_URLCONF`) |
| --- | --- | --- |
| `backend/<앱>/tests/` | 닿는 앱이 그 앱과 그 앱이 쓰는 아래 앱(`app_deps.toml` 의 `uses` 닫힘)뿐인 시험 | `<앱>.tests.urls` — 그 앱과 아래 앱의 라우터만 |
| `backend/tests/integration/` | 옆 앱·위 앱에 닿는 앱 사이 흐름 | 전체(`config.urls`) |
| `backend/tests/` | 저장소 구조 시험(경계·배포 구성 등)과 전체 주소에 기대는 시험, 그리고 헬퍼 | 전체 |

- 앱 시험의 주소는 `backend/conftest.py` 의 모듈 픽스처가 바꾼다 — 강의실 시험이 로그인(accounts)을 부르는 것은
  되고, 위 앱·옆 앱의 주소는 404 다. 404 가 나면 그 시험은 통합이다.
- 라우터·뷰가 어느 주소에 붙는지는 `backend/config/routes.py` 표 하나다. `config/api.py`·`config/urls.py` 와
  `tests/app_urls.py`(앱 시험 주소)가 같은 표를 읽는다. 라우터를 더하면 이 표에 더한다.
- 픽스처·훅은 `backend/conftest.py`(루트)에 있고, 한 앱의 여러 파일이 같은 몸으로 쓰는 픽스처는 그 앱의
  `tests/conftest.py` 에 둔다(autouse 가 아닌 것으로 — 켜는 파일이 `usefixtures` 로 고른다). 헬퍼(`tests/classroom_scenarios.py` 등)는 `from tests.… import`
  로 그대로 쓴다.
- 시험 파일의 자리(앱 폴더·`tests/integration/`·`tests/`)는 사람이 정한다 — 한 앱만 보는 시험은 앱 폴더, 여러 앱·배포·설정 시험은 공용이다.
  `scripts/tests_layout.py` 는 옮기지 않고 파일이 닿는 앱(import·부르는 주소)만 읽어 선택 실행(`pytest_plan.py`)에 준다.
  정적으로 안 보이는 파일은 그 스크립트의 `OVERRIDES` 에 적으면 늘 돈다.

**`backend` pytest를 dev 컨테이너 안에서 돌리지 마라.** `docker compose -f
docker/compose.dev.yaml exec backend uv run pytest`(또는 컨테이너 안 셸에서 직접)로
돌리면 12건 안팎이 실패한다 — 회귀가 아니라 어댑터 불일치다. 테스트는
`STORAGE_BACKEND=fake`(기본값)를 기대하는데, dev compose의 backend 서비스는
`STORAGE_BACKEND=s3`로 실제 MinIO를 물려서 띄운다(업로드 e2e가 실물 스토리지를
쳐야 하기 때문 — FE-09, #34). backend 이미지에는 dev 의존(pytest)도 없다(운영 이미지와 같다). 항상 호스트에서 돌린다:

```bash
scripts/test.sh backend tests/test_x.py   # 호스트에서 돈다 — 포트는 dev-env.sh 가 고른다
```

macOS 기본 환경(bash 3.2, `nproc`·`taskset`·`flock` 없음)에서도 같은 명령이 돈다 —
코어 수는 `sysctl`, 칸은 디렉터리 잠금으로 잡고 CPU 고정은 건너뛴다(#1006).
mac 에서만 다르게 하는 것(#1419): `scripts/test.sh backend` 가 `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib`(WeasyPrint 가
`brew install pango` 의 libgobject 를 찾는다)·진짜 git(`xcrun -f git`, `/usr/bin/git` 껍데기는 실행마다 CPU 가 2.5배)을 앞에 두고,
tree-sitter 문법을 미리 받는다(캐시가 빈 머신). 시험 하나 CPU 한도는 mac 에서 1.25배다(프로세스 띄우기가 비싸다 — `conftest.py`).
mac 의 tree-sitter 캐시는 `~/Library/Caches` 라 `XDG_CACHE_HOME` 으로 못 비운다 — `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR` 로 비운다.

**강의실 컴포넌트 시험(ADR-0086).** `classroom/test/**/*.test.tsx` — jsdom, `pnpm --filter codemit-classroom exec vitest run --project components [파일]`
(`pnpm test:unit` 이 순수 함수 시임 `pure` 와 함께 돈다). 일꾼은 하나고(`maxWorkers: 1`, 쪼개지 않는다) 한도는 다른 vitest 와 같다. 규칙:
**응답은 `test/fixtures.ts` 의 스키마 타입 자료로만 만든다**(`@codemit/bff-client/schema` — 손으로 쓴 임의 객체로 단언을 약하게 만들지 않는다) —
백엔드가 늘 주는 `null` 도 그대로 적는다. `test/bff.ts` 의 `mockBff()` 가 `fetch` 를 가로채고, 등록하지 않은 요청은 시험을 실패시킨다.
화면은 `renderScreen()`(`test/render.tsx`)으로 그린다 — `BusyGuard`·`MeProvider`·`EventStreamProvider` 로 감싸고 주소는 `route` 로 정한다.
jsdom 이 못 보는 단언(레이아웃·`toBeInViewport`·CSS·`document.title` 의 SSR·화면 캡처)과 신호(SSE)가 있어야 하는 단언은 옮기지 않고 e2e 에 둔다.

**로컬 시험 고르기 — `scripts/test.sh affected`(#1330).** 바뀐 파일(기준 커밋 뒤의 커밋·커밋하지 않은 변경·새 파일)에서
백엔드·vitest·e2e 를 골라 돈다. `--list` 는 고르기만, `--only backend,vitest,e2e` 로 좁힌다. 기준을 주지 않으면
`origin/main`·`origin/spec/*` 가운데 HEAD 와 가장 가까운 것이다. 고른 시험마다 까닭이 한 줄 붙고, 고르지 못한 것은
`!` 줄로 말한다. PR 검사의 고르기(`pytest_plan.py`·`e2e_plan.py`, 앱 단위로 넓다)와 따로다 — 이쪽은 파일 단위로 좁다.

| 종류 | 고르는 것 |
| --- | --- |
| 백엔드 1단 | 바뀐 시험 파일 · 가드 시험(`scripts/affected_tests.py` 의 `GUARDS` 표 — 소스를 훑거나 선언·계약을 대조하는 시험, 파일 또는 가드인 함수만) |
| 백엔드 2단 | 바뀐 모듈을 import 하거나 경로 문자열로 가리키는 시험. 1·2단 합이 400개를 넘으면 1단만 돈다 |
| vitest | 바뀐 파일에서 import 를 거꾸로 따라 닿는 `*.test.ts(x)`. 워크스페이스 설정(package.json·tsconfig·vitest.config)이면 그 워크스페이스 전부. `*.gen.ts` 는 고르지 않는다 |
| e2e | 바뀐 스펙 · 바뀐 e2e 도우미를 import 하는 스펙 · 바뀐 화면 파일에서 가장 가까운 `.tsx` 의 `data-testid` 를 쓰거나 가장 가까운 page·layout 의 라우트로 `goto` 하는 스펙 · HTTP 겉면(`api`·`schemas`·`urls`)이 바뀐 백엔드 앱의 e2e 폴더. 스펙을 못 찾거나 루트 레이아웃·middleware 에 닿으면 그 앱의 e2e 전부 |
| 고르지 않음 | 문서 · 공통 경로(`scripts/`·`docker/`·루트 — 가드는 고른다) · 백엔드 안쪽 모듈만 바뀐 때의 e2e — 모두 PR 검사가 넓게 돈다 |

**TDD 순서**: 고칠 자리의 시험을 먼저 쓰고 그 파일만 돈다(`scripts/test.sh backend <파일>`, `pnpm --filter <앱> exec vitest run <파일>`,
`scripts/test.sh e2e <스펙>`) → 초록이 되면 `scripts/test.sh affected` 로 바뀐 파일이 고른 셋을 한 번에 → push. 빠른 되풀이는
`--only backend` 처럼 좁혀도 되지만, push 전 마지막 한 번은 고른 종류를 다 돈다 — pre-push 훅이 그 기록을 본다
([커밋 훅](commit-hooks.md) 「로컬 고르기 기록」).

가드 시험을 새로 만들면 `GUARDS` 에 더한다 — 표의 시험·함수가 사라지면 `tests/test_local_affected_tests.py` 가 빨갛다.
그 시험이 #1305·#1309·#1315·#1328 에서 PR 검사에서야 빨갛던 시험·스펙이 골라지는 것을 붙들고 있다.

로컬 e2e 시간(work, 칸 하나 = 4코어, `class-settings.spec.ts` 한 파일 11시험, 2026-11-23): 스택 없이 시작 **63초**(이미지
층 캐시가 찬 굽기 + 띄우기 + 시험 16초), `CODEMIT_E2E_KEEP=1` 로 남긴 스택에 되풀이 **74초·67초**(시험 10초). 되풀이도
`up --build` 의 캐시 확인과 health 대기를 다시 하므로 거의 줄지 않는다 — 시간의 대부분이 시험 밖이다. 층 캐시가 빈
굽기는 재지 않았다. 흔들림을 보려고 되풀이할 때는 `--repeat-each` 를 쓰지 않는다 — 실행 토큰(`e2eRunId`)이 스위트에
하나라 같은 계정을 다시 켜는 스펙이 「unchanged」로 실패한다(#1333). 스위트 실행을 따로 한다.

dev compose의 `db` 서비스는 호스트 포트로 이미 노출돼 있으므로 호스트의 `uv run
pytest`가 그 DB에 직접 붙는다 — 컨테이너를 거칠 이유가 없다.

**`seed_e2e_*` 관리 명령도 마찬가지다 — 호스트에서 돌린다.** 같은 어댑터 불일치이고,
증상이 훨씬 헷갈린다: 시드는 제출물 소스를 **Fake 스토리지**에 쓰는데 컨테이너의
backend 는 `STORAGE_BACKEND=s3` 로 MinIO 를 물고 있어, 채점 스캔이 그 소스를 못 찾아
(`source_not_found`) Score 를 남기지 않는다. 그러면 시드가 다음 줄에서
**「아직 채점되지 않은 Submission은 이의제기할 수 없습니다」**로 죽는다 — 스토리지
이야기는 어디에도 안 나온다. 실제로 이 오류를 스토리지가 아니라 채점 결함으로 한 번
쫓았다.

```bash
cd backend && CODEMIT_DB_PORT=55432 uv run python manage.py seed_e2e_operator_appeal
```

**`seed_demo_contests` 는 반대다 — 스토리지를 실물로 물려 돌린다**(#253). 이 시드는
제출물 소스를 스토리지에 **실제로 쓰고**, 그 뒤 컨테이너의 backend(=MinIO)가 그것을
읽어 채점한다. fake 로 돌리면 오브젝트가 명령과 함께 사라져 채점이 소스를 못 찾고,
결국 상한에 걸려 **「플랫폼이 채점하지 못했다」 0%** 만 남는다(ADR-0031) — 당시 staging 에서
데모 14건이 통째로 그 상태였다. 시드가 fake 를 감지하면 경고하지만, 처음부터 이렇게
돌린다:

```bash
cd backend && CODEMIT_DB_PORT=55432 \
  STORAGE_BACKEND=s3 STORAGE_BUCKET=codemit-dev \
  STORAGE_ENDPOINT_URL=http://127.0.0.1:19000 \
  STORAGE_PUBLIC_ENDPOINT_URL=http://127.0.0.1:19000 \
  STORAGE_ACCESS_KEY=codemit STORAGE_SECRET_KEY=codemit-secret STORAGE_REGION=us-east-1 \
  uv run python manage.py seed_demo_contests
```

**채점이 한 번 돈 뒤에도 다시 심어진다**(#254, ADR-0064). 시드는
제목 접두어가 아니라 자기만 쓰는 표지 `Contest.is_demo_seed` 로 지울 것을 고르고, 데모
Contest 에 매달린 append-only `Score` 는 `scoring.models.hard_delete_demo_seed_scores`
가 그 표지로 범위를 고정한 채 지운다. #240 의 `hard_delete_e2e_fixture_rows` 는 그대로
배포 환경에서 거부되고, 새 함수는 production 에서 거부된다(시드 자체도 production 을
거부한다). 조건 하나 — 데모 Submission 을 PROTECT 로 잡는 다른 행(배분 몫·이의 판독)이
있으면 시드는 **무엇이 잡고 있는지를 말하며 거절한다**; 그 행은 데모가 실물 돈·심판
경로에 들어갔다는 뜻이라 시드가 조용히 치울 물건이 아니다.

**강의실 데모는 `seed_demo_classroom` 이 심는다 — 그리고 이쪽은 다시 심을 수 있다.**
한 강사 계정에 화면의 갈래가 전부 보이는 한 벌을 만든다(진행중 클래스 둘·보관된 것
하나, 초안과 열린 문제, 내보내진 참여자, 시도가 쌓인 제출과 통과·미통과가 섞인 채점,
사용량이 쌓인 클래스, 공개된 문제·클래스 템플릿). 출력에 가입 링크와 템플릿
공유 코드가 나온다.

**알림도 심는다**(#341) — 참여자에게 시도마다 채점 완료.
채점을 실제로 돌리지 않아 스캔이 알림을 만들 기회가 없었던 자리를, `ClassroomScore`
를 만드는 그 자리마다 스캔(`classroom.scoring`)이 부르는 것과 같은 알림 함수를
불러 채운다 — 문구·링크(#329)가 스캔이 실제로 만드는 것과 같은 모양이 된다.

```bash
cd backend && CODEMIT_DB_PORT=55432 uv run python manage.py seed_demo_classroom --email <계정>
```

`--many-notifications` 를 주면 `demo-classroom-1@example.com` 의 알림이 60건이 된다(2주차 시도를 늘린다, #1380) —
알림 화면의 「더 보기」를 걸을 때 쓴다. 접힌 2주차 묶음이 「시도 50건」에서 「더 보기」 뒤 「시도 58건」이 되고 1주차 묶음이 나타난다.

**채점을 돌리지 않고 `ClassroomScore` 를 직접 만든다** — 데모를 심는 데 강사의 OpenAI
키를 태울 이유가 없고, 통과·미통과를 의도대로 배치해야 화면의 모든 갈래가 보인다.
같은 이유로 클래스에 키를 넣지 않는다. 제출은 **저장소 형식만** 심는다 — 소스 형식은
값이 스토리지 object_key 라 실제 오브젝트를 함께 써야 하고, 그러지 않으면 화면이 없는
파일을 가리킨다(#253 이 겪은 실패다).

**재시드가 되는 이유는 `ClassroomScore` 를 먼저 걷기 때문이다.** 위 공모전과 똑같이
`ClassroomScore.submission` 이 PROTECT 라 클래스를 그냥 지우면 막힌다. 이 명령은
`[데모]` 로 시작하는 **그 강사의** 클래스에 달린 Score 만 QuerySet 으로 먼저 지운다
(append-only 가드가 인스턴스 `delete()` 에만 걸려 있다). 범위가 그 접두어로 닫혀
있다는 것이 이 우회의 근거 전부이므로 그 필터를 넓히면 근거가 사라진다 — 실데이터의
Score 는 어떤 경로로도 닿지 않는다. `--purge-only` 로 걷어내기만 할 수도 있다.

**e2e 가 남긴 것이 dev 화면을 덮으면 걷어낸다**(#183). Contest 는 스위트 시작에 저절로
걷히지만(`global-setup.ts` 가 세 정리를 순서대로 부른다 — 실행 토큰별 큐, 네임스페이스별
Contest, 그리고 기준데이터), 스위트를 한동안 안 돌렸다면 손으로 한 번 부른다:

```bash
cd backend && CODEMIT_DB_PORT=55432 uv run python manage.py prune_e2e_junk
```

이름이 `e2e`·`[e2e` 로 시작하는 Category·DeliverableType 을 지우고 플랫폼 정책을 기준값
(모델 필드 기본값)으로 되돌린다. **정책 변경 이력은 남긴다** — 감사 추적이다(ADR-0023).
다만 e2e 종류에 달린 변경 이력은 그 종류와 **함께 지운다**:
`DeliverableTypeChange.deliverable_type` 이 PROTECT 라 그러지 않으면 종류를 지울 수 없고,
실측에서 e2e 종류 127개 중 108개가 그런 이력을 달고 있었다. 살아남은 Contest 가 참조 중인
것은 건너뛰고 이름을 stderr 로 알린다. 청소가 스위트를 빨갛게 만들면 「테스트가 깨졌다」와
구별되지 않으므로, `global-setup.ts` 도 이 정리만은 실패를 삼키고 경고만 남긴다.

실측으로 산출물 종류 132개(진짜는 5개)·카테고리 24개(진짜는 4개)가 쌓여 개최 화면의
요구형태 목록이 통째로 묻혔고, 플랫폼 수수료율이 e2e 가 남긴 324bps 라 dev 에서 확인한 실수령액이 실제 정책과 달랐다.

**Contest 를 먼저 걷어야 기준데이터가 풀린다** — `Contest.category` 가 PROTECT 라서다.
`global-setup.ts` 의 순서가 그래서 그 순서다.

**pytest 는 프로세스를 가르지 않는다**(#1572). pytest-xdist·`-n`·`--numprocesses` 를 걷었다. PR 검사의 pytest 잡 하나는 4분 이하여야 하고 그 한도는
시험·준비를 줄여 맞춘다([PR 검사 시간](ci-speed.md)) — 병렬로 갈라 시간이 줄어 보이게 하지 않는다(split-lint 가 막는다). 로컬 `scripts/test.sh backend` 도 한 프로세스다(칸의 코어에 고정).
**예외 하나**: PR 검사의 `pytest` 잡만 한 잡이 4분을 넘어 matrix 조각으로 돈다 — 시험 시간 기록(`scripts/ci/pytest-durations.json`)으로 파일을 고르게 나눈 조각마다 프로세스 하나다
([PR 검사 시간](ci-speed.md) 「쪼개기 예외」, 줄이기 #1575 가 끝나 한 잡이 4분 안에 두 run 연속 들면 걷는다). 기록은 `scripts/ci/pytest-durations-update.sh` 로 사람이 올린다.
CI 의 `--durations=10` 이 느린 시험 상위 10 을 로그에 남기고, pytest·e2e 잡은 느린 시험 상위와 실패를 잡 요약에 적는다(`scripts/ci/test_summary.py`).

- **벽시계 한도**: 시험 본문 하나 10초(`pytest-timeout`, 준비는 재지 않는다 — `backend/pyproject.toml`). 멈춘 시험을 잡는 것이고 느린 시험은 CPU 한도가 잡는다.
- **시험 마감**: `CODEMIT_TEST_DEADLINE`(유닉스 초)을 넘으면 지금 시험을 마치고 멈춘다. PR 검사의 pytest 잡이 잡 시작 210초 뒤를 준다.
- **CI 의 pytest 는 `--assert=plain`** — 실패 문구에 값 비교가 풀려 나오지 않는다. 값은 로컬에서 같은 시험을 `scripts/test.sh backend` 로 돌려 본다.
- **바깥 주소는 풀리지 않는다**: 점이 든 호스트 이름의 `getaddrinfo` 가 실패한다(`backend/conftest.py`).
- **좁은 폭 되풀이는 `@nightly`**: 같은 e2e 를 폭만 바꿔 도는 항목의 390px 은 PR 검사에서 빠지고(`E2E_SKIP_NIGHTLY`) 매시 main 전체가 돈다. 로컬은 전부 돈다.
- **첫 조각은 `--random-order`**: pytest-django 의 묶음(롤백 → transactional → DB 안 쓰는) 안에서만 섞는다. 순서 때문에 붉으면 로그의 `--random-order-seed` 를 붙여 재현한다.
- **e2e 브라우저는 루프백 밖의 이름을 풀지 못한다**(`frontend/playwright.config.ts` `--host-resolver-rules`) — 외부 글꼴·스크립트는 곧바로 실패한다. 아래 `-n` 실측과 템플릿 DB 의 xdist 이야기는 프로세스를 가르던 때의 기록이다.

**(옛 기록) 스위트는 병렬 실행되던 때**(#104, `-n auto` — 지금은 없다). 실측(이 머신, 당시 1192건 — 지금 2482건 통과·1건 skip(요청 id·배포 JSON 로그·prod 지표를 더한 로깅·모니터링 4단계까지, 2026-09-21). Assignment 가 #205~#212 로
1312건에서 1377건까지, staging 검증이 낳은 #214~#217 로 1388건까지, 저장소만으로
제출하고 채점 시점에 박제하는 #218~#220 으로 1407건까지, 채점 상한과 화면 열한 개
(#213·#221~#231)로 1463건까지, 종류 게이트(#232)로 1467건까지, 공모전 이미지
(#233~#236)로 1512건까지, staging 걷기가 낳은 #237~#239 로 1514건까지, append-only
가드와 다운로드 파일명(#240·#241)으로 1524건까지, 알림 문구 분리와 제출 수정 진입
(#244·#245)으로, 채점 사유 청중 분리(#246)와 제출 화면의 「다음 행동」 단일화(#247)로,
제출 화면이 점수와 다음 갈래를 함께 보여주는 것(#248)으로, 신원 파기 뒤에도 제출물을
읽을 수 있게 하고 그 「다음 행동」에 재확인 상태를 접은 것(#250)·자동 0% 의 판정 주체
(#251)·데모 신원 시드(#252)·데모 제출물이 실제로 쓰이고 채점되게 한 것(#253)으로,
Contest 전이 그래프를 한 곳에 선언하고 선언 밖을 정적으로 막고 다이어그램을 낸 것
(#255~#257)으로, 업로드 용량·영상 보존·스크린샷 개수의 정책 필드 자리를 만든 것(#263)
으로 1603건까지, 그 바이트 상한을 presigned POST 서명 조건에 실제로 묶고(#261) ·
시연 영상을 보존 기간 뒤 파기하고(#262) · 스크린샷을 자료 종류로 세우고(#264) · 심사
비교와 공개 프로필이 영상·스크린샷을 실제로 열게 한 것(#265)으로, 옛 자료의 다운로드
확장자를 되돌리는 백필과 과제 소스 파일명에 제출자 이름을 붙인 것(#268 후속)으로
1640건까지, 앱 경계를 테스트로 세운 것(#269)으로 1659건까지, 제출물을 공통 부모와
공모전 자식으로 쪼갠 것(#270)으로 1661건까지, 공모전 제품 스위치(#271)로 1678건까지,
`classroom` 앱을 세우고 경계표에 등록한 것(#275)으로 1679건까지, Class·Problem·
체크리스트(#278·#282·#283)로 1699건까지, 강사의 OpenAI 키(#284)와 가입 링크
발급·재발급(#279)으로, 클래스·문제별 채점 모델(#285)과 링크로 회원가입과 클래스
가입이 한 번에 끝나는 것(#280)으로, 참여자 명단과 내보내기(#281)로 1740건까지,
제출 — 소스나 저장소를 내고 시도가 쌓이는 것(#286)으로 1753건까지, 제출 즉시
비동기로 채점되는 것(#287)으로 1763건까지, 통과 판정과 참여자의 문제 목록
(#288)으로 1772건까지, 강사가 제출물을 열어 보되 그 열람은 기록하지 않는 것
(#291, ADR-0040)으로, 클래스와 문제의 복사(#292·#293)로, 보관(#294)으로,
채점 토큰 예산 경고와 정지(#295)로 1831건까지, 가입 링크를 다시 열면 이름을
또 묻던 것을 고쳐 이미 참여자면(내보내진 사람 포함) 곧장 문제 목록으로
보내는 것(#300)으로, 문제 만들기 화면에서 체크리스트를 함께 받고 바로 여는
것(#315)으로, 문제 하나를 템플릿으로 공개하고 가져오는 것과 그 신고·모더레이션
(#316·#318·#320)으로, 클래스를 통째로 템플릿으로 공개하고 가져오는 것(#319)으로
1931건까지, 도달성 점검이 찾은 넷(#328~#331)으로 1959건까지, 강의실을 여섯 시선으로
걸어 찾은 결함·보충 아홉(#333~#341)으로 1985건까지, 화면이 역할에 맞게 말하게 한 것과
위험 표시·알림 분리(#332·#342~#345)로 1994건까지, staging 을 보통 사람의 감각으로
써 보고 찾은 다섯(#346~#350)으로 2000건까지
여기까지 늘었다. 그리고 처음으로 **줄었다** — 과제를 접으며(#358) 그 전용 테스트와, 마이그레이션을 앱마다 단일 initial 로 접으며(#364) 옛 마이그레이션을 직접 세우던 되감기 테스트 일곱 파일이 함께 빠졌다) `-n 4` 84초 → `-n auto` 57초.

**실물을 치는 시험은 표식 둘로 나뉘고 기본 실행에서 빠진다**(`addopts` 의 `-m`, `tests/live.py`).
`live_vendor` 는 돈이 드는 실제 벤더(OpenAI·PortOne·Toss 등), `live_infra` 는 dev 프로필로 띄운
실물 인프라(pgbouncer·Redis·OpenSearch, #751)다. 둘 다 접속값 환경변수(`OPEN_AI_API_KEY`,
`CODEMIT_PGBOUNCER_PORT`, `EVENT_BUS_REDIS_URL`, `OPENSEARCH_URL` …)가 없으면 실패가 아니라 skip
이고, CI 는 둘 다 건너뛴다. 돌릴 때는 `scripts/test.sh backend tests/test_pgbouncer_live.py -m live_infra`
처럼 표식을 직접 준다.

**시험 하나는 CPU 1초를 넘지 못한다**(2026-10-02). `backend/conftest.py` 가 시험 본문(call
단계)의 CPU 시간 — 자식 프로세스 몫 포함 — 을 재서 넘으면 실패로 바꾼다. 한도는
`CODEMIT_TEST_CPU_LIMIT`(로컬 기본 1.0, CI 의 `test` 잡은 1.5, 0 이면 끈다). 벽시계가
아니라 CPU 로 재는 이유는 붐비는 러너에서 한도 근처의 시험이 빌드마다 번갈아 떨어지지
않게 하려는 것이고, 준비(픽스처)는 재지 않는다 — 여러 시험이 같은 비싼 준비를 하면 모듈
픽스처로 옮긴다. 넘으면 **한도를 늘리지 않고 원인을 줄인다.** 처음 걸었을 때 340건이
넘었고 원인은 셋이었다:

- **비밀번호 해시** — 운영자 계정을 만들고 로그인할 때마다 PBKDF2 가 돌았다. 테스트에서만
  `MD5PasswordHasher` 를 쓴다(`config/settings.py` 의 `_RUNNING_TESTS` 블록). 이것 하나로
  340건 → 59건, 전체 106초 → 66초.
- **부팅 검사의 파이썬 기동** — `test_deployment_config.py` 가 시험마다 `manage.py check` 를
  새 파이썬으로 돌렸다. 지금은 설정과 무관한 모듈을 미리 읽어 둔 forkserver 의 자식이
  돌리고(`tests/boot_process.py`, 자식의 CPU 는 시험 몫으로 센다), 이 저장소가 등록한
  부팅 검사에만 붙인 태그(`core.adapters.BOOT_CHECK_TAG`)로 URLconf 적재를 건너뛴다.
- **필요보다 큰 데이터** — 배치 상한(50)을 보려고 공모전 53개를 개최하던 시험은 상한을
  2로 줄여 본다.

**넘은 시험이 나오면 실행기 속도만큼 한도를 늘려 준다 — 1.0~1.5배**(#1163·#1211, `backend/tests/cpu_speed.py`).
PR 검사의 호스티드 실행기는 같은 일에 드는 CPU 초가 세 무리(시험별 중앙값 대비 약 0.62·0.95·1.22배,
2026-11-19~21 실행 85회)로 갈리고, 한도에 걸린 시험은 그 배율을 따라 움직였다(상관 0.87~0.98).
속도는 **그 프로세스가 앞서 돈 시험들**로 잰다 — 시험마다 「쓴 CPU 초 / 기준 CPU 초」를 모아 두고,
넘은 시험이 나오면 그 중앙값을 한도에 곱한다. 기준은 최근 초록 병합 대기열 8번의 junit 에서 낸
시험별 중앙값(`backend/tests/cpu_reference.json`, 0.2초 이상만)이고 `scripts/ci/cpu-reference-update.sh`
가 다시 쓴다. 앞서 비교한 시험이 10개가 안 되면 1.0 이다. 배율은 1.0 아래로 내려가지 않고(빠른
실행기·개발 머신에서 지금보다 조이지 않는다) 1.5 를 넘지 않는다. 실패 문구가 그 배율을, junit 이
`cpu_scale`·`cpu_scale_samples` 로 남긴다. **기준이 낡았는지는 검사가 말한다**(#1222) — main 병합마다
`release.yml` 의 `cpu_reference_watch` 잡(`scripts/ci/cpu-reference-watch.sh`)이 최근 초록 병합 대기열 8번의
junit 에서 실행마다 「시험 CPU 초 / 기준」의 중앙값을, 그 값들의 중앙값을 내고, 0.85~1.2 밖이면 고정 제목
`ci-red` 이슈 「CPU 기준표가 낡았다 — cpu-reference-update.sh」를 연다(열려 있으면 본문을 새 값으로 바꾼다).
범위 안으로 돌아오면 닫힌다. 그 이슈가 열리면 `cpu-reference-update.sh` 로 다시 쓰고 PR 로 올린다
(새 기준 직후는 같은 실행들의 중앙값이라 약 1.0 — 2026-11-21 0.966). 배율이 1.5 에 붙은 채 떨어지면 실행기 탓이 아니라 시험이 무겁다.
처음(#1163)에는 넘은 자리에서 순수 파이썬 일감을 돌려 쟀는데, 2026-11-21 한도에 걸린 여섯 번이 모두
1.00 이었다 — 같은 조각의 시험들이 중앙값보다 1.26~1.39배 느리게 돌고 있었는데도(#1211).

**붐비면 CPU 초가 부푼다 — 조용할 때 0.5초를 넘기지 않는다**(#701). CPU 시간은 일의 양이
아니다 — 형제 하이퍼스레드가 바쁘면 같은 일에 1.6~2배가 든다(load 15 에서 0.6초짜리가
1.1초로 떨어졌다). 2026-10-15 에 0.5 를 넘던 69건을 0으로 줄였다(최대 0.48): 부팅 검사
자식이 미리 읽는 모듈을 늘리고(`_PRELOAD` — 마지막의 `tests.boot_preload_check` 가 설정을
건드린 모듈을 막는다), 채점 스캔을 여러 번 도는 시험은 상관없는 문법 검사(시도마다 파서
프로세스 하나)를 끄고, 「처음 세는 상태」·저장소·클래스 준비를 픽스처로 옮겼다. 새 시험이
그 근처면 같은 방법을 먼저 본다.

**상장 PDF 시험은 호스트에 `libharfbuzz-subset0` 이 있어야 한도 안이다**(#1126). WeasyPrint 는
그것이 없으면 글꼴 서브셋을 fontTools 로 돌려 한 장에 CPU 1초를 넘긴다(있으면 프로세스의 첫 장
0.3~0.4초, 다음 장부터 0.05초 남짓 — 글꼴 준비를 프로세스마다 한 번만 한다, #1196).
pango 는 데스크톱 우분투에 이미 있다. 이미지(`backend`·`ci`)에는 Dockerfile 이 넣는다.

**시험별 CPU 는 junit 의 `cpu_seconds` 로 본다** — PR 검사가 `test-results/backend-junit.xml` 에
남기고(Jenkins 화면에 junit 보고서를 붙이지는 않는다 — #873 전에는 열차가 붙였다), 로컬은 `--junitxml=<경로>` 를 붙여 돌린 파일에서 본다.
**junit 의 `time` 은 setup·teardown 을 포함하고 `cpu_seconds` 는 시험 본문만이다** — 둘이 크게
다르면 느린 것은 시험이 아니라 픽스처다.

**같은 세계를 시험마다 새로 만들지 않는다**(#1575, `tests/shared_world.py`). 준비가 HTTP 요청 수십 개(요청 하나가
쿼리 10여 개·약 7ms)인 모듈에서 세계가 시험마다 같으면 — 공동 강사 권한 표는 187건이 세계를 187번 만들고 본문은 요청
하나였다(`time` 104초, `cpu_seconds` 3초) — 세계를 모듈 범위 픽스처에서 **바깥 트랜잭션 안에 한 번** 만들고, 시험마다
pytest-django 의 `db` 가 여는 트랜잭션이 그 안의 savepoint 가 된다. 쓰기 라우트가 세계를 바꿔도 시험이 끝나면 되감겨
다음 시험은 갓 만든 세계를 본다(격리는 그대로). 되감는 것은 DB 뿐이다 — `conftest.py` 가 시험마다 비우는 프로세스
안 상태(흉내 저장소 `FakeStorageAdapter._store`·LocMem 캐시·`FakeEventBus` 큐)에 세계가 기대는 모듈은 쓰지 않는다
(완성도 순위 시험이 그랬다 — 제출 원문이 흉내 저장소에 있어 읽지 못한다). `transaction=True` 시험 앞에서는 바깥
트랜잭션을 닫는다(TRUNCATE 가 열린 트랜잭션에서 안 된다). 모듈 세계를 짓는 데 알아 둘 셋(#1575 다섯째): ① 세계가 시계(`ClockOverride`)를
마감 뒤에 멈춰 두면 같은 모듈의 다른 시험이 멈춘 시계에서 시작한다 — 짓는 끝에서 시계를 풀고 시험마다 거는 픽스처로 둔다(`closed`·`scored_world`·
`appeal_ready_full`). ② 함수 범위 자동 픽스처(`_contest_ai_scoring_on` 의 환경 스위치·`FakeStorageAdapter` 비우기)는 모듈 픽스처가 짓는 동안
돌지 않는다 — 스위치는 `pytest.MonkeyPatch.context()` 로 켜고, 올린 소스는 시험마다 픽스처가 다시 쓴다. ③ 세계의 행은 모듈 끝까지 보인다 —
세계 없이 스캔을 돌려 행 수를 보는 시험을 같은 모듈에 두지 않는다(두면 세계의 제출까지 잡힌다). 로컬 HTTP 시험 서버는 `serve_forever(poll_interval=0.01)` 로
띄운다 — 기본 0.5초면 `shutdown()` 이 시험마다 그만큼 기다린다.

**시험 DB 는 템플릿에서 복제된다**(#755, `tests/db_template.py`). 워커마다 마이그레이션을 전부
돌면 워커가 맨 처음 집는 시험의 setup 에 약 7.5초가 붙어 junit 이 「느린 시험 12건」을 보였다(열차
#1955·#1965, 12건·합 90초 — `cpu_seconds` 는 0.02초). 지금은 템플릿 DB(`test_codemit_<해시>_tpl`)를 한 번 만들어 마이그레이션하고, 워커는 `CREATE
DATABASE … TEMPLATE` 로 복제한다 — **워커당 첫 시험의 setup 은 시험 DB 복제(약 0.5초, 이 머신
실측)** 이고 마이그레이션은 어느 시험에도 붙지 않는다(세션 시작의 벽시계에만 든다). `-n 0` 은
픽스처가 처음 쓰일 때 템플릿을 만들어 그 시험 하나에 붙는다. 누가 먼저 만드나는 Postgres 자문
잠금이, 이 스키마의 템플릿이 이미 있는가는 DB COMMENT 의 표가 가른다 — **표는 설치된 앱의 마이그레이션·모델·앱 설정
파일의 내용 해시다**(#1575, `schema_fingerprint`). 세션이 끝나도 템플릿을 지우지 않아, 마이그레이션·모델이 그대로면 다음 실행이 지난
템플릿을 복제만 한다(로컬 `scripts/test.sh backend tests/test_cpu_speed.py` 벽시계 **13.0초 → 4.0초**). 새 마이그레이션이 있으면 해시가
달라 그대로 migrate 해서 새로 만든다(체크아웃마다 템플릿 하나). `--reuse-db`·`--no-migrations` 는 쓰지 않는다 — 시험이 쓴 DB 를 다시
쓰는 것이 아니고 템플릿은 복제만 된다. PR 검사의 postgres 는 잡마다 새 tmpfs 컨테이너라 거기서는 템플릿을 덤프로 건넨다 — pytest 조각 잡이
`actions/cache`(키 = 마이그레이션·모델·앱 설정·`db_template.py`·`uv.lock` 해시)로 `pgtpl-…` 폴더를 복원하면 `scripts/ci/pgtpl.sh restore` 가
`pg_restore` 로 템플릿 DB 를 되살리고(약 1초, 덤프 0.5MB), 시험 뒤 `save` 가 덤프를 남긴다(복원한 덤프가 있으면 다시 쓰지 않는다).
맞는지는 덤프가 아니라 DB COMMENT 의 표가 가른다 — 낡은 덤프는 `ensure_template` 이 지우고 다시 migrate 하니 느려질 뿐 틀리지 않는다.
캐시는 main 에서 채운다(`release-cache.yml` 의 `pgtpl` 잡, #1575 — PR·병합 대기열 ref 에서 저장한 캐시는 다른 PR 이 못 읽는다). 새 마이그레이션이 든 PR 은 같은 ref 의 다음 실행(재 push)이 받는다. 그 잡은 시험을 돌리지 않고 `scripts/ci/pgtpl_build.py` 로 템플릿을 직접 만든다(#1609). `-n` 으로 띄운 실행은 DB 를 안 쓰는 시험만 골라도 템플릿 값을 치른다(처음 한 번 약 9초, 재사용이면
복제 몫) — 컨트롤러는 어느 시험이 DB 를 쓰는지 모른다.

**`transaction=True` 시험의 뒷정리는 쓴 표만 비운다**(#1575, `tests/fast_flush.py`). pytest-django 의 정리는 Django `flush` — 표 145개를 TRUNCATE(0.15초)하고
`post_migrate` 를 다시 쏜다(0.10초)라 시험 하나 뒤에 0.28초가 들었다(약 40건, 합 11초). 지금은 첫 `transaction=True` 시험 앞에서 **기준**(템플릿 그대로의 행이 든
표 — 콘텐츠 타입·권한·키트 역할 — 과 그 지문)을 잡고, 시험 뒤에는 기준에 없는 비어 있지 않은 표만 DELETE 한다(0.02~0.05초). 기준 표의 지문이 달라졌으면
원래의 `flush` 로 돌아가 그 뒤 상태를 새 기준으로 삼는다(`tests/test_fast_flush.py`). `reset_sequences`·`available_apps`·`serialized_rollback`·`default` 가 아닌 DB 는 원래 길이다.
junit 에는 `setup_seconds`·`teardown_seconds` 속성이 시험마다 남는다(`time` 은 setup·call·teardown 의 합이라 고정 비용을 가를 수 없었다).

**고정 비용을 쟀다**(#1575 넷째, 병합 대기열 junit 6조각 5,163건): `time` 합 726초 가운데 call 본문 CPU 합이 423초(58%)이고 건당 중앙 0.037초·평균 0.082초다.
모든 시험에 붙는 autouse 픽스처는 건당 0.3ms(합 1.6초) — 줄일 몫이 아니다. 가장 큰 몫은 본문 CPU 이고 그 1위가 `test_deployment_config.py`(부팅 서브프로세스, 건당 `django.setup()` 0.36초 —
`ready()` 가 ninja 스키마를 만든다)다. 배포 구성 시험은 설정마다 부팅하던 것을 **부팅 하나에서 설정마다 자기 오류 줄이 있는지** 보는 것으로 줄였다(시스템 검사는 오류를 모아서 낸다
— 어긋난 어댑터 값 13→1, 알리고 자격증명 9→3, 채널 불일치 3→1).

**수집은 컴파일이 반이다**(#1575 측정, 백엔드 시험 전부 `--collect-only` 한 프로세스): pyc 가 없으면(CI 이미지) 8.2초, 있으면
3.6초. 한 모듈이 몫을 크게 먹는 것은 없다(가장 큰 `config/api.py` 0.34초, 나머지는 pytest 의 픽스처 매칭 약 1.3초와 장고·ninja·celery·boto3
가져오기에 흩어진다) — 가를 import 는 없다. `-X importtime` 으로 다시 쟀다(`-s` 로 캡처를 꺼야 stderr 가 보인다): 가져오기 자기 몫의 합이
1.4초뿐이고 그 가운데 시험 쪽은 `tests.*` 합 0.03초 — 나머지는 운영 코드(`config.api`·`classroom`·`contests`·`pypdf`·장고)다. 수집의 남은 몫(약 2초)은 pytest 의
픽스처 닫힘(시험마다 루트 conftest 의 autouse 16개를 포함해 `getfixtureclosure` 4,138번, cProfile 로 수집의 약 1/3)이다 — autouse 를 하나 줄여도 수집이
수십 ms 줄 뿐이라 건드리지 않는다. 한 모듈의 import 가 커 보여도(`test_banned_word_field_registration.py` 0.35초) 그 앱 모듈은 다른 시험이 어차피 읽는다.

**테스트는 서로를 밟지 않는다 — 손으로 갈라 줄 것이 없다.**

예전에는 체인마다 `CODEMIT_TEST_DB_NAME` 과 `SESSION_REDIS_URL` 의 인덱스를 손으로 달리
줘야 했고, 잊으면 조용히 서로를 떨어뜨렸다(`DROP DATABASE ... is being accessed`, 그리고
남의 로그인 세션이 통째로 지워져 나오는 401 무더기 — 둘 다 코드 회귀와 구분되지 않는다).
지금은 둘 다 자동이다:

- **테스트 DB 이름**이 체크아웃 경로에서 파생된다(`config/settings.py` 의
  `_default_test_db_name`). `CODEMIT_TEST_DB_NAME` 을 주면 그 값이 이긴다.
- **세션 캐시가 테스트에서는 LocMem 이다**(같은 파일의 `_RUNNING_TESTS`). 프로세스별로
  갈리므로 워커 격리도 체인 격리도 공짜다.

**그래서 pytest 에 Redis 가 필요 없다** — `db` 하나만 띄우면 된다. 예전 문장(「Operator
세션은 실제 Redis 에 산다, 그래서 테스트에도 redis 가 필요하다」)은 더 이상 사실이 아니다.
ADR-0018 은 **운영**에서 세션이 Redis 에 산다고 정한 것이고, 실물 Redis 위의 세션 동작은
운영자 로그인 e2e 가 실물 스택으로 계속 덮는다.

```bash
scripts/test.sh backend tests/test_x.py   # db 하나만 띄우고(스크립트가 한다) 그 위에서 돈다
```

**앱 경계는 선언 표와 테스트가 지킨다**(#1086, 처음은 #269·ADR-0037). `backend/app_deps.toml` 이 앱마다
`group`(shared·contest·classroom)과 두 칸을 적는다 — `uses`(부르는 아래 앱), `plugs`(제 구현을 올리는 아래 앱:
`Slot`·`Slots.register`·`register_*()`·시그널 `connect`·`@receiver`·`sender=`, 아래 앱이 읽는 설정의 dotted path 가
이 앱을 가리키는 것). `tests/test_app_boundaries.py` 가 `scripts/app_deps.py` 로 코드를 훑어
(import 는 함수 안까지, `"app.Model"`·다른 앱 모듈의 dotted path·celery 작업 이름 문자열, 설정 이름, ORM 경로) 표와
맞댄다:

- 코드의 결합이 표에 없으면 빨갛고, **표의 선언이 코드에 없어도 빨갛다** — 선언은 좁게 둔다.
- `uses`·`plugs` 가 순환이면 빨갛다(둘 다 위 → 아래).
- 아래 앱이 Django 역관계로 **위** 앱의 행을 걷는 ORM 경로(`select_related("score")`)도 빨갛다 — 적을 칸이 없다
  (`uses` 면 순환). 위 앱이 관계 이름과 판정 함수를 아래 앱의 자리에 올린다(#1102): 「다음 행동」은
  `contests.ports` 의 `NEXT_ACTION_RELATIONS`·`IS_SCORED`·`APPEAL_STATE`·`AWARDED_SUBMISSION_ID`, 저장소 스캔은
  `repositories.ports.STILL_TO_SCORE`, 휴면 판정은 `verification.ports.LAST_ACTIVITY`. 관계를 같이 올려야 목록이
  행마다 조회하지 않는다 — 쿼리 수는 `tests/integration/test_participation_query_counts.py` 가 못 박는다.
- 공유층(`group = "shared"`)은 어느 칸으로도 기능 앱에 묶이지 않는다 — 기능 앱이 공유층 자리에 꽂는다. 강의실 ↮
  공모전 가족은 어느 칸으로도 막힌다(ADR-0037).
- **`APP-BOUNDARY-EXCEPTION` 표식은 받지 않는다**(이유가 있어도). 마지막 표식(`accounts/middleware.py`, 공유층끼리라
  처음부터 필요 없던 것)을 #1086 이 지웠다. 결합은 표에 적거나 `core.registry` 자리로 뒤집는다.

고칠 때는 `python3 scripts/app_deps.py check`(Django 없이 — ORM 경로만 빼고 같은 판정), `draft`(지금 코드가 말하는
표). **바뀐 파일 → 다시 돌 앱**은 `python3 scripts/app_deps.py affected <파일…>`(`-` 면 표준 입력): 바뀐 앱과 그 앱을
쓰는·읽는 앱(닫힘), 그리고 그 앱들이 꽂힌 앱(한 단계 — 모두가 꽂히는 `core` 등록부에서 번지면 늘 전부가 된다).
`backend/` 안 앱 밖(`config/`·`tests/`·`pyproject.toml`·이 표)이 바뀌면 `ALL`, `backend/` 밖은 고르지 않는다.

**공개 모듈**(#1086). 다른 앱이 부르는 자리는 그 앱의 최상위 모듈 중 이름이 `_` 로 시작하지 않는 것이다 —
`models`(읽기·FK), `ports`(그 앱이 위 앱에게 여는 등록 자리, `core.registry.Slot`·`Slots`), `signals`, 그리고 쓰는
앱이 실제로 부르는 서비스 모듈. 아래 앱이 위 앱 코드를 돌려야 하면 import 하지 않고 `ports` 에 자리를 두고 위 앱이
`AppConfig.ready()` 에서 올린다(`plugs`). `_` 로 시작하는 모듈·`management/`·`migrations/`·`tests/` 는 그 앱 안에서만
쓴다. 새 앱 사이 부름은 먼저 표에 한 칸을 더하는 것으로 시작한다 — 그 칸이 순환이나 무리 규칙에 걸리면 부름의
방향이 틀린 것이다.

**앱 import 순환은 `python3 scripts/app_import_cycles.py` 로 센다**(#1085, spec #1079) — 모듈 최상단 import 만
세어 강결합 덩어리(서로 닿는 앱 묶음)의 크기와 구성을 보이고, `--edges` 는 덩어리마다 그 안의 import 자리를
파일:줄로 보인다. `--all` 은 함수 안 import 와 `"app.Model"` 문자열까지 넣는다. 공유층이 기능 앱을 부르던 자리는
`core.agent_ports`·`core.ops_ports`·`accounts.ports`·`submissions.resolvers.TARGET_SHAPES` 자리로, 공모전 가족의
아래가 위를 부르던 자리는 `contests.ports`·`awards.ports` 자리로 뒤집었다. 공모전 가족의 층은 아래부터
contests → payments·scoring·appeals → awards → handovers → distributions → payouts 이다.
`tests/test_shared_layer_ports.py` 가 자리가 올라 있음과 `--all` 순환이 없음을 지킨다.

**`INSTALLED_APPS` 에 앱을 더하면 표에 적기 전까지 빨갛다.**

`scripts/` 의 스크립트가 아니라 테스트인 이유는 **로컬 게이트**다(아래 「티켓을 닫는
기준」) — `scripts/` 검사는 그 셋 중 어디에도 안 걸려 push 해야만 결과를 안다. import
경계는 쓰는 순간 막혀야 뜻이 있다. 새 CI 잡도 늘지 않는다: 기존 `test` 잡이 돌린다.

**Next 앱이 빌드 때 바깥에 매달리는 길도 같은 모양의 시험이 막는다** — 세 앱과 `packages/` 의
소스를 줄 단위로 훑고, 시험 파일과 주석 줄은 보지 않는다(금지를 설명하는 문장은 남아야 한다).
`tests/test_next_public_env_stays_out.py`(#727·#733)는 `process.env.NEXT_PUBLIC_*` 가 다시
들어오는 것과 세 앱 `next.config.*` 의 `env:` 키를 막는다 — 둘 다 값을 빌드 때 번들에 굳혀 이미지가
환경을 알게 한다. 줄 단위 정규식이라 `process.env?.NEXT_PUBLIC_X`·구조 분해·`env,` 단축 속성은
못 잡는다. `tests/test_next_font_stays_local.py`(#743)는 `next/font/google` 을 막는다 — 빌드가
fonts.gstatic.com 에 매달린다. 왜 그런지는 [Next 프로덕션 빌드](next-build.md).

**그리고 이것이 실제 사고를 하나 막는다.** 호스트 pytest 의 기본 세션 URL 은 dev compose
가 노출한 **바로 그 Redis 의 같은 인덱스**였다. 즉 `uv run pytest` 한 번이 떠 있는 dev
환경의 운영자 세션과 조회 카운터를 통째로 지웠다(`RedisCache.clear()` 는 FLUSHDB 다).
LocMem 으로 바뀌면서 그 경로 자체가 사라졌다.

**빠뜨린 필드는 구조 테스트가 막는다**(#480, spec #474, `tests/
test_banned_word_field_registration.py`) — 사용자가 적는 이름·제목·본문에 금칙어
(사칭·욕설)를 거절하는 장치(`core.banned_words`)가 어느 필드에 적용되는지는
`core.banned_word_rules.RULES` 한 표가 든다. 이 구조 테스트가 백엔드 입력 스키마
(django-ninja `Schema`, 이름이 `In`으로 끝나는 관례 — `payload:` 타입 주석이 전부 이
접미사를 쓴다)를 `ninja.Schema.__subclasses__()`로 훑어 문자열·문자열 목록 필드를 전부
모으고 그 표와 대조한다. **등록되지 않은 필드가 있으면 빨갛다** — 앞으로 사용자 입력을
받는 새 필드를 더하면, 금칙어 검사를 어떻게 할지 정하기 전까지 이 테스트가 막는다.
앱 경계 테스트(`tests/test_app_boundaries.py`)와 같은 관용구를 쓴다: 아직 설치되지 않은
스키마는 표에 없어도 되지만(스캔 대상이 아니므로), 스캔되는 스키마가 표에 없으면
안 된다는 한 방향의 강제다. `test_no_stale_registrations`가 반대 방향(표에는 있는데
더는 스캔되지 않는 죽은 항목)도 잡는다.

**채점 응답 파서의 호출 경로는 한 표로 시험한다**(#1125, `backend/core/tests/test_scoring_parser_paths.py`) —
OpenAI·Anthropic·에이전트 판정 경로 × id 모양(양수·문법 검사 대체 항목 `-1`·빠짐·겹침·문자열·bool·모르는 id)을
지금 동작대로 못 박는다. 파서 호출 지점(`CALL_SITES`)이 늘거나 줄면 구조 시험이 막으니 그 경로를 표에 넣는다.

**면제는 이유가 있어야 한다.** `BannedWordRule(checks_impersonation=False,
checks_profanity=False, exempt_reason="...")` 로 적는다 — 둘 다 거짓인데
`exempt_reason`이 비어 있으면 실패한다(`scripts/check_screen_language.py`의
`SCREEN-LANGUAGE-EXCEPTION`과 같은 관용구). 이유 없는 면제는 잊힌 누락과 구별되지
않기 때문이다. 검사를 거는 쪽(`checks_impersonation`·`checks_profanity` 중 하나라도
참)은 반대로 `exempt_reason`을 비워야 한다 — 검사와 면제 이유가 동시에 있으면 어느
쪽이 실제 동작인지 코드를 읽어야만 안다. 면제 사유는 크게 셋이다: **운영자 표면**
(운영자 공지·이의 심판 사유·정책/기준데이터 변경 사유 — 운영진이 진짜 운영진이라
사칭이 성립하지 않고, 신고된 표현을 그대로 인용해야 할 때가 있다), **당사자만 읽는
글**(이의제기 사유·템플릿 신고 사유 — 운영자만 읽고, 권리를 행사하는 길이라 낱말로
막을 자리가 아니다), **자유 텍스트가 아닌 것**(식별자·URL·object key·자격증명·벤더
웹훅 페이로드·정해진 값 집합 중 하나로 고정된 값 등).

**#480 이 이 표를 완성하며 실제로 빠진 검사 여덟 줄(네 자리)도 찾았다** — 면제를
적으려 훑다가 이미 검사하는 필드와 같은 범주(공개 이름·공개 본문)인데 어느 티켓에도
없던 자리였다: 클래스 템플릿을 가져올 때 새로 붙이는 이름, 채점 지침 `"custom"` 문장
(만들 때·고칠 때), 공모전 요구사항 문구(만들 때 인라인·따로 추가·수정), 개최자·개발자
공개 소개글(`bio`). 면제 대신 실제 검사를 걸었다 — `core.banned_word_rules` 모듈
docstring 과 `tests/integration/test_banned_word_gap_fields.py` 가 경위와 HTTP 검증을 남긴다.
