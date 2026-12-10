# 백엔드 기능 명세

**현재형 문서다** — [`README.md`](README.md) 의 갱신 규율을 먼저 읽는다.

Django + django-ninja. 하나의 `NinjaAPI` 에 라우터를 붙여 `/api` 아래로 낸다
(`backend/config/api.py`). **HTTP 가 유일한 시임이다** — 테스트도 이 스택을 통과해 들어온다.

## 표면이 여섯이다

경로 접두어가 곧 「누가 부르는가」다. 인증 방식도, 실패했을 때 무엇이 막히는지도 다르다.

| 표면 | 접두어 | 누가 부르는가 | 인증 |
| --- | --- | --- | --- |
| 공개·참가자 | `/api/…` | 브라우저(공개 앱의 BFF 경유) | JWT(HttpOnly 쿠키에서 BFF 가 꺼내 헤더로) |
| 운영자 | `/api/operator/…` | 운영자 앱 | Django 세션 쿠키 + Origin 검증 미들웨어 |
| 내부 | `/api/internal/…` | Celery beat·운영자의 수동 tick | `X-Internal-Token` |
| 스토리지 | `/api/storage/…` | 브라우저(업로드·다운로드 URL 발급) | JWT |
| 연결된 앱 | `/api/classroom/mcp` · `/api/classroom/oauth/{metadata/*,register,token,revoke}` | 외부 AI 앱(강의실 앱이 `/mcp`·`/.well-known/oauth-*`·`/oauth/*` 를 넘긴다) | MCP 는 OAuth 접근 토큰(Bearer), 메타데이터·등록은 없음, 토큰·회수는 OAuth 클라이언트 인증 |
| 공모전 MCP | `/api/contests/mcp` · `/api/contests/oauth/{metadata/*,register,token,revoke}` | 외부 AI 앱(공개 앱이 `/mcp`·`/.well-known/oauth-*`·`/oauth/*` 를 넘긴다, #870) | 강의실 연결된 앱과 같다. 범위 `contests`, 개최 권한이 있어야 한다 |
| 지표 | `/metrics` | oracle 의 감시 스택(Prometheus, compose 네트워크 안에서 `backend:8000`) | 없음 — Host 가 내부 서비스 이름일 때만 답하고 나머지는 404 |

**운영자 표면은 기본 거부다.** 라우터 자체가 거부로 시작하고 Origin 검증이 경로 접두어로
걸린다. 그 오리진이 어긋나면 로그인을 포함한 모든 운영자 변경 요청이 조용히 403 이 된다 —
fail-closed 라 구멍은 아니지만 원인을 찾기 어렵다.

**운영자의 로그인·로그아웃·거절은 공용 키트 감사(`kit_audit`)에도 남는다**(#1557, 스펙 #1553). 변경 기록 `auth.login.succeeded` 는
업무와 같은 트랜잭션이라 기록이 실패하면 로그인도 5xx 로 실패하고, `auth.logout` 은 예외다 — 세션 지우기가 먼저 보장돼 기록이 실패해도
로그아웃은 끝나고 200 이며 실패는 로그 `core.kit_audit_failed`·지표 `codemit_kit_audit_logout_failures_total` 로 남는다. 보안 기록 `auth.login.failed`(까닭
`invalid_credentials`·`not_operator` — 감사 안에서만 가른다, 응답은 단일 문구)·`operator.access`(비운영자 세션 403)·
`operator.manage`(슈퍼유저 아님 403)는 별도 연결이라 실패해도 응답이 그대로다(`core/kit_audit.py` 의 `security()`,
로그 `core.kit_audit_failed`·지표 `codemit_kit_audit_security_failures_total`). 해시 사슬이 켜져 있어
`manage.py kit_audit_verify` 가 변조를 찾는다. 앱의 기존 기록(`HostingPermissionChange`·`ConnectedAppWrite`·장부)은 그대로다.
감사 IP 는 `REMOTE_ADDR` 라 BFF 뒤에서는 컨테이너 주소다.

**운영자 권한은 키트 `kit_perm` 에 역할로도 비친다**(#1558) — 원천은 그대로 `is_staff`·`is_superuser`·`is_active` 이고 역할은 거기서
**파생**한다(`accounts/kit_roles.py`, 두 원천을 두지 않는다). 전역 역할 `operator`(스코프 `operator.access`)·`superoperator`
(`operator.access`·`operator.manage`)를 User 저장(`post_save`) 한 지점에서 맞춘다 — 운영자는 기본 테넌트의 `active` 멤버십과 역할 배정을
받고, 비활성화·강등은 배정만 지운다(멤버십은 `disabled` 로 바꾸지 않는다 — 비활성 멤버십은 공개 API 까지 뷰 앞에서 거절한다).
`QuerySet.update` 처럼 신호가 없는 길은 `manage.py sync_operator_roles --all`(바뀐 수를 출력)이 잡는다. 참가자에게는 멤버십·역할이
없다. 요청 주체의 `scopes` 는 `ScopeMiddleware` 가 채운다. 판정은 `OperatorAuth` 가 한다 — 그 안에서 키트 스코프 판정(`check`)을 **견주기만**
한다(#1559, `core/kit_authz.py`): 앱과 키트가 다르면 로그 `core.kit_shadow_mismatch` 와 지표 `codemit_kit_shadow_mismatch_total` 만 남고
응답은 앱 판정 그대로다(`codemit_kit_shadow_compared_total` 이 비교가 돌았다는 증거). 설정 `KIT_OPERATOR_AUTH` 기본 `legacy`.

**운영자 로그인 판단은 스위치 `KIT_OPERATOR_LOGIN`(기본 `legacy`) 뒤에서 키트 세션 로그인으로 옮길 수 있다**(#1561). `kit` 이면 키트
`auth.session.login_password` 가 판단하고 **같은 아이디의 실패가 15분 안에 5회면 맞는 비밀번호도 막는 잠금**이 새로 생긴다 — 응답은 429
`{detail, code: "login_locked"}`(없는 아이디도 같이 잠겨 존재가 드러나지 않는다). 그 밖은 같다: 단일 실패 문구(401), 비운영자의 올바른
비밀번호도 인증 단계(`accounts/auth_backends.py` 의 `OperatorOnlyBackend`)에서 막혀 같은 401·실패 한 번으로 세고 세션이 생기지 않는다,
쿠키명·Origin 검사·운영자 서로소. 로그인 감사는 키트가 `auth.login.succeeded`·`auth.login.failed` 로 남기고(앱 쪽 호출은 건너뛴다) 입력한
아이디 원문은 싣지 않는다(`LOGIN_ID_IN_AUDIT=hash`). 어느 모드에서든 세션에는 `ModelBackend` 경로만 박혀 스위치·설정을 되돌려도 만들어진
세션이 산다. 잠긴 운영자는 15분을 기다리거나 서버에서 `manage.py unlock_operator_logins [--username U]` 로 푼다. TOTP·키트 로그인 엔드포인트·
`/kit/auth/…` 는 쓰지 않는다. `kit_auth.W001`(보안 쿠키 꺼짐)은 키트 0.4.0 부터 `check --deploy` 에서만 나서 가릴 것이 없다.

**실명·생년월일·CI·DI 와 전화번호는 키트 암호화 칸에서만 읽고 쓴다**(스펙 #1553 T12, 배포 B2a — #1569) — `Verification.*_sealed`·`PhoneContact.phone_number_sealed`
(키트 `EncryptedField`, AES-256-GCM). 옛 Fernet 칸(`*_encrypted`)은 모델에서 지웠다 — DB 칸도 B2b 가 DROP 했다. 읽기 스위치
`CODEMIT_KIT_IDENTITY_READ` 는 걷었다. 키 묶음(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)이 없으면 운영은 **부팅하지 않는다**. 동일인 조회는 그대로 `ci_hash`다.
파기(탈퇴·휴면·미성년 판정)는 키트 칸과 `ci_hash` 를 비운다.
**지급 전화번호(`Seller`)와 보관 신원(`RetainedIdentity` 실명·생년월일)도 키트 칸이 정본이다**(스펙 #1553 T12c, 3단계 b — #1619) — `Seller.phone_number_sealed`·`RetainedIdentity.{real_name,birth_date}_sealed`
에서만 읽고 쓴다. 옛 Fernet 칸(`*_encrypted`)은 모델에서 지웠고 DB 칸도 3b 가 DROP 했다. 읽기 스위치 `CODEMIT_KIT_PAYOUT_IDENTITY_READ`·불일치 지표·백필 명령 `backfill_kit_sealed` 는 걷었다.
파기는 키트 칸을 비운다(`Seller.erase_contact`, 보관 만료는 행 삭제).
운영 절차·되돌리기는 [키트](../ops/kit.md) 「개인정보 암호화」.

**내부 표면과 운영자 표면은 다른 것이다.** 내부는 사람이 판단하지 않는 자동 스캔 전용이고,
사람이 판단하는 행위는 전부 운영자 표면에서 신원과 함께 이루어진다(ADR-0019).

## 무엇을 받는가 — 참가자·발주자 표면

### 계정과 신원

| | |
| --- | --- |
| `POST /api/auth/social/{provider}/login` | 소셜 로그인 — 토큰 쌍을 발급한다 |
| `POST /api/auth/refresh` · `POST /api/auth/logout` | 갱신·블랙리스트 |
| `GET /api/accounts/me` | 나 |
| `POST /api/accounts/developer-profile` · `sponsor-profile` | 역할 프로필을 만든다(멱등) |
| `GET`·`POST /api/accounts/withdrawal` | 탈퇴 가능 여부와 탈퇴 실행 |

**두 프로필의 `display_name`(개최자 공개용 이름·개발자 표시 이름, CONTEXT.md
「이름」)에 금칙어(사칭·욕설)가 있으면 422 로 거절한다**(spec #474, #478) —
둘 다 로그인 없이 열리는 화면(공개 공모전 목록·상세, 공개 개발자 프로필)에
뜨기 때문이다. `POST` 가 생성과 수정을 겸하므로 처음 정할 때도, 나중에
사칭으로 바꾸려 할 때도 같은 검사를 받는다. **`bio`(소개글)는 욕설만
본다**(spec #474, #480) — 이름이 아니라 `display_name`과 같은 화면에 뜨는
공개 본문이라 「제 직업은 관리자입니다」 같은 문장이 막히면 안 되기
때문이다. 어느 필드가 검사 대상인지는 `backend/core/banned_word_rules.py`
표에 있다 — 그 표가 규칙 표와 어긋나지 않는지는 `tests/
test_banned_word_field_registration.py`(#480)가 매 커밋 확인한다.

**계정을 가리키는 것은 소셜 계정 `(제공자, 제공자 식별자)` 하나다**(ADR-0049,
CONTEXT.md 「소셜 계정」). 이메일은 로그인에서 사람을 찾는 데 쓰지 않는다 — 없을
수도 있고 주인이 바뀔 수도 있다. 대신 **로그인마다** 이메일과 「제공자가 인증했다고
말했는가」를 최신값으로 갱신한다(닉네임과 같은 자리). 그 이메일이 하는 일은 둘이다:

- **사람을 찾고 보이는 단서** — 운영자 표면(운영팀 알림의 계정 검색·발송 이력)에서만
  보인다. 참가자·강사 화면에는 나오지 않는다.
- **계정 연결** — 제공자가 **인증한** 이메일이 같으면 새 소셜 계정을 기존 계정에 붙여
  어느 쪽으로 로그인해도 같은 사람이 된다. 인증되지 않았거나 걸리는 계정이 하나가
  아니면 묶지 않는다. 묶인 사실은 `AccountLink`(append-only)에 언제·어떤 이메일을
  근거로 붙었는지 남는다.

**비어 있지 않은 계정 이메일은 유일하다**(부분 유일 인덱스). 다른 계정이 이미 그
이메일을 쓰고 있고 연결 조건도 아니면 **이메일 칸을 비운 채 로그인은 그대로 된다** —
이메일이 없다고 로그인을 막지 않는다는 것이 유일 제약보다 앞선다. **탈퇴는 이메일·
닉네임도 파기한다**(ADR-0025 의 같은 선) — 제공자 식별자는 남겨 같은 소셜 계정으로
다시 로그인하는 길을 계속 막는다.
| `POST /api/verification/start` · `verify` | 본인확인 시작·확정 |
| `GET /api/verification/me` | 내 본인확인 상태 |
| `POST /api/verification/lookup-by-ci` | CI 로 조회 |

**본인확인은 행위 시점에 요구한다**(ADR-0011) — 가입할 때가 아니라 개최·제출처럼 돈이나
책임이 걸리는 순간이다. 성인만 통과한다. **무료 공모전(#415/#416, ADR-0048)은 예외다** —
개최에는 개최 권한이, 제출에는 소스 열람 동의(`source_access_consent`)가 그 자리를
대신한다. 돈이 걸리지 않으므로 본인확인 자체가 없다.

**신원은 파기되어도 계정은 남는다**(ADR-0025). 탈퇴는 신원 정보를 지우고 상태를
`withdrawn` 으로 내리며, 2년 미이용 계정은 스캔이 `expired` 로 내린다 — 계정은 살아 있고
로그인도 되며, 다음에 개최·제출을 시도할 때 본인확인을 다시 요구받는다.

### 공모전

| | |
| --- | --- |
| `GET /api/contests` | 공개 목록 — 참가 가능한 것이 기본, `closed=1` 로 마감된 것, `q` 로 검색(#449) |
| `GET /api/contests/home` | 홈 큐레이션 |
| `GET /api/contests/{id}` | 상세 — 로그인 없이 열린다 |
| `POST /api/contests` | 개최(유료) |
| `PATCH /api/contests/{id}` | 브리프 수정 — DRAFT는 결제 전까지, PUBLISHED는 마감 전까지(제출을 받는 동안, #473, ADR-0051). 마감 뒤(CLOSED 이후)는 409. `require_demo_video`(파일 또는 video_link)·`require_screenshot` 제출 조건도 바꾼다. 무료 공모전은 `allows_classroom_import` 도 켜고 끈다(유료는 422) — 참가 조건이 아니라 변경 이력·참가자 알림에 싣지 않는다(#547) |
| `POST /api/contests/quote` | 개최 견적(유료) |
| `GET /api/contests/free/hosting-permission` | 내 무료 공모전 개최 권한(#415) |
| `POST /api/contests/free` | 무료 개최(#415) — 본인확인·결제 없이, 개최 권한만. `allows_classroom_import` 로 「클래스에서 들여오기」를 허용한다(#547) |
| `POST /api/contests/{id}/publish` | 무료 공모전 공개(#415) — 결제 대신 개최 권한이 연다, 요구사항이 없거나 개최자 표시 이름이 없으면 422(#447) |
| `GET /api/contests/mine` | 내가 연 것 — 행마다 `can_edit`(수정 게이트와 같은 `Contest.is_content_editable`, DRAFT·PUBLISHED 참, #881) |
| `POST`·`PATCH`·`DELETE .../requirements[/{id}]` | 요구사항 — `PATCH /contests/{id}`와 같은 문(DRAFT·PUBLISHED, #473). 문구(`text`)는 공개 제목·설명과 같은 노출이라 욕설이면 422다(spec #474, #480) — 상세 화면에서 로그인 없이 보인다. 더할 때 배점(`points` 1~10, 없으면 필수 2·선택 1, #904)을 받는다 |
| `PATCH .../requirements/{id}/points` | 배점(1~10)만 고친다(#904, ADR-0073) — 소유자면 **마감 뒤에도** 열리고 변경 이력·참가자 알림(ContestChange)을 남기지 않는다. 완성도는 읽을 때 지금 배점으로 다시 계산되고 AI 를 다시 부르지 않는다. 들여온 공모전 문제가 따라간다 |
| `.../requirement-chat/messages` | 요구사항을 LLM 과 함께 다듬는다 — 새 턴 보내기는 DRAFT뿐, 대화 이력 읽기는 상태 무관 |
| `POST .../images/upload-url` · `images` · `PATCH`·`DELETE .../images/{id}` | 이미지 — DRAFT뿐(#473 이후에도 넓히지 않았다) |
| `POST .../views` | 조회 기록 |
| `GET .../metrics` | 개최자용 지표 |
| `POST .../reopen` | 재개최 |
| `POST .../extend-judging-period[/{order}/confirm]` | 심사기간 연장(유료) |
| `GET .../submissions/roster` | 제출 명단(#956, ADR-0079) — 개최자만(남이면 403), **마감 전에도**. 표시 이름(탈퇴자는 null)·낸 시각뿐, 낸 시각 순. 제출 id·자료·점수·수상 여부는 없다. 유료·무료·강의실 경유가 같다 |
| `GET .../submissions/compare` | 제출작 비교 — 요구사항마다 배점, 제출마다 완성도(#884·#904, ADR-0072·0073: 지금 배점으로 계산한 합·만점 「total / max_total」·정수 합 `raw_total`·「완성도 순위」 등수·요구사항별 0~5·항목 점수·근거, 아직 없으면 null) |
| `PUT .../submissions/{sid}/bonus/{rid}` | 가산 점수(#905, ADR-0073) — 개최자만(남이면 403), 마감 뒤에만(전이면 409), 가산 요구사항만. 0~5·메모(200자). 다시 매기면 덮어쓴다. Score·Distribution 은 바뀌지 않고 완성도 합에만 든다. 비교 응답에 `bonus_scores` |
| `POST .../award` | 선정 |
| `GET`·`POST .../handover[/accept]` | 인수 |
| `GET`·`POST .../payout` | 지급 |

**Contest 는 하나의 엔티티다**(ADR-0001). 과제(Assignment)를 같은 표에 함께
나르던 `kind` 필드(ADR-0033)는 과제가 접히며(#358, ADR-0044) 스키마에서도
걷혔다.

**공모전 제품 스위치는 「공모전 / 유료 공모전」 둘이다**(`settings.
CONTEST_PRODUCT_ENABLED`·`PAID_CONTEST_PRODUCT_ENABLED`, `core.contest_switch`,
ADR-0048). 공모전 스위치가 꺼지면 위 표의 `contests.api` 소관 표면 전체(목록·
상세·홈·수정·요구사항·AI grill·이미지·조회 기록·무료 개최·공개와, 아래 유료
스위치가 닫는 것 전부)가 404다. 유료 스위치만(공모전은 켜진 채) 꺼지면
견적·본인확인이 필요한 개최·재개최·심사기간 연장이 404다 — 무료 개최
(`POST /api/contests/free`)·공개(`POST /api/contests/{id}/publish`, #415)는
공모전 스위치만 보므로 유료 스위치가 꺼져도 그대로 열려 있다. `GET
/api/contests/categories`·
`deliverable-types`(주소만으로는 다른 소관과 갈리지 않아 예외로 열어 둔다)와,
`award`·`handover`·`payout`·`metrics`·`submissions/compare`(각각 awards·
handovers·payouts·submissions 앱 소관 — 이미 존재하는 공모전을 마무리하는
표면이라 두 스위치와 무관하게 열려 있다)는 예외다. 기본은 둘 다 켜짐이고
prod 배포만 유료 스위치를 끈다(`CLAUDE.md` 「배포」). 닫히는 표면의
전체 목록은 `core.contest_switch` 모듈 docstring 이 든다.

**제출을 받는 동안(published)에도 브리프·요구사항을 고칠 수 있다**(#473,
ADR-0051). 예전에는 공개하는 순간 통째로 잠겼다. 지금은 마감(closed 이후)이
그 문이다 — Score가 마감 직후 한 번만 만들어지는 불변 스냅샷이라서다
(ADR-0006). `prize`는 이 문이 열어주는 대상이 아니다(PUBLISHED에서 오면
422) — 이미 결제·Escrow가 확정한 금액이고, 요구형태가 바뀌어도 개최 시점에
굳은 `required_minimum_prize`·`is_underfunded` 스냅샷은 다시 계산하지 않는다.
AI grill 대화(새 턴 보내기)와 이미지 CRUD는 그대로 DRAFT뿐이다. PUBLISHED에서
실제로 바뀐 필드가 있으면 `ContestChange`(누가·언제·무엇을 남기는 이력,
DeliverableTypeChange와 같은 규율)가 남고 이미 제출한 참가자 전원에게
`NotificationType.CONTEST_UPDATED` 알림이 간다 — 「알림」절 참고.

### 제출

| | |
| --- | --- |
| `POST /api/contests/{id}/submissions` | 제출 |
| `GET`·`PUT /api/contests/{id}/submissions/me` | 내 제출 조회·수정 |
| `GET /api/submissions/mine` | 내 참가 현황 |
| `GET /api/submissions/{id}` | 제출물 하나 |
| `GET /api/submissions/{id}/score` | 내 점수 — 본인 완성도(#884·#904, 등수 없이 「total / max_total」·요구사항별 0~5·항목 점수·근거, 아직 없으면 null). 숨은 항목(#906)은 reasoning 에서 빠지고 `hidden_summary {total, met}`, 완성도 항목은 「숨은 항목 k」·점수만. 이의 대상은 Score 뿐이다. 판정 필드는 현재 점수이고, 정정됐으면 `corrected` 와 `original_percentage`·`original_model_version`·`correction_reason` 이 붙는다(#1179, 운영자 이의 상세의 `score` 도 같다) |
| `GET`·`POST /api/submissions/{id}/appeal` | 이의 |
| `GET`·`POST /api/submissions/{id}/build-assets` | 인수용 빌드 산출물 |
| `GET .../source-readings` | 내 소스를 누가 열람했는가 |

**「공모전 문제」가 건너오는 공유층 자리**(#547, ADR-0054). 강의실은 공모전 앱을 임포트하지
못하므로(ADR-0037) `core.contest_catalog` 가 계약만 든다. 공모전 쪽이 구현을 등록하고
(`contests.classroom_catalog`) 강의실이 읽는다.
- 들여오기 목록: 공개 중 · 마감 전 · 「클래스에서 들여오기」 허용된 무료 공모전.
- 공모전 하나의 원본: 제목·설명·Requirement·마감과, 지금 「공모전에도 내기」를 받는가. 마감 뒤에도 읽힌다.
- 「공모전에도 내기」 폼에는 `require_demo_video`·`require_screenshot`도 실린다 — 직접 제출과 같은 필수 자료 검사지만, 시도를 만들기 전 422 로 막지 않는다. 시도는 접수(201)되고 공모전이 받을 때 「내지 못했다(스크린샷/시연 영상 자료가 필수입니다.)」로 남는다.
- 공개 중인 무료 공모전의 제목·설명·마감·Requirement 가 바뀌거나 허용이 바뀌면 커밋 뒤
  `contest_source_changed` 신호가 나간다. 공모전 제품 스위치가 꺼지면 목록은 비고 아무것도
  받지 않는다.
- **「공모전에도 내기」**(#549). 강의실이 공모전 문제의 시도를 커밋한 뒤
  `contest_entry_requested` 로 내기 하나를 보내면, 공모전 쪽(`contests.classroom_entries`)이
  직접 제출과 같은 검증(마감 전·허용·소스 열람 동의·확인 위치 모양·필수 자료)을 거쳐 그 사람의
  ContestSubmission 을 만들거나 통째로 바꾸고 `contest_entry_resolved` 로 답한다. 시도의 소스는
  공모전 업로드 대상으로 복사한다. 공모전 제출에는 클래스를 가리키는 칸이 없다 — 직접 낸 것과
  구별되지 않는다. 강사 자신의 시도도 같은 문을 지난다(#878) — 강사 본인 명의다. 강의실이 시도를 만들기 전에 거를 수 있는 것은 카탈로그의 `check_entry` 가
  미리 답하고(422), 미리 채울 값은 `entry_context` 가 준다.
  받는 선택 자료는 데모 URL·시연 영상·시연 영상 링크(`video_link`)·스크린샷이고 `_clean_assets_in`
  을 그대로 지난다(링크 모양·영상 파일+링크 합산 한도가 직접 제출과 같다, #921). 확인 위치는
  이 내기의 선택 자료를 `asset_index`(순번)로 가리키고, 자료를 저장한 뒤 새 asset id 로 잇는다.

**무료 공모전 제출은 본인확인 대신 소스 열람 동의를 요구한다**(#416, ADR-0048).
`contest.is_free`면 `POST`·`PUT .../submissions[/me]`가 본인확인·자전거래 검사를
건너뛰고 대신 `SubmissionIn.source_access_consent`를 확인한다 — 없으면(또는
false면) 422다. 동의마다 `ContestSubmission.source_access_consent_at`(제출·
수정 때마다 다시 찍는다)을 남기고 `SubmissionOut`에 그대로 싣는다. 유료
공모전은 이 필드를 무시한다(그 대신 본인확인이 있다).

**제출물은 자료를 여럿 갖는다**(ADR-0027) — 소스·저장소·시연 영상·스크린샷·데모 URL(#264,
ADR-0036). **시연 영상은 파일(`demo_video`)이나 외부 링크(`video_link`, #910)로 낸다** — 링크는
http(s)·호스트 있음·사용자 정보(`user:pass@`) 없음·2000자 이하만 받고(`submissions/video_link.py`,
아니면 422) 파일이 아니라 파기 대상이 아니다. 공개 범위는 `demo_video` 와 같고(진행 중 본인·Sponsor,
마감 뒤 공개), 개수는 파일과 링크를 합쳐 `max_demo_video_assets` 안이며, 채움률의 「시연 영상 있음」·
개수도 둘을 합쳐 센다. 확인 위치(`video_timestamp`)가 링크를 가리킬 수 있다. 업로드 자료의 값은 `submission:{공모전id}:{개발자id}:{슬롯}/…` 로 시작해야
한다. 그 접두어가 「이 파일이 누구의 어느 제출에 속하는가」를 값 자체에 박아 남의 오브젝트를
자기 제출에 붙이지 못하게 한다. **스크린샷은 파일이 사는 버킷·마감 규칙이 시연 영상과
같다**(마감 전 비공개, 마감 후 전면 공개) — 다만 채점 입력(#191 의 LLM 컨텍스트 예산)에는
들어가지 않는다. AI 채점은 텍스트 프롬프트만 읽어 이미지를 보지 못하기 때문이다. 업로드
시점에 MIME 허용목록(png·jpeg·webp·gif, `ContestImage` 와 같다)이 이미지가 아닌 파일을
거절한다.

**확인 위치(Evidence)는 채점 입력이 아니다**(#909, ADR-0074). Score 프롬프트는 Requirement·
자가 응답(참고용)·선별된 소스만 싣고 「소스에 그 기능이 실재하는가」로 판정하게 한다 — 완성도는
그 프롬프트의 제출물 절을 그대로 다시 쓰므로 거기에도 없다. 확인 위치는 저장·응답(`evidence`
필드 그대로)되어 심사 화면에 보일 뿐이다.

**「지금 무엇을 해야 하는가」는 서버가 판단한다.** `next_action` 하나가 **15개 값** 중
하나로 답한다 — 기다리는 것(채점 대기 · 심사 대기 · 이의 심판 대기 · 배분 대기 · 인수 확인
대기 · 지급대행 등록 대기 · 지급 처리 확인 중), 네 차례인 것(제출물 수정 가능 · 이의 제기
가능 · 재확인 필요 · 지급 요청 · 세무 신원 제출 · 실이체 재시도), 끝난 것(미선정 · 지급
완료). 값이 enum 이라 하나 늘면 생성된 TS 타입에도 늘고 `tsc --noEmit` 이
프론트의 누락된 분기를 빌드타임에 잡는다.

**「마감 대기」는 없다.** 예전에 있었고 지웠다 — 마감 전에는 기다리는 것 말고도 할 일이
있기 때문이다(자료와 체크리스트를 고치는 것). 지금 그 자리는 「제출물 수정 가능」이다.

**그 값은 행위 엔드포인트의 전제와 같은 조건에서 나와야 한다.** 조건을 두 벌로 쓰면
언젠가 갈라지고, 그때 화면은 시키는 대로 한 사용자에게 403 을 보여준다.

### 상장(#1071)

개최자는 마감이 지난 자기 공모전의 제출자에게 상장(A4 가로 PDF)을 발급한다 — 당선(`Award`)과
따로 움직인다. 표면은 모두 `/api/contests/{id}/certificates` 아래이고 개최자 본인만 닿는다(남의
공모전은 404, 마감 전·초안이면 409).

| 주소 | 하는 일 |
| --- | --- |
| `GET …/certificates` | 칸 기본값(수여자 이름·직함, 수여 날짜 범위), 발급할 수 있는 사람(제출자 — 받는 사람 이름 기본값은 프로필 표시 이름, 지금 유효한 상장 id), 발급한 것 전부(취소 포함, 최근 것부터) |
| `POST …/certificates/preview` | 칸을 받아 「미리보기」 표시·예시 번호·QR 을 얹은 PDF(#1126). 저장하지 않는다 |
| `POST …/certificates` | 발급 — 받는 사람(제출 id)마다 칸 한 벌, 한 번에 50명까지. 201 과 발급본 목록 |
| `GET …/certificates/{cid}/pdf` | 발급 때 저장해 둔 한 장 |
| `GET …/certificates/bundle.pdf[?ids=1,2]` | 상장을 이은 한 파일(pypdf, 저장하지 않음). `ids` 가 있으면 고른 것만(번호 순), 없으면 유효한 것 전부, 없으면 404. `ids` 에 이 공모전의 것이 아니거나·취소됐거나·받는 사람이 탈퇴해 파일이 없는 장이 섞이면 400(그 장과 까닭을 말한다), 번호가 숫자가 아니거나 비어 있어도 400 |
| `POST …/certificates/{cid}/cancel` | 취소. 이미 취소된 것은 409. 알리지 않는다 |
| `POST …/certificates/{cid}/reissue` | 취소하고 새 번호로 다시 발급(칸 한 벌). 옛 것의 `replaced_by` 가 새 것을 가리킨다 |
| `GET /api/certificates/mine` | 받는 사람(#1130) — 내 상장(제출 id·공모전·번호·상 이름·`valid`/`cancelled`·확인 페이지를 닫았는지·확인 주소). 다시 발급되어 바뀐 옛 상장은 빼고 취소만 된 것은 남긴다. 제품 스위치와 무관 |
| `GET /api/certificates/{cid}/pdf` | 받는 사람 본인만 — 개최자가 받는 것과 같은 저장본. 남의 것 404, 취소된 것 409 |
| `POST /api/certificates/{cid}/visibility` | 받는 사람이 확인 페이지를 닫는다/연다(`{"hidden": bool}` → `recipient_hidden_at`). 남의 것 404 |
| `GET /api/certificates/verify/{token}` | **로그인 없이**(#1128) 확인 페이지가 부른다. 상태 셋 — `valid`(번호·공모전·상·받는 사람·수여자·발급일), `cancelled`(번호·공모전·취소일, 다시 발급됐는지만 — 새 상장은 가리키지 않는다), `hidden`(받는 사람이 닫음·탈퇴, 번호만). 없는 토큰만 404. `X-Robots-Tag: noindex, nofollow`. 공모전 제품 스위치와 무관하다 |

받는 사람이 탈퇴하면(#1130, 스펙 G6) `user_withdrawn` 시그널을 받는 `certificates/withdrawal.py` 가 그
사람의 상장 전부에 `recipient_hidden_at` 을 채우고 `recipient_name`·`pdf_object_key` 를 비우며, 커밋 뒤
PDF 객체를 지운다(실패해도 탈퇴는 막지 않고 키를 오류 로그로 남긴다) — 이름이 박힌 파일이라 신원 값과
함께 파기한다(`docs/legal/personal-data.md` 파기 표). 상장 행(번호·상·발급일)은 남는다. 확인 페이지는
「확인할 수 없는 상장」이 되고, 개최자 쪽은 `CertificateOut.pdf_available=false` — 한 장 받기 404
(「받는 사람이 탈퇴해 상장 파일이 없습니다.」), 묶음에서는 그 장을 빼고, 다시 발급은 409. 탈퇴한
제출자에게는 새로 발급할 수 없다(409).

발급 규칙(`certificates/services.py`): 받는 사람은 그 공모전의 제출자다(아니면 422), 한 사람은
유효한 상장을 하나만 가진다(이미 있으면 409, DB 의 부분 유니크 제약이 같은 것을 막는다), 유효한
상장 수는 제출자 수를 넘지 않는다. 발급본은 바뀌지 않는다 — PDF 는 발급 때 한 번 그려 오브젝트
저장소(비공개 버킷, `certificates/{공모전 id}/{번호}.pdf`)에 둔다. 번호는 `YYYY-CCCC-NNN`(발급
연도·공모전 id 네 자리·그 공모전 안 일련번호, 취소된 것까지 세어 다시 쓰지 않는다), 확인 토큰은
`secrets.token_urlsafe(16)`. 수여자 칸 기본값은 그 공모전의 마지막 발급본, 없으면 개최자 표시 이름.
발급·다시 발급은 받는 사람에게 알림이 간다(「알림」). 공모전에는 취소 상태가 따로 없어 「취소된
공모전」 규칙은 걸 자리가 없다.

운영자 표면(#1131, `certificates/operator_api.py`, 운영자 세션): `GET /api/operator/contests/{id}/certificates`
는 그 공모전의 발급본 전부(번호·받는 사람 이름·상 이름·상태 `valid`/`cancelled`/`reissued`·발급·취소 시각·확인
페이지가 닫혔는지)를 최근 것부터 돌려주고, `POST …/certificates/{cid}/cancel` 은 취소한다(이미 취소된 것은 409,
받는 사람에게 알리지 않는다). 개최자 표면과 달리 마감·소유를 따지지 않는다 — 등급 구분 없이 운영자 전원이다.

칸 제한: 상 이름·받는 사람 이름 1~20자, 본문 0~120자(줄바꿈 없음), 수여자 이름 1~30자, 직함
0~30자, 수여 날짜는 마감일부터 오늘+30일. 다섯 칸 모두 금칙어 표(`core/banned_word_rules.py`)에
있다 — 두 이름 칸은 사칭까지, 나머지는 욕설만.

PDF 는 서버에서 WeasyPrint 로 그린다(`certificates/rendering.py`). 틀은 금색 두 줄 테 하나, 글꼴은
`certificates/fonts/` 의 고운바탕(OFL, 한글·라틴만 남긴 woff)뿐이고 바깥 글꼴 서버에 기대지 않는다.
QR 은 확인 주소(`{CODEMIT_WEB_ORIGIN}/c/{토큰}`, 비면 `https://codemit.kr`)를 담는다. 이미지에는
pango·harfbuzz-subset 시스템 라이브러리가 들어간다(`docker/backend.Dockerfile`).
글꼴(woff 풀기·fontconfig 등록)은 프로세스마다 처음 한 번만 준비하고 다음 장부터 다시 쓴다 — 한 장 약
0.05초(처음 0.4초), 발급·다시 발급·미리보기 모두 요청 안에서 그린다(#1196).

### 돈

| | |
| --- | --- |
| `POST /api/payments` · `/{order}/confirm` · `/webhook` | 결제 |
| `POST /api/payouts/{key}/confirm` | 지급 확정 |
| `POST /api/payouts/{key}/identity` · `seller-contact` · `seller-registration` | 지급대행 등록 |
| `POST /api/payouts/webhook[/toss|/toss-seller]` | 웹훅 |
| `GET /api/ledger/contests/{id}/balance` · `entries` | 원장 |

**유료 공모전 스위치가 꺼지면 `POST /api/payments`·`/{order}/confirm`이 404다**
— 이 스위치가 공모전 쪽 새 결제를 막는다. `/webhook`은 닫지 않는다(PG가 서버 대
서버로 부른다) — 새 REQUESTED Payment 자체가 안 생기므로 사실상 부를 일이
없어진다. 지급·원장은 그대로 연다 — 이미 확정된 지급을 마무리하는 표면이다.

**`/payments/webhook` 은 서명이 맞아도 본문을 그대로 믿지 않는다**(#1567) — 실물 PG 어댑터(`PAYMENT_ADAPTER_MODE` 가 Fake 아님)에서는 본문의 `status` 를 PG 조회(`query_status`·`query_refund_status`)와 맞춰 본 뒤에만 반영한다. 다르면 409(아무것도 안 바뀐다), 조회가 실패하면 502·503(보낸 쪽이 다시 보낸다). Fake PG 는 조회 없이 본문대로 반영한다(웹훅이 승인보다 먼저 오는 장애 흐름 시험). `webhook_id`·`status` 가 `WebhookDelivery` 열(64·16자)보다 길면 422 다. 키트 `payments` 와의 대조는 [키트](../ops/kit.md) 「결제 어댑터·웹훅 대조」.

**`POST /api/payments`도 개최자 표시 이름이 없으면 422다**(#447) — 결제로
공개되는 경로라 PG 등록 전에 여기서 막는다. 무료 공개와 같은 조건
(`accounts.sponsor_display.require_sponsor_display_name`)이고, 초안
생성·수정에는 요구하지 않는다.

**복식부기 원장이 진실이다**(ADR-0004). 계정은 다섯이다 — 발주자 예치금 · 개발자 미지급금 ·
플랫폼 수수료 수익 · 원천징수 예수금 · PG 수수료 비용. 분개는 **append-only** 이고, 배포
환경에서는 삭제 자체가 거부된다.

**지급대행 등록은 지급 확정 뒤에 일어난다**(ADR-0020) — 순서가 반대면 아직 받을지도 모르는
사람에게 판매자 등록을 요구하게 된다. 신원은 토스가, 세무는 Codemit 가 맡는다(ADR-0008).

**무료 공모전은 이 절 전체를 건드리지 않는다**(#417, ADR-0048). `awards.api.
award_submission`이 무료 공모전이면 `Award`만 만들고 `Handover`를 만들지 않는다 —
Escrow 해제·지급 절차 자체가 없다. 그 결과 `POST/GET .../handover[/accept]`·
`POST/GET .../payout`이 그 공모전에 대해 자연스럽게 404다("이 공모전은 아직
선정되지 않아 인수 정보가 없습니다" — Handover 행이 없다는 사실 그대로다).
심사기간이 무응답으로 끝나도 `contests.models.distribution_due_q`가
`is_free=False`를 조건에 넣어 `Distribution`을 만들지 않는다 — 나눠 줄 돈이
없다. 이의제기(`POST /submissions/{id}/appeal`)도 무료 공모전이면 404다.
유료 심사기간 연장(`.../extend-judging-period`)도 유료 스위치가 켜져 있어도
무료 공모전 자신에 대해서는 409다. 수상자 알림(`notify_award_result`)만은
유료·무료 구분 없이 그대로 보낸다.

### 강의실

`/api/classroom` 아래다(ADR-0037) — 공모전 가족과는 앱 경계가 양방향으로 막혀 있다
(`tests/test_app_boundaries.py`). 상금도 결제도 본인확인도 없다. 마감은 클래스가 아니라
문제마다 있고(#769, ADR-0063) 채점을 가르지 않는다 — 아래 문제 API.

| | |
| --- | --- |
| `POST`·`GET /api/classroom/classes[/{id}]` | 클래스를 열고 내가 강사인 것만 본다 — 소유한 것과 공동 강사인 것, 어느 쪽인지 `role` 이 말한다(#561) |
| `GET /api/classroom/classes/former-instructor` | 한때 강사(수락한 초대·오간 이전)였다가 지금은 아닌 클래스 번호 — 404 안내가 이유를 말하는 데만 쓴다(#1465 2) |
| `GET /api/classroom/classes/joined` | 참여자로 들어간 클래스 — 본인이 강사인 클래스는 여기 겹쳐 나오지 않는다(#328) |
| `PATCH /api/classroom/classes/{id}` | 이름·기본 채점 모델·기본 추론 강도·「추론 모델」 스위치(`default_model_is_reasoning`, 호환 서버만 뜻이 있다, #602)를 고친다(#402) — 소유자의 강사 이름 칸은 소유자만. 채점 상한 칸은 없다(#629, ADR-0060) — 응답의 `token_usage_total`·`token_usage_estimated` 가 누적 사용량이다. 호환 서버에서 모델이나 스위치가 바뀌면 시험 호출(`classroom.scoring_model_probe`)이 채점과 같은 `json_schema` 판정 하나를 받아 보고, 못 지키면 이유 문장의 422. 통과는 (연결, 모델, 추론 여부) 단위로 하루 캐시한다. 채점 방식 두 칸 `scoring_method`·`quality_method`(`single`·`agent`, #1036) — 호환 서버 연결이면 `agent` 는 422(까닭 코드 `compatible_server`). 읽기 응답은 두 칸과 `grading_method_options`(선택지마다 `selectable`·`unavailable_reason`)를 싣는다 |
| `PUT /api/classroom/classes/{id}/openai-key` | 강사 본인의 OpenAI 키를 저장한다 — 마스킹된 값만 돌려준다(#284). OpenAI 키·Claude 키는 따로 산다(#1269, `ClassOut.openai_key`·`anthropic_key` 에 끝 네 자리·상태·`switchable`). 채점 연결이 「OpenAI 키」로 넘어가는 것은 이미 OpenAI 이거나, 지금 연결로 채점할 수 없거나(키 없음·거부됨), 호환 서버 연결일 때(인증 값이 같은 칸이라 덮는다 — 주소도 지운다, #601)뿐이다. 그 밖에는 키만 넣어 두고 스위치는 그대로다 |
| `PUT /api/classroom/classes/{id}/anthropic-key` | 채점 연결을 「Claude(Anthropic) 키」로 저장한다(#795, ADR-0066) — 소유자 전용, 몸통은 `openai-key` 와 같은 `{"api_key": …}`. 저장 전 `GET https://api.anthropic.com/v1/models`(`x-api-key`·`anthropic-version: 2023-06-01`)로 한 번 확인해 401·403 만 422, 닿지 못하면 「미검증」으로 저장(#681). 키는 자기 칸(`Class.anthropic_api_key_*`, #1269)에 살고, 스위치가 넘어가는 조건은 `openai-key` 와 같다(호환 서버 연결이면 넘어가지 않는다 — 키만 넣어 둔다). 넘어가면 `scoring_connection_kind="anthropic_key"` 이고 `openai_key_masked`·`openai_key_status` 는 지금 연결의 키를 말한다. 기본 모델이 OpenAI 이름이면 `claude-haiku-5-5` 로 옮긴다(Claude 키에서 OpenAI 키로 돌아가면 `gpt-4.1-mini`). 채점은 `core.llm_scoring_anthropic` — 네이티브 Messages API(`POST /v1/messages`)에 구조화 출력(`output_config.format` json_schema, 같은 판정 스키마)과 추론 강도(`output_config.effort`)를 싣는다. 모델 목록은 `/v1/models` 의 `line`(haiku·sonnet)·`capabilities`(structured_outputs·effort)로 거르고 Haiku 가 먼저, 조회 실패면 Haiku 5.5·Sonnet 5.5 두 줄. 예상 비용은 Claude 단가(`classroom.scoring_cost.PRICES`)로 원화다 연결 종류를 OpenAI↔Claude 로 바꿔 저장하면 문제마다 따로 고른 모델 중 새 연결이 받지 않는 벤더의 것은 같은 트랜잭션에서 클래스 기본으로 되돌린다(#796). **방침 개정 시행일(`settings.PRIVACY_POLICY_EFFECTIVE_DATE`, 한국 시간 0시, #803) 전에는 422 로 거절한다** — 판정은 `core.privacy_policy.anthropic_key_connection_open()`(`Clock`), 클래스 응답의 `anthropic_key_selectable` 이 화면에 그 결과를 준다. 시행일이 지나면 저절로 열린다 |
| `PUT /api/classroom/classes/{id}/scoring-vendor` | 채점 벤더 스위치(#1269) — 몸통 `{"kind": "openai_key"|"anthropic_key"}`, 소유자 전용(ADR-0055). 넣어 둔 키가 없거나 거부된 쪽(`switchable=false`)이면 422, Claude 는 방침 시행일 전이면 422. 벤더에 묻지 않는다. 넘어가면 키 저장으로 벤더가 바뀔 때와 같게 기본 모델·다른 벤더의 문제별 모델을 옮기고, 확인 시각·크레딧 멈춤을 비운다. 호환 서버에서 Claude 로 넘어가면 서버 주소·인증 값을 지운다. 점수 있는 제출은 다시 채점하지 않는다 — 대기·「크기 초과」 보류만 새 모델로 집힌다 |
| `DELETE /api/classroom/classes/{id}/openai-key` · `DELETE …/anthropic-key` | 넣어 둔 벤더 키 하나를 지운다(#1269) — 소유자 전용. 지금 채점하는 쪽이면 연결 없음이 된다(다른 쪽으로 저절로 넘어가지 않는다). 호환 서버 연결 동안 `openai-key` 지우기는 아무것도 하지 않는다(그 칸은 서버의 인증 값이다) |
| `PUT /api/classroom/classes/{id}/compatible-server` | 채점 연결을 「호환 서버」로 저장한다(#601, ADR-0058) — 소유자 전용. 주소(https·공인)와 `Authorization: Bearer` 값(비워 둘 수 있다). 저장 전에 `core.safe_outbound` 로 그 서버의 `…/models` 를 한 번 받아 보고, 거부·실패는 이유별 한 문장의 422(https 아님·공인 주소 아님·이름 못 찾음·인증서·닿지 않음·리다이렉트·인증 실패). 인증 값은 OpenAI 키 칸에 암호화해 두고 끝 네 자리만 소유자에게 보인다 — 넣어 둔 OpenAI 키는 덮이고 Claude 키는 남는다(#1269). 공동 강사의 `ClassOut` 에는 종류와 호스트만 실린다. `ClassOut.scoring_connection_verified_at` 은 연결이 마지막으로 실제로 닿은 시각이다(#671) — 키 저장 때 벤더가 받았을 때·호환 서버 저장·호환 서버 모델 시험 호출 통과·채점 성공이 찍고, 벤더에 닿지 못한 키 저장과 소유권 이전이 지운다(벤더를 기다리는 사이 연결이 바뀌었으면 찍지 않는다). 강사 누구나 읽고, 연결된 앱의 `get_class` 에는 싣지 않는다 |
| `GET /api/classroom/classes/{id}/scoring-models` | 그 클래스의 키로 실제로 쓸 수 있는 채점 모델·컨텍스트 크기·추론 모델 여부(#401, 예전 전역 `/scoring-models`를 대신한다). 호환 서버면 그 서버의 목록을 거르지 않고, 목록을 주지 않으면 `source="manual"` — 모델 이름을 직접 넣는다(#601)같은 연결의 목록은 5분 안이면 그대로 돌려주고, 5분이 넘었어도 하루 안이면 **바로 묵은 목록을 돌려주고 응답 뒤에 celery 작업(`classroom.refresh_scoring_models`)이 벤더에 다시 물어 캐시를 갈아 둔다**(#1051 — 같은 연결은 겹쳐 돌지 않고, 재조회가 실패하면 묵은 캐시를 둔다). 목록과 갱신 잠금은 웹 워커·celery 가 나누는 Redis 캐시 별칭 `scoring_models` 에 둔다(#1357 — default 는 LocMem 이라 프로세스마다 갈렸다. 시험은 LocMem). 캐시가 죽어도 500 이 아니라 벤더 조회로 물러난다. 캐시가 아예 없을 때만 요청 안에서 벤더에 묻는다 |
| `GET /api/classroom/classes/{id}/scoring-calculator[?vendor=&method=&model=&problem_id=&source=&source_chars=&requirements=]` | 채점 비용 예상표(#1270·#1304) — 단가표 모델 전부 × (한 번 호출·에이전트)의 제출 한 건 예상(`rows[]`): 한 번 호출 칸은 입력·출력 토큰·USD·원, 감당 글자 수(`capacity_chars` — 채점이 쓰는 `source_budget_bytes` ÷ `BYTES_PER_CHAR`)·한글 주석 많음 감당 글자 수(`capacity_chars_hangul` — 같은 바이트 ÷ `BYTES_PER_CHAR_MAX` 1.48, 보이기만 한다; MCP `get_class`·`get_problem` 은 `single_call_capacity_chars_hangul`)·소스 파일 수(`capacity_files`·`capacity_files_hangul`, 글자 ÷ `SOURCE_CHARS_PER_FILE` 1,600; 가정 제출 크기는 `assumptions.source_files`·`source_chars_per_file`, 화면은 파일 수 칸을 고치면 글자 칸이 따라 바뀐다; MCP `single_call_capacity_files`·`source_files`)·갈래(`route`: `single`·`two_step`·`hold` — 넘으면 「크기 초과」 보류라 금액 0)·가정한 초, 에이전트 칸은 가정 토큰 꼴 × 단가(`usd`·`krw`, 못 받는 프로바이더는 `available=false`·값 `null`)와 그 클래스·그 모델 실행의 실측(`measured_krw`·`measured_seconds` 중앙·p90, 3건 미만이면 값 `null`). 예상은 늘 있고 실측은 옆에 붙는다. 셈에 쓴 가정(`assumptions` — 값과 출처 `problem`·`assumed`·`custom`)과 기본값(`defaults`), staged 켜짐·두 걸음 숫자(`staged`), 에이전트 상한(`agent_limits`), 의심 재판정(`escalation` — 의심 비율은 가정)도 싣는다. 가정을 바꿔 본 값은 쿼리로만 받고 저장하지 않는다. 빈 값·고를 수 없는 값은 지금 이 클래스의 조합·기본 가정으로 채운다. 셈은 `classroom.scoring_calculator` |
| `GET /api/classroom/classes/{id}/scoring-cost[?problem_id=]` | 예상 채점 비용(#591) — 그 키로 쓸 수 있는 모델(추론 모델은 강도별)의 시도 1건·문제 하나·gpt-4.1-mini 대비 배율. 카탈로그 모델 전부를 카탈로그 순서로(벤더에 묻지 않는다 — 고르는 화면이 받아 둔 목록을 하루까지, 없으면 기본 목록, #982), 단가가 없는 것만 `priced=false`(#617) — 화면은 「단가 모름」, MCP 읽기 도구의 `scoring_cost_estimate` 는 `cost: "단가 모름"` 을 싣는다(#797). 기준은 그 문제의 지난 시도 평균 → 클래스 평균 → 소스 크기별(평균은 시도 `min_sample_count`=3건부터), 셈은 `classroom.scoring_cost`. 호환 서버 클래스는 `unit="tokens"` — 지금 설정 줄만, 원화·배율 없이 토큰(#604) |
| `POST /api/classroom/classes/{id}/join-link/regenerate` | 가입 링크를 다시 뽑는다 — 이전 코드는 죽는다(#279) |
| `POST .../archive`·`.../unarchive` | 클래스를 보관하고 되돌린다 — 지우지 않는다(#294) |
| `DELETE /api/classroom/classes/{id}` | 클래스를 지운다 — 어느 문제에도 제출이 없을 때만, 되돌릴 수 없다(#330) |
| `GET`·`POST /api/classroom/join/{code}` | 가입 링크 미리보기(인증 불필요 — 강사 전원의 강사 이름, 소유자 먼저·빈 이름 빼고, #565; 열린 문제 수·참여 중인 참여자 수는 내 클래스 행과 같은 기준·같은 이름 `open_problem_count`·`member_count`, #659·#664)와 가입(#280) |
| `POST /api/classroom/classes/{id}/co-instructor-invites` | 공동 강사 초대를 하나 만든다 — 강사 누구나, 보관된 클래스에서도, 여러 개를 동시에(#561) |
| `GET /api/classroom/classes/{id}/instructors` | 강사 목록 — 소유자 먼저, 그다음 공동 강사를 수락한 순서로(이름·역할·공동 강사가 된 때와 그 길 — 초대 수락 또는 소유권을 넘김(#565) — ·나인가, 공동 강사 줄의 id). 강사 누구나, 보관된 클래스에서도(#562) |
| `PATCH /api/classroom/classes/{id}/instructors/me` | 부른 강사가 이 클래스에서 불릴 **자기** 강사 이름을 바꾼다 — 소유자든 공동 강사든, 보관된 클래스에서도. 경로에 다른 강사를 가리킬 자리가 없다(#565) |
| `POST /api/classroom/classes/{id}/instructors/me/leave` | 공동 강사가 스스로 떠난다 — 보관된 클래스에서도. 소유자는 409(#563) |
| `POST /api/classroom/classes/{id}/co-instructors/{co_instructor_id}/remove` | 공동 강사를 내보낸다 — 소유자 전용(공동 강사는 403), 보관된 클래스에서도(#563) |
| `POST /api/classroom/classes/{id}/ownership-transfers` | 소유권 이전을 요청한다 — 소유자 전용, 받는 사람은 이 클래스의 공동 강사 줄(`co_instructor_id`). 클래스마다 대기 하나(409), 7일 만료, 보관된 클래스에서도(#564) |
| `POST /api/classroom/classes/{id}/ownership-transfers/{transfer_id}/cancel` | 대기 중인 이전 요청을 취소한다 — 소유자 전용, 끝난 요청이면 409(#564) |
| `POST .../ownership-transfers/{transfer_id}/accept`·`.../decline` | 받는 공동 강사 본인만(다른 강사는 403) 수락·거절한다 — 수락하면 곧바로 소유자가 되고 응답은 새 소유자가 보는 클래스다. 끝난 요청이면 409(#564) |
| `GET /api/classroom/classes/{id}/co-instructor-invites` | 아직 쓰이지 않은 공동 강사 초대 — 수락·만료·취소된 것은 빠진다. 만든 사람의 강사 이름과 토큰(다시 복사용)을 싣는다. 강사 누구나(#562) |
| `POST /api/classroom/classes/{id}/co-instructor-invites/{invite_id}/cancel` | 대기 중인 초대를 취소한다 — 강사 누구나, 누가 만든 초대든, 보관된 클래스에서도. 다른 클래스의 초대는 404, 이미 쓰였거나 만료·취소됐으면 409(#562) |
| `GET /api/classroom/co-instructor-invites/{token}` | 초대 미리보기(인증 불필요) — 클래스 이름·강사 이름들·상태(대기·수락됨·만료·취소됨), 쓸 수 없으면 그 문장(#561) |
| `POST /api/classroom/co-instructor-invites/{token}/accept` | 초대를 쓰고 공동 강사가 된다 — 이 클래스에서 불릴 강사 이름이 필요하다. 1회용(410), 7일 만료(410), 이미 강사면 409 이고 초대는 남는다(#561) |
| `GET /api/classroom/classes/{id}/members` | 참여자 명단 — 강사 전용(#281) |
| `POST .../members/{id}/expel` | 참여자를 내보낸다 — 행은 지우지 않는다(#281). 강사(소유자·공동 강사)의 자기 참여자 행은 403 「강사는 내보낼 수 없습니다.」(#669) |
| `GET .../roster-grid` | 참여자 × 문제 격자 — 셀마다 통과 이력과 「완벽」 여부(`perfect`, 심화 항목이 없는 문제는 `null`, #962), 문제 열에는 `perfect_count`, 달성률 행은 `problems` 목록과 같은 계산을 재사용한다(#290) |
| `GET .../recent-attempts` | 참여자의 최근 시도 열 건(고정) — 이름·문제 제목·상태(`passed`·`attempted_not_passed`·`scoring_failed`(실패 상한 점수, #1317)·`scoring`·`needs_setup`)·시각, 강사 전용(#632) |
| `POST`·`GET /api/classroom/classes/{id}/score-corrections` | 점수 정정(#1317) — 클래스 소유자만. `POST` 는 시도 id 목록과 사유(빠지면 「채점 실패 다시 채점」, 빈 사유는 422)로 시도마다 「진행 중」 정정을 걸고, 못 거는 시도는 까닭(`not_scored`·`not_latest`·`not_platform_failure`·`in_progress`)과 함께 `skipped` 로 돌려준다. 걸 수 있는 것은 그 (문제, 참여자) 짝의 가장 최근 시도이고 현재 점수가 「채점 실패」(실패 상한 점수)인 것뿐이다(`classroom.score_corrections.correctable`). 다른 클래스의 시도가 섞이면 422. `GET` 은 그 클래스의 정정을 최근 것부터 준다 |
| `GET /api/classroom/classes/{id}/attempts?page=` | 강사 「제출」 화면(#1317) — 「최근 제출」과 같은 줄(강사 본인·내보낸 참여자 빼고)을 최신순 한 쪽 20줄로, `has_next` 와 줄마다 `correctable`(「다시 채점」을 걸 수 있나 — 소유자에게만 참)을 붙인다 |
| `GET /api/classroom/classes/{id}/attempts/{submission_id}/verdicts` | 「제출」 화면 줄을 펼칠 때(#1334) 그 시도 하나의 현재 판정(`score`, 채점 전이면 `null`; 정정이 끝났으면 정정 뒤 판정)과 체크리스트 항목 문구. 강사·공동 강사만, 목록과 같은 참여자 집합 밖의 시도·남의 클래스는 404. 소스·제출 값은 싣지 않는다 |
| `POST`·`GET /api/classroom/classes/{id}/problems[/{id}]` | 문제를 만들고 고친다 — 채점 지침(#386)과 권장 기한·마감(`recommended_due_at`·`due_at`, 둘 다 nullable, 권장 > 마감이면 422, #769)도 받는다. PATCH 에서 두 날짜는 생략하면 그대로·null 이면 비운다. 마감이 지나도 참여자가 제출한다(#941, ADR-0078). 보관 → 내보냄 → 숨김에 의한 차단은 유지한다. 시도 응답·참여자 목록 줄·격자 칸의 늦음은 권장 기한 뒤와 마감 기한 뒤를 구분하고 마감이 우선이다(목록·격자는 마지막 시도 기준). MCP 명단 격자와 참여자 리포트도 같은 단계를 싣는다. 저장하지 않고 응답마다 셈하므로 날짜를 옮기면 바뀐다. 복사·템플릿은 두 날짜를 옮기지 않는다(`PROBLEM_FIELD_TRANSFER_TABLE`). MCP `create_problem`·`update_problem` 도 같은 칸을 받는다. 응답에 참여자(강사 본인·내보낸 사람 제외)의 마지막 제출 시각과 시도 수(`participant_attempt_count`, #674 — 제출 현황의 「시도」와 같은 집합, 목록에서도 질의 하나)를 싣는다 |
| `PATCH .../problems/{id}` | 제목·설명·제출 형식·채점 모델·추론 강도(#402)·「추론 모델」 스위치(`model_is_reasoning`, #602)·채점 지침(#386)·완성도 공개(`quality_public`, #883)를 고친다 — 호환 서버면 자기 모델을 고르거나 스위치를 바꿀 때 클래스 기본과 같은 시험 호출을 거친다(만들 때도) |
| `POST .../problems/reorder` | 클래스 상세의 문제 순서를 바꾼다 |
| `POST .../problems/{id}/open`·`.../hide`·`.../reopen` | 초안→열림→숨김→열림 전이(#440, `classroom.problem_transitions`) — 표에 없는 상태에서 부르면 400, 열림·숨김으로 가는 전이는 필수 체크리스트 항목이 없으면 400 |
| `DELETE .../problems/{id}` | 문제를 지운다 — 참여자의 시도(내보낸 사람 포함)가 없을 때만, 강사 자신의 시도만 있으면 그 채점도 함께 지운다, 되돌릴 수 없다(#430/#431, ADR-0050) |
| `POST`·`PATCH`·`DELETE .../checklist-items[/{id}]` | 체크리스트 항목을 더하고 고치고 지운다 — 열린·숨긴 문제의 마지막 필수 항목을 삭제·필수 해제하면 422(#440, 초안은 예외). 등급은 `grade`(필수·선택·가산, #905), `grade` 없이 `required` 만 오면 옛 모양으로 읽는다. 배점 `points`(1~10)는 완성도에만 쓰고 고쳐도 다시 채점하지 않는다(#904, ADR-0073) |
| `POST .../checklist-items/reorder` | 체크리스트 순서를 바꾼다 |
| `GET .../problems/mine` | 참여자의 문제 목록 — 문제마다 통과 여부·완벽 여부(`perfect`, #962)·상태·시도 수·마지막 시도 시각(#288, #639), 그리고 눈썹의 강사 이름들(`instructor_display_names`, 가입 미리보기와 같은 함수, #671) |
| `GET .../problems/{id}/mine` | 참여자가 보는 문제 하나 + 본인의 시도 목록(#286), 소스 업로드 상한(`max_source_asset_bytes`, 운영자 정책 값 그대로, #671) |
| `POST .../problems/{id}/submissions` | 참여자가 소스 또는 저장소로 낸다 — 낼 때마다 새 시도가 쌓인다(#286). 저장소는 저장소·`/tree/<브랜치>`·`/commit/<sha>` 셋을 받고(#777) 응답 `value` 는 낸 URL 그대로, `commit_sha` 는 고정 커밋 |
| `GET .../problems/{id}/quality` | 강사의 「완성도 순위」(#883, ADR-0072) — 참여자(강사·내보낸 사람 제외)별 가장 최근 통과 시도 가운데 지금의 기록(같은 시도 + 같은 체크리스트 지문)이 있는 사람만, 가중 점수로 등수(동점 같은 등수), 완성도(0~100)·항목별 0~5·근거, 큐에 있는 수·실패한 사람. 공개 스위치(`quality_public`)는 문제 PATCH 로 바꾼다 |
| `GET .../problems/{id}/quality/estimate` | 「완성도 채점」 확인 단계 — 새로 채점할 사람 수·재사용할 수·예상 비용(원, 단가 모름이면 null)·채점을 막는 사유(`no_api_key`·`model_rejected`) |
| `POST .../problems/{id}/quality/run` | 새로 채점할 시도를 큐에 넣는다(grader 가 판정과 같은 연결당 상한 아래에서 집는다) — 막는 사유가 있으면 409, 보관된 클래스면 403. 비용·사용량은 그 클래스의 채점 연결(강사 키) |
| `PUT .../problems/{id}/quality/bonus/{submission_id}/{item_id}` | 가산 점수(#905, ADR-0073) — 강사·공동 강사, 지금 완성도 대상 시도의 가산 항목만(아니면 409), 보관된 클래스면 403. 0~5·메모(200자), 덮어쓴다. 순위 행에 항목별 `bonus`·`rated`, 대상 시도가 바뀌어 다시 매겨야 하면 `bonus_needs_rerate` |
| `GET .../problems/{id}/quality/mine` | 참여자 본인의 「완성도 순위 k등 / N명」·완성도·항목별 — 공개가 꺼졌거나 본인 기록이 없으면 404. 다른 참여자의 이름·점수는 없다 |
| `POST .../problems/{id}/copy` | 문제를 자기 다른 클래스로 복사한다 — 체크리스트·채점 설정은 따라오고 제출물·시도·Score는 없다, 복사본은 언제나 초안이다(#292) |
| `POST /api/classroom/classes/{id}/copy` | 클래스를 복사해 다음 기수를 연다 — 문제·체크리스트·채점 설정이 순서대로 따라오고 참여자·제출물·Score·채점 연결(OpenAI 키·Claude 키·호환 서버 주소와 인증 값)은 따라오지 않는다(#293, #605) |
| `POST .../problems/{id}/publish-template` | 문제를 공개 시점의 사본(템플릿)으로 뜬다 — 원본을 고치거나 지워도 바뀌지 않는다, 채점 모델은 담기지 않는다(#316) |
| `GET /api/classroom/problem-templates` | 공개된 템플릿을 제목 검색·최신순으로 찾는다, 페이지네이션(#318) |
| `GET .../problem-templates/mine` | 내가 올린 템플릿 전부(내려간 것 포함) — 내리기 화면이 여기서 고른다(#316) |
| `GET .../problem-templates/{shareCode}` | 가져오기 전 미리보기 — 내려간 템플릿은 404(#316) |
| `POST .../problem-templates/{shareCode}/import` | 자기 클래스로 가져온다 — 체크리스트는 순서대로 오고 채점 모델은 대상 클래스의 기본값을 따른다(#316) |
| `POST .../problem-templates/{shareCode}/takedown` | 올린 사람이 자기 템플릿을 내린다 — 이미 가져간 사람의 것은 그대로다(#316) |
| `POST .../problem-templates/{shareCode}/report` | 부적절한 템플릿을 신고한다 — 자기 것은 신고 대상이 아니고, 같은 사람의 중복 신고는 한 건으로 센다(#320) |

**운영자는 강의실 사용량을 숫자로만 본다**(#492, 부모 #491, `classroom.usage_operator_api`).
`GET /api/operator/classroom/usage/daily?from=&to=` 가 기간의 **모든** 서울 날짜(0 인 날
포함)마다 가입·클래스 가입·강의실 제출·제출자 수와 기간 합계를 돌려준다. 운영자 전원이
본다(상위 등급 제한 없음). 응답에는 사용자 id·이름·제출 id 가 없다. 세는 기준:

- **날짜는 서울 달력 날**(`Asia/Seoul`) — 「오늘」은 주입 가능한 시계(ADR-0003)에서 온다.
- **가입**은 그날 생긴 계정 — 강사 여부와 무관하고 Operator 는 세지 않는다.
- **클래스 가입·강의실 제출에서 강사는 자기 클래스에서만 빠진다** — 남의 클래스에 학생으로
  낸 제출은 센다. 내보낸 학생의 지난 가입·제출은 남는다(그날 실제로 있었던 일이다).
- **제출자 수**는 그 제출을 낸 서로 다른 사람 수다 — 기간 합계의 제출자 수도 날마다의 값을
  더한 것이 아니라 기간 전체에서 겹치지 않게 센다.
- 기간을 주지 않으면 오늘을 포함한 최근 30일, 길이 상한은 없다. 날짜 형식이 틀리거나
  시작일이 종료일보다 늦으면 422(한국어 문자열 `detail`).

`GET /api/operator/classroom/usage/classes`(#493)는 클래스마다 **전체 기간**의 합계를
돌려준다(기간을 받지 않는다) — 참여자(강사·내보낸 학생 제외), 문제 수(열림·초안·숨김),
학생 제출과 제출한 학생(강사 자신의 것만 빼고 내보낸 학생의 것은 센다), 참여율(지금 남은
학생 중 한 번이라도 낸 사람 / 참여자, 참여자가 0 이면 `null`). 보관된 클래스도 오되 진행
중인 클래스 뒤에 온다. 클래스 id·이름은 있고 강사·학생의 id·이름은 없다.

`GET /api/operator/classroom/usage/classes/{class_id}?from=&to=`(#494)는 클래스 하나를
연다 — 클래스 이름·보관 여부와 두 표다. **문제별 표**는 그 클래스의 모든 문제(초안·숨김
포함, 제출이 없는 문제도 0 으로)마다 상태·제출·낸 참여자·첫/마지막 제출의 서울 날짜·
**채점 실패를 겪은 제출 수**(`ClassroomScoringAttempt` 가 하나 이상 남은 제출 — 그
테이블은 실패한 시도만 적는다)를 **클래스 전체 기간**으로 센다. **날짜 × 문제 표**만
`?from=&to=`(위와 같은 기본값·422 규칙)를 받아, 기간의 모든 서울 날짜마다 그날의 클래스
전체와 문제마다의 제출 / 낸 사람 수를 담고, `period_total` 이 그 기간의 합계(전체·문제마다,
낸 사람은 날마다의 값을 더하지 않고 기간 안에서 겹치지 않게 센다)를 준다. 세는 기준은 위와 같다(강사가 자기 클래스에
낸 제출은 빼고, 내보낸 학생의 제출은 센다). 없는 클래스는 404. 응답에는 문제 id 와
클래스·문제 이름이 있고, 사용자 id·이름·제출 id 는 없다.

**Class·Problem·체크리스트는 강사 전용이다.** 강사가 아닌 요청은 그 클래스가 아예
없는 것처럼 404를 받는다 — 403이 아니다, 목록에도 상세에도 존재를 드러내지 않는다.
`.../problems/mine`·`.../problems/{id}/mine`·`.../submissions`만 예외다(#286/#288) —
`ClassMember`인지, 그 문제가 열려 있는지를 같은 404로 가른다. 내보내진(`expelled`)
참여자는 새 시도만 403으로 막힌다.

**강사는 소유자 한 명과 공동 강사 여럿이다**(#561, ADR-0055, `classroom.instructors`).
소유자는 `Class.instructor`, 공동 강사는 공동 강사 초대를 수락해 생긴 `ClassCoInstructor`
행이다. 강사 전용 라우트는 강사 누구에게나 같은 답을 준다 — 소유자만 하는 일이 따로 있다:
채점 키 저장, 소유자의 강사 이름 칸을 고치는 설정, 클래스 삭제,
소유권 이전 요청·취소, 공동 강사 내보내기. 설정의 강사 이름 칸은 **소유자의** 이름이라 소유자만 고치고,
공동 강사는 자기 이름을 `PATCH .../instructors/me` 로 바꾼다(#565 — 같은 칸이 부르는 사람마다 다른 사람을
가리키지 않게).
공동 강사가 부르면 403이다(클래스는 보이므로 404 가 아니다, `classroom.instructor_scope` 의
`owner=True`). 같은 판정을 공용 키트 `@rule` 로도 **등록만** 해 두었다(#1562, `classroom/kit_rules.py` — 스코프 `class_instructor.read`·
`.write`(보관 아님)·`.owner`, `classroom.instructors` 술어 짝을 쓴다). 라우트는 아직 이 규칙을 부르지 않고 `class_scope` 가 문이며,
두 판정이 같은 답을 내는지는 `classroom/tests/test_classroom_kit_rules.py` 가 지킨다. 강사 전용 라우트 전부를 세 사람(소유자·공동 강사·남)으로 훑는 표가
`classroom/tests/test_classroom_co_instructor_permissions.py` 에 있다. 달성률 분모·명단·격자에서 빠지는
「강사」는 지금 강사인 사람 전원이다 — 참여자였다가 공동 강사가 된 사람도 빠지고, 그 사람의
지난 시도는 남는다. 공동 강사와 소유자의 시도만 있는 문제는 지울 수 있다. 강사용 실시간
신호(참여자의 새 시도·채점 완료)도 강사 전원에게 간다. 채점 키 알림(키 거부·크레딧 소진·서버 연결 불가·연결 없음)은
**소유자에게만** 간다 — 바꿀 수 있는 사람이 소유자뿐이고, 소유권이 넘어가면 새 소유자에게 간다(#566,
`classroom/tests/test_classroom_co_instructor_signals.py`).

**공동 강사 초대는 1회용이다**(#561, `classroom.co_instructors`). 수락은 한 트랜잭션에서
초대 행을 잠그고 「아직 대기인가」를 다시 본 뒤에야 공동 강사 행을 만든다 — 같은 링크를 둘이
동시에 눌러도 한 사람만 된다. 만료는 만든 때 + 7일(주입 가능한 시계, ADR-0003). 상태는
따로 저장하지 않고 수락·취소·만료 시각에서 읽는다. 보관된 클래스에서도 만들고 보고 취소하고
수락한다. 취소는 행을 지우지 않고 시각을 찍는다 — 수락과 같은 행 잠금이라 둘이 겹쳐도 한쪽만
이기고, 취소된 링크는 미리보기에서 「취소된 초대」로 보이고 수락은 410 이다(#562).
연결된 앱(MCP)에는 초대 도구가 없다(ADR-0055).

**공동 강사가 빠지는 길은 셋이고 정리는 하나다**(#563, `classroom.co_instructors.depart`).
스스로 떠나기, 소유자의 내보내기, 탈퇴(`accounts.signals.user_withdrawn` 을 받는다) 모두 한
트랜잭션에서 같은 일을 한다: 공동 강사 자리를 지우고(그 순간 그 클래스가 목록에서 사라지고
강사 라우트가 404 다), 그 사람의 참여자 행이 있으면 닫고(떠나기·탈퇴는 스스로 나간 것 `left_by_self`, 소유자의
내보내기는 내보낸 것 — 응답의 `left`·`submit_blocked_reason: "left"` 가 이 값을 싣는다, #1492-5. 참여자 내보내기도
내보낸 것으로 적는다. 새 코드가 적은 사유는 확정이라 흔적이 덮지 않는다, #1509 ①. 이 칸을 모르고 닫힌 행(칸이 NULL —
사유 불명) — 칸 이전의 행, 겹쳐 배포·코드 되돌리기 중 옛 서버가 닫은 행 — 만 탈퇴 흔적으로 읽을 때 다시 판정한다: 그 클래스의
공동 강사였고(수락한 초대 또는 수락된 소유권 이전의 넘긴 사람) 탈퇴한 그 순간에 닫혔으면 「나감」이다,
`classroom.departures`, #1503. 옛 서버가 처리한 떠나기는 흔적이 없어 「내보냄」으로 남는다), 그 사람이 만든
대기 중 초대를 취소하고, 그 사람에게 온 대기 중 소유권 이전 요청을 지운다(#564). 강사일 때 집계에서 빠지던 점검용 시도는 내보낸 참여자의 시도가 되어
달성률은 떠나기 전과 같고, 그 시도가 있는 문제는 지울 수 없다(ADR-0050). 소유자는 떠날 수
없다(409). 탈퇴 차단은 소유한 클래스만 세므로 공동 강사만 맡은 사람의 탈퇴는 막히지 않는다.

**소유권 이전은 받는 사람이 수락해야 끝난다**(#564, `classroom.ownership_transfers`, ADR-0055).
소유자가 공동 강사 한 사람에게 요청하면 클래스 응답(`ClassOut.pending_ownership_transfer`)에
대기 요청이 실려 강사 누구나 보고, 받는 사람에게는 `recipient_is_me` 가 참이다. 요청은 클래스
행을 잠가 클래스마다 대기 하나를 지키고, 만료는 요청한 때 + 7일, 상태는 수락·거절·취소·만료
시각에서 읽는다. 수락은 한 트랜잭션이다: `Class.instructor` 가 받는 사람으로 바뀌고, 받는
사람의 공동 강사 줄이 사라지고 넘긴 사람이 공동 강사가 된다(강사 이름은 각자의 것을 들고
자리만 바꾼다), 채점 키(암호문·끝 네 자리·상태)가 비워진다 — 호환 서버였으면 주소도 비우고, 호환 서버든 Claude 키든 연결은 「OpenAI 키」로 돌아간다(#601, #795). 사용량은
그대로다 — 키가 빈 동안 낸 시도는 채점 대기 사유 「키」(`no_api_key`)로 기다리다 새 소유자가
키를 넣으면 채점된다. 그 순간부터 소유자 전용은 새 소유자에게 열리고 넘긴 사람에게는 403
이다. 키 저장은 「지금도 소유자인가」를 조건으로 쓰므로 수락과 겹친 넘긴 사람의 키 저장은
403 으로 끝나고 키가 남지 않는다. 잠금 순서는 공동 강사 줄 → 요청 → 클래스 하나라 수락과
취소·거절·떠나기가 겹쳐도 한쪽만 이긴다. 연결된 앱(ConnectedApp)은 계정의 것이라 건드리지
않는다. 연결된 앱(MCP)에는 이전 도구가 없다(ADR-0055). 요청은 받는 사람에게, 수락·거절은
요청한 사람에게 강의실 알림으로 간다(#575) — 트랜잭션이 끝난 뒤 `notify_safely` 로 보내므로
알림이 실패해도 이전은 그대로다. 취소·만료는 알리지 않는다.

**보관(`archived_at`)은 지우지 않는다**(#294) — `.../unarchive`로 언제든 되돌아온다.
**보관은 읽기 전용이라는 뜻이다**(#438, `classroom.participation.assert_class_mutable`).
막히는 것: `POST /join/{code}`·`POST .../submissions`(이미 #294가 막던 것), 문제
만들기·수정·열기·숨기기·다시 열기·삭제, 체크리스트 추가·수정·삭제·순서 바꾸기, 문제
순서 바꾸기, 템플릿 가져오기(대상 클래스 기준), 다른 클래스 문제 복사해 넣기(대상
클래스 기준) — 모두 403이다. `GET /join/{code}`는 보관돼도 200과 `archived: true`를
주고(재발급으로 죽은 코드의 404와 다른 모양 — "링크가 없다"가 아니라 "수업이
끝났다"). 열려 있는 것: 모든 읽기(상세·문제·명단·참여자의 목록과 제출물·판정),
클래스 설정(이름·강사 이름·키·기본 모델), 보관 되돌리기, 복사해서 새로 열기,
클래스 삭제, 클래스 템플릿 공개, 이 클래스의 문제를 다른 진행 중 클래스로
가져가기(원본 기준으로는 막지 않는다).

**삭제는 보관과 다르다 — 지운다**(#330). 그 클래스의 어느 `ClassroomSubmission`도
없을 때만 허용되고(있으면 403, `ClassOut.has_submissions`가 판정 결과를 미리
내려준다 — 화면이 문제·제출물 목록을 다시 합쳐 셈하지 않는다), 있으면 그 제출과
판정이 참여자의 기록이라 강사가 지울 수 없다. 문제·체크리스트·`ClassMember`는
`Class`에 걸린 CASCADE로 함께 지워지고, `ProblemTemplate`·`ClassTemplate`은 애초에
`Class`를 가리키지 않는 사본이라(#316/#319) 영향받지 않는다.

**제출은 공모전 쪽(`submissions.Submission`)과 자료 모델을 공유한다**(ADR-0039).
`classroom.ClassroomSubmission`이 그 강의실 자식이다 — `contests.ContestSubmission`과
달리 유니크 제약이 없어, 같은 문제에 몇 번을 내도 시도(`attempt_number`)로 쌓인다.
소스 업로드의 target_ref는 `classroom-submission:<problem_id>:<user_id>:source`
모양이다(공모전의 `submission:<contest_id>:<developer_user_id>:<slot>`과는 접두어로
갈린다, `submissions.resolvers.SubmissionTargetStateResolver`).

**제출 즉시 비동기로 채점된다**(#287, #378, #584, ADR-0046, ADR-0059) — 채점하는 길은
상주 프로세스 `manage.py grader`(`classroom.grader`, 배포의 `grader` 서비스) 하나다 — 내부 HTTP·
Celery 를 거치지 않는다. 제출이 커밋되면 그 시도에 「큐에 넣은 시각」(`scoring_queued_at`)을
찍고(`enqueue_scoring`), `classroom-submission-scoring` 스캔(60초 주기, `ClassroomScore`가 아직
없고 그 클래스에 키가 있는 시도를 찾는다)이 안전망으로 남아 그런 시도를 **큐에 넣기만** 한다.
grader 가 0.5초마다 큐에 있는 후보를 읽어 **임대**(`scoring_lease_owner`·`scoring_lease_until`,
240초)를 조건부 UPDATE 로 집고, 트랜잭션·잠금 없이 비동기 HTTP 로 벤더를 기다린 뒤(OpenAI·호환
서버 모두, 호환 서버는 `core.safe_outbound` 의 보장 그대로), 임대가 아직 내 것인지 확인하는 짧은
트랜잭션 하나로 결과를 쓴다. 같은 시도를 둘이 집어도 임대를 이긴 하나만 벤더를 부르고(ADR-0006),
임대가 만료돼 다른 grader 가 집은 뒤에 늦게 온 결과는 버려진다. 동시성은 전역 64건·클래스(채점
연결)당 8건(`CLASSROOM_GRADER_*`)이고 grader 는 하나만 띄운다. 임대는 다른 연결이 잠근 행을 기다리지 않고 건너뛰며(잠금 대기는 `CLASSROOM_GRADER_LOCK_TIMEOUT_MS` 2초에서 포기하고 결과 쓰기는 다시 한다), 벤더를 부르기 직전에 늘리고(내 임대일 때만 — 실패하면 벤더를 안 부른다) 처리 중인 시도는 다시 집지 않는다. DB 일은 스레드 하나가 연결 하나를 쥐고 하며(grader 의 DB 연결은 정확히 1개, 실시간 신호 발행은 그 스레드 밖), 소스 읽기(`CLASSROOM_GRADER_SOURCE_THREADS` 8)는 DB 를 쓰지 않는 따로 둔 풀이다. 벤더 응답 본문은 `SAFE_OUTBOUND_RESPONSE_MAX_BYTES`(2MB)까지만 읽고 연결은 `SAFE_OUTBOUND_CONNECT_TIMEOUT_SECONDS`(10초)에 포기한다. 벤더 타임아웃은 3분이다. 벤더 호출은 지표(`codemit_llm_*`, grader 는 `CLASSROOM_GRADER_METRICS_PORT` 의 자체 `/metrics`)와 호출별 로그 한 줄(`codemit.llm`)로 남는다 — 라벨에 클래스·제출 id 가 없고 로그에 프롬프트·본문·키가 없다(`docs/ops/operations.md`). 처리를
마치면 큐 시각·임대를 비워 실패한 시도는 다음 스캔 tick 에, grader 가 죽어 잃은 시도는 임대 만료
뒤에 다시 줍힌다. SIGTERM 이면 새 후보를 잡지 않고 하던 채점을 끝낸다. dev compose·CI e2e 스택에도
`grader` 가 뜬다(운영과 같은 길, 제출 뒤 0.5초 안에 줍는다) — pytest 만 상주 프로세스 없이
`CLASSROOM_GRADER_INLINE` 으로 큐에 넣는 자리에서 한 시도를 동기 채점한다. 강사 본인의 키·그
문제의 모델로 친다는 사실은 그대로다.
`classroom.ClassroomScore`·`ClassroomScoringAttempt`가
`scoring.Score`·`ScoringAttempt`와 같은 규율(ADR-0006 「시도당 하나, 재채점 없음」)을
따르는 강의실 전용 테이블이다 — `scoring`·`ledger`가 공모전 가족이라 그 모델을
가리킬 수 없다(ADR-0037/0039). 채점 실패가 5회(문제의 마감은 채점을 가르지 않아 ADR-0031의 「마감 후
6시간 유예」는 적용하지 않는다, 횟수만 본다)에 이르거나 영구 실패(예: 틀린 키의
401)면 전체 미달 판정을 자동으로 남긴다 — 사유는 「고장」처럼 읽히지 않고
`submissions.scoring_basis.PLATFORM_FAILURE_MODEL_VERSION`을 재사용해 판정
성격을 남기되, 참가자 문구는 강의실 전용(이의제기가 없으므로 그 언급을 뺀다)이다.
키 없는 클래스의 시도는 스캔 후보가 아니다 — 실패 이력을 남기지 않고 "아직
시도하지 않은" 채로 있다가 강사가 키를 넣으면 다음 tick에 채점된다.
**429 는 둘로 갈린다**(#586, ADR-0057) — 어댑터(`core.llm_scoring`)가 벤더 응답의
`error.type`·`error.code` 로 크레딧 소진(`insufficient_quota`·`credit_balance_exhausted`)과
빈도 제한을 가른다(둘 다 일시 실패의 하위 예외라 공모전 채점은 지금처럼 재시도한다).
크레딧 소진은 실패 이력을 남기지 않고 `Class.scoring_quota_exhausted_at` 을 찍는다 — 대기
사유 「키」로 멈추고, 그 클래스는 10분 동안 스캔 후보에서 빠진다. 10분이 지나면 대기 시도
하나만(조건부 UPDATE 로 차례를 잡는다) 다시 쳐 보고, 채점되면 풀린다. 소유자가 키를 다시
저장하면 그 자리에서 풀린다. 빈도 제한은 시도 60번까지 실패 한도에 세지 않는
시도(`ClassroomScoringAttempt.rate_limited`)로 남고, 그 뒤로는 보통 실패로 센다.
**호환 서버에 닿지 않으면 같은 모양으로 멈춘다**(#603) — 안전한 바깥 호출(`core.safe_outbound`)의
거부 이유 중 서버에 닿지 않은 것(DNS·연결 거부·연결 타임아웃·인증서·막힌 주소·리다이렉트)은
어댑터가 `LLMAdapterUnreachableError`(일시 실패의 하위 예외)로 올리고, 강의실 채점은 실패 이력을
남기지 않고 `Class.scoring_server_unreachable_at` 을 찍는다. 대기 사유·10분 다시 확인(두 멈춤
시각을 한 조건부 UPDATE 로 함께 민다)·다시 저장하면 풀림은 크레딧 소진과 같고, 다시 확인한
시도가 채점되면 두 시각이 함께 풀린다. **닿았는데** 읽기 타임아웃·끊긴 몸통(`OutboundReason.
RESPONSE_FAILED`)·5xx·형식이 깨진 몸통은 지금처럼 실패 시도로 센다.
**에이전트 실행기(플랫폼)에 닿지 않아도 같은 모양으로 멈춘다**(#1318) — 실행기 호출의 연결 실패·응답 시간
초과·503 이 아닌 HTTP 오류·깨진 응답(`AgentGraderError`)은 `classroom.agent_grading.AgentPlatformUnavailable` 로
올라오고, 강의실 채점은 실패 이력을 남기지 않고 `Class.scoring_platform_unavailable_at` 을 찍는다. 10분 다시 확인·
채점되면 풀림은 위 둘과 같지만 **강사의 키·연결 문제가 아니라** 대기 사유 「키」도 클래스 응답의 멈춤 표시도
켜지 않는다. 실패마다 WARNING 로그, GlitchTip 이벤트 하나(지문 `agent-grader-unavailable`·갈래, 제출 id 태그는
뺀다), 1분 집계의 결과 `grader_unreachable` 한 건(운영 경보 `ClassroomGraderUnreachable` 의 입력)을 남긴다
(`classroom.platform_failures`). **실행기가 모델 호출 프록시(`llm-proxy`)에 닿지 못한 것도 같은 길이다**(#1326) — 결과는 200 이지만
실행기가 단 표식 `proxy_unreachable` 을 보고 `AgentProxyUnreachable` → 갈래 `proxy_unreachable` 로 옮긴다(시도 기록 없음·멈춤·강사 알림 한 번·
같은 지문 앞머리·같은 경보). 실행기 바쁨(503)은 빈도 제한, 입력 거절(400·413)과 프록시에 닿은 실행기 CLI 실패(200 에 종료코드)는
보류로 그대로 간다. 완성도 검사는 이 예외를 실패한 검사로 남기고, 같은 WARNING 로그·GlitchTip 지문·집계 한 건만
남긴다(멈춤·강사 알림 없음 — 완성도에는 점수·실패 상한이 없다).
**그 밖의 까닭으로 실패 상한 점수가 찍히면 찍힐 때마다 소유자에게 알린다**(#1318) — 문제·시도·참여자 이름(「최근 제출」과
같은 `member.display_name`, 오류 수집·로그에는 싣지 않는다)과 마지막 시도 기록을 줄인 까닭 한 줄(`classroom.scoring.failure_cap_reason`, 원문 예외는 싣지 않는다).

**채점 프롬프트는 그 문제의 채점 지침을 싣는다**(#386, CONTEXT.md 「채점
지침」) — `Problem`이 지침을 두 칸(단계·직접 입력 문장)으로 가지고, 기본은
「보통」이다(기존 문제도 마이그레이션으로 「보통」이 된다). 「엄격」·「보통」·
「관대」는 저장소에 정해 둔 문장을, 「직접 입력」은 강사가 쓴 문장을 그대로
프롬프트에 싣는다 — 강사의 문장은 신뢰할 수 있는 입력(그 클래스의 강사
본인)이지만, 그래도 인용부호로 감싸 **판정 방식에 대한 지시로만** 구획한다:
모든 requirement_id 판정·한국어 근거라는 고정 지시가 그 문장으로 뒤집히지
않는다. 알 수 없는 단계, 직접 입력인데 빈 문장, 길이 상한(500자)을 넘는
문장은 문제 만들기·편집 API가 422로 거절한다. **지침을 바꿔도 이미 매긴
판정은 바뀌지 않는다**(ADR-0006) — `ClassroomScore`가 append-only라 새로
들어오는 시도부터만 새 지침을 탄다.

**채점마다 문법 검사 기본 항목도 함께 판정된다**(#408/#409, CONTEXT.md 「문법
검사」, `classroom.syntax_check`) — `Problem.syntax_check_enabled`(기본 켜짐)가
켜진 문제라면, 파이썬은 표준 파서로, JS·TS·Java·Go·C/C++·Kotlin·Ruby는
tree-sitter 문법으로 제출 아카이브의 코드 파일 전부를 실행 없이 확인한다.
파싱은 파일마다 격리된 서브프로세스에서 시간(5초)·크기(500KB) 제한을 걸고
돈다 — 깊은 중첩·거대 입력이 채점 워커를 멈추거나 죽이지 않는다. 파서가
오류를 찾았거나 판정 못한 파일이 없으면 그 자리에서 끝나 토큰·벤더 요청을
쓰지 않는다. 파서가 없는 언어나 크기·시간 제한에 걸린 파일이 남으면 그
파일들만 콕 집어 **기존 채점 요청 안에서** AI에게 묻는다(추가 벤더 호출
없음) — 채점 지침과 무관한 별도 requirement로 판정을 받는다. 판정은
`ClassroomScore.syntax_check_result`에 강사 항목(`reasoning`)과 별도로
append-only 저장되고, 통과·달성률 계산이 이 항목을 필수로 포함한다.
점수 응답(`ClassroomScoreOut`)의 `is_platform_failure` 는 채점이 끝내 실패해 플랫폼이 미달로
닫은 점수인지(`model_version == PLATFORM_FAILURE_MODEL_VERSION`)를 서버가 판정해 싣는다(#679) —
화면은 그 문자열을 다시 쓰지 않는다.
tree-sitter 문법은 `tree-sitter-language-pack`으로 쓴다. **이 패키지는 문법을 설치 때가
아니라 처음 쓸 때 인터넷에서 받으므로, 백엔드 이미지를 구울 때 `classroom/grammar_prefetch.py`
로 아홉 문법을 미리 넣는다**(`XDG_CACHE_HOME=/opt/codemit-cache`, CI 테스트 잡도 테스트 전에
`manage.py prefetch_syntax_grammars`로 같은 함수를 부른다). 이미지의 받기 층은 backend 소스
복사 **앞**에 있고 그 파일 하나만 복사하므로(Django 를 가져오지 않는다) backend 파일이 바뀌어도
CACHED 로 남고, 받기가 끊기면 언어마다 3회 다시 시도한다(#1205). 채점 중에는 문법을 내려받지 않는다 — 문법이
캐시에 없는 언어의 파일은 AI 판정으로 넘어간다. backend·celery·events가 같은 Dockerfile을
쓰므로 이미지가 함께 커졌다(문법 포함 약 692MB).

**공모전 전용이던 어댑터 셋이 공유층으로 옮겨졌다**(#287) — 강의실이 채점하려면
공모전 가족(`scoring`·`repositories`)을 부를 수 없어서다(ADR-0037). `core.
llm_scoring`(#274)에 이어 `core.repository_adapters`(GitHub 저장소 clone·공개
확인, 원래 `repositories.adapters`)와 `core.source_selection`(zip에서 채점
대상 파일을 예산 안에서 선별, 원래 `scoring.source_selection`)이 옮겨갔다.
옛 경로는 재노출 shim으로 남아 있다(`GITHUB_ADAPTER_MODE` 등 dotted path와
`docker/*.env.example`을 건드리지 않기 위해서다, #274와 같은 판단) — 공모전
채점·저장소 스캔 동작은 그대로다.

**채점에 실리는 파일은 「알려진 잡음과 「코드 아님」을 뺀 텍스트 전부」다**(2026-10-02, #986 보탬 4,
`core.source_selection.excluded_kind` 한 자리 — 공모전·강의실 선별과 강의실 문법 검사가 같이 본다). zip
안에서 벤더·빌드 디렉터리(`node_modules`·`dist` 등)·잠금 파일·압축 번들·소스맵·바이너리, 맥 zip 의
`__MACOSX/`·`.DS_Store` 에 더해 **구현을 증명하지 않는 것**을 뺀다: 문서(`docs/`, `*.md`·`*.mdx`·`*.rst`,
루트 `README.md` 는 남긴다), 스크래치·도구(`.scratch/`·`experiments/`·`.claude/`·`.github/`·`.vscode/` 등),
생성물(`.sqlx/`·`generated/`, `*.snap`·`*.svg`·`*.csv`·`*.lock`·`schema.d.ts`), 시험(`tests/`·`e2e/`·
`spec/` 등, `*.test.*`·`*.spec.*`·`test_*.py`·`*_test.go|py`), 데이터 json(`package.json`·`tsconfig.json`·
`composer.json` 만 남긴다). **yml/toml/sql/conf/Dockerfile/compose·migrations·`.txt` 는 남긴다** — 미디어
서버 설정·마이그레이션·compose 볼륨이 송출·녹화·영구 저장 요구사항의 근거이고, `.txt` 는 Packet Tracer
장비 설정이다. 남은 것은 NUL 바이트 없이 UTF-8 로 읽히면 **앱 코드부터**(`selection_tier`: 앱 코드 →
README → 그 밖(설정·마이그레이션·배포·숨은 폴더), 같은 차례 안은 경로 이름 순) 예산까지 싣는다(NUL 이
프롬프트에 실리면 채점 결과 저장이 PostgreSQL `DataError` 로 깨진다). 공모전 채점의 예산은 부를 모델의
컨텍스트에서 정하고(`core.model_context.source_budget_bytes`, 모르는 모델은 128K), **남은 것이 하나라도 그
안에 다 들어가지 않으면 벤더를 부르지 않고 보류한다** — 시도 기록이 `SourceOverBudgetHold:` 로 시작하고,
재시도도 실패 상한의 0% 확정도 없다. 지시문 몫은 어댑터가 보낼 요청(시스템 지시문·응답 스키마 포함)을 그대로
잰 값이다. **벤더에 보내기 직전 어댑터가 그 요청 자체를 다시 재고**(#989, `core.llm_scoring.ensure_request_fits` —
문자열 값의 UTF-8 바이트/3 을 토큰으로 올림, 한도는 컨텍스트 − 응답 몫 16,384) 넘으면 벤더를 부르지 않는다. 벤더가
컨텍스트 초과로 거절해도(OpenAI `context_length_exceeded`, Anthropic 「prompt is too long」) 영구 실패가 아니라 같은
「크기 초과」(`LLMAdapterInputTooLargeError`)다 — 공모전은 둘 다 `SourceOverBudgetHold:` 보류로 남긴다. **보류가 정해지면 참가자에게 한 번 알린다**(#989 A2, 알림 `scoring_held_size` — 유료는 「심사 종료 때 0점, 그 전까지 이의 가능」, 무료는 「문의처(주소)」 — 주소는 설정 `PUBLIC_SUPPORT_EMAIL`(환경 `CODEMIT_PUBLIC_SUPPORT_EMAIL`, 운영은 공개 앱과 같은 `.env.prod` 의 `SUPPORT_EMAIL` 줄을 백엔드·celery 공통 환경이 받는다, #1077)이고 비면 「문의처」만). 유료 공모전은 보류 중(Score 없음)에도 심사 종료 전까지 이의를 받는다(`GET /submissions/{id}/scoring-hold` 가 사유·`can_appeal` 을 준다, 운영자 이의 상세의 `score` 는 null). 심사 종료(`judging_ends_at`)까지 풀리지 않은 보류는 `scoring-size-hold-expiry` 스캔이 자동 0% 로 남긴다 — `model_version` 「platform-auto (채점 입력 크기 초과)」, `scoring_basis` `source_too_large`, 채점 완료 알림 없음, 완성도 건너뜀. **제출·수정 저장 때는 참고로 미리 잰다**(#989 B, `upload_source_over_budget`) — 업로드 소스만 채점과 같은 선택기·예산(`_measure_source_fit`)으로 재고, 넘치면 응답 `SubmissionOut.scoring_size_warning` 이 true 다. 막지 않고, 저장소는 재지 않으며(마감까지 바뀌고 받는 비용이 든다), 에이전트가 zip 하나를 통째로 읽는 경우와 재다가 실패한 경우는 false 다. 호환 서버의
표에 없는 모델은 한도를 몰라 재지 않는다. `manage.py release_scoring_hold <제출 id…>` 로 풀면 실린 만큼으로
채점하고 빠진 양을 경고 로그로 남긴다(ADR-0027 개정). **에이전트 채점(`CONTEST_SCORING_METHOD=agent`, #1000)은 이
선별·예산을 거치지 않는다** — 에이전트가 박제본(clone 한 커밋의 zip, 또는 zip 소스 하나)을 Read·Grep·Glob(Claude)이나
read-only 셸(Codex)로 필요한 만큼 읽는다. 실행 토큰(예산 $1) → `agent-grader` → 스트림 해석 뒤 **받아들이는 조건**을 본다:
Claude 는 init 도구에 Read·Grep·Glob 이 다 있고 인증 출처가 실행 토큰, Read ≥1·Grep/Glob ≥1, Codex 는 명령 실행 ≥1 /
종료코드 0·스키마 일치·요구사항 id 가 빠짐도 남음도 없음 / 충족마다 근거 `경로:줄`(`경로:줄-줄`, 줄 없는 `경로` 는 파일 전체 — #1699, 최대 5개)이 박제본에
실재. 어긋나면 한 번 더 돌리고, 그래도면 **보류**다 — 시도 기록이 `AgentScoringHold:` 로 시작하고 소스 보류와 같이
재시도도 0% 확정도 없으며 GlitchTip 에 한 건 간다. `release_scoring_hold` 가 같이 풀고(다음 스캔이 에이전트를 다시
부른다). **벤더가 계정 쪽으로 거절한 시도는 보류가 아니라 미룸이다**(#1052) — CLI 결과의 오류 본문이 사용 한도
(`… workspace API usage limits`)·빈도 제한(`rate_limit`·429)·크레딧(`credit balance is too low`·`insufficient_quota`)이면
(문구 목록은 `core.agent_scoring.ACCOUNT_REFUSAL_MARKERS` 한 곳) 다시 돌리지 않고, 시도 기록도 `AgentRun` 도 남기지 않아
보류·실패 횟수가 늘지 않으며 다음 스캔에 다시 집힌다. 같은 스캔에서 첫 거절 뒤 남은 제출은 벤더를 부르지 않고
`deferred` 로 넘긴다 — 스캔마다 한 건만 묻는다. 완성도 리뷰(`submission-quality-review`)도 같고, 강의실(클래스 키)은
크레딧 소진과 같은 자리(`Class.scoring_quota_exhausted_at`)로 멈춘다. 다른 오류(스키마 어긋남 같은 400)는 그대로 재실행·보류다.
**계정 거절은 경보가 난다**(#1058, `core.agent_refusal_alert`) — 세 길이 같이 거치는 `run_agent_job` 에서 GlitchTip 경고 하나를 보낸다.
지문은 `["agent-account-refusal", 벤더, 종류]` 고정(종류 = `ACCOUNT_REFUSAL_KINDS` 의 키 `usage_limit`·`rate_limit`·`credit`)이라 한 이슈로
묶이고, 태그는 `vendor`·`refusal_kind`, 같은 (벤더, 종류)는 `rate_limits` 캐시 키로 한 시간에 한 번만 보낸다. 이벤트에는 이름만 있고 키·응답
원문은 없다. 보내지 않은 거절도 「마지막 계정 거절」(시각·벤더·종류, 같은 캐시에 30일)을 갱신하고, `GET /operator/runtime-settings` 의
`last_account_refusal`(없으면 null)로 나간다. 캐시가 비면 기록 없음이고 다음 거절이 채운다. 경보 실패는 채점을 막지 않는다.
시도 원본(구조화 출력·usage·턴·도구 호출 수·근거 검사 결과·지침 sha256)은 `AgentRun` 에 남고, 받아들였어도
필수 전부 충족·전부 미충족이면 `review` 가 붙는다 — 둘 다 `GET /api/internal/agent-runs` 가 보인다(강의실 `ClassroomAgentRun` 과 한
목록, 줄마다 `source` 가 `contest`·`classroom`이고 `contest_id` 또는 `class_id`·`problem_id` 가 찬다, #1167 — 출처마다 기능 앱이
`core.agent_ports.AGENT_RUN_LISTERS` 에 목록을 올린다). Score 의
`model_version` 은 `agent:<벤더>:<모델>`, 판정 이유는 「이유 근거: 경로:줄, …」(충족만, 근거 5개, 2000자)다. 지침·스키마는
`core.agent_prompt`(공모전 3 재채점의 규칙 일곱에, 충족 전에 파일을 Read 로 열어 보고 근거는 Read 로 본 줄을 대라는
규칙 8·9 — #1717, 모든 모델). **모델이 Haiku 계열(`claude-haiku-*`)이면 엄격 규칙 10~12 가 더 붙는다**(#1048 — 실제
코드 줄을 Read 로 열고, 못 찾으면 미충족, 충족마다 빈 구현·미연결 반례를 Grep). 지침은 실행 모델이 정해진 뒤 `AgentJob.build_prompt(model)` 로 만들고, Score·리뷰의
`prompt` 와 `AgentRun.record.prompt_sha256` 에는 CLI 에 넘긴 그 지침이 남는다. 강의실의 한 번 호출 채점은
공모전처럼 그 문제의 채점 모델 컨텍스트에서 예산을 정하고(지시문 몫에 문법 검사 덧붙임 — 파서가 못 본 파일의 전문 — 이
든다), **다 들어가지 않으면 클래스의 「한 번 호출로 못 담는 제출물」(`Class.oversize_policy`, #1311)대로 간다** —
「반려」(처음 값)는 모델을 부르지 않고 시도 기록 `SourceOverBudgetRejected: source_chars=<N> limit_chars=<M>` 하나를 남긴다(점수
없음, 다시 집지 않음, 실패 상한에 세지 않음 — 응답의 `pending_reason` 은 `rejected`, 사유는 `rejection`). 「에이전트로
채점」은 그 시도만 `Class.oversize_agent_model` 로 에이전트 채점에 넘기고, 「들어가는 파일만」은 예산에 든 파일만으로 채점해
못 본 파일 수를 `ClassroomScore.unseen_files` 에 남긴다. 예산으로 고른 뒤에도 보낼 요청이 넘치면(벤더 거절 포함) 반려한다. 완성도 검사와 강의실 에이전트
채점은 지금처럼 `MAX_SOURCE_BYTES`(약 300KB)로 고른다.

**zip 에는 Git 기록이 없다 — 그것을 묻는 필수 항목에 경고가 붙는다**(#587,
`classroom.git_history_hint`). 위 제외 목록이 `.git/` 를 빼므로, 받는 형식에 소스(zip)가
있는 문제의 필수 항목이 커밋·브랜치를 물으면 zip 으로 낸 사람은 그 항목을 언제나 놓친다.
판정은 그 모듈 한 자리다: 받는 형식에 소스가 있고, **필수** 항목의 문구에 `git`·`commit…`·
`branch…`(영어는 단어 경계 — `GitHub`·`digit` 은 안 걸린다) 또는 `커밋`·`브랜치`(조사가 붙어
경계를 보지 않는다)가 있다(대소문자 무시). 선택 항목과 문제 설명은 보지 않는다 — 놓쳐도 통과에
관여하지 않거나 채점 항목이 아니다. 결과는 강사의 문제 조회(`ProblemOut`)와 참여자의 문제
화면(`ClassroomProblemMineOut`)에 `zip_git_history_warning`(`{checklist_item_ids}` 또는
`null`)으로, 연결된 앱의 문제·체크리스트 쓰기 응답에 `warning` 한 줄로 실린다. 오탐은
괜찮다 — 경고일 뿐 저장도 제출도 막지 않는다.

**UTF-8 로 읽히지 않는 파일은 버리기 전에 변환 플러그인에게 묻는다**(#496,
`core.source_converters`). 설정 `SOURCE_CONVERTERS`(dotted path 목록, 쉼표 구분)에
적힌 순서대로 「내 형식인가」를 묻고 — 판정은 이름이 아니라 내용으로 한다(단일 파일
업로드는 선별 안에서 이름이 `source` 다) — 플러그인이 낸 텍스트는
`<원본 경로>/<이름>` 으로 다른 파일과 같은 예산·라운드로빈을 받는다. 형식을 확정한
뒤 실패하면 그 파일 자리에 「(열 수 없는 ○○ 파일 — 내용을 읽지 못했다)」 한 줄이
남아 채점자가 「없다」로 오판하지 않는다. 플러그인의 예외는 그 플러그인만, 시간
상한(10초)·입력 상한(저장소 다운로드 상한 운영 설정과 같은 값, 기본 100MB — #996·#1005)은 그 파일만 건너뛰고 선별은 계속한다. 쓸 수 없는 경로는
`manage.py check` 가 거절한다(`core.E004`·`core.E005`, dev 에서도). 플러그인은
지금 Packet Tracer(`.pkt`, #497 — `core.source_converters.packet_tracer`, 해독은
Unpacket 에서 들여온 MIT 코드) 하나다. **기본값은 dev·CI 가 Packet Tracer, 배포
환경이 빈 목록이고**, 배포 compose 두 파일이 Packet Tracer 를 명시해 켠다(#498 —
이용약관 제6조 ⑤·제10조 ⑥과 짝이다, 끌 때 함께 거둔다). 목록이 비면 읽을 수 없는
파일은 예전처럼 버려진다.

**통과는 필수 항목을 전부 충족했다는 판정이다**(#288, CONTEXT.md 「통과」) — 문제마다
합격선을 따로 두지 않는다. 그래서 필수 항목이 하나도 없는 문제는 통과가 정의되지
않아 `open`으로 전이할 수 없다. 이미 열린 문제도 강사가 언제든 체크리스트를 고칠 수
있다 — 돈이 걸려 있지 않아 순서상 불공평이 성립하지 않고, 지난 점수는 남고
「통과」는 **요청마다** 지금의 체크리스트 기준으로 다시 셈된다(저장해 두지 않는다) —
지난 채점(`ClassroomScore.reasoning`)에 없는 항목(채점 뒤 새로 생긴 체크리스트
항목)은 "충족 확인 안 됨"으로 본다. 문제 하나의 통과 여부는 그 참여자의 시도
전체에 대한 OR이다 — 한 번 통과하면 나중에 미통과가 나와도 유지된다.

**Problem 상태 전이는 표 하나가 정한다**(#440, `classroom.problem_transitions`,
`contests.transitions`(#255)와 같은 모양이되 Problem에는 시간 기반 스캔 전이가
없어 그 무게를 옮기지 않는다). 간선은 셋뿐이다 — 초안→열림, 열림→숨김,
숨김→열림. 열림으로 가는 두 간선(초안→열림, 숨김→열림)은 필수 체크리스트
항목이 하나 이상이어야 하고, 표에 없는 간선(예: 열린 문제에 다시 `open`)은
400이다. **불변식도 하나 있다** — 열린·숨긴 문제는 필수 항목을 하나 이상
유지해야 한다, 그래서 마지막 필수 항목의 삭제·필수 해제는 422다(초안은
예외, 그래서 필수 항목이 하나도 없는 열린·숨긴 문제는 API로 만들 수 없다).
강사용 `ProblemOut.available_transitions`가 지금 상태에서 나갈 수 있는
전이(지금 그래프에서는 언제나 하나)와 막힌 이유("archived"|
"no_required_item")를 실어, 수정 화면은 이 값으로 버튼을 그리고 화면 안의
전이 계산을 갖지 않는다.

### 연결된 앱 — OAuth 와 MCP(#512, ADR-0052)

강사가 claude.ai 같은 외부 AI 앱에 강의실 `/mcp` 주소 하나를 넣고 강의실 로그인으로
허락하면, 그 앱이 MCP 로 강의실을 부른다. **백엔드가 MCP 서버와 OAuth 2.1 인가 서버를
함께 연다** — 바깥 주소는 강의실 도메인이고(backend 는 배포에서 호스트 포트가 없다)
강의실 앱이 넘겨준다. 메타데이터의 issuer·resource 는 강의실 공개 오리진이다
(`CODEMIT_CLASSROOM_ORIGIN`, 비어 있으면 강의실 앱이 실어 보낸 오리진).

| | |
| --- | --- |
| `GET /api/classroom/oauth/metadata/protected-resource` | 보호 자원 메타데이터(RFC 9728) — 바깥에서는 `/.well-known/oauth-protected-resource`(와 뒤에 `/mcp`를 붙인 꼴) |
| `GET /api/classroom/oauth/metadata/authorization-server` | 인가 서버 메타데이터(RFC 8414) — 바깥에서는 `/.well-known/oauth-authorization-server` |
| `POST /api/classroom/oauth/register` | 동적 클라이언트 등록(RFC 7591). 인증 없음 |
| `GET` · `POST /api/classroom/oauth/authorize` | 동의 화면이 요청을 확인받고(GET) 허락·거절을 보낸다(POST — 앱으로 돌아갈 주소를 돌려준다). 강의실 로그인(JWT) |
| `POST /api/classroom/oauth/token` | 인가 코드(+PKCE)·갱신 토큰을 토큰으로 바꾼다 |
| `POST /api/classroom/oauth/revoke` | 토큰 회수(RFC 7009) |
| `POST /api/classroom/mcp` | MCP(Streamable HTTP, 상태 없음). GET·DELETE 는 405 |
| `GET /api/classroom/connected-apps` · `DELETE …/{id}` | 「연결된 앱」 목록과 끊기. 강의실 로그인(JWT) |

**규칙**: PKCE 는 S256 만, `resource` 는 이 서버의 `/mcp` 하나만 받는다(다른 서버 몫의
토큰을 여기서 받아 갈 수 없다). 평문 http 돌아갈 주소는 같은 기계(127.0.0.1·localhost)만
등록된다. 공개 클라이언트(`none`)와 비밀을 받는 클라이언트(`client_secret_post`·
`client_secret_basic`) 둘 다 된다. 인가 응답에 `iss` 를 싣는다(RFC 9207).

**토큰**: 접근 토큰 1시간, 갱신 토큰은 쓸 때마다 새것으로 바뀌고 이미 바뀐 것을 다시 내면
거절된다(연결을 통째로 끊지는 않는다). 토큰·인가 코드(5분, 한 번)는 **해시로만** 저장된다.
**허락(`ConnectedApp`) 하나가 문이다** — 범위는 그 강사의 모든 Class 하나뿐이고, 같은 앱에
다시 허락하면 살아 있는 허락을 이어 쓴다. 끊기·90일 동안 한 번도 안 부름(스캔)·탈퇴·
휴면 신원 파기(`accounts.signals` 를 강의실이 받는다) 가운데 하나라도 일어나면 그 허락에서
나온 토큰이 그 순간부터 전부 거절된다.

**MCP**: 요청 하나가 POST 하나, 응답은 늘 JSON 하나다 — 세션·SSE 를 만들지 않는다. MCP
2026-07-28 의 요청마다 버전을 싣는 방식(`params._meta`, 헤더와 본문 대조, `server/discover`)과
그 전 판(2025-03-26 ~ 2025-11-25)의 `initialize` 방식을 함께 받는다. 토큰이 없거나 틀리면
401 과 `WWW-Authenticate: Bearer resource_metadata="…"` 로 어디서 허락받을지 알린다. Origin
헤더가 실려 오면 강의실 오리진이어야 한다. **강사당 분당 120번**(`CODEMIT_CLASSROOM_MCP_
CALLS_PER_MINUTE`)을 넘으면 429 와 JSON-RPC 오류로 몇 초 뒤에 다시 하라고 알린다(`Retry-After`).
제출 소스 열기는 그 위에 도구 자신의 상한 **분당 20번**(`CODEMIT_CLASSROOM_MCP_SOURCE_CALLS_PER_MINUTE`)을
하나 더 받는다(#518).

| 도구 | 하는 일 |
| --- | --- |
| `list_my_classes`(읽기) | 내가 강사인 클래스(소유한 것과 공동 강사인 것) — 이름·내 역할(`role`: owner·co_instructor, #566)·보관 여부·참여자 수(강사와 내보낸 사람 제외)·문제 수(열림·초안·숨김별). 강사 화면의 「내 클래스」와 같은 서비스 함수(`classroom.services.instructor_classes`)를 부른다 |
| `get_class`(읽기, `class_id`) | 클래스 상세 — 화면의 `GET …/classes/{id}` 와 같은 값에서 채점 연결의 값 조각(`openai_key_masked`·`scoring_server_url`·`scoring_auth_masked`)을 뺀다(#605). 내 역할(`role`), 채점 연결이 있는가(`has_openai_key` — 이름은 예전 그대로, 호환 서버여도 참)와 상태·종류(`scoring_connection_kind`)·호환 서버의 호스트(`scoring_server_host`)만, 사용량(어림한 몫 포함)·기본 모델·가입 코드·보관 여부, 그리고 기본 모델·추론 강도의 예상 채점 비용 한 줄(`scoring_cost_estimate`, #591 — 화면에는 없는 칸)과 제출 한 건 예상(`per_submission_estimate`, #1304 — `get_problem` 과 같은 꼴, 문제 없이 가정으로 셈) |
| `list_problems`(읽기, `class_id`) | 문제 전부(초안·열림·숨김)의 **요약**(#579) — 화면의 `GET …/problems` 한 줄에서 제목·상태·할 수 있는 전이·순서·제출 형식·달성률(통과 수·참여자 수)·채점 모델 거부·지울 수 있는가만 옮기고 체크리스트 항목 수를 더한다. 설명·체크리스트·채점 설정은 싣지 않는다 — `get_problem` 으로 읽는다(도구 설명이 그렇게 말한다) |
| `get_problem`(읽기, `class_id`·`problem_id`) | 문제 하나의 상세 — 화면의 `GET …/problems/{id}` 와 같은 값(설명 원문·체크리스트·채점 설정까지)에 이 문제가 실제로 쓸 설정의 예상 채점 비용 한 줄(`scoring_cost_estimate`, #591)과 제출 한 건 예상(`per_submission_estimate` — 예상표의 처음 값과 같은 셈: 한 번 호출·감당 글자 수·에이전트 예상은 늘 있고 실측 중앙·p90 만 표본이 모자라면 `null`, #1270·#1304)을 더한다 |
| `list_participants`(읽기, `class_id`) | 참여자 명단 — 화면의 `GET …/members` 와 같은 값(클래스에서 불릴 이름·가입 시각·내보냄·스스로 나감(`left`)·강사(소유자·공동 강사) 자리). 이메일 없음 |
| `get_roster_grid`(읽기, `class_id`) | 명단 격자 — 화면의 `GET …/roster-grid` 와 같은 값(문제별 달성률 + 참여자 × 문제 칸의 통과 이력, 공모전 문제면 「공모전에도 냈다」 표시 #550) |
| `create_problem`(쓰기) | 문제 만들기 — 설명·제출 형식·체크리스트·채점 설정을 한 번에, `open` 이면 바로 연다(#514). 결과는 문제 요약(번호·클래스·제목·상태·순서·제출 형식·채점 지침 단계·모델·추론 강도·문법 검사·체크리스트·할 수 있는 전이) — **설명·채점 지침 원문은 싣지 않는다**(#579) |
| `update_problem`(쓰기) | 문제 고치기 — 보낸 칸만 바뀐다. 결과는 `create_problem` 과 같은 요약 |
| `add_checklist_item` · `update_checklist_item` · `delete_checklist_item` · `reorder_checklist_items`(쓰기) | 체크리스트 항목 더하기·고치기·지우기·순서 바꾸기. 결과는 바뀐 항목(지우기면 지운 번호)과 그 문제의 항목 목록(`problem_id`·`checklist_items`)뿐 — 설명·채점 설정은 없다(#579). 더하기·고치기는 기계 확인 규칙 `machine_rule`(#1283)도 받고, 항목 결과에 그 값을 싣는다 |
| `open_problem` · `hide_problem` · `reopen_problem`(쓰기) | 문제 열기·숨기기·다시 열기 — 전이 표(`classroom.problem_transitions`) 그대로. 결과는 번호·제목·새 상태·할 수 있는 전이만(#579) |
| `reorder_problems`(쓰기) | 문제 순서 바꾸기 |
| `copy_problem`(쓰기) | 문제를 내 다른 클래스로 복사 — 복사본은 초안, 보관된 클래스에서 꺼내 갈 수는 있고 넣을 수는 없다. 결과는 복사본의 요약(`create_problem` 과 같은 모양) |
| `get_participant_report`(읽기, `class_id`·선택 `problem_id`) | 참여자 리포트 — 참여자(격자와 같은 범위, 강사(소유자·공동 강사) 자리·내보낸 참여자도 표시와 함께) × 문제마다 통과 이력(격자의 칸)·시도 수·마지막 제출 시각·최신 시도의 제출 번호와 판정(충족 항목 수, 항목별 근거 300자까지, 문법 검사). 문제 줄에는 체크리스트와 달성률. 숫자는 격자·문제별 제출 목록과 같은 함수에서 나온다. 공모전 문제의 칸에는 「공모전에도 냈다」(`contest_entry`: current·entered)와 지금 공모전 제출인 시도의 번호(#550) — 근거·공모전 점수·수상은 없다. 소스·이메일 없음 |
| `open_submission_source`(읽기, `submission_id`) | 제출 소스 열기 — 내 클래스의 제출 하나. 소스(zip)는 텍스트 파일 내용을 파일당 20,000바이트·전체 120,000바이트까지, 목록은 500개까지 싣고 넘으면 `truncated` 로 잘렸다고 표시한다. 바이너리와 의존성·빌드 폴더·잠금 파일(채점 선별과 같은 판정)은 경로·크기만. 저장소 제출은 낸 URL 그대로(`repository_url`)와 고정 커밋(`commit_sha` — 브랜치·커밋으로 낸 시도만, #777)과, 채점됐다면 채점 때 채점기가 본 소스(그 시도의 채점 프롬프트 「제출된 소스」 구획 — 저장소는 소스를 박제하지 않아 이것이 유일한 사본이다). 남의 제출은 「제출을 찾을 수 없습니다」 |
| `delete_problem`(쓰기·두 단계) | 문제 삭제 — 미리보기: 제목·상태·체크리스트 수·강사(소유자·공동 강사)의 시도 수(그 채점도 사라진다)·공개한 템플릿이 남는가. 참여자 시도(내보낸 사람 포함)가 있거나 보관된 클래스면 표 없이 화면 문장으로 거절(#515) |
| `delete_class`(쓰기·두 단계) | 클래스 삭제 — 소유자만(공동 강사는 화면과 같은 문장으로 거절). 미리보기: 이름·보관 여부·문제 수(상태별)와 제목·참여자 수(내보낸 사람 따로)·공개한 템플릿이 남는가. 제출이 있으면 화면 문장으로 거절 |
| `expel_member`(쓰기·두 단계) | 참여자 내보내기 — 미리보기: 클래스에서 불릴 이름·가입 시각·강사인가·시도 수. 이미 내보낸 사람이면 `nothing_to_do`. 강사(소유자·공동 강사)의 행이면 화면처럼 거절한다(403, #669) |
| `publish_problem_template` · `publish_class_template`(쓰기·두 단계) | 문제 하나·클래스 통째를 템플릿으로 공개 — 미리보기: 공개될 사본의 범위(옮겨지는 것·안 옮겨지는 것, 클래스면 초안·숨김 문제까지 전부의 제목)·공개자 이름·누가 보는가. 공개자 이름 금칙어는 미리보기에서 화면 문장으로 거절, 살아 있는 템플릿이 이미 있으면 `nothing_to_do` |
| `create_class`(쓰기) | 클래스 만들기 — 이름·강사로 불릴 이름(#516). 키 없이 시작한다 |
| `copy_class`(쓰기) | 클래스 복사해서 새로 열기 — 화면의 복사와 같다(「 사본」, 새 가입 코드, 참여자·제출·채점 연결은 따라오지 않음). 보관된 클래스도 복사한다 |
| `archive_class` · `unarchive_class`(쓰기) | 클래스 보관·보관 되돌리기 — 멱등 |
| `update_class_settings`(쓰기) | 클래스 설정 고치기 — 이름·강사로 불릴 이름·기본 채점 모델·기본 추론 강도 중 보낸 칸만. 보관된 클래스도 고친다. 강사로 불릴 이름(소유자의 이름)은 소유자만 — 공동 강사가 보내면 아무것도 바뀌지 않고 거절된다(내 강사 이름은 아래 도구로). **키 칸이 없다** |
| `rename_my_instructor_name`(쓰기, `class_id`·`display_name`) | 내 강사 이름 바꾸기(#576) — 부른 강사(소유자든 공동 강사든) **자기** 이 클래스에서 불릴 이름만. 화면의 `PATCH …/instructors/me` 와 같은 `co_instructors.rename_myself` 를 부르고, 다른 강사를 가리킬 인자가 없다. 보관된 클래스도 된다. 금칙어·빈 이름은 화면과 같은 문장으로 거절 |
| `regenerate_join_link`(쓰기) | 가입 링크 다시 발급 — 이전 코드는 곧바로 죽는다. 보관된 클래스도 된다 |
| `import_problem_template`(쓰기) | 공개된 문제 템플릿을 내 클래스의 초안 문제로 가져오기 — 보관된 클래스로는 안 된다. 결과는 `create_problem` 과 같은 요약 |
| `import_class_template`(쓰기) | 공개된 클래스 템플릿을 새 클래스로 가져오기 — 이름은 직접 정한다, 채점 연결 없이 시작한다 |

**응답은 할 일에 맞는 크기다**(#579). 원문(설명·채점 지침)은 `get_problem` 하나만 싣는다 — 상태
하나를 바꾸거나 체크리스트 한 줄을 고칠 때마다 설명 마크다운이 대화에 다시 실리지 않도록. 모든
도구의 실제 응답이 자기 `outputSchema` 를 만족하는지는 MCP 시험이 부르는 도구 호출마다 저절로
검사된다(`tests/mcp_output_schema.py`). 문제·체크리스트 쓰기의 결과에는 zip 으로 낸 사람이
언제나 놓칠 필수 항목이 있을 때만 `warning` 한 줄이 붙는다(#587, 위 「zip 에는 Git 기록이 없다」).

**채점이 확인할 수 있는 것·없는 것을 만들기 전에 알린다**(#805, `classroom.gradability_hint`).
강의실 채점은 제출 소스 텍스트를 모델에 한 번 보낼 뿐이라(도구·접속·실행 없음) 「공개 /숫자 주소가
실제로 리디렉션된다」 같은 실행·접속형 항목은 판정할 수 없다 — 지금은 「확인 불가」로 나오고(#811, 아래),
확인 불가는 충족이 아니라 필수 항목이면 통과하지 못한다. 그래서 같은 안내(소스·설정·README 의 정적 내용은 확인하고,
실행 결과·배포 접속·HTTP 응답·동시성·브라우저 동작은 못 한다, 「…하는 코드가 있다」로 바꿔 쓴다)를
서버 instructions·`create_problem`/`update_problem`/`add_checklist_item`/`update_checklist_item`
설명·항목 문장 인자의 description 에 각각 둔다(한 자리에서 본문을 두고 가리키지 않는다 — 각자 따로 읽어도
알도록). 보조 안전망으로 저장한 뒤 어구 규칙(실제로·접속·배포·브라우저에서·재시작·동시·응답 시간 따위,
정적 확인 어구 「코드가 있다」「구현되어 있다」「README 에 적혀」가 함께 있으면 면제)에 걸린 항목을 응답의
`gradability_warnings`(`{checklist_item_id, text, reason}`)와 사람이 읽을 `gradability_warning` 한 줄로
돌려준다 — 오탐은 허용하고 저장은 막지 않는다. 만들기·문제 고치기는 항목 전부를, 항목 더하기·고치기는
방금 다룬 항목만 본다.

**강의실 판정은 세 값이다 — 충족·미충족·확인 불가**(#811, ADR-0067). 강의실 채점만 어댑터를
`allow_unverifiable=True` 로 만들어(`classroom.scoring._scoring_adapter`, OpenAI·Anthropic 둘 다) 스키마가 `is_met`
대신 `verdict`(`met`·`unmet`·`unverifiable`)를 받고, 프롬프트에 판정 규칙(`gradability_hint.UNVERIFIABLE_VERDICT_RULE`
— 「확인할 수 없는 것」 목록이 위 안내와 같은 말이다: 그것을 봐야만 판정할 수 있을 때만 확인 불가, 근거에 무엇이
필요한지, 정적으로 판정할 수 있으면 미루지 말 것, **실제 동작·결과를 말하는 항목은 그 동작을 하는 코드가 있어도 확인 불가**이고
근거에 어느 파일·함수가 그 코드인지 적을 것, 코드·설정·문서의 존재를 말하면 정적 판정, 판정 예시 두 줄 — #816)이 실린다. `ClassroomScore.reasoning` 항목은 `is_met`(확인 불가면
`false`)과 `verdict` 를 함께 저장한다 — 옛 기록(`verdict` 없음)은 `classroom.verdicts.verdict_of` 한 자리에서
`is_met` 으로 유도한다. 통과·달성률·명단 격자·`met_count` 는 `is_met` 만 본다(확인 불가는 충족 아님). REST
`ClassroomChecklistVerdictOut.verdict`, MCP `get_participant_report` 의 판정 `verdict`(출력 스키마에서는 선택 필드,
`is_met` 은 그대로 필수)로 나간다. 강사가 손으로 판정을 바꾸는 길은 없다. **공모전 채점은 바꾸지 않았다** —
`core.llm_scoring.get_adapter()` 는 이 인자를 주지 않아 스키마·파서가 `is_met` 그대로다. 확인 불가 쏠림은
`manage.py measure_unverifiable_verdicts`(키는 `CODEMIT_MEASURE_OPENAI_KEY`·`CODEMIT_MEASURE_ANTHROPIC_KEY`
환경변수에서만, 어림 500원 상한)로 실제 모델에서 잰다.

강의실 화면(사람이 직접 쓸 때)도 같은 안내를 받는다(#810). 항목 입력칸 아래 한 줄은 `GRADABILITY_FORM_NOTE`
(강의실 `lib/problems/gradability.ts` 에 같은 문장이 있고 `classroom/tests/test_classroom_gradability_hint.py` 가 같음을 지킨다),
저장 뒤 경고는 REST 응답의 `gradability_warnings` — 항목 만들기·고치기(`ChecklistItemSavedOut`, 문구를 고친 때만)와
문제 만들기(`ProblemOut`)가 MCP 와 **같은 `gradability_warnings()`** 로 방금 쓴 항목만 가려 싣는다. 저장은 막지 않는다.

읽기 도구 다섯(#513)은 화면 라우트와 **같은 함수**를 부른다 — 범위는 `instructor_scope`
(`write=False`)가, 값은 `classroom.api` 의 직렬화 함수가 정하고, 화면과 같은 인코더로 내보내
시각의 모양까지 같다. 남의 클래스·문제는 화면처럼 「찾을 수 없습니다」이고, 보관된 클래스도
화면처럼 읽힌다. 화면이 4xx 로 거절할 자리(없음·잘못된 인자)는 프로토콜 오류가 아니라 도구
오류(`isError: true`, 본문은 화면과 같은 한국어 문구)로 돌려준다. 처리기는 `classroom.mcp_read_tools`
에 산다. 참여자 리포트와 제출 소스 열기(#518)는 `classroom.mcp_report_tools` 에 산다.

**쓰기 도구는 화면 라우트와 같은 함수를 부른다**(#514). 도구마다 화면과 같은 강사 범위
(`instructor_scope`, 남의 클래스는 「없다」·보관된 클래스는 잠금)를 열고, 화면 라우트가 부르는
`classroom.problem_authoring`(만들기·고치기·체크리스트·순서)·전이 표·복사 함수를 그대로 부른다.
인자도 화면의 입력 스키마로 검증한다 — 그래서 금칙어·필수 항목 하한·없는 전이가 **화면과 같은
문장으로** 거절된다 — 읽기 도구와 같은 도구 오류(`isError: true`)다. 모르는 인자 이름은 조용히
버리지 않고 거절한다. 처리기는 `classroom.mcp_problem_tools` 에 산다.

**되돌릴 수 없는 도구는 두 단계다**(#515, `destructiveHint: true`). `confirmation` 없이 부르면
실행하지 않고 미리보기와 확인 표를 돌려준다(`status: "needs_confirmation"`) — 바뀐 것이 없으니
기록도 없다. 같은 도구를 같은 인자에 `confirmation` 만 더해 다시 부르면 실행되고(`done`) 다른
쓰기처럼 기록된다. 표는 **그 연결된 앱·그 도구·표를 뺀 인자 전부(곧 그 대상)·5분**에 묶이고
한 번만 쓰인다 — 서버는 표의 SHA-256 만 둔다(`ConnectedAppConfirmation`, `core.mcp_confirmation`).
틀린 대상·다른 앱·만료·이미 쓴 표는 도구 오류로 거절되고 새 미리보기를 받으라고 말한다. 판정은
화면 라우트와 같은 함수(`api.ensure_problem_deletable`·`ensure_class_deletable`·`remove_*`·
`expel_class_member`, `template_api.publish_*_template_checked`)를 미리보기와 실행 **양쪽에서**
부른다 — 화면이 막는 일이면 표를 내주지 않고, 표를 받은 뒤 상태가 바뀌었으면(그 사이 참여자가
냈다) 실행이 같은 문장으로 거절된다(그때 표 사용도 되돌아간다). 처리기는 `classroom.mcp_destructive_tools`.

**도구가 닿는 클래스는 화면과 같은 판정으로 고른다**(#560, ADR-0055). 연결된 앱의 주인이
「강사인」 클래스(`classroom.instructors`)가 범위이고, 명단·리포트의 「강사 자리」 표시와 삭제
미리보기의 「강사 자신의 시도」도 같은 판정이다 — 공동 강사가 연결한 앱도 공동 강사인 클래스에
닿는다(#561). 소유자 전용 일 — 클래스 삭제, 설정의 소유자의 강사 이름 칸 — 은
소유자일 때만이고 아니면 화면과 같은 문장으로 거절된다. 강사마다 자기 강사 이름은 `rename_my_instructor_name`
으로 바꾼다(#576). 공동 강사 초대·내보내기·소유권 이전 도구는 없다.
공동 강사의 앱이 공동 강사인 클래스를 목록에서 보고 문제를 만들고 고치되 클래스 삭제·소유자의 강사 이름은 거절되는 것을
`classroom/tests/test_classroom_mcp_co_instructor.py` 가 본다(#566). 구조 테스트(`tests/test_classroom_instructor_scope_structure.py`)가
도구 모듈에 `Class.instructor` 직접 참조가 없고 소유자 확인이 그 두 도구에만 있음을 지킨다.

**클래스 도구도 같다**(#516). 화면 라우트와 같은 범위를 같은 `write` 값으로 연다 — 설정·복사·
보관과 되돌리기·링크 재발급은 보관된 클래스에서도 열려 있고, 문제 템플릿 가져오기는 보관된
클래스면 화면과 같은 문장으로 거절한다. 만들기·설정·보관·링크·템플릿 가져오기의 몸통은
`classroom.class_authoring` 하나를 화면 라우트(`classroom.api`·`classroom.template_api`)와 함께
부른다. 처리기는 `classroom.mcp_class_tools` 에 산다. **채점 연결(OpenAI 키·호환 서버)을
넣거나 바꾸거나 지우는 도구는 없다**(#605) — 설정 고치기에 `api_key`·`scoring_server_url` 같은 인자를
주면 「알 수 없는 인자」로 통째로 거절되고, 결과의 클래스도 값 조각 없이 「있는가」·종류·호스트만 싣는다. 클래스 삭제·템플릿 공개는 위 두 단계
도구가 맡는다.

**쓰기만 기록한다**(ADR-0052). 쓰기 도구가 성공할 때마다 `ConnectedAppWrite` 한 줄 — 강사·연결된
앱·도구 이름·대상 클래스/문제 번호·한 줄 요약(그 시점의 제목, 고친 칸)·시각 — 이 그 쓰기와 같은
트랜잭션에 남는다. 거절된 시도는 남지 않는다. 대상은 번호로 적어 문제를 지운 뒤에도 남는다.
**읽기는 기록하지 않는다**(ADR-0040) — 리포트를 받고 소스를 연 것도 마찬가지다. 「마지막으로 쓴 날」만 허락에 남는다. 이 기록을 보여 주는
화면은 아직 없다.

**MCP 쓰기·거절은 공용 키트 감사에도 남는다**(#1563, 스펙 #1553) — 앱의 MCP 서버(`core/mcp_server.py`, 강의실·공모전이 같은 클래스)는 그대로이고
`kit_audit` 에 기록만 잇는다. 쓰기 성공은 변경 기록 `mcp.tool.write`(`via=mcp`, 행위자는 허락의 주인, `meta.app` 은 `classroom`·`contests`,
`meta.destructive`)로 `ConnectedAppWrite` 와 **같은 트랜잭션**에 쓴다 — 감사가 실패하면 쓰기도 되돌아가고 응답은 성공이 아니다. 쓰기 도구의 거절
(확인 표 오류·화면과 같은 규칙의 거절)은 보안 기록 `mcp.tool.refused`(사유는 `tool_input`·`http_<상태>`뿐)로 별도 연결에 남고 저장소 장애가 도구
결과를 바꾸지 않는다. 읽기·미리보기는 남기지 않는다. 도구 인자 원문·예외 메시지는 감사에 싣지 않는다. 모든 MCP 쓰기가 한 사슬을 지난다.

### 공모전 MCP — 무료 공모전 만들기·관리(#870, ADR-0070)

위 연결된 앱과 **같은 엔진**(`core.oauth`·`core.mcp_server`, ADR-0069)에 자원 하나를 더 얹었다 —
범위 `contests`, 공개 앱의 `/mcp`. 엔드포인트는 강의실 것과 같은 모양으로 `/api/contests/` 아래에
있고, 공개 앱이 바깥 주소(`/mcp`·`/.well-known/oauth-authorization-server`·
`/.well-known/oauth-protected-resource[/mcp]`·`/oauth/{register,token,revoke}`)를 그대로 넘긴다.
메타데이터의 오리진은 `CODEMIT_WEB_ORIGIN`(비면 공개 앱이 실어 보낸 `X-Codemit-Public-Origin`).

| 엔드포인트 | 하는 일 |
| --- | --- |
| `GET`·`POST /api/contests/oauth/authorize` | 동의 화면의 확인과 허락·거절. 공개 앱 로그인(JWT). **개최 권한이 없으면 403** |
| `GET /api/contests/connected-apps` · `DELETE …/{id}` | 공모전 범위의 연결 목록과 끊기(「내 정보」). 공개 앱 로그인(JWT) |
| `POST /api/contests/mcp` | MCP(상태 없음). 분당 120번(`CODEMIT_CONTESTS_MCP_CALLS_PER_MINUTE`) |

**입장**: 개최 권한(`HostingPermission.is_granted`)을 동의 단계와 **MCP 호출마다** 다시 본다 —
꺼지면 모든 메서드가 403 이다. 운영자(`is_staff`)도 같은 검사를 받는다. 강의실 범위의 토큰은
여기서, 공모전 범위의 토큰은 강의실 `/mcp` 에서 401 이다.

**범위**: 개최자는 자기 sponsor 의 무료 공모전만, 운영자는 모든 무료 공모전. 남의 것·유료·없는
것은 같은 404 문구다. 만들기는 늘 부른 사람 명의다. `prize`·`is_free` 인자는 이름만으로 거절한다.
웹과 MCP 는 같은 서비스 함수를 부른다(`contests.api.create_free_contest_draft`·
`publish_free_contest_draft`·`apply_contest_update`·`add/update/delete_contest_requirement`,
`awards.api.award_contest_submission`) — 규칙(마감 뒤 409, 공개 조건 등)이 하나다.

**도구 15개**(`contests.mcp`): 읽기 `list_free_contests`(상태·보관 필터)·`get_free_contest`·
`list_contest_options`·`list_submissions`·`get_submission`, 쓰기 `create_free_contest`·
`update_free_contest`·`add_requirement`·`update_requirement`·`delete_requirement`·
`publish_free_contest`, 두 단계 `close_free_contest_now`·`award_submission`·`archive_free_contest`·
`unarchive_free_contest`. 사용 안내는 서버 `instructions` 에 있다. 제출물은 표시 이름·낸 시각·수상
여부만 돌려준다. 쓰기는 `ContestConnectedAppWrite` 에 한 줄씩 남는다.

**지금 마감**은 마감 시각을 지금으로 당기고 마감 스캔과 같은 간선(`contest-close`)·같은 심사 종료
시각으로 넘긴다. 마감 스캔도 알림을 보내지 않으므로 빠지는 알림은 없다.

**보관**(`Contest.archived_at`, `contests.archiving`): 초안·끝난 공모전·제출 0건인 공개 공모전만.
보관하면 공개 목록(`GET /api/contests`)·상세(소유자 말고는 404)·검색·홈 큐레이션·강의실 들여오기
목록에서 빠진다. 상태는 바뀌지 않는다. 「내 공모전」과 운영자 무료 목록은 그대로 보인다.
보관·해제할 때마다 `ContestArchiveEvent` 한 행이 남는다 — 누가(`actor`, 계정)·언제(`occurred_at`)·어느
길(`via`, MCP 도구 이름)로. `ContestChange` 에 넣지 않은 까닭은 그쪽이 초안을 남기지 않고 행위자 칸이 없어서다.
`GET /contests/mine`·`GET /operator/contests/free|paid` 는 행마다 `archived_at`(보관 중일 때만 값)을 싣는다.
시험은 `tests/integration/test_contest_mcp.py`.

### 스토리지와 알림

| | |
| --- | --- |
| `POST /api/storage/uploads` · `downloads` | presigned URL 발급 |
| `GET /api/notifications/me` · `unread-count` · `POST mark-read` · `POST {id}/mark-read` · `POST mark-read-many` | 내 알림 |

**버킷이 둘이다**(ADR-0032) — 제출물이 사는 비공개 버킷과 공모전 이미지만 사는 익명 읽기
버킷. 서버가 아니라 **버킷을 가른다**: 공개 읽기 정책이 버킷 단위라 이미지 쪽 설정을
잘못해도 소스에 닿지 못한다.

**소스는 선정 전까지 발주자에게 보이지 않는다**(ADR-0014). 운영자는 이의 심판을 위해 볼 수
있지만 **모든 열람이 기록된다**(ADR-0022).

**다운로드 서명 수명은 종류마다 다르다**(#265, ADR-0036) — 대부분은 300초(클릭해서
내려받는 파일에 맞춘 값)지만, 시연 영상은 화면 안에서 재생해야 해서 24시간이다. 마감 후
심사 비교·공개 프로필이 그 URL을 자료 목록에 이미 실어 보낸다 — 화면이 별도로 발급받지
않는다.

### 건의·버그 제보(#1237 스펙)

운영자가 계정별로 켠 사용자만 제보한다. 공개 앱·강의실 앱 둘 다 BFF(`/api/backend/feedback/…`)로 부른다.

| | |
| --- | --- |
| `GET /api/feedback/permission` | 내 제보 권한 — 권한이 없어도 200(`granted=false`) |
| `POST /api/feedback/screenshot-upload-url` | 스크린샷 presigned 업로드(PRIVATE 버킷, png/jpeg/webp, 5MB) |
| `POST /api/feedback/reports` | 제보 만들기 — 갈래(`suggestion`·`bug`), 내용(4,000자), 앱(`contest`·`classroom`), 화면 주소, User-Agent, 화면 크기, 스크린샷 키(없어도 됨) |
| `GET /api/feedback/reports` · `{id}` · `{id}/screenshot` | 내 제보 목록·상세(처리 글·상태 이력)·스크린샷 짧은 발급 |
| `GET /api/operator/feedback-permissions` · `search` · `changes` · `POST {user_id}` | 운영자 — 켠 계정·찾기·변경 이력·켜기/끄기(최고 운영자, 사유 필수) |
| `GET /api/operator/feedback-reports`(`status`·`app`·`kind` 거르기) · `{id}` · `POST {id}/status` | 운영자 — 제보 목록·상세(스크린샷 짧은 발급 포함)·상태와 처리 글 바꾸기 |

**권한이 없으면 제보 표면 전부가 403** 이다(`permission` 만 예외). 남의 제보·스크린샷은 404.
**하루 상한**: 계정당 최근 24시간에 20건, 넘으면 429. **스크린샷**: 올린 사람 접두어(`feedback-screenshot:<user_id>/`)
가 아닌 키, 아직 올라오지 않은 키, 앞 바이트가 png/jpeg/webp 가 아닌 것, 5MB 를 넘는 것, 이미 다른 제보에 붙은 키는
만들기에서 422. 열람 주소는 제보자 본인과 운영자에게만, 열 때마다 짧게 발급한다(목록엔 `has_screenshot` 만).
상태는 접수(`received`) → 작업 중(`in_progress`) → 배포됨(`deployed`) | 반려(`declined`).
상태가 바뀔 때마다 이력(누가·언제·전·후·처리 글)이 한 줄 남고 제보자에게 앱 안 알림이 한 건 간다(같은 상태로는
409). 배포됨·반려로 들어가면 종결 시각을 찍는다. 운영자 화면과 관리 명령(`manage.py feedback_report status`, 누가 =
「대장(명령)」)이 같은 서비스 함수를 부른다. 관리 명령은 그 밖에 `show`(읽기, 스크린샷은 있는지만)·`summary`·`list`·`take`(아직
전달 안 된 것을 집어 번호·갈래·앱·받은 시각만 JSON 으로, 집은 뒤 15분 안에 전달 표시가 없으면 다시 나온다)·
`untake`·`mark-forwarded`, 그리고 `screenshot`(그림 바이트를 표준출력으로 — 서명 주소를 만들지 않는다, 제보 없음 4 ·
스크린샷 없음 5 · 저장소에 그림 없음 6, #1347)을 둔다 — 대장 전달 길(`scripts/feedback.sh`, `docs/ops/feedback-relay.md`, #1240)이 쓴다.

## 스스로 도는 일 — 스캔 35개

**시간은 시임이 아니라 주입 가능한 의존성이다**(ADR-0003). 시각이 지났다고 상태가 저절로
바뀌지 않는다 — 스캔이 조건부 UPDATE 로 옮긴다. 등록부가 곧 beat 스케줄이고(beat 는 따로 뜨지 않고 celery-worker 안에서 `-B` 로 돈다, #859), 대부분 60초
주기다 — 예외는 조회수 옮기기(10분)·검색 전체 재색인(하루 주기)·연결된 앱 정리 둘과 제보 스크린샷 보관 기한(1시간)이다(아래).

| 무엇을 | 스캔 |
| --- | --- |
| 상태 전이 | `contest-close` · `contest-judging-end` |
| 채점 | `submission-scoring` · `score-correction`(#1180 — 운영자가 건 진행 중 정정을 처음 커밋으로 다시 채점) · `scoring-size-hold-expiry`(#989 — 심사 종료까지 풀리지 않은 「크기 초과」 보류를 자동 0%) · `repository-visibility` · `classroom-submission-scoring`(#287) · `classroom-scoring-key-missing-alerts`(#1389 — 채점 연결이 없고 참여자 대기 시도가 있으며 열린 기록이 없는 보관 안 된 클래스마다 「연결 없음」 알림을 한 번. 제출 콜백이 실패했거나 배포 전부터 멈춘 클래스, 소유권 이전 뒤 남은 대기 시도를 맡는다) · `submission-quality-review`(#884 — Score 가 생긴 공모전 제출에 완성도를 한 번 매긴다. 점수 정정이 끝나면 그 정정 판으로 한 번 더 매긴다(#1181 — 기록은 판마다 하나, 실패 상한도 판마다; 개최자 「완성도 순위」는 순위에 드는 판 중 가장 나중 것을 읽고, 배분 끝남 뒤의 정정 판은 순위에 들지 않는다; 내 점수는 가장 나중 판). 「입력 없음」·「채점 실패」·「크기 초과」 자동 0% 는 건너뛰고, 실패는 이력을 남겨 5번 또는 영구 실패에서 멈춘다. 무료·유료 모두라 제품 스위치와 무관하다. `CONTEST_SCORING_METHOD=agent` 면 Score 프롬프트 대신 박제본을 채점과 같은 격리·프록시의 에이전트로 읽고(#1001) 항목마다 근거 `경로:줄` 을 근거 문장 끝에 붙인다 — model_version `agent:벤더:모델`, 두 번 다 받아들이는 조건을 어기면 보류(실패 이력 「보류(…)」 — 실패 한 번으로 세어 5회 상한 안에서 다시 집는다, #1699), 실행기가 바쁘거나 예산이 찼거나 벤더가 계정 쪽(사용 한도·빈도 제한·크레딧)으로 거절했으면 실패로 세지 않고 다음 스캔에 다시 집는다 — 계정 거절은 그 스캔의 남은 제출을 부르지 않는다(#1052). 채점 스캔처럼 celery 워커 안에서 돈다(#1686 — 실행기는 `agent-call` 망에서만 닿는다). 에이전트 시도 하나는 CLI 300초·HTTP 360초, 재시도까지 720초라 두 스캔의 워커 한도는 840초다.) |
| 이미지 | `contest-image-optimization` |
| 조회수 | `contest-view-flush`(10분 주기, #446) — 바뀐 공모전만 Redis 에서 `Contest.view_count`(DB) 로 옮긴다 |
| 환불 | `payment-refund-request` · `payment-refund-reconcile` |
| 배분·지급 | `distribution-create` · `distribution-share-payout` · `handover-release` · `payout-awaits-you` · `seller-registration-recovery` |
| 알림 | `notification-dispatch-deferred` · `notification-reclaim-stuck` · `deadline-reminder` · `judging-end-reminder` · `distribution-final-warning` · `award-result-notice-recovery` · `distribution-result-notice-recovery` · `notification-dispatch-alert`(#1123 — 5분 주기, 아래 「운영 경보」와 같은 디스코드 길로 발송 실패·수신자 0 을 올린다, `notifications.dispatch_alert`) |
| 개인정보 | `identity-dormancy-purge` · `retained-identity-purge` |
| 연결된 앱 | `classroom-connected-app-expiry`(#512 — 90일 동안 한 번도 부르지 않은 허락을 끊는다, 1시간 주기) · `classroom-oauth-client-cleanup`(아무도 허락하지 않은 채 하루가 지난 동적 등록을 지운다, 1시간 주기) |
| 자료 | `demo-video-retention-purge` · `feedback-screenshot-retention`(#1239 — 제보 스크린샷을 종결 30일 뒤 또는 받은 지 180일 뒤 지우고 키를 비운다, 글은 남긴다, 1시간 주기) |
| 검색 | `contest-search-reindex`(#450 — 하루 주기, 다른 스캔과 다르다. 저장·변경 시점의 단건 색인은 스캔이 아니라 Celery 태스크 `contests.index_contest`가 맡는다, 아래 「바깥 세계」) |
| 관측 | `db-connection-usage`(#455 — DB 연결 사용률이 임계(기본 80%)를 넘으면 오류 수집기로 보낸다. 넘은 상태가 이어지는 동안은 간격(기본 15분)에 한 번만 보낸다 — 둘 다 환경변수로 조절한다, `core.db_connection_scan`) |
| 데모 | `scheduled-state-demo` |

**`repository-visibility` 는 GitHub 시간당 한도(인증 토큰 5,000회)를 아낀다(#490).** 채점 안 된
공모전 저장소 자산의 공개 여부를 다시 보는 주기는 값에 따라 다르다 — 아직 모르는 것(null)·
비공개로 확인된 것·마감까지 12시간이 안 남은 것은 **1시간**(`_STALE_AFTER`), 공개로 확인된
것은 **12시간**(`_STALE_AFTER_PUBLIC`, `repositories/services.py`)이다. 다시 볼 때는 지난
응답의 ETag(`SubmissionAsset.is_public_etag`)를 `If-None-Match` 로 보내고, 304 면 `is_public`
은 그대로 두고 확인 시각만 올린다 — GitHub 은 인증한 조건부 요청의 304 를 한도에 세지 않는다.
채점 시점의 재확인(#219)과 강의실 채점의 `check_public` 은 조건 없이 간다.

**GitHub 일시 실패(404 가 아닌 `GitHubAdapterError` — 5xx·순단·rate limit)는 경고로만 남는다(#1662).** 행은
다음 스캔이 다시 본다. 같은 행이 첫 실패로부터 30분(`_TRANSIENT_ESCALATE_AFTER_SECONDS`) 지나도 낫지
않으면 그때부터 예외가 실행기로 올라가 오류로 남는다. 첫 실패 시각은 `rate_limits` 캐시에 둔다. 404 와
다른 예외, 다른 스캔의 동작은 그대로다.

**같은 스캔이 브랜치·커밋으로 낸 저장소의 ref 도 본다(#777, ADR-0065).** 저장소 제출은 세 모양 —
저장소 · `…/tree/<브랜치>`(뒤 전체가 브랜치 이름, 슬래시 포함) · `…/commit/<sha>`(7~40자) — 을
받고, `SubmissionAsset.value` 는 저장소 URL 그대로, 브랜치 이름과 고정 커밋은 `repository_ref`·
`repository_commit_sha` 에 따로 든다. 공개로 확인된 자산에 ref 가 있으면 스캔이 `/commits/{ref}`
로 풀어 **처음 찾은 순간 그 SHA 를 박고**(`submissions.repository_pins`), 그 뒤 채점·재채점은 박힌
SHA 만 clone 한다(push 해도 안 바뀐다). 짧은 커밋 SHA 도 같은 길로 40자가 된다. 저장소 URL 제출은
고정하지 않는다(기본 브랜치 최신, 그대로). 못 찾으면(404·422) `repository_ref_found=False` — 제출
화면 배지가 「브랜치를 찾을 수 없음 — 채점에 반영되지 않습니다」를 말하고, 마감에도 없으면 비공개와
같은 0% 판정에 「낸 브랜치·커밋을 찾을 수 없었다」가 적힌다. 기본 브랜치로 대신 채점하지 않는다.
강의실에는 이 스캔이 없어 **첫 채점**이 박는다. 304 로 저장소가 그대로였고 지난번에 찾았으면 ref 를
다시 묻지 않는다.

**스캔이 아닌 정해진 시각의 작업 하나는 모델 단가 표 대조다(#798) — 매일 04:10(서울).** beat 가 `classroom.check_price_drift`
를 부르고, 워커가 LiteLLM 단가 파일 한 주소를 받아 `scoring_cost.PRICES` 와 견준다(표에 없는 쓰인 모델·1% 초과·
받기 실패·형식 바뀜일 때만 GlitchTip 경고, 표는 고치지 않는다 — `docs/ops/operations.md`). 내부 HTTP 를 거치지 않는다.

**운영 지표 1분 집계도 beat 가 돌린다(#827).** 매분 `ops_metrics.flush_minutes` 가 닫힌 분의 Redis 해시를
`LlmMinute`·`LlmQueueMinute` 행으로 옮기고, 매일 03:40(서울) `ops_metrics.purge_old_minutes` 가 90일보다
오래된 행을 지운다. 둘 다 내부 HTTP 를 거치지 않는다(`docs/ops/operations.md` 「감시」). 읽는 쪽은
`GET /api/operator/ops-metrics?range=1h|24h|7d`(운영자 전원)다 — LLM 채점의 결과별 호출 수·지연 p50/p95·토큰·
큐 대기 p95·동시 채점 최댓값을 합계와 시간대 버킷(1분·15분·1시간, 빈 칸은 0)으로 낸다. 같은 응답의 `requests` 영역(#828)은
백엔드 요청의 초당 요청·상태코드별 수·5xx 비율·지연 p50/p95 를 합계와 버킷으로, 경로별 상위 10(메서드 · URL 패턴,
수와 p95)을 합계로 낸다 — 미들웨어가 프로세스 안에 모아 5초마다 Redis 로 보낸 것을 같은 flush 가 `RequestMinute` 로 옮긴다.
**운영 경보도 beat 가 돌린다(#830).** 매분 `ops_metrics.check_alerts` 가 LLM 채점 여섯 규칙(타임아웃 비율·쿼터·
속도 제한·인증 거부·강의실 큐 대기 p95·grader 생존 신호)을 DB 집계 행 + 아직 옮기지 않은 Redis 분으로 검사해
`AlertState` 에 기록하고, 울리기 시작할 때와 해소될 때 한 번씩 디스코드 웹훅(`OPS_ALERT_DISCORD_WEBHOOK_URL`,
비면 보내지 않는다)으로 보낸다. 둘째 알림 목적지(`OPS_ALERT_NOTICE_WEBHOOK_URL`, 선택)에도 같은 본문을 알림마다 한 번 나란히 보낸다(#1364). 같은 응답의 `alerts` 가 지금 울리는 목록(규칙·시작·값·기준)이다
(`docs/ops/operations.md` 「운영 경보」).
**발송 실패도 같은 길로 올린다(#1123).** 스캔 `notification-dispatch-alert`(5분)가 최근 60분의 `NotificationDispatch` 를 보고 실패 이력이 5건 이상이거나, 한 알림 유형이 3건 이상인데 성공 이력이 하나도 없으면(닿은 수신자 0) 울린다 — 글에는 건수·채널·알림 유형만 있다. 문턱은 `NOTIFICATION_ALERT_WINDOW_MINUTES`·`_FAILURE_THRESHOLD`·`_ZERO_REACH_MIN` 이다.
같은 검사가 **느린 경로**(#971)도 본다 — 경로(메서드 + URL 패턴)마다 최근 30분 중앙값을 그 경로의 앞 14일 중앙값과
견줘(3건 이상 · 1초 이상 · 5배 이상) 울리기 시작할 때 GlitchTip `warning` 경고 하나를 올린다(디스코드가 아니다). 매일
00:10(서울) `ops_metrics.check_slow_routes_daily` 가 어제 하루를 같은 기준(1건 이상)으로 본다(`docs/ops/operations.md`
「운영 경보」).

**운영 스위치 경보(#1221).** 매일 10:00(서울) `ops_metrics.check_switch_alert_daily` 가 `switch` 설정 중 기본값과 다르거나 on → off 로 끝난 것이 마지막 변경 뒤 `SWITCH_ALERT_AFTER_DAYS`(기본 2)일 지났고 「이대로 둔다」(`POST /api/operator/runtime-settings/{key}/confirm`, 변경 이력 `ack`)로 확인되지 않았으면 같은 디스코드 길로 하루 한 번 알린다(`docs/ops/operations.md` 「운영 경보」).

`POST /api/internal/tick` 이 등록 순서로 전부 한 바퀴 돌고, `POST /api/internal/scans/{name}`
이 하나만 돌린다. **tick 은 시간을 앞당기지 않는다** — 「이미 밀린 일을 beat 를 기다리지
않고 즉시 처리한다」이다.

**유료 공모전 스위치가 꺼지면 환불·배분·지급 일곱 개(`payment-refund-request`·
`payment-refund-reconcile`·`distribution-create`·`distribution-share-payout`·
`handover-release`·`payout-awaits-you`·`seller-registration-recovery` — 상금이
있는 유료 공모전 전용이다)가 등록부에서 사라진 것처럼 군다** — tick·beat 스케줄·
`/scans/{name}` 직접 호출 어디에도 안 나온다. 채점·이미지·저장소 가시성·개인정보·
알림·**Contest 상태 전이**(`contest-close`·`contest-judging-end` — 무료 공모전도
거친다)는 공모전 스위치만 보고 그대로 돈다(`core.contest_switch` 모듈 docstring).

**채점은 반드시 끝난다**(ADR-0031). 실패가 5회에 이르고 **동시에** 마감 후 6시간이 지나면
0% 로 확정한다. 영구 실패는 유예를 기다리지 않고 즉시 끝난다. 벤더 시간 초과·판정 누락은
그 5회에 세지 않는다 — 그것까지 합쳐야 5회면 마감 후 24시간이 지나야 끝난다(#986). 공모전
채점은 celery 워커 안에서 돈다(#986 보탬 4, `ScanSpec.worker_time_limit_seconds`) — 벤더 한도 180초,
행 시작 예산 60초, 실행 상한 300초(잠금 `core.scan_lock` 으로 한 번에 한 실행 — 60초 임대를 실행이 사는 동안 늘린다, 워커가 죽으면 60초 안에 풀린다, #1699), 주기 60초.
OpenAI 판정 응답 스키마는 요청에 실은 requirement_id 를 키로 한 객체라(선택 요구사항 포함, 전부 required)
구조화 출력이 판정을 빠뜨리지 못한다(#986, 공모전·강의실 공통). 키는 요청에 실은 id 로만
정수로 되돌린다 — 강의실 문법 검사 AI 대체 항목(id -1)도 그대로 돌아오고, 모르는 키는 거절한다(#1059).
Claude 는 항목마다 `requirement_id` 를 단 배열을 받는다 — 키 객체는 키 24개부터 Anthropic 의 문법 컴파일 한도를
넘어 400 이 난다(#1273, ADR-0066 개정). 빠뜨림은 파서가 잡아 채점을 실패로 남기고, 요청에 없던 id 는 버린다.
id 키 객체(전부 required·`additionalProperties: false`)는 OpenAI 판정(`core.llm_scoring`)에만 쓴다 — Claude
판정(`core.llm_scoring_anthropic`)과 실행기 판정(`core.agent_prompt`)·완성도 판정(`core.quality_review`·`core.quality_review_agent`)은 배열이다.

**자동 0% 는 자기 사유를 밝힌다.** 두 종류이고 책임 주체가 반대다 — 참가자가 저장소를 닫아
채점 입력이 없었던 경우(ADR-0030)와 플랫폼이 채점하지 못한 경우(ADR-0031). 뒤엣것은 이의를
낼 사유다. 참가자에게는 내부 참조 없는 문장으로, 운영자 심판에는 원문 그대로 나간다.

**Score 는 불변이다**(ADR-0006). 원래 행은 고치지 않고, 플랫폼 오류로 틀린 점수는 **정정 기록**
(`ScoreCorrection`, #1179·스펙 #1178)을 덧대 바로잡는다 — 진행 중·끝·실패, 사유·운영자·판정 필드(Score 와
같은 모양), 끝·실패가 된 행은 다시 저장도 삭제도 못 한다. 「현재 점수」는 끝난 정정 중 가장 나중 것, 없으면
원래 Score 이고 `scoring.current` 하나로만 읽는다(공모전·이의 앱은 `contests.ports.CURRENT_SCORE`) — 배분
컷라인·내 점수·이의 상세·이의 소스 펼침·완성도 대상 거르기가 그것을 쓴다. 「채점이 한 번 돌았나」(채점 대기·
보류·이의 신청 가능)는 원래 Score 유무 그대로다. `tests/test_current_score_reads.py` 가 그 밖의 직접 읽기를
막는다.

**정정을 거는 길**(#1180, `distributions/correction_api.py`, 운영자 세션 — 등급 구분 없이 운영자 전원):
`POST /api/operator/contests/{id}/score-corrections` 가 `{reason, submission_ids?}` 를 받아(사유가 비면 422, 비운
`submission_ids` 는 그 공모전에서 채점된 제출 전부, 다른 공모전의 제출이 섞이면 422) 제출마다 「진행 중」 정정 행을
만들고 201 로 돌려준다 — Score 가 없거나 이미 진행 중 정정이 있는 제출은 `skipped` 에 까닭(`not_scored`·`in_progress`)과
함께 남는다(진행 중은 Score 당 하나, DB 제약). `GET` 같은 주소는 그 공모전의 정정 전부를 최근 것부터 주고, 정정 대상으로 고를 채점된 제출 목록(`submissions` — 참가자·처음 채점 점수·모델 판)도 싣는다(#1183). 둘 다
`prize_settled`(`distributions.services.is_prize_settled` — Distribution 이 있거나 AWARDED 면 참, 무료는 늘 거짓)와
정정마다 정정 전 점수·정정 점수·`error`·그 제출에 발급돼 취소되지 않은 상장 수(`certificates_issued`, 정정은 상장을
취소하지 않는다)를 싣는다. 채점은 `score-correction` 스캔(워커 안, 한도·스위치는 `submission-scoring` 과 같다)이 진행
중 정정을 집어 처음 채점과 같은 판정(에이전트·한 번 호출)으로 채운다. 입력만 다르다 — 저장소는 처음 채점이 받은
커밋(`scored_assets.commit_sha` → 그때의 RepositorySnapshot → 고정 커밋)으로 받아 마감 뒤 push 가 섞이지 않고, 처음
커밋을 모르는 저장소는 싣지 않는다. 소스 자료는 참가자가 올린 것만 싣는다(처음 채점이 만든 박제본은 빼고 다시 만들지도
않는다). 보류·오류는 정정을 「실패」로 넘기고 `error` 에 까닭을 남긴다(처음 채점의 시도 기록·실패 상한에는 닿지 않고,
다시 걸 수 있다). 벤더 계정 거절만 진행 중으로 두고 다음 실행에 미룬다. **진행 중 정정이 있는 공모전은 배분 스캔이
건너뛴다**(대기 이의와 같은 틀). 배분이 끝난 공모전의 정정은 기록만 남는다 — 이미 만든 Distribution·몫·컷라인은 다시
계산하지 않는다.
**정정이 끝나면 알린다**(#1182) — `scoring.corrections` 의 정정 완료 훅(`CORRECTION_DONE_HOOKS`, 커밋 뒤 한 번씩, 한 줄의
실패가 다른 줄을 막지 않는다)에 `distributions/correction_notices.py` 가 건다. 참가자에게 `score_corrected`(「플랫폼 오류로
다시 채점했다」, 원래·새 점수), 그 제출에 취소되지 않은 상장이 있으면 개최자에게 `certificate_score_corrected` 한 번(상장은
자동으로 취소하지 않는다). 둘 다 거래성이다. 실패한 정정은 알리지 않는다. 채점 완료 알림의 「이의제기 기간」 문구는 유료
공모전에만 붙는다(무료는 이의가 없다).

**시연 영상은 보존 기간 뒤 파일만 파기된다**(ADR-0035). `demo-video-retention-purge`가
이의 창의 끝(`judging_ends_at`) + `demo_video_retention_grace_days`가 지난 시연
영상을 집어 **스토리지 오브젝트만**
지운다. 자료 행·라벨·그것을 가리키던 근거는 그대로 남는다 — Score는 불변인데(ADR-0006)
판정의 근거만 없어지는 사고를 피한다. 소스는 이 스캔의 대상이 아니다. 파일이 사라진
자료의 다운로드는 오류가 아니라 "보존 기간이 지났다"를 정상 응답으로 답한다.

## Contest 의 상태

| 상태 | 무엇인가 | 어떻게 들어오는가 |
| --- | --- | --- |
| `draft` | 초안 | 개최 |
| `published` | 공개 | 결제 확인(유료) 또는 개최 권한(무료, #415) |
| `closed` | 마감 | 스캔(마감 시각 경과) — 이때 심사 종료 시각도 함께 찍힌다 |
| `awarded` | 선정 완료 | 발주자의 선정 |
| `judging_ended` | 심사기간 종료 | 스캔(아무도 선정하지 않은 채 심사 종료) |

**전이 그래프는 `contests/transitions.py` 한 곳에 선언되어 있다**(#255) — 위 표의
「어떻게 들어오는가」열이 서술하는 다섯 간선이 그 선언의 `CONTEST_TRANSITIONS`다
(`draft -> published`가 결제(`publish-on-payment`)와 개최 권한(`publish-free`,
#415) 둘로 갈린다). 그 밖에서 `Contest.status`를 바꾸는 코드는 태어날 수
없다(#256, AST 정적 스캔). 아래 다이어그램은 그 선언에서 **자동으로 낸다** —
손으로 그리지 않는다:

```mermaid
stateDiagram-v2
    published --> closed : contest-close
    closed --> judging_ended : contest-judging-end
    draft --> published : publish-on-payment
    draft --> published : publish-free
    closed --> awarded : award
    note right of closed : judging-extension (제자리 갱신, 상태 불변)
```

**심사 연장(`judging-extension`)은 화살표가 아니다** — CLOSED에서 CLOSED로 돌아오는
제자리 갱신(상태는 그대로, `judging_ends_at`만 늘어난다)이라 전이 그래프의 간선이
아니라 note로만 그린다(#255가 그 둘을 타입으로 가른다).

**다시 만드는 법**(선언이 바뀌면 이 블록을 통째로 바꿔 넣는다):

```bash
cd backend && uv run python manage.py print_contest_transition_diagram
```

CI의 `pytest` 잡이 매번 같은 텍스트를 재생성해 이 블록과 글자 그대로 비교한다
(`contests/tests/test_contest_transition_graph.py`) — 선언과 이 문서가 갈리면 그 자리에서
빨개진다.

**그래프 자체의 모순도 테스트가 잡는다**(`contests/tests/test_contest_transition_graph.py`,
#257): 어느 간선으로도, 생성으로도 닿지 않는 상태(도달 불가능), 시각이 지나면
일어나야 하는데 스캔 등록부에 없는 전이, 끝 상태가 아닌데 나가는 간선이 없는
상태(갇힌 상태) 셋이다. 끝 상태(`AWARDED`·`JUDGING_ENDED`·`ASSIGNMENT_CLOSED`)는
`contests/transitions.py`의 `TERMINAL_STATES`가 선언한다.

**상태에 대한 질문은 순수 함수로 묻는다**(ADR-0026, `Classification`) — 「이 상태에서 결제할
수 있는가」 같은 질문이 enum 의 **모든** 값에 답을 갖는다. 값이 하나 늘면 답을 채우지 않은
질문이 즉시 터진다. 종류에 따라 갈리는 게이트는 `contests/gates.py` 한 곳에 모인다.

## 알림

종류는 스물다섯이다 — 제보 상태 변경 둘(#1239 — 공모전 앱에서 보낸 제보는 `feedback_status_changed`, 강의실 앱에서 보낸 것은 `classroom_feedback_status_changed` 로 갈라 보낸 앱의 벨에만 뜬다. 앱 안에서만 보인다) · 마감 임박 · 심사기간 종료 임박 · Distribution 최종 경고 · 결과 · 채점 완료 ·
이의 심판 완료 · 관심 카테고리 신규 공모전 · 지급이 당신을 기다린다 · 강의실 제출
채점 완료(#303, 낸 사람에게 매 시도마다 간다) · 강의실 채점 키 거부(#356, ADR-0045 — 벤더가
그 클래스의 채점 키를 401·403으로 거절해 상태가 "거부됨"으로 **바뀌는 순간**에만 그
소유자에게 한 번 간다, 밀린 제출이나 반복된 스캔은 다시 보내지 않는다) · 강의실 채점 연결 없음(#1389 — 연결이
없는 클래스에서 참여자의 시도가 채점 대기로 멈추면 소유자에게 한 번 간다. 「한 번」은 클래스마다 하나뿐인 열린
기록 `ClassScoringKeyMissingAlert`(부분 유일 제약)이 지키고, 기록과 알림은 `Class` 행을 잠근 한 트랜잭션에서 함께
생긴다. 연결을 바꾸거나 소유권이 넘어가면 기록이 닫혀 다시 멈출 때 다시 간다) · 강의실 채점 크레딧
소진(#586, ADR-0057 — 벤더가 429 `insufficient_quota` 로 그 키의 크레딧이 바닥났다고 답해 채점이
**멈추는 순간**에만 소유자에게 한 번 간다, 다시 확인한 시도가 또 소진을 받아도 다시 보내지 않고
풀렸다가 다시 바닥나면 다시 간다) · 강의실 채점 서버 연결 불가(#603 — 채점 연결의 호환 서버에
닿지 않아 채점이 **멈추는 순간**에만 소유자에게 한 번 간다, 크레딧 소진과 같은 규율) · 강의실 채점 플랫폼
장애(#1318 — 에이전트 실행기에 닿지 않아 채점이 **멈추는 순간**에만 소유자에게 한 번 간다, 풀릴 때는 없다) · 강의실
채점 실패 상한(#1318 — 시도가 실패 상한으로 자동 미달이 될 때마다 소유자에게 간다, 문제·시도·참여자 이름·까닭 한 줄) · 운영팀 알림
(#418, CONTEXT.md 「운영자 알림」 — Operator 가 계정 하나를 찾아 제목·본문을 직접
보낸다. 문자 채널을 시도하지 않고 앱 안에서만 보인다는 점에서 강의실 셋과 같은
성질(`is_internal_only`)이지만, 강의실 알림이 아니라 공모전 쪽 알림이라
`CLASSROOM_NOTIFICATION_TYPES`에는 들지 않는다 — 강의실에서는 세지도 보이지도
않고 공개 앱 알림 목록·벨에는 그대로 뜬다) · 공모전 내용 변경(#473, ADR-0051 —
제출을 받는 동안 개최자가 브리프·요구사항을 고치면 이미 제출한 참가자 전원에게
간다, 거래성이라 옵트인이 필요 없다) · 강의실 공모전 출품 실패(#549, 「공모전에도 내기」로 낸
시도를 공모전이 받지 않았으면 낸 사람에게 간다) · 강의실 소유권 이전 요청·수락·거절(#575 —
요청은 받는 공동 강사에게, 수락·거절은 요청한 사람에게 간다, 취소·만료는 알리지 않는다) · 상장 발급·
상장 다시 발급(#1127, 받는 사람에게 간다, 거래성 — 취소만 하면 알리지 않는다).

**보관된 공모전에는 수명주기 알림을 보내지 않는다**(#1235) — 마감 임박·심사기간 종료 임박·Distribution 최종 경고의 후보에서 `archived_at` 이 있는 공모전을 뺀다(개최자·참가자 모두). 건너뛸 때 `*_sent_at` 을 찍지 않아 보관을 풀면 아직 기한 안일 때 다음 틱에 나간다. 상태 전이(`contest-close`·`contest-judging-end`)는 보관과 무관하게 돈다. 보관은 초안·끝난 공모전·제출 0건인 공개 공모전만 되므로 내용 변경 알림(제출을 받는 동안만)에는 닿지 않는다.

**운영팀 알림은 운영자 API 셋으로 오간다**(#418) — 계정 검색(이메일·닉네임,
`is_staff` 계정은 대상에서 뺀다), 보내기(받는 사람 한 명·제목 필수·본문
선택, 받는 사람 없음·빈 제목은 422), 발송 이력(받는 사람·보낸 운영자·시각·
읽음 여부, 최신순). **보낸 뒤 고치거나 지우는 API 가 없다**(append-only,
CONTEXT.md 「운영자 알림」) — 잘못 보냈으면 새 알림을 다시 보낸다. 제목·
본문은 `Notification`이 아니라 `OperatorNotice`라는 별도 테이블에 산다 —
보낸 운영자 신원(`sent_by`)이 수신자 응답의 `context`를 타고 참가자에게
새는 것을 막기 위해서다(`APPEAL_RULED`가 심판자 이름을 담지 않는 것과 같은
이유). 수신자 쪽 `GET /notifications/me` 응답에는 제목·본문·이미지 유무만
얹힌다.

**이미지 한 장(선택)은 비공개 버킷에만 산다**(#419) — 공모전 이미지(ADR-0032)
와 달리 공개 이미지 버킷을 쓰지 않는다, 기프티콘 바코드는 주소만으로 새면
안 되는 값이라서다. 운영자가 업로드 주소를 발급받는 시점(`POST
/operator/notifications/operator-notices/image-upload-url`)에는 아직 받는
사람도 제목도 정해지지 않았을 수 있다 — 작성 화면이 이미지부터 받기
때문이다. 그래서 `target_ref`는 대상 알림이 아니라 **보낸 운영자**로 가른다
(`operator-notice-image:<operator_id>`) — 「보내기」 시점에 그 접두어로
소유권을 확인해, 남의 업로드 응답에서 얻은 키를 붙이는 경로를 막는다.
형식(png·jpeg·webp)·크기(5MB) 상한은 presigned POST 정책에 서명해 묶는다.
**다운로드 주소는 열 때마다 짧게(5분) 새로 발급한다** — 받는 사람
(`POST /notifications/{id}/image-download`)과 보낸 운영자(`GET .../{id}/
image-download`)만 받고, 그 외(다른 사용자·비로그인·다른 운영자)는 404다
— 존재 자체를 알려주지 않는다.

**알림톡이 주 채널이고, 도달하지 않아도 배분은 진행된다**(ADR-0009) — 대신 발송 이력을
드러내는 것이 방어다. **야간(21:00~08:00)은 버리지 않고 미룬다**(ADR-0010).

**유형이 `is_internal_only`면 애초에 어느 채널로도 나가지 않는다**(#301) — 강의실
알림 전부(제출 채점 완료·채점 키 거부·공모전 출품 실패·소유권 이전 요청·수락·거절)와
운영팀 알림(#418)이 그렇다. 알림톡·
SMS·LMS 어느 것도 시도하지 않고 야간 연기 대상도 되지 않으며, `Notification.status`가
`not_dispatched`로 곧바로 끝난다 — `failed`(시도 후 전부 실패)와 구별된다. 강의실
알림은 학습용 도구라 밤에 휴대폰이 울릴 일이 아니라서고, 운영팀 알림은 전화번호가 없는
사람(본인확인을 하지 않은 사람)에게도 닿아야 해서다.

**도달 실패 사유는 청중을 가른다.** 운영자·도구에는 원문 그대로, 수신자에게는 전달 상태만
보고 만든 문장이 간다 — 원문에는 내부 참조와 벤더 오류가 들어 있다.

**공모전과 강의실 알림은 서로 섞이지 않는다**(#345). `/me`·`unread-count`·
`mark-read` 셋이 공유하는 `classroom_only` 쿼리 하나가 경계를 긋는다 —
`true`(강의실 앱이 언제나 붙인다)면 강의실 알림만, 기본값(`false`, 공개
앱이 쓰는 값)이면 강의실 알림을 **뺀** 나머지만 세고·보이고·읽음 처리한다.
**읽음은 당사자가 누르거나 「모두 읽음」으로 치운 사실이다** — 목록을 연
것만으로는 읽음이 아니다(CONTEXT.md 「Notification」). 알림 하나를 지목하는
`POST /{id}/mark-read`는 `recipient=request.auth_user`로만 조회해, 남의
알림 id는 존재하지 않는 것처럼 404를 낸다 — 조건부 `UPDATE`(`read_at__isnull
=True`인 행만)라 동시에 들어온 두 요청도 최초로 읽은 시각을 덮어쓰지 않는다.
여러 개를 한 번에 지목하는 `POST /mark-read-many`(강의실 알림 묶음(#305)의
머리글이 쓴다)는 `pk__in`을 같은 `recipient` 필터로 좁혀 갱신한다 — 남의
id가 섞여 들어와도 에러 없이 그 행만 걸러진다.

`GET /notifications/me?classroom_only=true`는 채점 완료 알림마다 `problem_status`
(`passed`·`attempt_count`)를 싣는다(#1405) — `context.passed`는 그 시도를 채점한 때의
값이고, `problem_status`는 응답하는 때의 값이다. 통과는 참여자의 문제 목록과 같은
판정(시도 어느 하나라도 지금의 체크리스트로 통과)이고, **받는 사람 자신의 시도만**
센다 — 자기 시도가 없는 문제와 다른 알림 유형은 `null`이다. 읽음 처리 응답은 언제나
`null`이다. 강의실 앱이 `notifications.ports.CLASSROOM_PROBLEM_STATUSES`에 구현을
올리고, 한 쪽의 문제들을 한 번에 물어 질의 수가 문제 수만큼 늘지 않는다.
소유권 이전 요청 알림에는 `transfer_status`(그 요청의 지금 상태, #1441)를 싣는다. 요청 행이 지워졌으면 `gone`
(끝난 요청, #1448). `context.transfer_id` 가 없는 옛 알림(`classroom.0052` 가 요청 하나로 정하지 못함)은 그 클래스에
그 사람 앞 대기 요청이 있으면 `unknown`(그 요청인지 모른다), 없으면 `gone` 이다(#1459 ①) — 대기 요청 확인은
`notifications.ports.CLASSROOM_PENDING_TRANSFER_CLASSES` 로 한 쪽에 질의 한 번. 다른 유형은 `null`.

## 정책 값

**정책은 DB 에 살고 운영자 API 로만 바뀐다**(ADR-0023). 단일 행이고 모든 변경이 이력으로
남는다.

| | 기본값 |
| --- | --- |
| 플랫폼 수수료 | 1000 bps |
| 원천징수 | 440 bps (필요경비 8000 bps, 소액부징수 50,000원) |
| 개최 등록비 · 심사 연장비 | 50,000원 · 30,000원 |
| 심사기간 · 연장 | 7일 · 7일 |
| 인수 확인 기간 | 14일 |
| 배분 대기 | 14일 |
| 리마인더 선행 | 마감 24시간 · 심사종료 24시간 · 배분 최종경고 1일 |
| 배분 컷라인 | `distribution_cutline_percentage` |
| 자료 개수 상한 | 소스 5 · 영상 5 · 데모 URL 10 · 저장소 8 · 채점 입력 합산 8 · 공모전 이미지 10 · 스크린샷 10 |
| 판매자 주간 한도 | 10,000,000원 |
| 자료 업로드 용량 상한(#263, presigned POST 로 강제된다 — #261) | 소스 50MB · 시연 영상 500MB · 스크린샷 10MB · 인수 산출물 20MB |
| 시연 영상 보존 유예일수(#263, ADR-0035, `demo-video-retention-purge` 스캔이 읽는다 — #262) | 30일 |

## 운영 설정

**`GET /api/health`**(인증 없음, #949)는 db(`SELECT 1`)·redis(`PING`)와 — `HEALTH_REQUIRED_WORKERS` 가 있으면 — celery-worker·
grader 의 생존 신호(redis 키, TTL 90초)와 beat 가 쏜 작업의 신호(`beat`, TTL 120초, #1344)를 본다. 정상 200 `{"status":"ok"}`, 하나라도 실패면 503
`{"status":"error","failed":["db"|"redis"|"celery"|"grader"|"beat", …]}`(원문 없음). `?scope=ready` 는 db·redis 만 — 배포 판정용.
**공모전 AI 의 키·모델 값은 DB 가 env 를 이긴다**(#922, ADR-0075). `policies.RuntimeSetting`(키→값)에 행이
있으면 그 값, 없으면 지금까지의 환경변수다. 저장은 커밋 뒤 Redis 의 버전 번호(`codemit:runtime-settings:version`)를
올리고, 프로세스마다 쥔 값은 그 번호가 바뀌면 DB 에서 다시 읽는다 — 재시작 없이 다음 호출부터 새 값이다.
Redis 를 못 읽으면 30초, 읽혀도 60초마다 DB 를 다시 본다. 비밀은 `core.crypto` 로 암호화하고 응답·이력에는
끝 4자리만 나간다. 강의실 채점은 읽지 않는다(강사 키).

| 설정 | 종류 | 쓰는 곳 | 출처가 없을 때 |
| --- | --- | --- | --- |
| `OPEN_AI_API_KEY` | 비밀 | 공모전 채점·완성도·요구사항 대화 | (어댑터가 만들어지지 않는다) |
| `LLM_OPENAI_MODEL` | 모델 이름 | 같은 셋 | `gpt-4o-mini` |
| `LLM_OPENAI_TEMPERATURE` | 0~2 | 공모전 채점·완성도 | 0 |
| `LLM_REQUIREMENT_CHAT_OPENAI_TEMPERATURE` | 0~2 | 요구사항 대화 | 0.7 |
| `LLM_SCORING_VENDOR` | `openai`·`anthropic`(#994) | 공모전 채점·완성도(`core.llm_scoring.get_adapter`, 실물 모드만) | `openai` — `anthropic` 도 시행일과 상관없이 저장되고 돈다(대표 결정 2026-11-20, `config/settings.py`). 방침 개정 시행일 `PRIVACY_POLICY_PLATFORM_ANTHROPIC_DATE`(2026-11-27, #997)는 방침 화면 잠금 시험만 본다 |
| `CONTEST_SCORING_METHOD` | `single_call`·`agent`(#1000) | 공모전 채점(`scoring.services.score_submission_once`) — `agent` 면 CLI 에이전트(`core.agent_scoring`)가 박제본을 읽고 판정한다. 벤더는 `LLM_SCORING_VENDOR`(openai → Codex, anthropic → Claude Code), 모델은 아래 모델 설정. 채점 입력이 저장소 하나 또는 zip 소스 하나가 아니면 한 번 호출로 채점한다 | `single_call` — 알 수 없는 값도 `single_call` |
| `ANTHROPIC_API_KEY` | 비밀(#994) | 벤더가 `anthropic` 일 때의 공모전 채점·완성도 | (어댑터가 만들어지지 않는다) |
| `LLM_ANTHROPIC_MODEL` | 모델 이름(#994) | 같은 둘 | `claude-sonnet-5-5` |
| `AGENT_SCORING_DAILY_LIMIT_USD` | USD 0~1000(#998) | 에이전트 채점 키 프록시(`llm-proxy`)의 하루(KST) 비용 합계 상한 — 넘으면 그날 요청을 429 | 20 |
| `AGENT_EXPERIMENT_DAILY_LIMIT_USD` | USD 0~1000(#1246) | 채점 방식 비교 실험의 하루(KST) 비용 상한 — 실행 토큰 용도 `experiment` 만 세고 운영 상한과 따로다. 0 이면 실험이 돌지 않는다 | 0 |
| `REPOSITORY_DOWNLOAD_LIMIT_MB` | MB 1~200(#1005) | 저장소 zip 다운로드 상한과 변환 입력 상한 — 다운로드할 때마다 읽어 다음 채점부터 먹고, 넘으면 0점이 아니라 보류. 최대 200 은 grader `mem_limit: 2g` × 소스 스레드 8 에서 나온 안전치 | 100 |
| `CONTEST_AI_SCORING` | on/off(#991) | 공모전 채점(`submission-scoring`)·정정 채점(`score-correction`, #1180) 스캔만 — 꺼지면 정정은 진행 중으로 기다린다 | **off** — 채점 스캔이 돌지 않는다 |
| `CLASSROOM_SCORE_REUSE` | on/off(#1287) | 강의실 채점이 같은 문제·같은 모델·같은 프롬프트의 이전 점수(플랫폼 자동 점수 제외)를 벤더 없이 그대로 쓴다 — 토큰 0, 강사 화면에 「같은 제출 재사용」. staged 갈래(#1310 부터 꺼짐 고정)면 모델 판정만 가져오고 기계 판정은 이번 것을 쓴다(#1283). 두 걸음 채점은 입력 지문(`ClassroomScore.input_fingerprint`)으로 찾는다(#1296) | **off** — 매번 벤더를 부른다 |
| `CONTEST_AI_QUALITY_REVIEW` | on/off(#1033) | 완성도 리뷰(`submission-quality-review`) 스캔만 — 채점 스위치와 따로 | **off** — 리뷰 스캔이 돌지 않는다 |
| `CONTEST_SCORING_METHOD` | `single_call`·`agent`(#1000, ADR-0082) | 공모전 채점·완성도 리뷰의 방식 — `agent` 면 CLI 에이전트가 마감 커밋의 박제본을 읽고 판정한다. 벤더는 `LLM_SCORING_VENDOR`(openai → Codex, anthropic → Claude Code)를 따른다 | **single_call** — 지금처럼 한 번 호출 |

**에이전트 채점 키 프록시 `llm-proxy`**(#998) — backend 이미지의 별도 프로세스(`manage.py llm_proxy`,
`core.llm_proxy`, aiohttp, 8002). 에이전트 실행기에 진짜 벤더 키 대신 **실행 토큰**을 주고, 이 프로세스가 토큰을
확인해 진짜 키(`ANTHROPIC_API_KEY`·`OPEN_AI_API_KEY`)를 붙여 넘긴다. 경로는 Anthropic `POST /v1/messages`·OpenAI
`POST /v1/responses` 둘이고 스트리밍을 그대로 흘려보낸다. 토큰(`core.models.AgentRunToken`, 해시만 저장)은
`core.agent_run_tokens.issue_run_token` 이 실행마다 발급한다 — 제출 id·용도(채점/완성도)·벤더·모델·예산(기본 $1)·
만료(15분)가 묶이고, Anthropic 은 방침이 덮을 때만, 단가표(`classroom.scoring_cost.PRICES`)에 없는 모델은 발급하지
않는다. 요청마다 토큰 없음·모름·만료(401), 다른 벤더·다른 모델·방침 닫힘(403), 실행 예산·하루 합계(429)를 본다.
응답의 usage 와 그 비용이 토큰 행에 쌓인다(`run_usage`). 벤더 오류 응답은 진짜 키·키 꼴 문자열을 가려 돌려준다.
**토큰은 에이전트 채점기(`core.agent_scoring`, #1000)만 발급한다** — `CONTEST_SCORING_METHOD=agent` 도, 에이전트를 고른 강의실 클래스도 없으면 발급하는 곳이 없어 떠 있어도 모든 요청이 401 이고 벤더로는 아무것도 나가지 않는다.
토큰은 **키 출처**를 든다(`key_class_id`, #1036) — 비면 플랫폼 키, 차 있으면 그 강의실 클래스의 채점 연결 키를
프록시가 풀어 붙인다(`classroom.scoring_connection.agent_vendor_key` — 연결이 그 벤더 키가 아니면 503, 플랫폼 키로
대신하지 않는다). 클래스 키 실행은 하루 합계 상한에 세지도 막히지도 않는다(`spent_today_usd(key_class_id=…)` 로 따로 센다).

**에이전트 채점**(#999·#1000·#1001, ADR-0082) — 채점(`submission-scoring`)의 받아들이는 조건·보류·시도 기록은 위 「제출」
절의 에이전트 채점 단락이 말한다. 여기는 실행 구조다. `agent-grader` 서비스(`scoring.agent_runner.request_run`)가 마감 커밋의
박제본 zip 을 실행마다 읽기 전용 디렉터리에 풀고(경로 검사·0444 — 벤더·빌드·VCS 폴더 `.git/`·`node_modules/`·`dist/`·`build/` 등은
선별과 같은 폴더 조각 `core.vendor_paths.EXCLUDED_DIR_FRAGMENTS` 로 풀지 않고(잠금 파일·그림·데이터는 푼다) 빠진 수·바이트를 서비스 로그에 한 줄 남긴다, 크기·항목 수 상한은 푸는 것만 센다, #1300), 빈 HOME 으로 CLI(Claude Code 또는 Codex)를 띄워 필요한
파일만 읽게 한다 — 참가자 코드는 실행하지 않고, 진짜 키는 없고(실행 토큰만), 네트워크는 `llm-proxy` 뿐이다. 실행기를
부르는 쪽은 두 프로세스다 — 공모전 채점·완성도 스캔이 도는 `celery-worker` 와 강의실 채점·완성도 검사가 도는 `grader`(#1036·#1316).
둘 다 실행기와 내부 망 `agent-call` 을 함께 쓰고, backend(API)는 실행기를 부르지 않는다. 동시 실행 2,
실행당 10분. 실행기는 실행 전과 실패한 실행(종료코드·시간 초과, 루프는 판정이 빠지거나 멈춤) 뒤에 `llm-proxy` 에 TCP 로 붙어 보고,
닿지 못하면 결과에 `proxy_unreachable`(`connection_refused`·`name_resolution`·`timeout`·`connect_error`)을 단다 — 실행 전이면 CLI·루프를
띄우지 않는다(#1326). `run_agent_job`·`run_selfloop_scoring` 은 이를 재실행 없이 `AgentProxyUnreachable`(보류 `AgentRunHeld` 의 하위)로
던진다 — 공모전·실험은 지금처럼 보류, 강의실은 플랫폼 탓으로 가른다. 채점·완성도 리뷰는 같은 `run_agent_job` 을 쓰고(`AgentJob.purpose` 가 `scoring`·`quality`) 한 실행으로 묶지
않는다. 결과는 같은 `Score`·`SubmissionQualityReview` 이고 화면·알림·순위·박제는 그대로다.

- **완성도**(#1001)는 `CONTEST_SCORING_METHOD=agent` 일 때 같은 박제본을 읽고 항목마다 0~5 와 근거 `경로:줄` 을 받는다.
  모든 모델에 「1 점 이상은 파일을 Read 로 열어 보고, 근거는 Read 로 본 줄」 규칙 7·8 이 붙고(#1717), Haiku 계열이면
  채점의 엄격 규칙을 0~5 로 옮긴 규칙 9~11 이 더 붙는다(#1048, 강의실 완성도도 같다).
  기록의 `model_version` 은 `agent:<벤더>:<모델>`.
- 비용은 실행별 예산($1)·`AGENT_SCORING_DAILY_LIMIT_USD`(하루) 두 겹에 CLI 자체 상한이다. `anthropic` 도 방침 시행일
  (2026-11-27) 전에 막지 않는다(대표 결정 2026-11-20 — 시행일은 방침 화면 잠금 시험만 본다).
- **강의실**(#1036)은 클래스가 「에이전트」를 고르면(`Class.scoring_method`·`quality_method`) 판정 채점·완성도 검사가
  같은 `run_agent_job` 을 탄다(`classroom.agent_grading`) — 벤더는 클래스 연결(Claude 키 → Claude Code, OpenAI 키 → Codex).
  **에이전트가 받는 모델은 `agent_model_allowed` 한 곳이 정한다**(#1311) — Claude 는 단가표 모델 전부, OpenAI 는
  `AGENT_OPENAI_MODELS`(gpt-5-mini·gpt-5·gpt-5.1·gpt-5.2·gpt-5.4-mini·gpt-5.4·gpt-5.5)만이다. 클래스 응답의 `agent_models` 가 그
  목록이고, 「에이전트」 클래스의 모델 목록(`/scoring-models`)·기본 모델·문제 모델 저장(422)이 같은 판정을 쓴다. 막힌 모델이 이미
  저장된 문제는 모델 거부(`model_rejected`)와 같은 길로 채점 대기에서 빠진다. 호환 서버는 에이전트를 못 부른다(까닭 코드
  `compatible_server`; `grading_method_options` 와 PATCH 422 가 같은 코드를 싣는다. 이미 고른 값은 두고 한 번 호출로 돈다).
  모델은 문제의 채점 모델, 키는 그 클래스 키, 박제본은 채점 준비가 읽은 zip(아니면 보류). 기록은 `ClassroomAgentRun`
  (공모전 `AgentRun` 과 같은 꼴, 운영자 조회 `GET /api/internal/agent-runs` 에 `source=classroom` 으로 보인다). 지침은 공모전과 같은
  규칙·요구사항에 첫머리만 클래스 말(「클래스 문제의 제출물」「참여자가 제출한 저장소」, 완성도는 「문제 제목」)이다 —
  `audience="classroom"`(#1167). 공모전 지침 글자는 그대로다. 판정 보류는 시도 기록 머리 `AgentScoringHold:` 로 채점 대기에서 빠지고 실패 상한에
  세지 않는다(0% 로 굳히지 않는다). 완성도 보류는 「보류(…)」 실패 한 번으로 남는다(영구 아님, #1699). grader 는 에이전트 실행을 제 스레드에서
  돌리고 임대를 실행 전체(`AGENT_LEASE`, 14분)로 늘린다. 실행기와 실행 코드는 공유층(`core.agent_scoring`·
  `core.agent_prompt`·`core.quality_review_agent`)에 있고, 공모전 박제본 받기만 `scoring.agent_snapshot` 에 있다.
- **우리 루프(실험용, #1245, ADR-0083)** — `agent-grader` 의 셋째 갈래 `selfloop`(`scoring.selfloop`, 실행 요청의
  `mode`). CLI 를 띄우지 않고 실행기가 `llm-proxy` 를 직접 부른다(Anthropic Messages tool use·OpenAI Responses function
  calling, 어댑터 하나). ① 지도: 파일 트리와 요구사항 목록 → 요구사항마다 파일 후보(`submit_plan`). ② 요구사항마다 **새 문맥**
  하위 루프: 그 요구사항 하나와 후보만 주고 읽기 도구(`list_dir`·`glob`·`grep` 50줄·`read_file` 한 번 20KB, 박제본 루트 밖·링크
  밖은 거절, 같은 호출 반복은 막고 알린다)로 찾아 읽게 한 뒤 `submit_verdict`(`met`·`evidence`·`reason`)로만 판정을 받는다.
  근거 `경로:줄` 은 코드가 박제본에서 확인한다(파일·줄 범위·빈 줄/주석/import 만은 아닌가) — 틀리면 실제 줄을 붙여 다시 묻고(2번),
  그래도 틀리면 미충족 + 「근거 확인 불가」. 꼴이 깨지면 오류를 붙여 다시 묻고(2번), 글만 내면 한 번 재촉한다. 하위 루프마다 8턴,
  실행 전체 300초, 예산은 프록시(실행 $1). 부르는 함수는 `scoring.selfloop_scoring.run_selfloop_scoring`(벤더·모델을 인자로 받는다,
  `model_version` `agent:selfloop:<모델>`, 기록은 `AgentRun.record` 꼴 + 단계·요구사항별 토큰·비용·다시 물은 횟수·근거 탈락 수·시간,
  판정이 안 난 요구사항이 있으면 보류). **운영 채점은 이것을 타지 않는다** — `CONTEST_SCORING_METHOD` 선택지에 없고, 부르는 곳은
  방식 비교 실험(#1246)뿐이다.
- **채점 방식 비교 실험(#1246)** — `manage.py compare_scoring_methods --contest <id> --rows <방식:모델,…> --repeat N
  [--limit-submissions K [--pick id|spread]] [--confirm [--cost-only]]` 가 운영 채점이 끝난 제출에 줄(`single_call`·`agent`·`self_loop` × 모델)마다 회차만큼
  돌려 `ScoringExperiment`·`ScoringExperimentRun`(칸 = 제출·줄·회차: 점수·판정·근거 실재 수·보류/실패 까닭·토큰·비용·시간·
  `model_version`)에만 남긴다. 입력은 `Score` 의 처음 커밋으로 다시 받는다(정정 채점과 같은 길). `--confirm` 없이는 예상 호출
  수·줄별 비용 범위·실험 하루 상한·남은 돈과 뽑힌 제출마다의 기대 점수(운영 점수, 끝난 정정이 있으면 그 점수)·미충족 수
  (필수, 선택·가산)를 찍는다. 기대 점수가 모두 같으면(하나뿐이어도) 방식을 가를 수 없어 `--confirm` 을 거절하고, `--cost-only`
  를 주어야 돈다 — 그 실험은 비용 측정 전용으로 남는다(#1261). 에이전트·우리 루프의 실행 토큰은 용도 `experiment` 라 프록시가
  `AGENT_EXPERIMENT_DAILY_LIMIT_USD` 에 세고(운영 몫과 따로, 기본 0 = 꺼짐), 한 번 호출 비용은 표에 적어 같은 하루 합계에
  넣는다. 에이전트·우리 루프 칸 하나(에이전트는 시도 둘 합)의 하드 상한은 칸 예산 $1 이고, 실행 토큰 예산은 min(칸 예산,
  남은 하루 돈)이며, 남은 돈이 칸 예산보다 적으면 그 칸을 시작하지 않는다(#1259 — 넘칠 수 있는 것은 요청 하나). 칸 비용은
  프록시가 요청마다 센 값이다. 상한에 닿으면 멈추고, 같은 인자로 다시 부르면 남은 칸만 돈다. `--pick spread` 는 운영 점수
  분위로 K 건을 고른다(실험에 남는다). 에이전트·우리 루프 줄이 있으면 실행기
  (`agent-grader:8003`)의 health 에 먼저 닿아 보고, 못 닿으면 `--confirm` 이어도 칸을 만들지 않고 실패로 끝난다(#1257).
  인프라 실패(실행기에 못 닿음·HTTP 오류·바쁨, 실행 토큰 거절, 벤더 계정 거절·실행 도중 상한 429)는 칸으로 남기지 않아 다음
  실행에서 다시 돌고(그 전에 `failed` 로 남은 그런 칸도 같은 판정으로), 연속 3칸이면 멈춘다. `manage.py experiment_report <실험>` 이 줄마다 기준 줄
  (첫째 줄) 대비 평균·최대 점수 차, 스피어만, 흔들림, 근거 실재율, 실측 건당 비용과 전체(제출 N × 회차 3) 예상 금액(돈이 든 칸이
  없는 줄은 「실측 없음」이고 합계에서 빠진다), p50·p90,
  요구사항 단위 판정 일치율(기준 줄 대비, 필수·선택)·회차 사이 판정 흔들림(필수·선택), 기준 판정과의 일치·기준 미충족 재현율·기준 대비 오탐률(사본에 항목별 기준 판정이 있을 때만 — `compare_scoring_methods --material <사본> --fill-truth <CSV>` 로
  채운다, 없으면 「—」, #1288), 문턱 열과 표본의 한계를 마크다운·CSV 로 낸다(비용 측정 전용 실험은 머리에 「점수 비교 아님」, #1261). `--bill` 은 벤더·모델·UTC 날짜·시간 창별 요청·입력·캐시 읽기/쓰기·출력·금액
  (청구 대조)을 낸다. 같은 `--name` 으로 회차·건수를 늘려 이어 갈 수 있다(먼저 2건 × 1회로 단가 실측). `Score`·`ScoreCorrection`·`AgentRun`·순위·지급은 쓰지 않는다. 절차: `docs/ops/scoring-experiment.md`.
- **채점 방식 실험의 사본 재료(#1262)** — 운영에서 `manage.py export_experiment_material --classroom-submissions <id,…> --name
  <이름> --out <파일>`(강의실 앱, 읽기만)이 운영 채점이 끝난 강의실 제출을 가명 사본 파일 하나(tar.gz, 0600)로 꺼낸다: 소스 바이트
  (저장소는 고정 커밋의 zip), 문제 제목·설명·채점 지침, 체크리스트 항목(id·라벨·등급·숨김·점수, 가산 제외), 운영 판정(항목·충족·
  근거)·model_version, manifest(가져온 날·이름·건수·체크섬). 이름·계정·멤버 id·이메일·클래스 이름·제출 시각·운영 제출 id·자산
  라벨은 담지 않는다 — 제출은 가명 id(이름 솔트 + sha256 앞 12자)뿐이다. 화면에는 건수와 크기만 찍고, 꺼낼 수 없는 제출(고정 커밋 없음·저장소 닿지 않음)은 건너뛰어
  까닭별 번호를 한 줄로 찍는다(꺼낸 건수가 0 이면 파일 없이 실패). 개발 환경에서
  `compare_scoring_methods --material <파일>` 이 그 사본에서 입력을 지어(운영 DB·저장소·GitHub 를 부르지 않는다) 같은 줄을 돌리고,
  줄 방식 `classroom_call:<모델>` 이 강의실 운영 채점과 같은 프롬프트(`classroom.scoring._build_prompt`)·한 번 호출로 돈다(사본에서만).
  `single_call`·`classroom_call` 의 Anthropic 줄은 끝에 추론 강도를 붙여 고른다(`…:claude-haiku-5-5@medium`, `low`·`medium`·`high`, #1350) —
  붙이지 않으면 전과 같고(`single_call` 은 `low`, `classroom_call` 은 사본의 문제 강도), 그 밖의 줄에 붙이면 거절한다. `medium`·`high` 줄은 비용
  어림의 높은 쪽이 출력 상한까지, 벤더 요청 한도가 600초다(실험 길에서만).
  서브에이전트 줄(#1352)은 기준선 대비 비용 1.28배·시간 약 3배·정확도 같은 수준이라 접고 걷어냈다(#1354).
  기준 판정 표(`--fill-truth`)의 꼴은 `material_id,item_id,is_met,evidence,confidence,note`(앞 세 열만 있어도 받는다, #1297) — `confidence`(`high`·`medium`·`low`)만
  사본에 담고 `evidence`·`note` 글은 담지 않으며, 보고표는 기준 판정 세 열 옆에 `high` 확신 칸만 센 같은 셋(medium·low 를 함께 뺀다, #1299)을 내고(확신 표시가 없으면 「—」), 끝에 항목 id 별 불일치 칸 수 표를 더한다(기준 판정이 있는 재료만). 한 제출의 충족 칸이 모두
  비면 매기지 않은 제출로 건너뛰고, 일부만 비면 거절한다.
  줄 방식 `classroom_staged:<모델>`(#1295)은 같은 사본에서 staged 갈래(강사 기계 규칙 판정·줄 번호 인용·큰 제출 두 걸음, 운영에서는 #1310 부터 꺼짐 고정)를 운영 설정
  기본값대로 돌고 같은 입력 재사용은 끈다. 칸마다 규칙 도출(#1293)을 새로 하고(저장하지 않는다) 그 호출 비용도 칸에 더한다. 보고표는 이 줄에만 「기계 확정 항목 수」·「모델에 간
  항목 수」 열을 채우고(둘의 합 = 항목 수), 비용 미리 보기가 이 줄의 예상도 낸다. 사본 항목은 기계 규칙(`machine_rule`)을 함께 담는다.
  기대 점수는 사본의 운영 점수(필수 충족 비율)이고 #1261 의 거절 장치가 그대로 돈다. 칸은 운영 제출 FK 없이 가명 id 로
  남고(`ScoringExperimentRun.material_id`), 사본의 운영 판정이 돈 0 인 「운영:<model_version>」 줄로 들어가 보고표가 운영 점수
  구간(0~20 … 80~100%)별 평균 차를 더 낸다. 사본이 저장소 안·`/tmp` 아래면 거절하고(기본 자리 `~/.cache/codemit-work/
  experiment-material/<이름>/`, 읽을 때 파일 0600·폴더 0700 으로 좁힌다), 가져온 지 7일이 넘으면 미리 보기·보고표가 경고하며,
  `--purge-material <이름>` 이 지운다. `--confirm` + 사본일 때만 직접 호출(`single_call`·`classroom_call`·`classroom_staged`)이 개발 환경 어댑터 모드(fake)와
  상관없이 운영 설정의 벤더 키로 실제 벤더에 나가고, 키가 빈 줄은 미리 보기에 「키 없음」이며 `--confirm` 이 거절한다. 키 인증
  실패(만료)는 인프라 실패라 결과로 굳지 않는다.

| 엔드포인트 | 하는 일 |
| --- | --- |
| `GET /api/operator/runtime-settings` | 설정마다 출처(db·env·none)·설정됨·끝 4자리·기본값·변경 시각·변경자. 일반 등급도 |
| `GET /api/operator/runtime-settings/changes` | 변경 이력(최근 200건, 비밀은 `••••abcd` 표시만). 일반 등급도 |
| `POST /api/operator/runtime-settings/{key}` | 저장(`{"value": …}`). 빈 값은 기존 값 유지(`changed: false`). 상위 등급만 |
| `POST /api/operator/runtime-settings/{key}/clear` | DB 값을 지운다 — env 로 돌아간다. 상위 등급만 |
| `POST /api/operator/runtime-settings/{key}/confirm` | 스위치의 「이대로 둔다」(#1221) — 경보 대상이고 아직 확인하지 않은 스위치만 `ack` 로 기록(`changed`). 스위치가 아니면 422. 상위 등급만. 목록 응답의 스위치에는 `changed_at`·`confirmed_at`·`confirmed_by`·`needs_confirm` 이 붙는다 |
| `POST /api/operator/runtime-settings/{key}/test` | 연결 시험(키만) — 입력값, 없으면 지금 값으로 `/v1/models` 한 번. `ok`·`invalid_key`·`unavailable` 만. `LLM_ADAPTER_MODE` 가 fake 면 흉내. 상위 등급만 |

## 바깥 세계

**모든 외부 의존은 어댑터 뒤에 있다**(ADR-0007). 열세 값이 바인딩을 고르고, **배포 환경에서
fake 이거나 임포트되지 않으면 부팅 자체를 거부한다** — 컨테이너가 뜬 채로 첫 요청에서야
죽는 것보다 정직하게 못 뜨는 편이다.

| 무엇 | 열 값 |
| --- | --- |
| 본인확인 | `VERIFICATION_ADAPTER_MODE` |
| 결제 | `PAYMENT_ADAPTER_MODE` |
| 지급·판매자 | `PAYOUT_ADAPTER_MODE` · `SELLER_ADAPTER_MODE` |
| 채점 LLM | `LLM_ADAPTER_MODE` |
| 강의실 채점(#340, ADR-0043 — 강사 본인의 키로 돈다, dev·CI 는 결정적 fake) | `CLASSROOM_SCORING_ADAPTER_MODE` |
| 요구사항 대화 LLM | `LLM_REQUIREMENT_CHAT_ADAPTER_MODE` |
| GitHub | `GITHUB_ADAPTER_MODE` |
| 알림 3채널 | `NOTIFICATION_ALIMTALK_ADAPTER` · `_SMS_` · `_LMS_` |
| 스토리지 | `STORAGE_BACKEND` |
| 강의실 실시간 신호(#380, ADR-0046 — 벤더 연동이 아니라 우리 자신의 Redis 위에서 도는 코드, dev·CI 는 결정적 fake) | `EVENT_BUS_ADAPTER_MODE` |
| 공모전 검색 — **OpenSearch**(#450/#451, 부모 #444 스펙 — nori 한국어 분석기, 판(backing index) + 별칭으로 끊김 없는 전체 재색인, 연결 실패·시간 초과 시 DB 검색으로 물러남, dev·CI 는 결정적 fake) | `SEARCH_ADAPTER_MODE` |

**강사가 적은 주소로 나가는 요청은 `core.safe_outbound` 하나를 거친다**(#600, ADR-0058) —
https 만, 공인 IP 로 풀리는 이름만(사설·루프백·링크로컬·CGNAT·예약·멀티캐스트·IPv6 ULA·
IPv4-mapped·docker 내부 이름은 거부), 푼 그 IP 로 직접 붙고 TLS(SNI·인증서 이름)는 원래 이름으로
검증한다, 리다이렉트는 따라가지 않는다. 거부는 이유별(`OutboundReason`)이고, fake 스위치
(`CLASSROOM_SCORING_ADAPTER_MODE`)에서는 나가지도 이름을 풀지도 않는다. 채점 경로에 잇는 것은 #601.

**색인은 두 경로로 맞는다.** 저장·변경(Contest 저장, 요구형태 M2M 변경,
`SponsorProfile.display_name` 변경)마다 Celery 태스크 `contests.index_contest`가
트랜잭션 커밋 뒤 그 공모전 하나만 다시 색인한다(dev·CI는 태스크가 eager 라 그
자리에서 바로 색인한다, #582) — 안전망으로 스캔 `contest-search-reindex`가 매일 전체를
다시 만든다(위 「스스로 도는 일」). `manage.py rebuild_contest_search_index`로
사람이 직접 한 번 돌릴 수도 있다.

**Django admin 은 없다**(ADR-0019). 모델 행을 직접 편집할 수 있는 한 감사 추적에 우회로가
남는다.

## 앱과 모델

| 앱 | 모델 |
| --- | --- |
| `accounts` | SocialAccount · AccountLink · SponsorProfile · DeveloperProfile · PhoneContact · RefreshToken · BlacklistedToken · Withdrawal |
| `verification` | Verification · VerificationRequest · RetainedIdentity · IdentityReading |
| `contests` | Contest · Category · DeliverableType · Requirement · ContestImage · RequirementChatMessage · JudgingExtensionPayment · ContestSubmission(#270, `submissions.Submission`의 공모전 자식) · 변경 이력 넷(CategoryChange · DeliverableTypeChange · HostingPermissionChange · ContestChange, #473) |
| `submissions`(공유층 — #270, ADR-0039) | Submission(부모) · SubmissionAsset · RequirementResponse · Evidence |
| `scoring` | Score · ScoreCorrection(#1179) · ScoringAttempt |
| `repositories` | RepositorySnapshot |
| `awards` · `handovers` | Award · Handover · BuildAsset |
| `certificates`(#1071) | Certificate |
| `appeals` | Appeal · AppealRuling · SourceReading |
| `payments` · `payouts` | Payment · Payout · TaxIdentity · Seller · 웹훅 전달 기록 · OperatorPayoutAction |
| `distributions` | Distribution · DistributionShare |
| `ledger` | Account · JournalEntry · LedgerLine (전부 append-only) |
| `notifications` | Notification · NotificationDispatch · NotificationOptIn |
| `feedback`(공유층 — #1238) | FeedbackPermission · FeedbackPermissionChange · FeedbackReport · FeedbackStatusChange |
| `policies` | PlatformPolicy · PolicyChange |
| `core` | ClockOverride · ScheduledStateDemo |
| `ops_metrics`(공유층 — #827) | LlmMinute · LlmQueueMinute · RequestMinute(#828)(1분 집계, 90일 보관) · AlertState(#830, 규칙마다 한 행 · 느린 경로는 경로마다 한 행, #971) |
