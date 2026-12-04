# 공용 키트(`sandcorp_kit`) — 올리고, 켜고, 되돌리고, 복구한다

`CLAUDE.md` 의 부록이다. 무엇을 왜 키트로 옮겼는지는 ADR-0085, 지금 동작은 `docs/features/backend.md`. 여기는 **운영하는 사람이 쓰는 절차**다.

## vendor 올리기 — 키트 태그로 고정한다

키트는 `vendor/python/` 의 **휠 하나**로 들어온다(`backend/pyproject.toml` 의 `[tool.uv.sources]`). 키트 물결마다 `django-vX.Y.Z` 태그가 붙고, **언제나 태그로 고정한다**(브랜치·
임의 커밋 금지). 지금 고정: `django-v0.4.0`(cf56c52).

```sh
git clone <키트 저장소> && cd sandcorp-kit && git checkout django-vX.Y.Z
tools/kit-vendor build <이 저장소 루트>        # 기본 묶음 — vendor/ 를 다시 만든다
cd <이 저장소 루트> && rm -rf vendor/src vendor/npm vendor/python/*.tar.gz     # 소스·UI·sdist 는 두지 않는다
python3 -c "import sys; sys.path.insert(0, '<키트>/tools'); import kit_vendor, pathlib; kit_vendor.write_sums(pathlib.Path('vendor'))"   # SHA256SUMS 다시
<키트>/tools/kit-vendor check .                # 통과해야 한다
```

- 판 번호(`0.4.0`)가 바뀌면 휠 파일 이름이 바뀐다 — `backend/pyproject.toml` 의 경로, `docker/backend.Dockerfile`·`docker/ci.Dockerfile` 의 `COPY vendor/python/<휠>`,
  `scripts/ci/image_context.py`(경로 `vendor/python` 은 그대로), 시험의 휠 이름 정규식을 같이 고친다. 번호가 그대로여도 내용이 바뀌면 해시가 바뀌니
  `cd backend && uv lock --upgrade-package sandcorp-kit --refresh-package sandcorp-kit` 로 잠금을 갱신한다.
