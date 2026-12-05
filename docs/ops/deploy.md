# 배포 (dev / prod)

`CLAUDE.md` 의 부록이다 — 거기서 앵커로 가리키고, 같은 「지금」을 말한다.

compose 파일이 분리되어 있다 — 시크릿·어댑터 바인딩이 환경을 넘어 섞이지 않는다.
환경은 dev 와 prod 둘이다(staging 은 2026-10-30, #836 에서 걷었다):

| | 파일 | `CODEMIT_DEPLOYMENT_TARGET` | 어댑터 | TLS·secure 쿠키 하드닝 |
| --- | --- | --- | --- | --- |
| dev | `docker/compose.dev.yaml` | (미설정) | 전부 Fake (MinIO만 예외) | 없음 |
| prod | `docker/compose.prod.yaml` | `production` | 전부 real(토스 실물, 스토리지는 OCI Object Storage — 비공개 버킷·공개 이미지 버킷 둘, 이름은 운영 `.env.prod`) | 있음 |

어댑터 바인딩표(ADR-0007)는 각 compose 파일 상단 주석에 있다. 시크릿은
`docker/prod.env.example`을 복사해 `docker/.env.prod`로 채운다 — `.gitignore`가 막아 커밋되지 않는다.

**prod 의 버킷은 둘이다**(#233, ADR-0032) — 제출물이 사는 비공개 버킷(`STORAGE_BUCKET`)과, 공모전 이미지만 사는 **익명 읽기 버킷**(`STORAGE_IMAGES_BUCKET`)이다. 버킷 생성·정책·CORS 는 이 저장소 밖의 수작업이다. prod 의 어댑터가 전부
실물 구현이다: `PortOneV2VerificationAdapter`(#85) ·
`TossPGAdapter`(#87) · `TossPayoutAdapter`·`TossSellerAdapter`(#57) ·
`OpenAIScoringAdapter`(#88) · `OpenAIRequirementChatAdapter` ·
`GitHubAPIAdapter`(#193) · 알림 3채널(`AligoAlimtalkAdapter`·`AligoSmsAdapter`·
`AligoLmsAdapter`) · `RedisEventBus`(#380, ADR-0046 — 벤더 연동이 아니라 우리
자신의 Redis 위에서 도는 코드라 다른 일곱과 달리 "아직 미구현"인 적이 없었다) ·
`OpenSearchContestSearch`(#450/#451, 부모 #444 스펙 — `RedisEventBus`와 같은
이유로 벤더가 아니라 compose 가 직접 띄우는 `search` 서비스 위에서 도는 코드,
접속 주소는 `OPENSEARCH_URL=http://search:9200`).
각 dotted path 는 `docker/prod.env.example` 에 그대로 적혀 있다.

**prod는 공모전 켜짐·유료 공모전 꺼짐이다**(#271/#413, ADR-0037을
ADR-0048이 amend). 스위치가 둘이다:

- **공모전** — `CODEMIT_CONTEST_PRODUCT_ENABLED`(기본값 켜짐, `CODEMIT_DEPLOYMENT_
  TARGET`과 무관한 독립 값). prod도 기본 켜짐이다(dev·CI는 원래부터
  켜진 채).
- **유료 공모전** — `CODEMIT_PAID_CONTEST_PRODUCT_ENABLED`(같은 원칙의 독립 값).
  `docker/compose.prod.yaml`만 기본을 `false`로
  겹쳐 쓴다 — dev·CI는 건드리지 않으므로 둘 다 켜진 채다(기존 유료 공모전
  테스트가 계속 초록인 이유).

**운영자 판정 스위치**(#1553) — `CODEMIT_KIT_OPERATOR_AUTH=legacy|kit`(기본 `legacy`, `compose.prod.yaml` 의 backend env). `legacy` 는 앱의
`OperatorAuth` 가 정하고 공용 키트 스코프 판정은 견주기만 한다(지표 `codemit_kit_shadow_mismatch_total`·로그 `core.kit_shadow_mismatch`).
`kit` 은 앱과 키트가 둘 다 허용할 때만 연다. **켜는 것은 운영 담당 몫**이다 — 그림자 불일치 0 을 하루 본 뒤 `.env.prod` 에 한 줄을 넣고
재시작한다. 되돌리기는 그 줄을 지우고 재시작(재배포 없음).

**운영자 로그인 스위치**(#1561) — `CODEMIT_KIT_OPERATOR_LOGIN=legacy|kit`(기본 `legacy`, 같은 자리). `kit` 은 로그인 판단을 키트 세션 로그인으로 옮기고
**같은 아이디 실패 5회/15분 잠금**이 생긴다(429 `login_locked`). 켜는 것은 운영 담당 몫이다. 잠긴 운영자는 15분 뒤 자동으로 풀리고, 급하면
`docker compose … exec backend python manage.py unlock_operator_logins [--username U]`. 되돌리기는 줄을 지우고 재시작 — 이미 만든 세션은 그대로 산다.

**신원 암호화 키 묶음**(#1569 배포 B1) — `KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY` 는 필수다(둘 중 하나라도 비면 부팅이 실패한다). 신원은 키트 암호화
칸에서만 읽고 쓴다. 읽기 스위치 `CODEMIT_KIT_IDENTITY_READ` 는 걷었다(환경에 남아 있어도 무시한다). 순서·되돌리기는 [키트](kit.md) 「개인정보 암호화」.

**지급·보관 신원 읽기 스위치**(#1619 T12c) — `CODEMIT_KIT_PAYOUT_IDENTITY_READ` 는 3단계 a 에서 걷었다(환경에 남아 있어도 무시한다). 순서·되돌리기는 [키트](kit.md) 「T12c」.

코드도 데이터도 지우지 않았다(ADR-0048) — 닫는 것은 표면뿐이다:

- **백엔드가 거절한다(진짜 문).** 공모전 스위치가 꺼지면 목록·상세·홈 큐레이션·
  내가 개최한 목록·조회수 기록, Contest 수정, 요구사항 AI grill, 공모전 이미지가
  전부 404다(403이 아니다 — 존재를 알려주지 않는다). 유료 공모전 스위치만 꺼지면
  (공모전은 켜진 채) 추가로 견적, 본인확인이 필요한 유료 개최·재개최, 유료
  심사기간 연장, 공모전 결제가 404다 — 무료 개최(`POST /api/contests/free`)·
  공개(`POST /api/contests/{id}/publish`, #415)는 이 스위치가 꺼져도 열려 있다
  (개최 권한만 본다). `GET /api/contests/categories`·`deliverable-types`는 예외다 — 주소는
  `/contests/` 아래지만 주소만으로는 어느 제품의 것인지 갈리지 않는 공용 참조
  데이터다. 운영자 표면(`/api/operator/*`)은 두 스위치와 무관하게 그대로 연다.
- **공개 앱이 감춘다.** 공모전 스위치가 꺼지면 헤더의 「공모전」·「공모전 개최」·
  「무료 공모전 개최」(#415), 헤더 계정 메뉴의 「내 공모전」(#375, 콘솔 현관은
  없다), `/contests/**`·`/console/contests/**` 전체가 빠지거나 404다. 유료
  공모전 스위치만 꺼지면 「공모전」 링크와 「무료 공모전 개최」 CTA는 남고
  「공모전 개최」(유료) CTA만 빠진다 — `/console/contests/new`가 전부 본인확인·
  견적·결제로 이어지는 유료 흐름이기 때문이다. 「무료 공모전 개최」가 가리키는
  `/console/contests/new-free`는 개최 권한이 결제를 대신하므로 유료 스위치와
  무관하게 열려 있다(prod의 기본값이 정확히 이 조합이다). 앱과
  백엔드가 어긋나면 링크는 보이는데 앞이 404인 것이 고른 실패 모양이다
  (`CODEMIT_OPERATOR_ORIGIN`과 같은 종류의 어긋남).
- **유료 전용 스캔이 등록부에서 사라진다.** 유료 공모전 스위치가 꺼지면 환불
  둘·배분 둘·지급 관련 둘·인수인계(`payment-refund-request`·`payment-refund-
  reconcile`·`distribution-create`·`distribution-share-payout`·`payout-awaits-
  you`·`seller-registration-recovery`·`handover-release`) — `/api/internal/tick`·
  `/scans/{name}`·beat 스케줄 어디에도 안 나온다. 채점·저장소 가시성·알림·휴면·
  신원 파기·**Contest 상태 전이**(`contest-close`·`contest-judging-end` — 무료
  공모전도 마감·심사종료·수상을 거친다)는 공모전 스위치만 보고 그대로 돈다.

**한 곳에 모은 목록**은 `backend/core/contest_switch.py` 모듈 docstring이다 —
다시 켤 때 읽을 자리. **되돌리는 법**: `.env.prod`에
`CODEMIT_PAID_CONTEST_PRODUCT_ENABLED=true` 한 줄을 추가하고 배포한다 — backend 와 frontend 가
같은 줄을 나눠 읽고(frontend 는 실행 env `CODEMIT_PUBLIC_PAID_CONTEST_PRODUCT_ENABLED`, #711),
`deploy.sh` 가 설정이 바뀐 앱을 다시 띄운다(이미지를 다시 굽지 않는다). ADR을 새로 쓰지 않는다 —
되돌리기가 환경변수 한 줄이다(ADR-0037·ADR-0048).

**그래도 가드는 그대로다.** `core.adapters.check_adapter_mode`(`django.core.checks` 로
등록되어 `django.setup()` 이후 `manage.py migrate`/`check`/`runserver` 부팅 파이프라인에서
평가된다, #83)가 **열세 값**(`VERIFICATION_ADAPTER_MODE`·`PAYMENT_ADAPTER_MODE`·
`PAYOUT_ADAPTER_MODE`·`SELLER_ADAPTER_MODE`·`LLM_ADAPTER_MODE`·
`CLASSROOM_SCORING_ADAPTER_MODE`(#340, ADR-0043 — 강의실 채점 전용, `LLM_ADAPTER_MODE`와
별개다)·`LLM_REQUIREMENT_CHAT_ADAPTER_MODE`·`GITHUB_ADAPTER_MODE`(#193)·
`NOTIFICATION_ALIMTALK_ADAPTER`·`NOTIFICATION_SMS_ADAPTER`·`NOTIFICATION_LMS_ADAPTER`·
`EVENT_BUS_ADAPTER_MODE`(#380, ADR-0046 — 강의실 실시간 신호)·
`SEARCH_ADAPTER_MODE`(#451, 부모 #444 스펙 — 공모전 검색, 실물은
`contests.search_opensearch.OpenSearchContestSearch`)이
배포 환경에서 fake 이거나 임포트되지 않으면 부팅 자체를 거부한다 — 컨테이너가 뜬 채로 첫 요청에서야 죽는 것보다 정직하게 못 뜨는 편이다.

`CODEMIT_DEPLOYMENT_TARGET` 이 받는 값은 `development`(미설정)와 `production` 둘뿐이다 — 그
밖의 값(옛 `staging` 포함)은 백엔드(`config/settings.py`)와 세 앱의 `instrumentation.ts` 가
부팅을 거부한다(#844). `config/settings.py`의 `IS_DEPLOYED_ENVIRONMENT` 가 fake 어댑터
바인딩을 부팅 시점에 거부하고, `IS_PRODUCTION_DEPLOYMENT` 가 `manage.py check --deploy`가
요구하는 HSTS·SSL 리다이렉트·secure 쿠키·강한 `SECRET_KEY`를 강제한다 — 둘 다 production 에서만
참이다(묻는 질문이 달라 이름을 둘로 둔다). 운영자는 `POST /api/internal/tick`을 수동으로 쏠 수 있다(tick 은 스캔 등록부 `core/scans.py` 의 스캔
**전부**를 등록 순서로 한 바퀴 돈다 — 전이·채점·환불·배분·지급·알림. 스캔 하나만 돌리려면
`POST /api/internal/scans/{name}`, #137/#140) — 두 파일 모두 `INTERNAL_API_TOKEN`이 없으면
부팅 자체가 거부된다.

**tick 은 시간을 앞당기지 않는다.** 예전 문장은 「tick 을 쏴서 21일 시나리오를 몇 초에
재현할 수 있다」였는데 그건 사실이 아니다 — tick 은 인자를 받지 않고(`core/api.py`),
`/scans/{name}` 의 `params` 는 **fake 어댑터 시나리오 선택 전용**이며(환불의 `simulate` 등,
배포 환경은 실물 어댑터라 해당 없음), 배포 환경의 시계는 실제 시계다(ADR-0003). tick 이 하는
일은 **「지금 시점에서 이미 밀린 일을 beat 를 기다리지 않고 즉시 처리한다」**이지 미래로
가는 것이 아니다.

그래서 며칠 걸리는 시나리오를 몇 초에 보려면 **데이터의 시각을 과거로 옮긴다.** 데모 시드가
그렇게 되어 있고(9/2 에 심으면서 마감을 8/25~9/26 으로 흩뿌린다), #186 의 환불 검증도 그렇게
했다 — Contest 의 `deadline_at` 을 한 시간 전으로 옮기고 tick 을 한 번 쏘니 `contest-close` 와
`payment-refund-request` 가 같은 `as_of` 안에서 연달아 돌아 토스에 실제 취소까지 갔다.
이걸 모르고 tick 만 쏘면 「아무것도 안 움직인다」로 보인다.

**내부 API 는 컨테이너 안에서 치고, Host 헤더를 붙인다.** prod 의 backend 는 호스트
포트를 열지 않는다(#485 — 아래 「backend·events 는 겹쳐 바꾼다」) — `docker exec
codemit-prod-backend-1 …` 안에서 `127.0.0.1:8000` 으로 친다. 그때 Host 가
`ALLOWED_HOSTS` 에 없으면 Django 가 **400** 을 낸다 — gunicorn 은 멀쩡한데 400 만 온다.
`DJANGO_ALLOWED_HOSTS` 의 첫 항목을 쓴다(배포 헬스 체크가 이미 그렇게 한다).

**운영자 앱(`operator/`)도 두 compose 파일에 뜬다**(#70). 공개 앱(`frontend`)과
같은 3스테이지 이미지(`docker/operator.Dockerfile` — dev/builder/runner)를 쓰고,
배포 compose는 `target: runner`를 명시적으로 고른다. 필수 설정은
`CODEMIT_OPERATOR_ORIGIN`과 `CODEMIT_API_BASE_URL`— 배포 환경에서 둘 중 하나라도
비면 `operator/instrumentation.ts`가 첫 요청을 받기 전에 `process.exit(1)`로
프로세스를 끊는다(`throw`만으로는 Next가 그 에러를 삼켜 컨테이너가 Up인 채로
이유 없는 500만 낸다는 게 공개 앱 쪽에서 이미 확인된 사실이다).

**`CODEMIT_OPERATOR_ORIGIN`은 백엔드와 운영자 앱이 같은 `.env.prod`
줄 하나를 나눠 읽는 값이다** — 백엔드의 `OperatorOriginMiddleware`가 기대하는
오리진과 운영자 앱이 나가는 요청에 붙이는 오리진이 어긋나면 로그인을 포함한
모든 운영자 변경 요청이 조용히 403이 된다(fail-closed라 보안 구멍은 아니지만
원인을 찾기 어렵다 — 이 저장소가 이미 두 번 겪은 실패). 공개 앱의 오리진과
반드시 다른 서브도메인을 쓴다 — 같은 오리진을 공유하면 공개 앱이 뚫렸을 때
운영자 세션 쿠키까지 노출될 길이 생긴다.

**커밋이 prod 까지 가는 길은 셋이다**(ADR-0077 — 2026-11-09 #938, sandcorp-metrics 와 같은 「Actions 가 굽고 production 으로
승격, Jenkins 는 배포만」. ADR-0071 의 「병합 하나 = 배포 하나」는 그대로다):

1. **브랜치 → PR → `main`.** GitHub Actions `PR 검사`(`pr-check.yml`)가 검사 묶음·amd64 이미지 부팅 가드·e2e·celery 를 돈다
   (Jenkins PR 검사는 2026-11-09 에 꺼졌다, #932 — 「CI」 문서). 「결과」 잡이 초록(`gh pr checks <PR>`)이면 **작업자가 바로 병합한다**(`gh pr merge <N> --squash --match-head-commit <sha>`, #1657 — 병합 대기열을 걷었다). **`main` 에 직접 push 하지 않는다** — 그러면 PR 검사 없이 release 가 돈다.
   release 는 검사하지 않는다: PR 의 「결과」(ruleset 필수)가 병합을 거르고, 병합 뒤 전부와 guard 는 `after-push.yml` 이 배포와 나란히 돈다(붉으면 `ci-red` 이슈, 「CI」 문서).
2. **`main` → `production`**(GitHub Actions `release.yml`, `push: main` 과 수동 실행 — release 를 끈 뒤 켜면 `gh workflow run release.yml --ref main` 으로 한 번 돌린다, main 밖 ref 는 `main_only` 잡이 막는다, #1018). 검사는 돌지 않는다(#1090) — 두 잡이 차례로 돈다(PR 검사의 캐시를 채우는
   `cache`·`cache-node` 는 곁에서 돌고 승격은 기다리지 않는다):
   - **image** — `image.yml`: 일곱 서비스마다 `ubuntu-24.04-arm` 실행기 하나(matrix)가 `scripts/ci/images.sh arm64` 로 굽거나
     건너뛰고(문맥 해시 — 아래), 이번에 구운 앱의 **부팅 가드**(`deploy-guard.sh`, arm64 그대로), 초록이면 **문맥 태그**
     (`images-ctx.sh`), 끝으로 같은 매니페스트에 접미사 없는 `<sha>` 태그를 더한다(라이브러리가 기다리는 이름).
     `packages: write` 는 이 잡에만, 로그인은 `GITHUB_TOKEN`.
   - **promote** — `scripts/ci/promote.sh ff <sha>`: `production` 을 이 sha 로 **fast-forward 만**(`contents: write` 는 이 잡에만).
     더 새 판이 이미 승격돼 있으면(늦게 끝난 옛 실행) 건너뛴다. `GITHUB_TOKEN` 의 push 는 Actions 를 다시 깨우지 않고 Jenkins 웹훅만 깨운다.
3. **`production` → prod.** **`production` push 하나가 곧 prod 배포 하나다.** 웹훅이 Jenkins `codemit/deploy`
   잡(`Jenkinsfile` = jenkins-shared `sandcorpDeploy`, `deployFrom: 'production'`, 브랜치 지정자 `*/production`)을 부른다.
   **굽지도 검사하지도 않는다**(라이브러리 README 「승격 브랜치에서 배포」가 원문):
   - **배포할 커밋 확인**(built-in) — production 머리가 직전 성공 빌드의 sha 와 같으면 `NOT_BUILT`, 배포하기로 하면 그
     커밋에 GitHub 상태 `sandcorp/deploy` = pending.
   - **이미지 기다리기** — 일곱 `ghcr.io/sandcorporation/codemit-<서비스>:<sha>` 가 ghcr 에 보일 때까지(상한 5분, 승격 전에
     이미 올라가 있다). 못 찾으면 교체 전에 실패한다.
   - **배포**(에이전트 `oracle`) — `scripts/ci/deploy-prod.sh` 가 `deploy.sh prod <명령>` 을 Preflight → 변경 계획 → 이미지
     받기 → 교체(마이그레이션이 있으면 migrate 전에 덤프, #839; backend·events 는 겹쳐 바꾸기) → 확인 → 배포 표식 →
     **GlitchTip 해결 표시** → 정리 순으로 부른다. **「문서만」 병합**은 변경 계획이 배포 표식(`.jenkins-prod-deployed` = 마지막
     성공 배포) 기준으로 비워 교체 없이 표식만 옮긴다 — 단 `docker/.env.prod` 의 지문이 표식 옆 `.jenkins-prod-env-sha256`(600,
     성공 배포 때 `mark` 가 남긴다)과 다르거나 그 파일이 없으면 이미지는 받지 않고 backend·celery-worker·events·grader·llm-proxy
     를 지금 env 로 다시 만든다(#1372, 로그는 「env 가 바뀌어 다시 올린다」 한 줄, 지문·값은 찍지 않는다). 빌드 노드 단계가 없으니 문맥 해시(`CODEMIT_CTX_*`)가 오지 않아 변경
     계획은 경로 비교로 고른다(oracle 에이전트에는 python3 가 없다, #849).
   - **끝**(built-in) — 커밋 상태 `sandcorp/deploy` 를 success/failure 로, 실패면 그 커밋을 만든 PR 에 「배포 실패 — …」
     댓글, 디스코드 한 줄.

   **GlitchTip 해결 표시**(`scripts/ci/glitchtip-resolve.sh`)는 배포 표식이 옮겨진 뒤 직전 배포 → 이 커밋 범위의 커밋 메시지
   `GlitchTip: <id>` 줄을 resolved 로 돌린다(git·curl 만 — 예전 `build-images.sh` 가 부르던 `glitchtip_resolve.py` 와 같은 줄 꼴, 그 파이썬은 지웠다).
   쓰기 토큰은 oracle 의 `docker/.env.prod` 에 `GLITCHTIP_TOKEN_FOR_AUTOMATION=` 한 줄(주소는 `GLITCHTIP_URL`, 없으면
   `SENTRY_DSN_BACKEND` 의 호스트)이다. 없으면 「표시하지 않고 넘어간다」만 찍는다 — 배포는 실패하지 않는다. Actions 에는
   `GITHUB_TOKEN` 말고 비밀을 두지 않으므로 이 일은 배포 단계에 있다.

   **e2e 대조는 걷었다**(#938). 예전에는 PR 검사(Jenkins)가 e2e 가 본 arm64 digest 에 `e2e-<트리>-arm64` 태그를 붙이고 배포가
   떠 있는 이미지와 견줬다(`deploy.sh prod e2e-digest`, #729). Actions PR 검사는 이미지를 올리지 않아 태그가 생기지 않으므로
   그 대조와 `images-e2e.sh` 를 지웠다. 「배포되는 것은 검사가 통과한 커밋」은 release 의 promote 가
   check·image 를 둘 다 기다리는 것이 지킨다(check·image 는 병렬) — production 은 그 커밋의 check 와 일곱 이미지가 모두 초록일 때만 움직인다.

   **배포 뒤 확인·자동 되돌리기(#1092)는 스위치 뒤에 있고, 기본은 꺼져 있다.** 라이브러리의 되돌리기(`autoRollback: false`)는
   그대로 끈다 — `deploy.sh` 는 배포 표식 기준으로 바꿀 서비스를 정해서, 같은 스크립트를 옛 sha 로 다시 부르면 아무것도
   되돌리지 않는다. 되돌리기는 `deploy-prod.sh` 안에서 한다. 스위치는 oracle 의 `docker/.env.prod` 의 `CODEMIT_POSTDEPLOY=` 한 줄
   (환경변수가 먼저)이다:

   | 값 | 하는 일 |
   | --- | --- |
   | `off`(없으면) | 지금 그대로 — 확인도 되돌리기도 없다. 교체 뒤 실패(종료 2)는 사람이 본다 |
   | `check` | reindex 뒤 `scripts/ci/post-deploy-check.sh` — 실패면 표식을 옮기지 않고 2 로 끝난다 |
   | `rollback` | 교체 뒤 실패(up·verify·health·reindex·확인 어디서든)면 직전 배포 표식의 이미지로 되돌리고 2 로 끝난다 |

   확인은 한도 `CODEMIT_POSTDEPLOY_SECONDS`(기본 60초) 안에서 넷을 본다 — **준비**(backend 안 `/api/health?scope=ready`),
   **작업자**(backend 안 `/api/health` 가 작업자 생존 신호까지 200 이고 celery-worker 안 `celery inspect ping` 에 답이 있다),
   **필수 설정**(#1124 — backend·celery-worker 마다 그 컨테이너 안에서 `python manage.py check_required_settings --service
   <이름>`: 그 서비스가 실제로 읽는 값이 비었는지. 운영 설정(DB)이 env 보다 앞서는 키는 그 규칙대로 본다. 키 이름과
   「비어 있음」만 찍고 값·길이·해시는 찍지 않는다. 기다려도 채워지지 않으므로 한 번만 본다. 표는
   `backend/ops_metrics/required_settings.py` 한 곳 — `SUPPORT_EMAIL`·`OPS_ALERT_DISCORD_WEBHOOK_URL` 은 늘, `ALIGO_*` 셋은
   알림 어댑터가 알리고일 때, `OPEN_AI_API_KEY`·`ANTHROPIC_API_KEY` 는 공모전 AI 채점이 실물로 켜져 있을 때 운영 설정의
   벤더 것 하나만 celery-worker 에서. 빈 설정은 이미지를 되돌려도 채워지지 않는다 — `rollback` 이면 되돌린 뒤 확인도
   같은 줄로 실패하니, `.env.prod`(또는 운영 설정 화면)에서 그 키를 채우고 그 서비스를 다시 띄운다. 표에 키를 더하는 PR 은
   병합 전에 운영에 그 키가 있는지 대장에게 키 이름으로 확인받는다),
   **핵심 경로**(`CODEMIT_POSTDEPLOY_URLS` 의 주소마다 2xx·3xx, 쉼표나 빈칸으로 가른다). 주소는 `.env.prod` 에만 둔다 —
   켰는데 비어 있으면 확인이 실패한다. 되돌리기는 `deploy.sh prod rollback-plan` 이 실패한 계획을 표식 커밋으로 고치고
   (같은 서비스, 겹쳐 바꾸기), `post-deploy-rollback.sh`(임시 사본으로 돈다)가 그 커밋을 체크아웃해 `image`·`up`·`verify`·
   `health`·`reindex`·확인을 다시 돈다. 스키마는 되돌리지 않는다 — 직전 판 코드가 새 스키마에서 도는 것은
   [마이그레이션 호환 검사](migrations.md)가 지킨다. 표식은 옮기지 않고 잡은 빨갛게 끝나며, 운영 경보 채널(backend 운영 경보와
   같은 `OPS_ALERT_DISCORD_WEBHOOK_URL`)로 한 줄이 간다 — `🔥 [Codemit] 배포 자동 되돌리기 — <실패 sha> → <되돌린 sha> · 실패 단계: <단계> ·
   <결과>`(되돌리기 실패·되돌릴 곳 없음도). 호스트에서 curl 로 보낸다(`scripts/ci/ops-alert.sh` — 되돌리기가 실패하면 알릴 대상이 바로
   backend 다). 주소는 `.env.prod` 에만 있고 명령줄·로그에 남지 않으며, 보내기 실패는 되돌리기·끝 코드를 바꾸지 않는다(#1166). 뒤로 가는 배포
   (`ROLLBACK_SHA`)는 되돌리지 않는다. 직전 커밋의 이미지는 ghcr 에 최근 24개가 남아 있어 받을 수 있다(`ghcr_prune.py`).
   **켜는 것은 대장이 oracle `.env.prod` 에서** — `check` 로 며칠 보고 `rollback` 으로 올린다(날짜 조건은 없다, 대표 지시 2026-11-21).

   **한 줄 요약 `.postdeploy-summary`**(#1206) — 배포 작업 폴더(저장소 루트, `deploy-prod.sh` 가 도는 곳)에 한 줄이 남고,
   배포 파이프라인이 그 줄을 배포 커밋 상태(`sandcorp/deploy`) 설명에 붙인다 — work 에서 `gh` 로 본다. `deploy-prod.sh` 가 시작할
   때 지난 줄을 지운다. 줄 모양: `확인 꺼짐` · `교체 없음`(문서만) · `확인 통과(<스위치>, <초>초)` · `확인 실패(<항목>·…)` ·
   `교체 뒤 실패(<단계>)`, 되돌리기면 그 뒤에 ` → 되돌림 <sha12>`(되돌린 뒤 확인도 실패면 `, 되돌린 뒤 확인 실패`) 또는
   ` → 되돌리기 실패(<단계>)`. 커밋 상태는 공개라 항목·단계 이름과 초, sha 만 싣는다(주소·호스트·키 값 없음).

   시연: `bash scripts/ci/post-deploy-drill.sh` — 로컬 dev 스택(따로 띄우는 `codemit-drill-6`)에서 일부러 깨진 backend
   이미지로 바꿔 끼우면 확인이 실패하고, 직전 이미지로 되돌리면 다시 통과한다. 이어서 문의 이메일을 비워 띄우면 필수 설정이
   `SUPPORT_EMAIL: 비어 있음` 으로 실패하고, 채워 다시 띄우면 통과한다. 되돌리기의 순서는
   `backend/tests/test_deploy_postdeploy.py` 가 본다(꺼진 상태의 순서가 스위치를 넣기 전과 같다는 것도).

   **리허설(#1166, 2026-11-21)**: `bash scripts/ci/post-deploy-rehearsal.sh` — `deploy-prod.sh` 를 **고치지 않고** 개발 머신의
   실제 docker 로 A(지금 HEAD, 처음 배포) → B(A + `ops_metrics` 열 추가 마이그레이션 + `config/wsgi.py` 가 import 때 죽는 진입점)를
   배포한다. 운영과 다른 것은 환경 값뿐이다: 로컬 레지스트리(`CODEMIT_IMAGE_REPO`, x86 이미지에 `-arm64` 태그), 세 앱·agent-grader 는
   busybox 대역, preflight 의 ghcr 로그인 검사를 넘기는 `DOCKER_CONFIG`(빈 `ghcr.io` 항목), 임시 클론의 `.env.prod`(어댑터는 예시
   파일의 실물 경로 — 운영 설정이 fake 를 거부한다 — 키·주소는 닿지 않는 값, `COMPOSE_PROJECT_NAME=codemit-rehearsal-<오프셋>`),
   가짜 웹훅, `image prune`·`builder prune` 만 건너뛰는 `docker` 감싸개(deploy.sh 의 prune 은 호스트 전역이다).
   **스크립트를 바꿔야 돌릴 수 있는 곳은 없었다.**

   | 시각(UTC) | 단계 |
   | --- | --- |
   | 07:59:48 → 08:01:00 | A 처음 배포 — 마이그레이션 전부, 확인 통과(11초), 종료 0, 표식 A |
   | 08:01:03 | B 배포 — plan: backend 만, 마이그레이션 `ops_metrics.9999` |
   | 08:01:15 | 마이그레이션 적용(새 이미지의 일회성 컨테이너 — `manage.py` 는 wsgi 를 읽지 않아 성공) |
   | 08:01:16 → 08:05:21 | backend 겹쳐 바꾸기 — 새 것이 `rehearsal: 일부러 깨진 진입점` 으로 죽고, 옛 A 컨테이너가 그대로 받는다 |
   | 08:05:21 | `교체 뒤 실패(up)` → `rollback-plan`(PLANNED_COMMIT=A) |
   | 08:05:22 → 08:06:28 | `post-deploy-rollback.sh`: A 체크아웃 → image backend → up(적용할 마이그레이션 없음, A 를 다시 겹쳐 바꾸기) → verify·health 셋 |
   | 08:06:28 → 08:06:41 | reindex → 배포 뒤 확인 통과(10초) → 종료 2, HEAD·표식 A |
   | 08:06:41 | 경보 한 줄: `🔥 [Codemit] 배포 자동 되돌리기 — 10822af472fc → fd3adaf9be2e · 실패 단계: up · 되돌렸다, 확인 통과` |

   B 의 열(`rehearsal_note`)은 남아 있고(스키마는 되돌리지 않는다), A 이미지가 그 스키마 위에서 확인을 다시 통과했다(11초).
   걸린 시간: 실패 판정까지 258초, 되돌리기 80초. 판정이 긴 것은 겹쳐 바꾸기의 기다림이다 — 문구는 「150초」지만 시도마다
   `exec` 가 몇 초씩 더 걸려 245초를 기다렸다. 그동안 옛 컨테이너가 받으므로 끊김은 없다.
   **#1189 뒤(2026-11-21 재실행)**: 기다림을 벽시계 마감으로 재고 죽은 새 컨테이너는 바로 실패로 본다. 리허설은
   진입점을 두 가지로 깨뜨린다(`CODEMIT_REHEARSAL_BREAK`). `crash`(기본, 보통 예외 — gunicorn 마스터가 「Worker failed
   to boot」로 끝나 재시작에 들어간다)는 판정 **7초**·되돌리기 84초, `hang`(`SystemExit` — 워커만 끝나고 마스터가 끝없이
   다시 띄워 컨테이너는 running)은 판정 **155초**(마감 150초)·되돌리기 51초. 되돌리기 안의 정상 겹쳐 바꾸기는 응답까지
   backend 6~7초·events 7초로 전과 같다(첫 확인은 곧바로, 간격 5초 그대로). 리허설의 첫 두 판은 가짜 값이
   운영 설정 검사(`DJANGO_SECRET_KEY` 길이, 실물 어댑터의 키)에 걸려 A 에서 멈췄고, 그때는 「되돌릴 곳 없음」 경보가 갔다.
   **#1206(2026-11-21)**: 위 `crash` 판 되돌리기 84초 가운데 약 30초가 옛 backend(살아 있던 A) 멈춤이었다(유예 끝).
   같은 리허설을 다섯 판(main 에서 crash 셋·hang 하나, 그 PR 의 트리에서 crash 하나) 다시 돌리자 옛 backend 멈춤은
   매번 1~2초, 되돌리기는 41~50초였다 — 재현되지 않았다(원인 미확인, 그 순간 끝나지 않은 연결이 하나 있었다고 본다).
   되돌리기가 멈추는 옛 것이 이미 죽은 판이면 이제 유예 없이 지우고, 살아 있으면 멈춤 초를 로그에 남긴다(아래 「겹쳐 바꾼다」).

   **prod 를 멈추려면 Jenkins 에서 `codemit/deploy` 를 「Disable」한다.**

   **되돌리기는 둘이다.** ① **정석: `main` 에 revert PR** — 병합되면 release 가 그 커밋을 검사·굽고 production 을 앞으로
   옮겨 배포한다(production 은 앞으로만 간다 — ruleset 이 강제 push·삭제를 막는다. production 을 옛 sha 로 옮기는
   워크플로는 두지 않는다). ② **급하면 Jenkins 「Build with Parameters」의 `ROLLBACK_SHA=<sha 40자>`** — 빌드 없이 그 커밋의
   이미지로 같은 절차를 돈다(`deploy-prod.sh` 가 그 커밋을 체크아웃한다). production 은 그대로라 다음 승격이 다시 앞으로
   간다 — 그 전에 revert PR 을 넣는다. 같은 커밋을 다시 배포할 때도 `ROLLBACK_SHA` 에 그 sha. **env 만 고쳤으면 지금
   production sha 로 `ROLLBACK_SHA` 재배포** — env 지문이 달라 앱 컨테이너를 다시 올린다(#1372).
   Actions image job 이 실패하면 해당 GitHub Actions 실행을 고치거나 다시 실행한다. Jenkins 는 빌드 노드를 선택하지 않고, `ROLLBACK_SHA` 도 Actions 가 GHCR 에 올린 이미지에만 쓴다.

   예전 흐름: 2026-10-02 ~ 10-15 에는 GitHub Actions(`images.yaml`)가 이미지와 가드를 돌리고 `staging` 을
   앞당겼고 그 push 가 이 잡을 불렀다(조직의 Actions 분량이 바닥나 떠났다 — ADR-0061). 10-15 ~ 10-30 에는
   한 빌드가 amd64·arm64 둘을 굽고 staging 에 배포했으며 prod 는 파라미터를 켠 빌드만 갔다(2026-10-30 에 staging 과 함께 걷었다, ADR-0068). 2026-10-23(#779) 전에는 `production` 을 배포 **전**에
   앞당기고 웹훅이 별도 잡 `codemit-deploy-prod`(`Jenkinsfile.production`, `Jenkinsfile` 의 배포 단계를 복제한
   것)를 깨웠다. 10-30 ~ 11-05 에는 열차가 rebase 병합하고, 배포 잡이 「대상 확인」에서 GitHub 의 `production` 과 견줘
   「문서만」을 가르고 배포가 초록이면 `production` 을 앞당겼다. 11-05 ~ 11-09 에는 `main` push 하나가 빌드 노드에서 굽고 곧장 배포했다(ADR-0071). 2026-11-09(#938)부터 `production` 은 다시 운영 머리다 — 이번에는 Actions 가 검사·이미지 뒤에 앞당기고, Jenkins 는 그 push 만 배포한다.

배포 단계(`scripts/ci/deploy-prod.sh`)는 `deploy.sh prod <명령>` 을 차례로 부르는 얇은 껍데기이고, **home 의 Jenkins(같은 컨트롤러)에
붙은 에이전트 `oracle`** 에서 돈다(라이브러리의 `deployDir` = `ws('/home/jenkins/agent/workspace/codemit-deploy-prod')`).
에이전트는 Oracle A1 호스트의 `jenkins-desktop-agent`
컨테이너(root·호스트 docker 소켓, 이미지 정의는 호스트 `/server/jenkins`)이고, 이제 **이미지를 굽지
않고 ghcr 에서 받기만 한다**(아래). 비상용 로컬 빌드(`DEPLOY_IMAGE_SOURCE=build`)를 쓸 때만 그 이미지에
buildx 가 있어야 한다 — 없으면 Dockerfile 의 `RUN --mount` 에서 네 빌드가 전부 죽었다(2026-09-14 빌드
#4~#6, 지금은 `deploy.sh` preflight 가 먼저 멈춘다). 호스트 `/var/jenkins_home/workspace` 가 컨테이너
`/home/jenkins/agent/workspace` 로 붙어 있어, 노드의 Remote root directory 는 컨테이너 경로
`/home/jenkins/agent`, 단계의 `customWorkspace` 는 `workspace/codemit-deploy-prod`(옛 잡 이름) 여야 호스트의
`/var/jenkins_home/workspace/codemit-deploy-prod` 에 둔 `docker/.env.prod`(chmod 600)·배포 표식 `.jenkins-prod-deployed` 를
쓴다 — 경로가 바뀌면 preflight 가 멈춘다. 상대 `customWorkspace` 는 노드의 Remote root 기준이지 그 아래
`workspace/` 가 아니다(`codemit-deploy-prod` 로 뒀던 #520 은 `/home/jenkins/agent/codemit-deploy-prod` 에 새로 clone 해
「`.env.prod` 이 없다」로 멈췄다). 노드·`.env.prod` 는 저장소 밖에서 사람이 만든다.

**이미지는 GitHub Actions `image.yml` 이 굽는다 — prod 서버는 받기만 한다**(2026-09-17 ghcr, 2026-10-15 Jenkins —
#705, ADR-0061, 2026-11-09 Actions — #938, ADR-0077). 예전에는 배포마다 각 서버가 다시 구웠다 — prod(oracle)는
배포마다 제 CPU 로 Next 빌드 셋을 돌렸다. 지금은 `main` 에 들어온 커밋마다 release 의 image 잡이 서비스마다
`ubuntu-24.04-arm` 실행기에서 `scripts/ci/images.sh arm64` 를 돌려 ghcr(`ghcr.io/sandcorporation/codemit-*`)에 일곱 전부 `codemit-<서비스>:<sha>-arm64` 로 올린다 — backend·세 앱·search(#450/#451)·pgbouncer
(#453/#458)·agent-grader(#999). 노드가 제 아키텍처로 굽는다 — 에뮬레이션이 없다. 예전에는 home 가 같은 여섯을 `-amd64` 로도 구웠다(2026-10-30 에 걷었다, #840·#841). 레지스트리 캐시(`codemit-buildcache:<서비스>-<태그>`)
를 함께 쓰고, 노드에는 buildx 빌더 `codemit-images`(docker-container 드라이버 — docker 드라이버는 캐시를
내보내지 못한다)가 남아 제 캐시를 20GB 까지 둔다. 예전에는 GitHub 호스티드(그 전 셀프호스티드 mac, 그
전 home)가 커밋마다 열둘을 다 구웠다.

- **바뀌지 않은 서비스는 굽지 않는다**(#705). `scripts/ci/image_context.py` 가 서비스마다 빌드
  문맥 해시를 낸다 — Dockerfile 이 읽는 경로 아래 파일 중 `.dockerignore` 가 문맥에서 빼지 않는 것의
  blob 목록(BuildKit 과 같은 규칙을 해시에도 적용한다 — e2e 스펙·단위 시험·시험 설정만 고친 커밋은
  해시가 그대로라 굽지 않는다, #714)·그 Dockerfile·루트
  `.dockerignore`(와, 있으면 BuildKit 이 그 대신 쓰는 `docker/<서비스>.Dockerfile.dockerignore`)·빌드 대상·플랫폼. 태그 `ctx-<해시>-<arch>` 가 ghcr 에 있으면 굽지 않고
  커밋 태그를 그 매니페스트에 더하기만 한다(`imagetools create --prefer-index=false` — 같은 digest,
  수 초). **구운 이미지는 커밋 태그로만 올리고, `ctx-` 태그는 굽기와 부팅 가드가 모두 초록인 뒤에**
  「문맥 태그」 단계(`scripts/ci/images-ctx.sh`)가 붙인다(#709) — 가드에서 떨어졌거나 굽기가 실패한
  빌드의 이미지는 ctx 가 없어 다음 빌드가 다시 굽고 가드도 다시 돈다(같은 커밋을 다시 돌려도). 콘솔에 서비스마다 「굽는다/건너뛴다」 한 줄이 남는다. `deploy.sh plan` 도
  **같은 해시로** 바꿔 끼울 서비스를 고른다(#712, `image_context.py changed <직전 배포> HEAD` — 양쪽 커밋의 표에서 경로 목록·빌드 대상·`HASH_VERSION` 까지 읽어 해시 전체를
  견준다, #729·#738) — 직전 배포와
  지금 커밋에서 문맥이 다른 서비스만 받아 띄우므로, 문맥 밖 파일(e2e 스펙·playwright 설정)만 바뀐 커밋은
  아무것도 다시 띄우지 않는다(예전의 경로 패턴은 `frontend/playwright.config.ts` 주석 하나에
  frontend 를 다시 띄웠다, #474). **prod 에이전트(`jenkins-desktop-agent`)에는 python3 가 없다**(#849). Actions 이미지 빌드의 문맥 해시는 배포 단계로 전달되지 않으므로, `plan` 은 경로 비교로 바꿀 서비스를 고른다. compose
  파일·없는 컨테이너·앱 실행 env 의 규칙은 그대로다. **어떤 경로가 문맥에 드는지는
  Dockerfile 을 읽어 정하고 `scripts/test_image_context.py` 가 못 박는다**(PR CI) — Dockerfile 이
  새 경로를 `COPY` 하는데 표에 없으면 빨갛다. 빠뜨리면 그 경로를 고친 커밋이 옛 이미지로 배포된다.
- **이미지는 환경을 모른다 — 아키텍처로만 가른다**(#711, ADR-0062). 세 Next 앱도 빌드 인자가 없다:
  공개 값(Sentry DSN·환경·release, 토스 클라이언트 키, 포트원 store·channel, 문의 주소, 공모전·유료
  공모전 스위치)은 compose 의 `environment:` 가 서버의 `docker/.env.<target>` 에서 `CODEMIT_PUBLIC_*` 로
  넣고, 앱은 서버에서 그것을 읽어 루트 레이아웃이 브라우저로 넘긴다(`<앱>/lib/public-config.ts`).
  방문 메트릭 스니펫(Sandcorp 공통, #785)도 같은 길이다 — `.env.<target>` 의 `METRICS_SNIPPET_URL` 이
  frontend·classroom 둘의 `CODEMIT_PUBLIC_METRICS_SNIPPET_URL` 로 들어가 `<head>` 의 `<script defer
  src=… data-site="codemit">` 한 줄이 된다. operator 에는 없고, 비우면 태그 자체가 없다 —
  켜고 끄는 데 코드 변경이 없다.
  그래서 배포 잡은 arm64 여섯만 굽는다(예전에는 amd64 까지 열둘).
  값을 바꾸면 `.env.<target>` 을 고치고 배포한다 — `deploy.sh plan` 이 떠 있는 앱의 compose 설정 해시를
  지금 설정과 견줘 어긋난 앱을 다시 띄운다(이미지를 다시 굽지 않는다). 견주지 못하면(`config --hash` 실패 등)
  그 메시지와 「견줄 수 없어 다시 띄운다」를 찍고(실제 어긋남의 로그와 갈린다) 다시 띄운다(#727·#733, `backend/tests/test_deploy_plan_app_env.py`). 어느 키가 어느 이름으로 가는지는
  `docker/prod.env.example` 과 compose 파일의 앱 서비스에 있다.
- **ghcr 쓰기는 Actions 의 `GITHUB_TOKEN`**(image 잡만 `packages: write`, `docker/login-action`)이다 — 패키지는 Actions 가
  만들어 저장소에 연결된다(#938 에서 Jenkins 개인 토큰이 만든 옛 패키지를 지우고 새로 만들었다). 패키지가 저장소에 연결돼 있지 않으면 `GITHUB_TOKEN` 의 push 는 `permission_denied` 로 막힌다. Jenkins 용 GHCR 쓰기 자격은 필요 없다.
- **부팅 가드**(`scripts/ci/deploy-guard.sh <앱>`, `CODEMIT_GUARD_ARCH` 기본 arm64)는 이번에 구운 앱만 본다 — prod(arm64) 이미지는 Actions 의 image workflow 에서 가드한다(#838·#840) — 건너뛴 앱의 이미지는
  ctx 태그가 가드 뒤에만 붙으므로 이미 한 번 지났다.
- **서버는 배포 에이전트 컨테이너에 한 번 저장해 둔 ghcr 로그인으로 받는다**(read:packages
  classic PAT). 두 컨테이너(home 의 `jenkins`, oracle 의 `jenkins-desktop-agent`) 모두
  `/root/.docker` 가 named volume 이라 컨테이너를 다시 만들어도 남는다(oracle 은 2026-09-17
  에 `jenkins_docker` 를 붙였다). 로그인이 없으면 `deploy.sh preflight` 가 멈추고, PAT 가
  만료되면 pull 에서 멈춘다. ghcr 는 git SSH 키로 인증할 수 없다.
- Jenkins 배포 에이전트에는 GHCR 읽기 자격만 둔다(`scripts/ghcr-setup-wizard.sh`). 이미지가 없거나 못 받으면 배포는 교체 전에 실패한다. `Jenkinsfile`(배포)은 PR 검사가 보지 못한다 — 바꾼 PR 의 첫 실행이 곧 그 병합의 배포다.
- **GitHub 에는 비밀을 두지 않는다**(#752, #930·#938 — 워크플로는 `GITHUB_TOKEN` 하나만 쓴다). 저장소
  변수·시크릿(옛 `PROD_*`·`JENKINS_*` 등, `PROMOTE_DEPLOY_KEY`·`JENKINS_API_TOKEN`·
  `GLITCHTIP_TOKEN_FOR_AUTOMATION`)과 Deploy key `promote-production` 은 지웠다 — 공개 값은 서버의
  `.env.<target>`(#711), Jenkins 의 GitHub 쓰기는 자격증명 `github-sandcorporation-token`, GlitchTip 쓰기
  토큰은 oracle 의 `docker/.env.prod`(`GLITCHTIP_TOKEN_FOR_AUTOMATION`, #938 — 그 전에는 Jenkins 자격증명 `glitchtip-automation-token`)다. 조직 셀프호스티드 러너는 0대다(2026-10-15).

**prod 배포는 `production` 의 push 가 부른다**(2026-11-09 #938 — 2026-10-30 #840 ~ 11-09 는 `main` push, 11-05 #873 부터 jenkins-shared). Jenkins 잡
`codemit/deploy`(`/var/jenkins_home/jobs/codemit/jobs/deploy`)는 **Pipeline** 이고(`<flow-definition>`, `scriptPath: Jenkinsfile`),
브랜치 지정은 `*/production`(대장이 바꾼다 — 바꾸기 전에는 라이브러리 gate 가 main push 를 「배포 브랜치가 아니다」로 `NOT_BUILT`),
트리거는 GitHub 웹훅(`githubPush()`)이다. 승격이 이미지 뒤라 배포 단계에 닿는 순간 이미지는 ghcr 에 있다. 노드마다 첫 단계가 고른 커밋(`DEPLOY_SHA`)을 체크아웃하므로 그 사이 `main` 이
움직여도 한 빌드는 한 커밋이다. 한 push 에 병합이 여럿 묶이면 끝 커밋만 배포되고 그 앞 병합 커밋에는 상태가 없다
(`wait-deploy.py` 는 그 뒤 첫 `sandcorp/deploy` 커밋을 본다). 늦게 도착한 옛 커밋은 `deploy.sh plan` 이 「더 새 커밋이
이미 배포돼 있다」로 건너뛰고, 배포 표식도 뒤로 옮기지 않는다.

**배포는 `deploy-prod.sh` 가 차례로 부르는 `deploy.sh` 의 명령이다** — 「Preflight → 변경 계획 → 이미지 받기(서비스별 병렬
pull) → 교체 → 확인 → 배포 표식 → GlitchTip 해결 표시 → 정리」. `plan` 이 `.jenkins-<대상>-plan` 에 `KEY=value` 로 적은 계획을 그 스크립트가 읽어
받을 이미지를 정한다. 논리는 여전히 `deploy.sh` 에만 있고, 사람이 손으로 돌릴 때는 `deploy.sh <대상>`(= `all`) 한 번이면
전부 돈다. 종료 코드는 라이브러리 약속이다: 1 = 교체 전 실패(옛 서비스 그대로), 2 = 교체 뒤 실패. 2026-11-05 전에는
`Jenkinsfile` 이 단계마다 한 줄씩 불러 Jenkins 화면에 단계가 보였다 — 지금은 「배포」 단계 하나의 콘솔에 `== deploy.sh prod
<명령>` 줄로 남는다. 더 예전에는 잡이 freestyle 이라 `Jenkinsfile` 이 읽히지 않았고, 그걸 모르고 Jenkinsfile 만 고쳤다가
빌드가 `cannot open ./deploy.sh` 로 통째로 실패한 적이 있다.

**빌드가 끝나면 디스코드로 결과가 간다**(2026-09-18, 지금은 라이브러리) — ✅ 성공 · ❌ 실패 · ⚪ 중단, 커밋 12자·빌드 번호·
빌드 노드·소요 시간·빌드 주소 한 줄(`[Codemit] 배포 SUCCESS — <sha> · #N · 빌드 macos · …`). 건너뛴 빌드(`NOT_BUILT`)는
보내지 않는다. 배포는 사람이 화면을 보고 있지 않을 때 도는 일이라 끝났다는 사실이 사람에게 닿는 자리가 없었고, 실패는 더
그랬다(2026-09-17 배포가 정리 단계에서 빨갛게 끝난 것을 한참 뒤에 알았다). 같은 결과가 GitHub 커밋 상태 `sandcorp/deploy`
로도 남는다 — work 의 작업자에게는 Jenkins 자격이 없어 이것을 읽는다.

**웹훅 주소는 저장소에 없다** — Jenkins 자격증명(Secret text) `discord-deploy-webhook`
이 들고 있고 파이프라인은 이름으로만 부른다. 그 값을 아는 사람은 그 채널에 아무 말이나
올릴 수 있어서 커밋에 남기지 않는다. **알림이 실패해도 빌드 결과는 그대로다** —
`catchError` 와 `|| true` 가 그것을 보장하므로, 자격증명이 없는 Jenkins 에서도 배포는
그대로 돈다.

**운영 경보는 다른 웹훅으로 간다**(#830) — backend·celery 의 env `OPS_ALERT_DISCORD_WEBHOOK_URL`
(`.env.prod`, compose 파일이 `${OPS_ALERT_DISCORD_WEBHOOK_URL:-}` 로 이름만 넘긴다,
예시는 `docker/*.env.example`·`backend/.env.example`). 빌드 알림의 Jenkins 자격증명은 CI 의 것이라 쓰지
않는다. **비어 있으면 보내지 않고 상태만 기록한다** — 콘솔 `/ops` 경보 패널은 그대로 채워진다. 값은 대표가
서버의 env 파일에 넣고, 저장소·로그에는 남기지 않는다(전송 실패 로그도 예외 종류만 적는다).
**둘째 알림 목적지**(#1364) — 같은 본문을 `OPS_ALERT_NOTICE_WEBHOOK_URL`(디스코드 꼴 `{"content": …}` 을 받는 주소, 선택·필수 설정 아님, 비면 건너뛴다)로도 나란히 보낸다. backend 경보(web·celery worker·beat)와 배포 뒤 경보(`scripts/ci/ops-alert.sh`)가 읽는다. 값을 넣은 뒤 backend·celery worker·beat 컨테이너를 다시 띄운다. 두 전송은 서로 독립이고, 둘째는 알림마다 한 번만 보낸다(다시 보내지 않는다).

**배포 끝에 호스트의 도커 디스크를 비운다**(`deploy.sh <대상> prune`, 2026-09-17). 커밋마다
ghcr 에서 새 태그를 받으니 옛 커밋 이미지가 쌓이고, oracle 에는 ghcr 이전에 굽던 빌드 캐시가
남아 있었다(정리 전 home 이미지 78GB·빌드 캐시 107GB·루트 86%, oracle 이미지 76GB·캐시 47GB).
이 저장소의 ghcr 이미지 중 **이번 커밋 것이 아닌 것**과, 태그 잃은 이미지, 사흘 넘게 안 쓴
빌드 캐시만 지운다 — 돌고 있는 컨테이너가 쓰는 이미지는 도커가 거절해 남고, 다른 프로젝트의
이미지는 건드리지 않는다(`image prune -a` 를 쓰지 않는다). 정리는 무엇이 실패해도 0 으로
끝나 배포를 실패로 만들지 않는다. 되돌리기는 ghcr 에서 다시 받는다.

**그 정리는 호스트 디스크만 비운다 — ghcr 쪽은 따로 지운다**(2026-09-20, Jenkins 잡
`codemit/ghcr-prune` — `Jenkinsfile.ghcr-prune`·`scripts/ci/ghcr_prune.py`, 2026-10-02 에 Actions
에서 옮겼다). 레지스트리에 쌓이는 옛 버전을 아무도 걷지 않아 **쓰기가 403 으로 막혔다**:
09-18 까지 초록이던 이미지 잡이 09-20 부터 전부 ghcr 토큰 교환에서 403 을 받아 **배포가 이틀
멈췄다**. 그때 실측이 이미지 여섯 99 버전 · 빌드 캐시(`codemit-buildcache`) **176 버전**이다 —
캐시 쪽은 대부분 태그 없는 블롭이라 화면에서 보이지도 않는다. **읽기는 그대로 됐다** — 쓰기만
막히는 것이 용량 초과의 모양이다. 지금은 매일 새벽 4시(서울)와 손으로 도는 잡이 패키지마다
최근 것만 남기고 지운다(이미지 24·캐시 10, 파라미터로 바꾼다, `DRY_RUN` 도 있다 — 이미지는 2026-10-15 에 12 에서 24 로 올렸다: 하루에 열 번 넘게 배포하는 날은 12 로는 되돌리기 창이 하루가 안 됐다). **지금 `main` 끝 커밋의
태그를 가진 버전은 몇 번째든 남긴다**(#705 — 지울 때마다 GitHub 에서 다시 읽고, 못 읽으면 지우지 않고 멈춘다, #709. 옛
`production` 브랜치가 남아 있으면 그 끝도 남긴다 — #873 뒤로 움직이지 않는다) — 바뀌지 않은 서비스는 옛 버전에 커밋
태그만 더해지므로 배포 중인 이미지가 오래전에 만든 버전일 수 있다. 순서는 태그가 붙은 때(`updated_at`)로
센다. `ctx-` 태그만 남은 버전은 다른 버전처럼 순서대로 지워지고, 그러면 그 문맥을 다음에 한 번 다시 굽는다. **빌드 캐시는
이름으로 가른다**(#727): 지금 이름(`<서비스>-arm64`, 일곱)은 늘 남기고, 옛 이름(`<앱>-prod`·`<서비스>-amd64` 등)은 늘 지우고,
캐시 10 은 태그 없는 버전에만 센다 — 순서로만 자르면 (당시 amd64 까지) 살아 있는 태그 열둘이 10 을 넘어 드물게 굽는 search·pgbouncer 의
캐시가 지워졌다. **병합되지 않은 커밋의 이미지는 순서보다 먼저 지운다**(#729): PR 검사는 브랜치 커밋 sha 로
이미지를 올리는데(열차 시절에는 쌓은 묶음 sha) squash 병합이라 그 sha 는 main 에 오지 않아, 순서로만 자르면 이것들이 12 를 채워
main 커밋의 되돌리기 창이 줄었다. 잡이 main 의 커밋 목록(`--main-shas`, 얕은 체크아웃이면 쓰지 않는다)을 넘기면
커밋 태그가 전부 main 에 없고 `ctx-` 도 없는 버전을 먼저 지우고 12 는 나머지로 센다 — 지금 도는 PR 검사의 것은
6시간 유예로 남긴다(2026-10-15 실측: classroom 26 버전 중 4개가 그런 버전이었다). **레지스트리
쓰기가 막혀도 이 삭제는 된다.** 토큰은 Jenkins 자격증명 `ghcr-prune-token`(Secret text·Secret file·아이디/비밀번호 어느 종류든) — **classic PAT**
(`read:packages`·`delete:packages`)여야 한다(fine-grained 토큰은 패키지 API 에 닿지 못한다).
**되돌릴 수 없지만 돌고 있는 서비스는 영향이 없다**: 배포된 이미지는 이미 그 호스트에 있고,
지워서 잃는 것은 그 커밋으로 pull 해 되돌리는 길뿐이다(최근 몇 커밋은 남는다).

**기반 서비스(db·redis)는 배포가 건드리지 않는다**(#790, 2026-10-26). `deploy.sh up` 은
`up -d --no-recreate db redis` 이고 compose 의 두 이미지는 멀티아키 인덱스 digest 로 고정이다
(`redis:7-alpine@sha256:…`). 같은 호스트의 다른 프로젝트가 `redis:7-alpine` 태그를 새로 받으면
compose 가 이미지 id 가 달라졌다며 redis 를 재생성해(prod 10-26 00:03) 큐가 비워졌다. 올릴 때는
compose 의 digest 를 커밋으로 바꾸고, 호스트에서 `sh ./deploy.sh prod recreate-infra`
를 손으로 부른다(Redis 비워짐·db 잠깐 끊김을 감수할 때만).

**기반 이미지는 digest 로만, 올림은 Dependabot PR**(#945, 2026-11-18). `docker/*.Dockerfile` 의 외부
`FROM`(uv·node·opensearch·debian)과 compose.prod 의 외부 `image:` 는 `이름:태그@sha256:<멀티아키 인덱스 digest>` 다 —
`docker buildx imagetools inspect <이름:태그>` 의 `Digest:`(운영은 arm64, CI 는 amd64 라 인덱스여야 한다).
태그만 쓴 줄은 `scripts/test_release_flow.py` 가 PR 검사에서 막는다. `.github/dependabot.yml` 이 `/docker`
를 주 1회 보고 digest·부 판을 올리는 PR 을 연다(`ignore` 로 주 버전 갱신은 끈다, #1147 — node 22→26·opensearch 2→3
같은 런타임 판 올리기는 따로 티켓으로 한다). `search.Dockerfile`·`pgbouncer.Dockerfile` 의 digest 가 바뀌는 병합은 `deploy.sh` 가 이미지를 새로 구워 운영
search·pgbouncer 컨테이너를 바꿔 끼운다 — 그 Dependabot PR 은 때를 골라 넣는다.

**backend 이미지에는 dev 의존이 없다.** `docker/backend.Dockerfile` 이 `uv sync --locked --no-dev` 로 설치하고
`UV_NO_DEV=1` 을 남긴다 — 시험은 호스트와 CI 이미지(`docker/ci.Dockerfile`)에서 돈다.

**backend·events 는 겹쳐 바꾼다 — 배포 중에도 요청이 끊기지 않는다**(#485, 2026-09-22).
예전에는 컨테이너를 내리고 새로 올려, 배포마다 공개 앱이 13~16초 동안 500 을 냈다(당시 staging
실측, GlitchTip 64·74·75 — BFF 재시도 예산 약 15.8초보다 길었다). 지금은 `deploy.sh` 의
`rolling_replace` 가 서비스를 잠시 둘로 늘려(`--scale 2 --no-recreate`) 새 것이
`/api/health?scope=ready`(db·redis 만 — 워커 신호는 안 본다, #949)에 답한 뒤에야 옛 것을 멈추고, 새 것의 이름을 옛 이름(`…-backend-1`)으로
되돌린다 — 그래서 `docker exec codemit-prod-backend-1` 은 배포 뒤에도 그대로다. 새 것이
150초(벽시계 마감 — 시도 횟수로 세지 않는다, #1189) 안에 답하지 않거나, 그 전에 새 것이 죽으면(exit·재시작 반복 —
마감을 기다리지 않는다) 새 것만 지우고 배포가 실패로 끝난다 — **옛 것은 계속 요청을
받는다.** 교체 뒤 `verify` 는 compose 정의의 서비스 전부(`config --services`)가 running 인지 본다 — 컨테이너가
없거나 멈춰 있으면(`ps -a`) 실패다(#1189, 예전에는 「없다」만 찍고 통과했다). celery-worker 는 지금처럼 내리고 올린다(그 안에서 `-B` 로 도는 beat 는 하나여야 하고
태스크는 Redis 에서 기다린다).

**옛 것은 SIGTERM 으로 따뜻하게 내려간다**(#1170). backend·events 의 compose 명령은 `sh -c "… && exec gunicorn …"`·
`sh -c "exec uvicorn …"` 이다 — `exec` 가 없으면 PID 1 이 sh 로 남아(단일 명령도 sh 가 exec 하지 않았다) SIGTERM 을
넘기지 않고, `docker stop -t <grace>` 가 유예를 다 채운 뒤 SIGKILL 해 진행 중 요청이 끊겼다. 실측(dev 이미지,
운영과 같은 명령, 2026-11-21): gunicorn 사슬 22.7초 → **4.9초**(「Handling signal: term」 → 워커 마무리),
uvicorn 11.0초 → **2.5초**. 그래서 `rolling_replace` 가 옛 것을 내리는 시간도 유예 끝(30초·10초)이 아니라
진행 중 요청이 끝나는 때다. `test_compose_commands_exec.py` 가 compose 파일의 `sh -c` 마지막 명령이 `exec` 인지 본다.
**이미 죽은 옛 것은 유예 없이 지운다**(#1206). 자동 되돌리기에서 옛 것은 방금 실패한 판일 수 있다 — 재시작을
되풀이하거나(`restarting`, 또는 running 이어도 재시작 이력) 끝나 버린 컨테이너는 받던 요청이 없으므로 `docker rm -f`
한다(새 것의 「죽었다」 판정과 같은 `container_gave_up`). 살아 있는 옛 것은 그대로 SIGTERM + 유예다. 로그에
「옛 것을 내렸다 — 따뜻한 종료 N초(유예 M초)」가 남는다 — N 이 유예와 같으면 끝나지 않은 연결이 있었던 것이다.

**`/api/health` 의 워커 신호와 롤링**(#949). 신호(TTL 90초)가 끊겨도 `/api/health`(전체)가 503 인 것은 감시용이고,
배포 판정(`rolling_replace`·`health`)은 `?scope=ready` 라 영향이 없다. 겹쳐 바꾸는 배포에서 celery-worker 는
`up -d` 한 번에 옛 것 종료 → 새 것 시작이라 신호가 끊기는 구간은 종료~새 `worker_ready` 사이(수 초~수십 초)로 TTL 90초
안이다. grader 는 옛 것이 따뜻한 종료(최대 4분)를 하는 동안에도 신호 스레드가 살아 있어 키가 유지되고, 프로세스가
끝난 뒤 새 것이 뜨는 사이만 비며 TTL 안이다. 겹쳐 바꾸지 않는 길(표식 마이그레이션·풀러 교체)은 grader 를 먼저
내리고 backend 도 내리므로 그 구간은 backend 자체가 없다 — 마이그레이션 시간 + 90초 이상 503 이 이어질 수 있다.

**beat 는 celery-worker 안에서 돈다**(#859) — 따로 띄우던 `celery-beat` 컨테이너를 걷었다(oracle
메모리 153MiB). worker 는 `-B --concurrency 2` 로 뜬다. beat 일정은 파일 없이 메모리에만 있다
(`CELERY_BEAT_SCHEDULER = celery.beat:Scheduler`, #1329 — 옛 일정 파일 밑의 `dbm.sqlite3` 가 「locking
protocol」로 beat 프로세스를 죽인 적이 있다). 그래서 worker 가 새로 뜨면 60초 스캔은 60초 뒤, 시각 작업은 다음
그 시각에 첫 발사하고, 내려가 있던 동안 놓친 시각 작업을 뒤늦게 쏘지 않는다 — 파일도 /tmp 라 배포마다 사라졌으니
배포 때는 전과 같다. 그래서
**celery-worker 는 replica 를 늘리지 않는다** — 늘리면 beat 가 그만큼 늘어 주기 작업이 겹쳐 쏘인다.
늘려야 하면 beat 를 다시 떼어 낸다. compose 에서 사라진 옛 `celery-beat` 컨테이너는 `deploy.sh` 의
`retire_orphan_services` 가 마이그레이션·새 worker 보다 먼저 걷는다(채점 고아와 같은 자리). prefork
자식을 둘로 둔 근거(2026-11-01 prod 8시간 9,907건: 최장 0.17초·평균 0.02초·분당 약 20건)는
`docker/compose.prod.yaml` 의 celery-worker 주석에 있다.

**강의실 채점 `grader` 는 맨 끝에, 최대 4분 걸려 바뀐다**(#584, ADR-0059). 강의실 채점은 이
상주 프로세스가 한다 — backend 와 같은 이미지로 `python manage.py grader` 하나(브로커 없이 DB 의
「큐에 넣은 시각」을 읽고, 전역 64·클래스당 8 건을 비동기로 기다린다). 벤더를 3분까지 기다리므로
`stop_grace_period: 4m` 이다 — `up -d` 가 옛 컨테이너에 SIGTERM 을 보내면 grader 는 새 후보를 잡지
않고 채점 중인 것을 마저 끝낸다. 그래서 `deploy.sh` 는 backend·worker·events 를 다 바꾼 **뒤에**
이 서비스를 바꾼다 — 앞에 두면 사용자 요청을 받는 쪽의 교체가 그만큼 늦어진다. 그동안 큐에 넣은
시도는 DB 에서 기다린다(채점이 늦어질 뿐 잃지 않는다). 물러서는 배포·풀러 교체에서는 이 서비스를
**먼저 따로** 내린다 — backend 가 아직 요청을 받는 동안 그 4분을 쓴다. 그래도 4분 안에 끝나지 않아
SIGKILL 로 끊긴 채점은 임대(240초)가 만료된 뒤 다른(새) grader 가 다시 줍는다. **벤더를 기다리는
동안 DB 연결·트랜잭션을 쥐지 않는다** — 풀러의 서버 연결(`PGBOUNCER_DEFAULT_POOL_SIZE` 기본 20)은
짧은 DB 일(임대 집기·읽기·결과 쓰기)에만 쓰고, **grader 의 몫은 정확히 1개**다 — DB 일은 스레드
하나(`grader-db`)에서만 하고 그 스레드가 Django 연결 하나를 계속 쥔다(작업 전에 죽은 연결을 걷고, 연결
오류면 닫고 한 번 다시 한다). 그 스레드에는 짧은 DB 일만 있다 — 알림이 내는 실시간 신호(Redis)는 모아
두었다 다른 작은 풀에서 보낸다. 나머지 19 는 backend(gunicorn 워커 넷 × 스레드 넷)·celery-worker(beat 포함)·events 의
몫이다. 소스 읽기(저장소 clone 최대 100MB(운영 설정 `REPOSITORY_DOWNLOAD_LIMIT_MB`, 1~200, #996·#1005 — 임시 파일로 받아 한 벌만 든다, 스레드 8개 최악 8×상한 — 그래서 최대치 200)·
스토리지·문법 검사)는 **DB 를 쓰지 않는 따로 둔 스레드 풀**(`CLASSROOM_GRADER_SOURCE_THREADS` 기본
8)에서 돌아 DB 일을 막지 않고 DB 연결도 쥐지 않는다(시험이 DB 스레드 밖 쿼리 0번을 못 박는다). grader 컨테이너에는 **`mem_limit: 2g`** 가 있다(#996 — 저장소 100MB 상한 전엔 1g) —
64건의 요청·응답과 소스를 들고 있어도 호스트의 DB 까지 OOM 에 끌어들이지 않게 한다. 벤더(특히 강사의
호환 서버) 응답 본문은 `SAFE_OUTBOUND_RESPONSE_MAX_BYTES`(기본 2MB)까지만 읽고 넘으면 끊는다(닿았으나
실패한 시도로 센다), 연결 단계는 `SAFE_OUTBOUND_CONNECT_TIMEOUT_SECONDS`(기본 10초)에 포기한다 — 응답
없는 서버가 슬롯을 180초 쥐지 않는다. **첫 배포(#584)** 에는 `celery-scoring`(예전 채점
워커)이 compose 에서 사라져 고아 컨테이너로 남는다 — `deploy.sh` 의 `retire_orphan_services` 이 그것을 4분
기다려 멈추고 지우고, Redis 의 옛 큐 `classroom-scoring` 을 비운다(소비할 곳이 없다 — 시도는 DB 에 큐
시각이 찍혀 있어 grader 가 줍는다). **마이그레이션보다 먼저**(겹쳐 바꾸는 길·내렸다 올리는 길·풀러 길
모두) 부른다: 옛 워커는 벤더를 기다리는 동안 행 잠금 트랜잭션을 분 단위로 쥐고, 그 뒤에 0028 의 ALTER
TABLE 이 줄을 서면 `classroom_classroomsubmission` 의 뒤 쿼리가 전부 막힌다(리허설 실측: 마이그레이션
174초, 그동안 옛 backend 의 제출 요청이 타임아웃). 먼저 걷는 동안 backend 는 계속 요청을 받고 제출은 DB
큐에서 기다린다. 그래도 장기 트랜잭션이 남을 때를 대비해 마이그레이션 일회성 컨테이너는 **`lock_timeout`
5초**(`MIGRATE_LOCK_TIMEOUT`)로 돌고, 잠금을 못 얻으면 되감긴 뒤 10초 간격으로 5번까지 다시 한다
(`MIGRATE_LOCK_RETRIES`·`MIGRATE_LOCK_RETRY_SLEEP`) — 그래도 안 되면 이유를 로그에 남기고 배포를 멈춘다.
풀러(pgbouncer, 트랜잭션 모드)는 `PGOPTIONS` 의 시작 매개변수 `options` 를 거부하므로 이 일회성 컨테이너만
풀러가 붙는 실제 DB 주소(풀러 컨테이너의 `POSTGRES_HOST`/`POSTGRES_PORT`)로 직접 붙는다.

**되돌릴 때는 grader 를 먼저 내린다**(#584 리허설). 옛 compose(`celery-scoring` 이 있고 `grader` 가 없는)로
`up` 하면 grader 는 compose 에서 사라진 **고아**로 계속 돌며 옛 워커와 같은 큐를 본다 — 실측: 잠금을 기다리던
때에는 grader 가 통째로 멈췄고(그 덕에 벤더 이중 호출은 안 났다), 잠긴 행을 건너뛰게 고친 뒤에는 멈추지
않는 대신 grader 가 옛 워커가 아직 안 잡은 행(미리 받아 둔 것)을 같이 채점해 **40건 중 9건에서 벤더가
두 번 불렸다** — 둘이 한 큐를 보면 안 된다. 그래서 ① **이 `deploy.sh` 로 되돌리면** `retire_orphan_services` 이 지금 compose 에 없는 채점
프로세스(`grader`·`celery-scoring`)를 자동으로 걷는다. ② **옛 `deploy.sh`(이 변경 이전 커밋)로 되돌리면
소용없다** — 그 스크립트는 grader 를 모른다. 되돌리기 전에 손으로 `docker stop -t 240 <grader 컨테이너>` 후
`docker rm` 한다. ③ 순서는 항상 grader 를 내린 뒤 옛 compose 를 올린다. **강제 종료(SIGKILL·`docker kill`)
에서는 그때 벤더를 기다리던 시도마다 벤더 비용이 두 번 나간다**(임대 만료 240초 뒤 다시 줍는다 — 리허설
실측: 진행 중 6건이 호출 12번) — 그래서 정상 종료 유예(`stop_grace_period` 4분)를 기다리는 것이 기본이다.

- **새 마이그레이션은 먼저 돌리고 겹쳐 바꾼다**(#526, ADR-0053). `deploy.sh` 가 새 이미지의
  일회성 컨테이너(`compose run --rm backend`, 풀러 경유)에서 `migrate` 를 돌리는 동안 옛
  컨테이너는 그대로 요청을 받는다. 성공해야 겹쳐 바꾸고, 실패하면 아무것도 내리지 않고
  배포가 실패로 끝난다. 배포 compose 의 backend 기동 command 는 migrate 를 부르지 않는다 —
  migrate 는 그 한 곳에서만 돈다. 그 몇 초 동안 옛 코드가 새 스키마 위에서 돌므로
  **마이그레이션은 뒤로 호환되어야 한다**(삭제·이름 바꾸기·NOT NULL 은 다음 배포로 나눈다).
  예: 채점 상한 칸 셋은 `classroom.0029` 가 상태에서만 지우고, 그 배포가 prod 에 닿은 뒤
  `classroom.0032` 가 `RunSQL` 로 DB 칸을 지운다(#629·#665).
  PR 검사의 `scripts/ci/migration_compat.py` 가 base 코드와 호환되지 않는 마이그레이션을 거절한다 — 규칙과
  두 단계 절차는 [마이그레이션](migrations.md)(#1091). 예전에는
  마이그레이션이 든 배포가 전부 내리고 올렸고, 2026-10-02 prod 에서 그 창이 공개 앱 재시도
  예산보다 길어 `/contests` 가 500 을 냈다(`0014_connected_apps`, GlitchTip 75·83).
- **prod 는 적용할 마이그레이션이 있으면 migrate 전에 DB 를 덤프한다**(#839, 우산 #836 §7 — 배포 전에 마이그레이션을
  미리 돌려 보던 staging 이 없어진 자리를 메운다). `deploy.sh prod up` 이 backend 를 바꿀 때, 아무것도 내리기 전에
  새 이미지의 일회성 컨테이너에서 `migrate --plan` 을 묻는다(배포 범위의 파일 diff 가 아니라 DB 의
  답이다 — 묻지 못하면 있다고 본다). 있으면 db 컨테이너의 `pg_dump --format=custom --no-owner` 를
  표준출력으로 받아 배포 디렉터리의 `.jenkins-prod-dumps/codemit-predeploy-YYYYMMDD-HHMMSS-<sha12>.dump`
  (서울 시각, 디렉터리 700·파일 600, gitignore)에 둔다 — oracle 에서는 호스트
  `/var/jenkins_home/workspace/codemit-deploy-prod/.jenkins-prod-dumps/`. 최근 3개(`DEPLOY_DUMP_KEEP`)만
  남기고, 그보다 오래된 것은 02:00 백업(14일)이 맡는다. 그 파일시스템에 DB 크기+1 GiB 가 없거나
  덤프가 실패하면(빈 파일·`PGDMP` 머리 없음 포함) **migrate 도 교체도 하지 않고 배포가 멈춘다**.
  로그에는 경로와 크기만 남는다(`[deploy:prod] 배포 전 덤프 끝 — <경로> (<n> 바이트)`). 마이그레이션이
  없으면 `배포 전 덤프를 건너뛴다` 한 줄이다. 손으로는
  `sh ./deploy.sh prod predeploy-dump`. 되돌릴 때는 grader·backend·celery-worker·events 를 내리고
  `docker compose … exec -T db sh -c 'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < <덤프>`
  ([운영](operations.md)의 02:00 백업 복원과 같은 줄이다).
  `backend/tests/test_deploy_predeploy_dump.py` 가 가짜 docker 로 판정·멈춤·보관·권한을 본다.
- **물러서는 배포가 둘이다** — 풀러를 바꿀 때(「풀러를 바꿔 끼울 때는」), 겹칠 옛 컨테이너가 없을 때(직전
  배포 표식이 없을 때 포함). 옛 `# ROLLING-DEPLOY-UNSAFE:` 표식 길은 지웠다(#1092 — 호환 검사에 예외가 없어 닿지 않았다). 그때는 넷을 먼저 내리고 migrate 를 돌린 뒤 올린다. 그동안 backend
  가 없고, 그 창은 공개 앱 재시도 예산보다 길 수 있다. migrate 가 실패하면 내렸던 옛
  컨테이너를 다시 켠다. `deploy.sh plan` 이 어느 쪽인지와 이유를 출력한다.
- **그래서 호스트 포트가 없다** — 같은 서비스 둘이 한 호스트 포트를 잡을 수 없다. 쓰는 곳이
  없었다: 배포 헬스 체크는 컨테이너 안에서 치고 세 앱은 `backend:8000` 으로 간다. 옛 staging 의
  `api.<옛 staging 도메인>`(저장소 밖 npmplus → 호스트 8000)는 남은 로그 사흘 동안
  인증서 확인 말고는 스캐너뿐이었다 — 포트가 닫히며 끊긴다.
- **실측**(세 호스트의 compose 2.33·5.1·5.5, 장난감 서비스): 둘인 동안 DNS 가 둘을 번갈아
  돌려주고, 옛 것을 멈추는 7초 동안 699번 중 연결 거부 1번 — BFF 가 연결 거부를 다시
  보낸다.

`deploy.sh` 는 **바뀐 것만 바꿔 끼운다** — 이미지 태그가 커밋마다 달라서 계획 없이 `up` 하면
바뀌지 않은 서비스까지 전부 다시 뜨기 때문이다(CI 는 매 커밋 여섯 이미지를 다 올리므로 어느
서비스든 받을 이미지는 있다). 기준점은 `.jenkins-<대상>-deployed`
(gitignore, 빌드 디렉터리에 남는다 — 시크릿과 같은 전제). 그 파일이 없거나 그것이
가리키는 커밋이 저장소에 없으면 전부 바꿔 끼운다. 경로 → 서비스 팬아웃은 1:1 이 아니다:
`backend/` 는 **backend + celery-worker(beat 포함, #859) + events + grader + llm-proxy**(#380,
ADR-0046, #584, #998)을 함께 간다(llm-proxy 는 celery-worker 와 같이 겹쳐 바꾸지 않고 다시 만든다)(넷이 한 이미지 이름을 쓴다, 2026-09-17 — 예전에는 공유 `image:` 태그가 없어
**이미지가 넷**이었고, `build backend` 만 하면 나머지 셋이 옛 이미지에 남아 배포가 초록으로
끝난 채 스캔·강의실 실시간 신호만 옛 코드로 돌았다),
`packages/` **아래 무엇이든** 과 `pnpm-lock.yaml`·`pnpm-workspace.yaml`·루트
`package.json` 은 **frontend + operator + classroom**(#277)을 함께 간다 — 어느 앱이 어느
패키지를 쓰는지로 가르지 않는다(`deploy.sh` 의 경로 규칙 하나다). `docker/search.Dockerfile`
은 **search**(#450/#451) 하나만 간다 — backend 코드와 무관하게 nori 플러그인을 넣은
OpenSearch 이미지 자체만 바뀐다. `docker/pgbouncer.Dockerfile`·`docker/pgbouncer/`
는 **pgbouncer**(#453/#458) 하나만 간다 — 연결 풀러 이미지 자체만 바뀐다. 없는
컨테이너는 변경 여부와 무관하게 받아서 띄운다 — 「없음」은 「최신」이 아니다.

**`compose.prod.yaml` 이 바뀌어도 search·pgbouncer 는 자기 정의가 바뀐 때만 바꾼다**(#951,
풀러는 #582). 파일이 바뀌면 backend·세 앱은 어느 환경이 바뀌었는지 몰라 다시 세우지만,
search·pgbouncer 는 `service_definition_changed <서비스>` 가 직전 배포 커밋의 compose 와 지금
것에서 `docker compose config --hash <서비스>` 를 내어 견준다(이미지 태그는 두 렌더가 같은
`CODEMIT_IMAGE_TAG` 를 써서 해시를 흔들지 않는다). 해시를 내지 못하면 바뀐 것으로 본다. 같으면 계획에서 빠지고
받지도 않으며 `up` 도 부르지 않는다 — 모든 `up` 이 `--no-deps` 라 다른 서비스의 `up` 이 의존성으로
다시 만들지도 않는다. 이미지가 바뀌는 길(`search.Dockerfile`·`pgbouncer.Dockerfile`, 문맥 해시)과
없는 컨테이너는 그대로 바꾼다. #950 이 워커 healthcheck 만 더했는데 운영 search 가 다시 만들어진
것이 계기였다. 되돌리려면 `compose.prod.yaml` 변경 블록의 두 `service_definition_changed` 를 `BUILD_* = true` 로 바꾼다.

**에이전트 채점 실행기 `agent-grader`(#999)는 따로 받고, `CONTEST_SCORING_METHOD=agent` 가 아니면 놀기만 한다.** 이미지
`codemit-agent-grader`(`docker/agent-grader.Dockerfile`)는 Claude Code·Codex CLI 를 고정 버전으로 담고(버전은
`backend/scoring/agent_runner.py` 의 상수 한 자리), 실행 틀 파일 하나만 문맥에 든다 — 그 파일과 Dockerfile 이 바뀐 커밋만 다시
굽는다. 키·자격증명이 없고 네트워크는 `agent`(internal, 프록시뿐)와 부르는 쪽 `agent-call`(internal, `celery-worker`·`grader`,
#1031·#1316)이라 벤더에는 `llm-proxy`(#998)를 거쳐서만 닿는다. 공모전 채점기(#1000)는 `CONTEST_SCORING_METHOD=agent` 일 때, 강의실
grader 는 클래스가 에이전트 방식을 고른 시도에서만 부른다 — 그 전에는 HTTP 요청을 기다릴 뿐 CLI 를 띄우지 않는다. `plan` 은 문맥 해시·없는 컨테이너·`compose.prod.yaml` 변경으로 계획에
넣고(`BUILD_AGENT_GRADER`), `up` 은 맨 끝에 `--no-deps` 로 띄운다 — 정의·이미지가 그대로면 다시 만들지 않는다. 실행 중에
바뀌면 그 실행이 끊기고 부르는 쪽이 일시 실패로 센다. **seccomp 는 자기 프로필을 쓰는 유일한 서비스다**
(`docker/agent-grader-seccomp.json`): docker 기본 프로필(moby/profiles seccomp v0.2.4)에 Codex `--sandbox read-only` 의
bubblewrap 이 사용자 네임스페이스 안에서 샌드박스를 세우는 데 쓰는 다섯 — `clone`(CLONE_NEWUSER 가 있을 때만)·`unshare`·
`mount`·`umount2`·`pivot_root` — 만 더했다. 하나라도 빼면 bwrap 이 그 단계에서 멈춘다. 능력 전부 제거·no-new-privileges·읽기
전용 루트·비루트라 사용자 네임스페이스 밖에서는 여전히 EPERM 이다. 프로필 내용만 바뀐 배포는 `plan` 이
`AGENT_GRADER_RECREATE` 로 컨테이너를 다시 만든다(compose 는 경로 글자만 본다). 운영 호스트(AppArmor 없음)는 사용자
네임스페이스가 열려 있어 호스트 sysctl 은 건드리지 않는다 — PR 검사 실행기(Ubuntu)만 AppArmor 제한을 끄고 푼다.

**agent-grader 샌드박스 확인**(배포 뒤 한 번, 배포 체크아웃 루트에서, `<tag>` 는 배포된 이미지 태그). 벤더·키·네트워크
없이 Codex 샌드박스만 운영과 같은 제한으로 띄워 빈 폴더를 읽고 끝난다. PR 검사의 `agent-grader` 잡
(`scripts/ci/agent-grader-check.sh`)이 이미지 자리만 바꾼 같은 줄을 돌린다 — 실행기(Ubuntu)에서는 AppArmor 가 있어
`--security-opt apparmor=unconfined` 하나를 더 붙인다.

```sh
docker run --rm --read-only --tmpfs /work:size=768m,mode=0700,uid=10001,gid=10001 --tmpfs /tmp:size=64m,mode=1777 --cap-drop ALL --security-opt no-new-privileges:true --security-opt seccomp=docker/agent-grader-seccomp.json --memory 1536m --pids-limit 512 --network none --entrypoint sh ghcr.io/sandcorporation/codemit-agent-grader:<tag>-arm64 -c 'mkdir -p /work/probe/home /work/probe/empty && cd /work/probe/empty && HOME=/work/probe/home codex sandbox -- ls -A /work/probe/empty && echo agent-grader-sandbox-ok'
```

| 출력 | 뜻 |
| --- | --- |
| `agent-grader-sandbox-ok` 한 줄 | 된다 |
| `bwrap: No permissions to create a new namespace, …` | 프로필이 안 걸렸다(docker 기본 seccomp) 또는 커널이 사용자 네임스페이스를 막는다(`user.max_user_namespaces=0`) |
| `bwrap: unshare user ns`·`Failed to make / slave`·`unmount old root`·`pivot_root: Operation not permitted` | 프로필이 그 syscall 을 막는다 — 낡은 프로필 |
| `bwrap: loopback: Failed RTM_NEWADDR` | AppArmor 의 사용자 네임스페이스 제한(Ubuntu 호스트) |
| `bwrap: Failed to make / slave: Permission denied` | AppArmor 의 docker 기본 프로필이 mount 를 막는다(Ubuntu 호스트) |
| `opening seccomp profile (…) failed: … no such file` | 체크아웃 루트가 아닌 곳에서 돌렸다 |

**이벤트 서비스가 없어도 배포는 실패로 끝나지 않는다 — 다만 헬스 체크는 있다.**
`events` 는 `backend`·`celery-worker` 와 같은 무게로 받고 바꿔
끼우지만, 그 프로세스가 죽으면 강의실 화면만 폴링으로 물러난다(ADR-0046). 그래도 `deploy.sh` 는 다른 서비스와 똑같이
`/api/health` 로 응답을 확인한다 — 옛 코드가 조용히 계속 도는 것과, 프로세스가
아예 죽어 있는 것은 다른 문제이고 후자는 배포 실패로 다뤄야 하기 때문이다.

**동시 시청자의 천장은 자원이 아니라 열 수 있는 파일 개수였다**(2026-09-18).
실시간 신호 스트림 하나가 이벤트 서비스에서 서술자 둘(브라우저 소켓 + Redis
구독)을, 강의실 앱에서도 둘(브라우저 소켓 + 이벤트 서비스로 나가는 소켓)을
쓴다. 컨테이너 기본 soft 한도가 1024 라 당시 staging 실측에서 **약 505개**에서
`Too many open files` 로 막혔다(1500개를 붙여 잰 값 — 그때도 이벤트 서비스는
CPU 0.2%·메모리 180MB 로 거의 놀고 있었다). 두 서비스의 `nofile` soft 를
65536 으로 올려 두었다(검색 서비스가 이미 쓰던 값, hard 는 원래 524288).

**같은 날 잰 처리량**(당시 staging, 컨테이너 직접, CI 유휴): 백엔드 API 는 동시 4에서
**602 rps**(그때는 sync gunicorn 워커가 넷이라 그 지점이 정점이고, 그 뒤로는 처리량이
유지된 채 지연만 늘었다 — 지금은 워커마다 스레드 넷인 gthread 다, #725), 공개 앱의 서버 렌더링은 **약 135 rps**(Next 프로세스가
하나다 — 사람이 쓰는 경로에서는 여기가 백엔드보다 먼저 막힌다). prod 는 코어 4의
arm64 라 같은 페이지 한 건이 당시 staging 11ms 대 prod 41ms 였다.

**검색이 없어도 배포는 실패로 끝나지 않는다 — 다만 헬스 체크는 있다**(#450/#451,
부모 #444 스펙과 같은 원칙). `backend`·`celery-worker`·`events`·`grader`
넷은 `search` 를 시작 순서로만 기다린다(compose의 `depends_on: service_started`
— 헬스가 아니다) — 검색이 죽어 있어도 그 넷은 뜨고, 목록 API 는 DB 검색으로
물러난다(`contests.search.search_contests`). 그래도 `deploy.sh health search`
는 OpenSearch 자신의 클러스터 헬스 엔드포인트로 응답을 확인한다 — 옛 색인이
조용히 계속 도는 것과 프로세스가 아예 죽어 있는 것은 다른 문제다. 검색이나
backend 를 바꿔 끼운 뒤에는 `deploy.sh reindex`(`manage.py
rebuild_contest_search_index`)가 전체 재색인을 한 번 강제한다 — 매일 도는
`contest-search-reindex` 스캔의 하루 제한을 기다리지 않는다.

**세 앱은 backend 가 응답할 때까지 `node server.js` 를 띄우지 않는다**(#869). compose 의
`depends_on: backend: service_started` 는 컨테이너 시작만 기다리고, 호스트 재부팅 때는 데몬이
그것조차 지키지 않는다 — backend 가 8000 을 듣기까지 컨테이너 시작 뒤 약 36초(2026-11-04
측정)라 BFF 재시도 예산(15.75초)을 넘기던 틈을 이미지 진입점
(`docker/entrypoint/wait-for-backend.cjs`)이 메운다. 상한 `CODEMIT_BACKEND_WAIT_SECONDS`(기본
120초)를 넘으면 앱을 그대로 띄운다. **배포의 교체 경로는 늘지 않는다** — 앱을 바꿀 때 backend 는
이미 듣고 있어 첫 시도에 응답한다(전 0.36초 · 후 0.34초). 자세한 것은 `operations.md`.

**연결 풀러(pgbouncer)가 죽으면 검색·이벤트 서비스와 반대로 배포가 실패로
끝난다 — 그리고 그래야 맞다**(#453/#458). `backend`·`celery-worker`·
`events`·`grader` 넷은 이제 DB 를 직접 가리키지 않고 `pgbouncer` 를
가리킨다(`POSTGRES_HOST=pgbouncer`) — search 처럼 시작 순서만 기다리는
`service_started` 가 아니라 `db` 와 같은 `service_healthy` 로 그 넷의
`depends_on` 에 걸려 있다. **DB(`db`) 자신은 살아 있어도 풀러가 죽어 있으면
그 넷은 애초에 뜨지 못한다** — 이 넷이 실제로 여는 것은 DB 연결이 아니라
풀러 연결이기 때문이다. `deploy.sh health backend`(그리고 `events`)가
평소처럼 `/api/health` 로 확인하는 것이 곧 풀러가 붙어 있다는 확인이다
(#453 사용자 스토리 13) — 그 경로 자체가 DB 까지 왕복해야 200 을 낸다.
풀 모드는 트랜잭션이고, 그 제약(서버측 커서가 깨지는 것)을 dev pgbouncer
프로필로 실제로 재현해 확인한 결과는 위 「Postgres 앞 연결 풀러」 절과
`config/settings.py`의 `DISABLE_SERVER_SIDE_CURSORS` 주석에 있다 — prod compose 는 그 환경변수(`CODEMIT_DB_DISABLE_SERVER_SIDE_CURSORS=true`)를
기본으로 켠다. **되돌리는 법**: 네 프로세스의 `POSTGRES_HOST`를 다시 `db`로
(그리고 위 환경변수를 다시 `false`로) 돌리면 앱이 DB를 직접 가리키던
이전 상태로 즉시 돌아간다 — 풀러 컨테이너 자체를 지울 필요는 없다.

**풀러를 바꿔 끼울 때는 그 넷을 먼저 내린다**(2026-09-22, #481~#484). 예전
순서(넷이 풀러에 붙은 채 풀러부터 교체)는 그 순간 날아가던 질의를 전부
`server closed the connection unexpectedly` 로 끊어 prod 사용자에게 500 을
냈다 — 9-21 배포에서 공모전 목록 한 화면의 요청 셋이 같은 밀리초에 그렇게
죽었다(GlitchTip 70~73). 지금 `deploy.sh` 는 넷을 `stop`(SIGTERM — 받던 요청은
끝낸다) → 풀러 교체 → `health pgbouncer` → 넷을 다시 올린다. 풀러가 끝내 안
뜨면 배포가 실패로 끝나고 넷은 **내려간 채** 남는다(풀러 없이는 어차피 DB 에 닿지
못한다). backend 를 바꾸지 않는 배포면 내린 그 컨테이너를 `start` 로 되살린다 —
다시 만들지 않으므로 이미지가 그대로다.

**실제로 돌려 본 결과**(2026-09-22, 풀러만 바꾼 `6c63063` 이 당시 staging·prod 둘 다에
배포됐다): 순서는 설계대로였고 backend 넷은 같은 컨테이너·같은 이미지로 되살아났으며,
**backend 의 `OperationalError`(70~73)는 두 곳 모두 다시 나지 않았다.** 다만 **실패
창이 사라지지는 않았다** — staging 공개 도메인을 0.5초마다 찔러 보니 **약 13초** 동안
`/contests` 가 500 이거나 5초 넘게 응답하지 않았다(앞단이 502 를 내는 것이 아니라,
살아 있는 Next 가 백엔드에 닿지 못해 500 을 낸다). 그리고 그 실패는 **공개 앱의
`TypeError: fetch failed` 로 GlitchTip 에 오른다**(staging 74·prod 75 가 그렇게
되살아났다) — BFF 의 재시도(`a458d03`)가 덮는 시간보다 창이 길다. 즉 이 순서가 바꾼
것은 「반쯤 처리된 질의가 끊기는 것」과 오류가 오르는 자리이지, 사용자가 보는 실패의
길이가 아니다.

**헬스 체크는 Host 헤더를 붙여야 한다.** 루프백으로 치면 Host 가 `127.0.0.1` 이
되는데 그건 `ALLOWED_HOSTS` 에 없어 Django 가 400 을 낸다 — gunicorn 이 멀쩡히
떠 있어도 배포가 실패로 끝난다(빌드 #5 가 세 이미지를 다 굽고 다섯 컨테이너를 다
띄운 뒤 그렇게 죽었다). 스크립트는 `DJANGO_ALLOWED_HOSTS` 의 첫 항목을 쓴다 —
`events` 의 `/api/health` 확인도 같은 규약을 따른다(URLconf 가 `backend` 와
완전히 같은 코드다).

**Jenkins 는 home 호스트에 있다 — 개발 머신이 아니다.** 아래 `docker exec
jenkins` 와 `/server/jenkins/...` 는 그 호스트에서만 유효하다(개발 머신에서 치면
컨테이너도 경로도 없다).

Jenkins 컨테이너는 호스트 docker 소켓을 물고 root 로 돈다. 빌드 로그는
`docker exec jenkins sh -c 'tail /var/jenkins_home/jobs/codemit/jobs/deploy/builds/<N>/log'`.
컨트롤러에서 도는 단계(배포할 커밋 확인·알림)의 워크스페이스는 잡의 기본 자리인 컨테이너의
`/var/jenkins_home/workspace/codemit/deploy` 이자 호스트의 `/server/jenkins/workspace/codemit/deploy` 다(예전에는 staging 의 `workspace/codemit-deploy-staging` 을 붙잡았다) — **경로가 다르므로** compose 에 상대경로
바인드 마운트를 넣으면 호스트 데몬이 엉뚱한 곳을 본다. 지금은 named volume 뿐이다.

**마이그레이션이 앱마다 단일 initial 로 다시 만들어졌다**(#364, 부모 #358).
예전에는 `appeals` 하나만 그랬지만(#44), 과제를 걷으며 **열일곱 앱 전부**를 같은
모양으로 정리했다 — 당시 prod 는 한 번도 배포된 적이 없고 staging 은 DB 를 통째로 다시
만들었으므로 잃을 이력이 없었다. 106개 파일이 27개가 됐다(순환 참조가 있는 앱은
Django 가 둘로 가른다).

**그래서 옛 마이그레이션을 이미 적용한 DB 는 못 쓴다.** Django 는 그 DB 를 "적용
완료" 로 보고 조용히 지나가고, 테이블이 없다는 오류가 한참 뒤 런타임에 난다.
그런 DB 가 있다면 볼륨째 다시 만든다:

```bash
sh docker/dev-env.sh down            # 주 워크트리(오프셋 0, 공용 스택)면 down --shared
eval "$(sh docker/dev-env.sh)"
docker compose -f docker/compose.dev.yaml up -d
```

**Celery 는 dev 기본 기동에 없다**(#40). beat 가 60초마다 쏘는 스캔이 마감 전이·채점·
배분·환불을 실제로 진행시켜, e2e 가 심은 데이터를 테스트 도중에 다른 상태로
옮겨버리기 때문이다. 워커가 없어도 태스크는 돈다 — dev·CI 는 `CELERY_TASK_ALWAYS_EAGER`
라 `.delay()` 자리에서 그대로 실행된다(#582, [개발 환경](dev-environment.md)). 강의실 채점은 Celery 가 아니라 `grader` 서비스고, dev 기본 기동에 있다(#584). 스캔
경로를 돌려보고 싶을 때만 프로필로 켠다:

```bash
docker compose -f docker/compose.dev.yaml --profile celery up -d
```

**공모전 검색의 실물 어댑터(OpenSearch, #450, 부모 #444 스펙)도 dev 기본 기동에
없다.** `SEARCH_ADAPTER_MODE` 기본값은 fake(DB 포함 검색, `contests.search.
FakeContestSearchAdapter`)라 실물 없이도 `/api/contests?q=...`가 그대로 돈다 —
`search` 프로필은 실물 어댑터(nori 한국어 분석기, `docker/search.Dockerfile`)를
직접 확인하고 싶을 때만 켠다:

```bash
docker compose -f docker/compose.dev.yaml --profile search up -d
SEARCH_ADAPTER_MODE=contests.search_opensearch.OpenSearchContestSearch \
  OPENSEARCH_URL=http://127.0.0.1:${CODEMIT_SEARCH_PORT:-19200} \
  uv run python manage.py rebuild_contest_search_index
```

단일 노드·JVM 힙 1GB·컨테이너 메모리 한도 2GB(`mem_limit`)이고 보안 플러그인은
끈다. **호스트의 `vm.max_map_count`가 262144 이상이어야 뜬다**(OpenSearch
공식 권장값, 커널 전역이라 컨테이너 안에서 올릴 수 없다) — `sysctl
vm.max_map_count`로 먼저 확인한다. `contests/tests/test_contest_search_opensearch_live.py`
(`@live_infra`, `OPENSEARCH_URL`이 있을 때만 돈다, CI는 건너뛴다)가 이 실물
어댑터를 실제로 친다 — 한국어 조사가 달라도 찾아지는지, 제목 가중이 설명보다
높은지, 재색인(`rebuild`) 중에도 검색이 끊기지 않는지(별칭 원자적 교체) 확인한다.

**Postgres 앞 연결 풀러(pgbouncer, #453/#457)도 dev 기본 기동에 없다** — search 와
같은 관용구로 프로필 뒤에 둔다. dev 의 backend·celery·events 는 이 프로필을 켜도
기본으로는 여전히 `db` 를 직접 가리킨다(POSTGRES_HOST=db) — 이 프로필은 "풀러
뒤에서 Django 가 무엇이 되고 안 되는가"를 직접 확인하는 자리이지, dev 의 기본
접속 경로를 바꾸는 것이 아니다(배포에 실제로 앞에 두는 것은 #458 의 몫이다):

```bash
docker compose -f docker/compose.dev.yaml --profile pgbouncer up -d
```

**풀 모드는 트랜잭션이다**(`docker/pgbouncer/docker-entrypoint.sh` — `[databases]`
는 `*` 와일드카드라 요청한 dbname 을 그대로 실제 Postgres 로 넘긴다, 인증은
`auth_type = plain` 이고 뒷단 자격증명은 `POSTGRES_USER`/`POSTGRES_PASSWORD`
그대로다). 트랜잭션 모드에서 실제로 재현해 확인한 것 — **서버측(named)
커서가 깨진다**: `QuerySet.iterator()` 를 그대로 돌리면 트랜잭션이 끝나는
순간 커서가 물려 있던 물리 연결이 다른 클라이언트에게 넘어가
`ProgrammingError: portal "_django_curs_..." does not exist` 로 죽는다.
`config/settings.py` 의 `DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"]`
(환경변수 `CODEMIT_DB_DISABLE_SERVER_SIDE_CURSORS`, dev 기본은 풀러가 없으므로
`false`)를 `true` 로 켜면 같은 코드가 통과한다 — 켠 채로도 재현해 확인했다.
준비된 문장(prepared statement)은 Django 가 psycopg3 백엔드에서 이미 기본으로
끄고 있어(연결 풀러 호환을 위해서라고 Django 자신의 주석이 밝힌다) 따로 손댈
것이 없다. `server_reset_query_always = 1`(entrypoint 의 `DISCARD ALL`)은
pgbouncer 문서가 트랜잭션 모드의 표준값으로 권하는 것을 그대로 따른 것이고
(임시 테이블·세션 SET 이 다음 클라이언트에 새는 것을 막는다), 직접 재현해
확인한 것은 위 커서 하나뿐이다. `tests/test_pgbouncer_live.py`
(`@live_infra`, `CODEMIT_PGBOUNCER_PORT` 가 있을 때만 돈다, CI 는 건너뛴다)가
이 풀러를 거쳐 실제로 마이그레이션(일회용 DB 를 새로 만들어 처음부터
DDL 을 낸다)·쓰기·읽기가 되는 것을 확인한다.
