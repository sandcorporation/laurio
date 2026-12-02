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
이 기록은 시험이 아니라 리허설로 증명한 것이다 — 시험(`tests/test_kit_rollback.py`)은 그 판의 설정에서 세션이 산다는 것(`INSTALLED_APPS` 에서 앱을 빼는 것은 시험 안에서 못 한다 — 앱 레지스트리가 다시 채워져 스캔 등록이 겹친다)과
스위치가 `legacy` 면 `kit_*` 행 유무와 무관하게 응답이 같다는 것을 지킨다. 리허설을 다시 하려면 판을 만든 뒤 스크립트를 부른다. 끝나면 `docker compose -f docker/compose.dev.yaml down` 으로 dev 스택을 내린다.