- `vendor/python/.gitignore`(`*`)가 있어 `git add -f vendor` 로 넣는다.
- 소스·npm 묶음을 빼는 까닭: 휠만 설치하면 되고, 사용권의 소스 공개 제한 때문에 소스 묶음은 공개 저장소에 두지 않는다. 자사 서비스라 ④ 의 대상은 아니라는 대표 결정(2026-12-02)으로 휠은 둔다(`vendor/README.md`).
- 0.4.0 으로 올릴 때 본 것(#1555): 새 마이그레이션 아홉 중 이 앱이 설치한 앱의 것은 `kit_auth 0006`(MySQL·MariaDB 열 collation — PostgreSQL 은 변화 없음) 하나뿐이다. `kit_storage`·`kit_documents`·`kit_payments`·`kit_privacy`·`kit_notify` 는 설치하지
  않아 마이그레이션도, `KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`(웹훅 비밀 봉인, E172·E173)도 필요 없다(`kit_notify` 를 켜는 날 그때 정한다). `AUTH["ON_BEARER_REJECTED"]` 는 쓰지 않는다(기본값). `kit_auth.W001` 은 0.4.0 부터 `check --deploy` 에서만 나서
  `config/settings.py` 의 `SILENCED_SYSTEM_CHECKS` 한 줄을 지웠다(`manage.py check`·`check --deploy` 모두 0 issues).
- 올린 뒤: 키트 시험을 아래 「호환 행렬」 조합으로 돌리고, `tests/test_kit_*`·`tests/test_auth_behavior_pinned*.py`·`classroom/tests/test_classroom_kit_rules.py` 가 초록이어야 한다.
  `vendor/` 가 바뀐 PR 은 PR 검사가 전부를 돈다(`scripts/ci/paths.py` 의 공통 경로).

## 호환 행렬

키트 CI 에는 Python 3.14 × Django 5.2 조합이 없다(이 앱의 조합). 그래서 키트 시험을 그 조합으로 직접 돈다:

```sh
cd <키트>/django && uv sync --python 3.14 --group django52 && uv run --no-sync pytest -q
```

| 키트 판 | 조합 | 결과 |
| --- | --- | --- |
| `django-v0.4.0`(cf56c52) | Python 3.14 × Django 5.2 | 4108 통과 · 49 건너뜀 · 실패 1(`test_ops_scripts` 백업 보관 시험 — 키트 운영 스크립트·호스트 macOS 의 날짜 도구, 앱과 무관) · 제외 1파일(`test_documents_render` — WeasyPrint 시스템 라이브러리가 호스트에 없다) |
| `django-v0.1.0`(92ef2bd) | Python 3.14 × Django 5.2 | 2764 통과 · 26 건너뜀 · 실패 0 |
| 765d796(`django-v0.1.0` 전 main) | Python 3.14 × Django 5.2 | 2598 통과 · 26 건너뜀 · 실패 0 |

Django 상한(`<6.0`)을 올리지 않는다(스펙 E11) — 올리는 것은 별도 결정이다. **깨지면 적용을 멈추고 검토에 올린다.**

## 스위치 둘 — 기본은 둘 다 `legacy`

둘 다 환경변수이고 `docker/compose.prod.yaml` 의 backend env 가 통과시킨다. 켜는 것은 **운영 담당 몫**이다 — 코드 배포와 동작 전환은 따로다.

| 환경변수 | 값 | 뜻 |
| --- | --- | --- |
| `CODEMIT_KIT_OPERATOR_AUTH` | `legacy`(기본) · `kit` | 운영자 **판정**. `legacy` 는 앱의 `OperatorAuth` 가 정하고 키트 스코프 판정은 견주어 세기만 한다(그림자). `kit` 은 앱과 키트가 **둘 다** 허용할 때만 연다 |
| `CODEMIT_KIT_OPERATOR_LOGIN` | `legacy`(기본) · `kit` | 운영자 **로그인 판단**. `kit` 은 키트 세션 로그인이 판단하고 같은 아이디 실패 5회/15분 잠금(429 `login_locked`)이 생긴다 |

둘 다 잘못된 값이면 부팅이 실패한다. 순서: ① `CODEMIT_KIT_OPERATOR_AUTH` 는 그림자 불일치(지표 `codemit_kit_shadow_mismatch_total`, 로그 `core.kit_shadow_mismatch`)가
**하루 동안 0** 인 것을 보고 켠다(`codemit_kit_shadow_compared_total` 이 늘고 있어야 비교가 돌고 있는 것이다). ② 그다음 `CODEMIT_KIT_OPERATOR_LOGIN`. 되돌리기는 줄을 지우거나
`legacy` 로 두고 **재시작**만 한다(재배포 없음) — 이미 만든 운영자 세션은 어느 쪽에서도 산다(세션에는 `ModelBackend` 경로만 박힌다).

개인정보 암호화는 스위치가 아니라 키 묶음이 필수인 구성이다 — 아래 「개인정보 암호화」.

## 롤백

단계마다 따로 되돌린다. 어느 것도 운영자 재로그인을 요구하지 않는다(「롤백 리허설」에서 확인).

- **(a) 스위치** — 두 환경변수를 `legacy` 로 두고 재시작.
- **(b) `kit_auth` 만 빼기** — T07(#1561) 커밋을 revert 하고 `INSTALLED_APPS` 에서 `sandcorp_kit.auth` 를 뺀다(`AUTHENTICATION_BACKENDS`·`CredentialBoundary`·
  `SILENCED_SYSTEM_CHECKS` 도 T07 과 함께 돌아간다). 앱 쪽 로그인 감사(T03)가 다시 도는 길이 된다.
- **(c) 키트 전부 빼기** — 앱 마이그레이션(`core 0012`·`accounts 0005`)이 키트 마이그레이션에 의존하므로 **T09 → T02 역순으로 티켓 커밋을 전부 revert** 한다(마이그레이션 파일 포함).
  `kit_*` 테이블과 `django_migrations` 잔여 행은 남지만 무해하다(앞으로만 가는 마이그레이션). 한 번에 못 하면 (b) 까지만 한다.
  - `kit_core_membership`·`kit_auth_*` 에는 `auth_user` 를 가리키는 DB 외래키가 남는다 — 키트를 뺀 판에서 멤버십이 있는 User 를 지우면 커밋 때 `IntegrityError` 다(지금 앱에는 User 를 지우는 길이 없다).
  - 키트를 다시 올리면 백필 마이그레이션은 적용된 것으로 남아 다시 돌지 않는다 — `sync_operator_roles --all` 을 돌려 역할을 다시 맞춘다.

## 운영자 잠금 복구 — `unlock_operator_logins`

`CODEMIT_KIT_OPERATOR_LOGIN=kit` 에서 같은 아이디가 15분 안에 5번 틀리면 맞는 비밀번호도 막힌다(남이 알려진 아이디를 틀려 잠글 수 있는 것이 이 잠금의 대가다).

- **기본은 15분을 기다린다** — 자동으로 풀린다.
- 급하면 서버에서: `docker compose -f docker/compose.prod.yaml exec backend python manage.py unlock_operator_logins [--username U]`. `--username` 이 없으면 전부 푼다. 출력은 지운 실패 기록 수.
- **마지막 활성 슈퍼유저까지 잠겼을 때**도 같은 명령이다. 그래도 안 되면 스위치를 `legacy` 로 되돌리고 재시작한다(잠금이 없는 길).

## 그 밖의 명령·검사

- `manage.py sync_operator_roles --all` — 운영자 역할(키트 `kit_perm`)을 `is_staff`·`is_superuser`·`is_active` 에 다시 맞춘다. User 저장 신호가 없는 길(`QuerySet.update`·`bulk_update`·원시 SQL)로 원천을 바꿨을 때 쓴다. 멱등이고 바뀐 수를 출력한다.
- `manage.py kit_audit_verify` — 감사 해시 사슬의 끊김(사후 변조)을 찾는다. 사슬마다 한 줄(`ok <사슬> <행 수>` 또는 `BROKEN …`), 끊긴 사슬이 있으면 종료 코드 1.
- **첫 `migrate` 로그에 `kit_core.W131` 이 한 번 나온다** — `kit_core` 마이그레이션이 아직 남았다는 경고다. 적용이 끝나면 다음 `migrate` 부터 나오지 않는다. 막지 않는다.
- **`kit_auth.W001`(세션 쿠키 `Secure` 꺼짐)** — 키트 0.4.0 부터 `check --deploy` 에서만 난다(sandcorporation/sandcorp-kit#133). 개발·CI 의 일반 `check` 는 억제 없이 깨끗하고(`SILENCED_SYSTEM_CHECKS` 는 비었다), 운영 대상의 `check --deploy` 가 쿠키 회귀를 잡는다(`tests/test_kit_operator_login.py`).
- 감사 IP 는 `REMOTE_ADDR` 라 BFF 뒤에서는 컨테이너 주소다(키트 기본 raw). 실제 방문자 주소가 필요해지면 키트의 `AUDIT["TRUSTED_PROXIES"]`·`IP_STORAGE`(raw·truncate·hash·omit)로 따로 정한다.

## 롤백 리허설

2026-12-02, **이 워크트리의 dev 스택**(별도 스테이징은 없다 — 배포 환경은 dev·prod 둘뿐이다, ADR-0068)에서 세 롤백을 따로 연습했다. 같은 프로젝트의 db·redis 를 켜 둔 채 backend 컨테이너만
`docker/compose.rehearsal.yaml`(`/app` 마운트를 `CODEMIT_REHEARSAL_SRC` 로 돌리고 스위치 둘을 통과시킨다)로 갈아 끼웠다 — 판이 바뀌어도 같은 DB·같은 세션(Redis DB 1)이다. 판은 `git worktree` 로 따로 만든 체크아웃이다
(체크아웃만 바꾸면 `.pyc`·마이그레이션 상태가 섞인다). 절차 전체가 `scripts/kit-rollback-rehearsal.sh <새 판> <(b) 판> <(c) 판>` 이다(CI 에는 걸지 않는다).

| 판 | 커밋 | 만든 법 |
| --- | --- | --- |
| 새 판 | `3719183b` | 키트 T07·T10 까지 들어간 커밋 |
| (b) `kit_auth` 만 뺀 판 | `2b7af9d9` | 새 판 위에서 T07(#1561) revert — `sandcorp_kit.auth`·`OperatorOnlyBackend`·`CredentialBoundary` 가 설정에서 빠진다 |
| (c) 키트 전부 뺀 판 | `d9e643fa` | 새 판 위에서 T07 → T09 → T08 → T06 → T05 → T04 → T03 → T02 순으로 revert(마이그레이션 파일 포함 — 충돌 없이 전부 깨끗하게 돌아갔다) |

순서와 결과(모두 `GET /api/operator/me`, 쿠키는 **처음 받은 파일 그대로**):

| 단계 | 명령 | 응답 |
| --- | --- | --- |
| ① 새 판·`CODEMIT_KIT_OPERATOR_LOGIN=legacy` 로 올리고 운영자 시드, 로그인으로 쿠키 A | `docker compose … up -d --no-deps --force-recreate backend` · `POST /api/operator/login` | `/api/health` 200 · 로그인 200 |
| ① 같은 판·`CODEMIT_KIT_OPERATOR_LOGIN=kit` 로 다시 올려 로그인으로 쿠키 B | 같음 | `/api/health` 200 · 로그인 200 · A 200 · B 200 |
| (a) 두 스위치 `legacy` 복귀 — 재시작만 | `up -d --no-deps --force-recreate backend`(환경변수 기본값) | A 200 · B 200 · 새 로그인 200 |
| (b) `kit_auth` 뺀 판 | 같음, `CODEMIT_REHEARSAL_SRC=<(b) backend/>` | A 200 · B 200 · 새 로그인 200 · 앱 쪽 로그인 감사(`auth.login.succeeded`)가 돌아와 행이 늘었다 |
| (c) 키트 전부 뺀 판, `kit_*` 표·`django_migrations` 잔여 행이 남은 DB | 같음, `CODEMIT_REHEARSAL_SRC=<(c) backend/>` | A 200 · B 200 · 새 로그인 200 · `django_migrations` 의 `kit_*` 잔여 행 14 · `kit_audit_event` 표 그대로 |

세 단계 모두 **운영자는 다시 로그인하지 않았다** — 처음 받은 쿠키 둘이 단계마다 200 이었다. (b)·(c) 에서 `migrate` 는 코드에 없는 적용 기록(`core 0012`·`accounts 0005`·`kit_*`)을 그대로 두고 지나갔고 앱은 정상으로 떴다.
이 기록은 시험이 아니라 리허설로 증명한 것이다 — 시험(`accounts/tests/test_kit_rollback.py`)은 그 판의 설정에서 세션이 산다는 것(`INSTALLED_APPS` 에서 앱을 빼는 것은 시험 안에서 못 한다 — 앱 레지스트리가 다시 채워져 스캔 등록이 겹친다)과
스위치가 `legacy` 면 `kit_*` 행 유무와 무관하게 응답이 같다는 것을 지킨다. 리허설을 다시 하려면 판을 만든 뒤 스크립트를 부른다. 끝나면 `sh docker/dev-env.sh down` 으로 dev 스택을 내린다(주 워크트리면 `--shared`).


## 개인정보 암호화 — 키트 `EncryptedField`(스펙 #1553 T12, 배포 A → B1 → B2a → B2b — 끝)

옛 칸(Fernet `*_encrypted`)에서 키트 `EncryptedField`(AES-256-GCM, 값 모양 `enc1:<kid>:…`, AAD = `앱.모델.열`) 새 칸(`*_sealed`)으로 신원을 옮긴다. **네 번의 배포**다 — 한 배포에서 읽기를 바꾸고 칸을 지우지 않는다(expand → migrate reads → contract, [마이그레이션](migrations.md)).

| 배포 | 무엇 | 상태 |
| --- | --- | --- |
| A (#1621) | 새 칸을 더하고 두 칸에 쓴다. 읽기 스위치 `CODEMIT_KIT_IDENTITY_READ`(`legacy`\|`kit`)와 그림자 불일치 지표 | 나갔다. 운영은 키 묶음이 들어 있고 스위치는 `kit` 이었으며 백필 점검은 0 이었다 |
| B1 (#1569, #1623) | 읽기·쓰기에서 옛 칸을 뺀다 — 새 칸에서만 읽고 쓴다. 스위치·불일치 지표를 걷고, 키 없이는 부팅하지 않는다. 칸은 그대로 둔다 | 나갔다. 백필 점검은 다섯 칸 모두 0 이었다 |
| **B2a** (#1569) | 옛 칸을 코드·모델 상태에서 지운다(`accounts 0008`·`verification 0004` — `SeparateDatabaseAndState`: DB 는 칸에 기본값 `''` 만 달고 남기고 상태에서만 `RemoveField`). 점검 명령 `backfill_kit_sealed --check` 와 백필 명령도 걷는다. **DB 칸은 남는다** | 나갔다 |
| **B2b** (#1569) | DB 에서 다섯 칸을 DROP 한다(`accounts 0009`·`verification 0005` — `RunSQL ALTER TABLE … DROP COLUMN IF EXISTS`, 상태 연산 없음). 옛 암호문이 DB 에서 사라진다 | 이 문서가 말하는 「지금」 |

| 모델 | 옛 칸(모델에도 DB 에도 없다 — B2b 가 DROP) | 새 칸(정본) | 마이그레이션 |
| --- | --- | --- | --- |
| `accounts.PhoneContact` | `phone_number_encrypted` | `phone_number_sealed` | `accounts 0006`(칸) · `0007`(백필) · `0008`(옛 칸을 상태에서 지움) · `0009`(옛 칸 DROP) |
| `verification.Verification` | `real_name_encrypted` · `birth_date_encrypted` · `ci_encrypted` · `di_encrypted` | `real_name_sealed` · `birth_date_sealed` · `ci_sealed` · `di_sealed` | `verification 0002`(칸) · `0003`(백필) · `0004`(옛 칸을 상태에서 지움) · `0005`(옛 칸 DROP) |

- **읽기·쓰기는 새 칸 하나다.** 모델의 속성(`phone_number`·`real_name`·`birth_date`·`ci`·`di`)이 새 칸을 읽고, setter(`phone_number`·`real_name`·`birth_date`·`set_ci`·`di`)가 새 칸에 쓴다. 값은 정규화·검증을 거친 문자열이다(생년월일은 ISO 문자열). 옛 칸은 모델에 없어 ORM 이 읽지도 쓰지도 건드리지도 못한다.
- **옛 칸은 DB 에도 없다.** B2b 가 다섯 칸을 DROP 했다 — 옛 암호문이 남은 곳이 없다(시험: `verification/tests/test_kit_identity_sealed_only.py` 의 「DB 에서 사라졌다」). 새 코드의 INSERT 는 처음부터 옛 칸을 싣지 않는다.
- **파기는 새 칸을 비운다.** `Seller.erase_contact()`(탈퇴)가 `phone_number_sealed` 를 비우고, `RetainedIdentity` 는 값을 지우는 경로가 없어 보존 만료(`retained-identity-purge` 스캔)가 **행을 지운다**(암호문이 함께 사라진다).
  거래가 있었던 사람의 `purge_identity` 는 보관 행을 setter 로 만든다. 옛 칸이 DB 에서 사라졌으니 옛 암호문은 어디에도 남지 않는다([개인정보](../legal/personal-data.md) 「저장」).
- **읽기 스위치는 없다.** `CODEMIT_KIT_PAYOUT_IDENTITY_READ` 는 `config/settings.py`·`docker/compose.prod.yaml`·`prod.env.example`·`deploy-check.env`·`.env.example` 에서 걷었다. 운영 `.env.prod` 에 줄이 남아 있어도
  컴포즈가 통과시키지 않고 설정이 읽지 않으니 부팅은 깨지지 않는다(시험: `tests/test_kit_privacy_settings.py`). 그림자 불일치 지표(`codemit_kit_payout_identity_read_*`)와 로그 `core.kit_payout_identity_mismatch` 도 없다.
- **`backfill_kit_sealed`(백필·`--check`)는 걷었다** — 견줄 옛 칸이 모델에 없다. 옛 마이그레이션(`payouts 0003`·`verification 0007`)이 부르는 `core.kit_privacy.backfill_sealed` 는 남겼다(마이그레이션 시점의 모델로 돈다).
- **`purge_identity` 는 키트 파기 훅에 걸지 않는다**(위). Fernet 키(`VERIFICATION_ENCRYPTION_KEY`)·`core/crypto.py` 는 남긴다 — 이제 Fernet 을 쓰는 곳은 `policies.runtime_settings`(`RuntimeSetting` 비밀 값)·
  `classroom`(강사가 등록한 인공지능 서비스 키 `classroom/api.py`·`classroom/scoring_connection.py`)·`payouts.services`(주민등록번호 `TaxIdentity`)다. `ci_hash`(HMAC)도 `core/crypto.py` 에 있다.

#### 운영 순서 — 3b

켜는 것은 운영 담당 몫이다. 1·2·3a 는 나갔고 3a 뒤 확인(`/api/health` 200·지급 연락처 제출 한 번·오류 수집 `DecryptionFailed`·`KitConfigError` 0)이 깨끗했다.

1. **3b 병합·배포.** 마이그레이션 `payouts 0005`·`verification 0009` 가 `DROP COLUMN IF EXISTS` 로 세 칸(`payouts_seller.phone_number_encrypted`·`verification_retainedidentity.{real_name,birth_date}_encrypted`)을 지운다.
   겹쳐 바꾸는 동안 옛 컨테이너(3a 판)도 새 스키마에서 돈다 — 3a 코드는 이 칸을 모르므로 호환 검사(`scripts/ci/migration_compat.py`)가 통과한다.
2. **`.env.prod` 의 `CODEMIT_KIT_PAYOUT_IDENTITY_READ=kit` 줄을 지운다.** 3a 부터 설정이 읽지 않고, 3b 뒤에는 되돌릴 2단계 판도 쓸 수 없다.
3. **배포 뒤 확인.** `/api/health` 200 · 지급 연락처 제출 한 번 · 오류 수집에 `DecryptionFailed`·`KitConfigError` 0.

#### 되돌리기

- **3b 뒤**: 이미지 되돌리기로는 옛 암호문이 돌아오지 않는다 — 칸이 DB 에서 사라졌다. 옛 암호문은 DB 덤프 복원으로만 되돌린다. 마이그레이션 되돌림은 칸을 NOT NULL·기본값 `''` 로 다시 더할 뿐 값은 못 되살린다.
  3a 판 이미지로는 돌릴 수 있다(3a 코드는 옛 칸을 모른다). 키트 칸은 멀쩡하다.

시험(T12c): `payouts/tests/test_kit_payout_identity_sealed_only.py`(모델에서 지워짐·DB 칸이 없음·새 칸에서만 읽고 쓰기·`update_fields`·파기·보관 만료·마이그레이션 시점 모델의 백필) ·
`tests/test_kit_privacy_settings.py`(남은 스위치 값 무시·키 없는 운영 부팅 거부) · `payouts/tests/test_seller_registration_recovery.py`·`test_operator_payout_queue.py`(전화번호 제출 여부를 SQL 로 묻는 두 곳).

시험(T12b): `verification/tests/test_kit_identity_sealed_only.py`(모델에서 지워짐·DB 기본값·키트 칸에서만 읽고 쓰기·파기) · `verification/tests/test_kit_sealed_columns.py`(봉인·마이그레이션·마이그레이션 시점 모델의 백필·키 분실) · `tests/test_kit_privacy_settings.py`(키 없는 운영 부팅 거부·남은 스위치 값 무시).

## 결제 어댑터·웹훅 대조 — 키트 `payments`(0.4.0) ↔ 앱 `TossPGAdapter`

스펙 #1553 T13(#1567). **대조만 했다 — 어댑터를 바꾸지 않았다.** 장부(`ledger`)·지급대행(`payouts`)은 대상이 아니다(스펙 E12). 키트 쪽 근거는 `spec/modules/payments.md`(`django-v0.4.0`), 앱 쪽은 `payments/api.py`·`payments/webhook_security.py`·`payments/adapters_toss.py`·`ledger/pg.py`.
이 앱은 `kit_payments` 를 설치하지 않았다(`INSTALLED_APPS` 에 없다) — 그래서 이 표는 「옮긴다면」의 지도이고, 켜진 것은 아무것도 없다.

| 계약 | 키트 `payments` | 앱 | 판정 |
| --- | --- | --- | --- |
| 웹훅 인증 | 엔드포인트마다 주소 토큰(`<id>.<비밀>`, 해시 비교, 틀리면 404) + 어댑터 서명(`verify_webhook`, 틀리면 401·보안 기록). 토스 상태 웹훅에는 서명 머리가 없다 — 주소 비밀이 인증이고 계정에 `WEBHOOK_SECRET` 이 있으면 `tosspayments-webhook-signature` 도 본다 | 고정 경로 `POST /api/payments/webhook`(`auth=None`) + 본문의 `signature`(HMAC-SHA256, 정본 `webhook_id:order_id:status`, 비밀 `PAYMENT_WEBHOOK_SECRET`, `hmac.compare_digest`). **DB 를 만지기 전에** 검증하고 틀리면 401. 실제 토스 상태 웹훅은 이 서명을 달 수 없다 — 이 입구는 Fake PG·내부 호출용이고 실물 토스의 정본은 승인(`confirm`) 뒤 조회(`query_status`)다 | **동등.** 서명 없이는 한 줄도 안 바뀐다. 앱의 서명에는 시각·재생 방지 창이 없다(포트원의 5분 창과 다르다) — 전이가 조건부 UPDATE 라 재전송이 무해하고, 서명은 비밀을 아는 쪽만 만든다. 두지 않는다 |
| 본문을 믿는가 | 아니다 — 본문은 「다시 조회하라」는 신호이고 상태·금액은 PG 재조회(`fetch`) 결과만 | **예였다** — 서명이 맞으면 본문의 `status` 로 분개를 남겼다. 비밀이 새면 돈이 오가지 않은 `paid` 가 가능했다 | **앱이 약했다 → 고쳤다(#1567).** 실물 PG 어댑터에서는 `query_status`·`query_refund_status` 가 본문과 같을 때만 반영한다. 다르면 409(변화 없음), 조회 실패는 502·503. Fake PG 는 조회를 건너뛴다 |
| 멱등 | 안정 `eventId` 를 `PaymentEvent` 로 막고(재조회 없이 버림), 없으면 매번 재조회하되 저장이 멱등 | 방어선은 `Payment.status` 조건부 UPDATE(`apply_vendor_outcome`)·환불은 `REFUND_REQUESTED` 에서만 전이 — 같은 웹훅 두 번·승인과 웹훅의 순서 뒤바뀜에도 분개는 한 번. `WebhookDelivery` 는 관찰용(unique 없음) | **동등.** 키트는 같은 id 의 재조회를 아끼고, 앱은 매번 상태 전이 한 번을 시도할 뿐이다 |
| 본문 크기·형식 | 64 KiB 상한, 알 수 없는 종류는 무시(200) | 스키마가 필드를 고정한다. `webhook_id`·`status` 길이는 제한이 없어 `WebhookDelivery` 열(64·16)보다 길면 DB 오류(500)였다 | **앱이 약했다 → 고쳤다(#1567).** 두 필드에 같은 길이 상한(422). 크기 상한은 Django 기본(2.5 MiB)에 맡긴다 — 서명 없이는 파싱 뒤에 거절될 뿐이라 따로 두지 않는다 |
| 결속 비교 | 저장 전 (상점·결제 id·주문 id·금액·통화·PG 거래 id)가 `Payment` 와 모두 맞아야 반영, 틀리면 `mismatch` 표시·운영 알림 | 승인 요청에 **우리 금액과 주문번호를 실어 보내고**(토스가 자기 기록과 대조해 틀리면 거절) 응답의 `status` 만 읽는다. 웹훅·승인 어느 쪽도 응답의 금액·통화를 다시 비교하지 않는다 | **키트가 더 엄격하다.** 앱은 토스의 대조에 기댄다 — 금액이 다른 승인은 토스가 거절하므로 지금 열린 구멍은 없다. 옮기면 키트가 맡는다 |
| 승인 응답 | 쓰기 응답을 믿지 않고 곧바로 재조회(`fetch`)해 그 결과를 돌려준다. 응답을 잃으면 `Uncertain` → 재조회로 확정 | 승인 응답의 `status` 를 읽고(`DONE`→paid, 거절 계열→failed, 모르는 상태는 예외), 응답을 잃으면(5xx·시간 초과·네트워크) `PGTimeoutError` → 호출자가 `query_status` 로 확정. `ALREADY_PROCESSED_PAYMENT` 는 「이미 성공」이라 조회로 확정, 404 조회는 `pending` | **동등한 규율**(둘 다 「모르면 조회」). 키트는 정상 응답에도 한 번 더 조회한다 |
| 쓰기 멱등 키 | 취소 등 쓰기 호출에 `Idempotency-Key`(환불 id 기반) | 키를 싣지 않는다. 환불은 **항상 전액**(ADR-0004)이고 `ALREADY_CANCELED_PAYMENT` 를 조회로 확정해 이중 환불이 없다. 승인에 키를 붙이면 같은 `orderId` 로 다른 `paymentKey` 를 다시 보내는 길이 막혀 지금 동작이 깨질 수 있다 | **고치지 않는다.** 이중 환불은 전액 취소의 성질과 `ALREADY_CANCELED` 처리가 막고 있다. 부분 환불이 생기면 그때 키를 도입한다(키트가 이미 한다) |
| 부분 환불·가상계좌 | 능력 `partial_cancel`·`virtual_account` | 지원하지 않는다 — `PARTIAL_CANCELED` 응답은 「기대한 전액이 아니다」로 예외 | 앱 범위 밖(참여자 0명 전액 환불만 — ADR-0004) |
| 외부 호출 | `core.outbound` 관문의 `configured` 전송기 — 비밀은 정확한 경로에만, 호스트·경로 고정 | `requests` 로 `https://api.tosspayments.com` 고정 주소를 직접 호출. 시간 초과 10초, 자격증명은 Basic 헤더 | **키트가 더 엄격하다**(관문이 어긋난 주소·재전송을 거부). 앱은 주소가 코드 상수라 열린 구멍은 없다 |
| fake 허용 | 바인딩이 없으면 암묵 `fake` — `DEMO_MODE`·`ALLOW_FAKE`·`TESTING` 밖에서는 해석이 거부된다(`kit_core.E152`). 운영 설정은 키 있는 자리 모두에 바인딩이 있어야 한다 | 명시 스위치 대신 **배포 대상**으로 가른다: `CODEMIT_DEPLOYMENT_TARGET=production` 에서 `PAYMENT_ADAPTER_MODE` 가 `fake` 또는 클래스명이 `Fake` 로 시작하면 부팅 거부(`config.settings`), 같은 판정을 `core.E002` 시스템 검사가 한 번 더 한다. 운영에서 `DJANGO_DEBUG=true` 도 부팅 거부, `PAYMENT_WEBHOOK_SECRET` 이 비면 `DEBUG=false` 에서 부팅 거부(dev 에서만 공개 고정 비밀) | **동등.** 키트는 「허용하는 세 스위치 밖이면 거부」, 앱은 「운영 대상이면 거부」다. 같은 결론이고 앱이 둘을 한 판정 함수(`is_fake_adapter_binding`)로 맞춘다 |
| 비밀·개인정보 | `pg_tid`·`raw`·웹훅 비밀이 응답·로그·감사에 안 나온다(허용 목록 `raw`, `mask_toss`) | `PaymentOut` 은 공개 모양만 낸다(`pg_tid`·`raw` 없음). 새 불일치 로그(`payments.webhook_pg_mismatch`)는 주문 id·두 상태만 남긴다 | **동등** |

### 옮길까 — 제안만 한다

**지금은 옮기지 않는 쪽을 권한다.** 앱 어댑터는 키트보다 약한 두 곳(본문 신뢰·열 길이)을 이번에 고쳤고 나머지 차이는 앱이 지금 안 쓰는 능력(부분 환불·가상계좌·포트원)이거나 토스가 대신 막아 주는 것이다. 옮기면 `Payment`·`WebhookDelivery`·환불 상태기계·`ledger.charges.apply_vendor_outcome` 가 걸린 에스크로 흐름(공모전 공개·원장 분개·환불 스캔)과 `kit_payments` 의 주문 해석기·`Payment` 모델이 두 갈래로 갈라 새 이중 기록이 생긴다. 옮길 이유가 생기는 날은 ① 부분 환불·가상계좌·포트원이 제품 요구가 될 때, ② 토스 쓰기 호출에 멱등 키가 필요해질 때(부분 환불), ③ `core.outbound` 관문을 앱 전체 규칙으로 삼기로 할 때다. 그때 별도 스펙으로 다룬다.
