# 운영 — admin 없음·백업·감시·로그·오류 수집·GlitchTip 자동 진단

`CLAUDE.md` 의 부록이다 — 거기서 앵커로 가리키고, 같은 「지금」을 말한다.

**Django admin 은 없다**(#46, ADR-0019). `/admin/` 은 마운트되지 않고 각 앱의
`admin.py` 도 없다.

사람이 판단하는 행위는 `/api/operator/*` 로만 한다. 그 API 에는 이제 화면이 있다
(`operator/`, #63) — 이의 심판·지급·정책·운영 설정(#922)·산출물 종류·카테고리(#231)·무료 공모전
개최 권한(#414, ADR-0048)·운영자 계정이 각각 한 화면씩이다. 화면이 없는 조작만
운영자가 HTTP 로 직접 친다.

**공모전 AI 키·모델을 바꾸는 길은 Operator 「운영 설정」(`/settings`, 상위 등급)이다**(#922, ADR-0075).
저장하면 재시작 없이 다음 호출부터 모든 프로세스가 새 값을 쓰고, 「연결 시험」으로 키를 먼저 확인할 수 있다.
`.env` 의 `OPEN_AI_API_KEY`·`LLM_OPENAI_MODEL`·`LLM_OPENAI_TEMPERATURE`·`LLM_REQUIREMENT_CHAT_OPENAI_TEMPERATURE`
는 **폴백**으로 남는다 — 화면에서 「지우기」하면 그 값으로 돌아간다. DB 값은 `VERIFICATION_ENCRYPTION_KEY` 로
암호화돼 있으니 그 키를 바꾸면 운영 설정의 키도 다시 넣어야 한다(복호화 실패 시 그 설정만 env 로 물러난다).

**공모전 AI 채점만 멈추고 켜는 길도 「운영 설정」이다**(#991) — `CONTEST_AI_SCORING` 에 `off` 를 저장하면 다음
실행부터 공모전 채점(`submission-scoring`)만 멈춘다. 완성도 리뷰(`submission-quality-review`)는 따로
`CONTEST_AI_QUALITY_REVIEW`(#1033)가 여닫는다 — 같은 방식으로 값이 없으면 꺼짐. 강의실 채점·마감
전이·알림은 그대로 돈다(처리기를 세우지 않는다). 멈춘 동안에는 시도 기록·실패 상한 0%·「입력 없음」 0% 가 하나도
생기지 않는다. **값이 없으면 꺼짐**이라 운영·staging 은 화면에서 `on` 을 저장해야 공모전 채점이 돈다(「지우기」도
꺼짐이다). beat 일정에는 남아 있어 재시작 없이 따른다. dev 는 compose 가 환경변수로 켠다.

**강의실 채점 재사용도 「운영 설정」이다**(#1287) — `CLASSROOM_SCORE_REUSE` 에 `on` 을 저장하면 같은 문제에서 같은
모델이 같은 프롬프트(소스·체크리스트·지침 전문)를 받은 이전 점수를 벤더 없이 그대로 쓴다(토큰 0, 플랫폼 자동 점수는
제외, 학생이 달라도 같은 문제 안이면 쓴다). 값이 없으면 꺼짐. 재사용한 점수는 판정 항목마다 `reused_from_score_id` 를
들고, 강사 화면에 「같은 제출 재사용」이 뜬다 — 학생 화면·응답에는 원본에 대한 것이 없다. 에이전트 채점 방식은 재사용하지 않는다. 두 걸음 채점은
프롬프트 대신 입력 지문(고를 수 있는 소스 전체·판단 항목·지시문, `ClassroomScore.input_fingerprint`, #1296)으로 찾는다.

**공모전 채점 벤더(OpenAI·Claude)도 「운영 설정」에서 고른다**(#994) — `LLM_SCORING_VENDOR`(값이 없으면 `openai`)와
`ANTHROPIC_API_KEY`·`LLM_ANTHROPIC_MODEL`(기본 `claude-sonnet-5-5`). 고른 벤더의 키가 비면 OpenAI 키가 없을 때와
같이 채점 시도를 남기지 않고 실패한다. **채점 방식은 `CONTEST_SCORING_METHOD`**(#1000, 값이 없으면 `single_call`) — `agent` 면
그 벤더의 CLI 에이전트(openai → Codex, anthropic → Claude Code)가 `agent-grader` 에서 박제본을 읽고 판정한다. **`anthropic` 은 2026-11-27 0시(KST)부터 저장된다**(#997) — 방침 5·6절이 공모전 제출물의 Anthropic 이전을
적은 개정의 시행일이 `settings.PRIVACY_POLICY_PLATFORM_ANTHROPIC_DATE` 이고, 그 전에는 거절된다. 기본값은 계속 `openai` 다.

**에이전트 채점 키 프록시 `llm-proxy`**(#998)는 backend 계열과 함께 배포되는 상주 프로세스다(내부 전용, 포트를
열지 않는다). 하루 비용 상한은 「운영 설정」의 `AGENT_SCORING_DAILY_LIMIT_USD`(값이 없으면 $20), 실행 하나의 예산은
발급 때 정한다(기본 $1). 넘은 요청은 429 와 이유(`run_budget`·`daily_limit`)로 거절되고 로그에
`llm-proxy: refused … code=…` 한 줄이 남는다. 토큰은 에이전트 채점기(#1000)와 채점 방식 비교 실험(#1246)만 발급하므로 `CONTEST_SCORING_METHOD` 가 `agent` 가 아니면(기본 `single_call`) 실험을 돌릴 때 말고는 아무것도 중계하지 않는다. 실험 토큰(용도 `experiment`)은 운영 상한이 아니라 `AGENT_EXPERIMENT_DAILY_LIMIT_USD`(기본 0 = 꺼짐)에 세고 넘으면 `experiment_daily_limit` 로 거절한다 — 절차는 `scoring-experiment.md`.

**에이전트 채점을 켜는 순서**(#1002, ADR-0082) — 배포해도 꺼져 있다. 순서를 지킨다: ① 키 — 고른 벤더의 `OPEN_AI_API_KEY`
(Codex) 또는 `ANTHROPIC_API_KEY`(Claude, 방침 시행일 2026-11-27 이후)를 「운영 설정」에 저장하고 「연결 시험」으로 확인한다.
`agent-grader`·`llm-proxy` 가 떠 있고(`deploy.md` 의 샌드박스 확인 줄) 하루 상한 `AGENT_SCORING_DAILY_LIMIT_USD` 가 알맞은지 본다.
② `CONTEST_SCORING_METHOD=agent` 를 저장한다. ③ 마지막에 `CONTEST_AI_SCORING=on`(완성도 리뷰도 돌리려면 `CONTEST_AI_QUALITY_REVIEW=on` 도). 켜기 전에 한두 건을 먼저 돌려 시도
기록(`AgentRun`, `GET /api/internal/agent-runs` 의 `source=contest` 줄)의 근거와 비용을 사람이 본다. 되돌리기는 거꾸로다 — `CONTEST_AI_SCORING`·`CONTEST_AI_QUALITY_REVIEW` 를 끄면 각 스캔이 멈추고,
`CONTEST_SCORING_METHOD=single_call` 이면 다음 채점부터 한 번 호출이다(이미 매긴 Score 는 그대로). 보류된 제출은 0% 가
아니라 Score 없이 남고 `release_scoring_hold` 로 풀 때까지 스캔이 집지 않는다(위 「채점 보류」). `agent-grader` 는 내부 네트워크라 밖에서 직접 부르지 않는다.

데이터는 이렇게 훑는다:

```bash
cd backend && uv run python manage.py shell      # ORM 으로 조회
docker compose -f docker/compose.dev.yaml exec db psql -U codemit -d codemit
```

**서버 DB 백업은 앱이 하지 않는다 — `sandcorp-backup` 컨테이너가 한다**(2026-11-01, #857). 저장소
`sandcorporation/sandcorp-backup` 의 README 가 일정·보관 위치·**복원 절차**를 말한다(oracle 이 매일 04:30 에
`codemit-prod-db-1` 을 `pg_dumpall` 해 OCI restic 과 home `/data/backups/oracle` 두 곳에 둔다). 앱의
옛 백업(celery beat `core.backup_database`, `DB_BACKUP_*`, `DatabaseBackup`)은 걷었고, 비공개 버킷
비공개 버킷(`STORAGE_BUCKET`)의 옛 `db-backups/` 객체는 지우지 않고 그대로 둔다(삭제는 대표가 따로 정한다). backend
이미지에 `postgresql-client-17` 도 더는 없다. **손으로 쓰는 beat 항목은 `config/celery.py` 의
`SCHEDULED_JOBS` 한 자리뿐이다.** 이와 별개로 **prod 배포는 적용할 마이그레이션이 있을 때 migrate 직전에
한 번 더 덤프한다** — oracle 의 배포 디렉터리 `.jenkins-prod-dumps/` 에 최근 3개(custom 형식, 600)를
둔다([배포](deploy.md), #839). 그 덤프의 복원은 이렇게 한다:

```bash
pg_restore --clean --if-exists --no-owner -h <host> -U codemit -d codemit <덤프 파일>
```

첫 Operator 는 관리 명령으로 만든다 — `createsuperuser` 는 쓰지 않는다(ADR-0018·0019):

```bash
cd backend && uv run python manage.py create_operator <아이디> --superuser
```

보류된 공모전 채점(#986 — 「코드 아님」을 뺀 소스가 모델 컨텍스트를 넘어 벤더를 부르지 않은 제출, 시도 기록이
`SourceOverBudgetHold:` 로 시작한다 / #1000 — 에이전트 판정이 받아들이는 조건에 두 번 다 어긋난 제출, `AgentScoringHold:`)은
저절로 끝나지 않는다. 에이전트 보류의 사유와, 받아들였지만 필수 전부 충족·전부 미충족이라 한 번 더 볼 판정은
`GET /api/internal/agent-runs`(내부 인증, 강의실 실행도 `source=classroom` 으로 함께)가 보인다. 보고 정하면 푼다 — 소스 보류는 실린 만큼으로 채점하고, 에이전트 보류는
다음 스캔이 에이전트를 다시 부른다(조건은 그대로다). 다시 어긋나면 `CONTEST_SCORING_METHOD` 를 `single_call` 로 돌려 푼다 —
Score 없는 제출은 배분 컷라인에서 빠지므로 심사기간 안에:

```bash
cd backend && uv run python manage.py release_scoring_hold <제출 id> [<제출 id> …]
```

**`/api/health` 는 db·redis·워커를 본다**(#949). 예전에는 늘 `{"status":"ok"}` 라 db·redis·celery-worker·
grader 가 죽어도 200 이었다. 지금은 `SELECT 1`(statement_timeout 1초)·redis `PING`(소켓 1초)과, backend 에
`HEALTH_REQUIRED_WORKERS=celery,grader,beat`(compose.prod 의 backend 만)가 있을 때 세 신호를 본다.
하나라도 실패면 **503 `{"status":"error","failed":["db"|"redis"|"celery"|"grader", …]}`**, 정상이면 200
`{"status":"ok"}`. 호스트·버전·예외 원문은 내지 않는다. 신호는 celery-worker(beat 포함)·grader 프로세스 안의
**별도 스레드**(`core/heartbeat.py`)가 15초마다 redis 키 `codemit:heartbeat:<역할>`(TTL 90초)을 갱신하고
`/tmp/codemit-heartbeat` 의 mtime 을 만진다 — 채점 한 건이 LLM 을 오래 기다려도 멈추지 않는다. 컨테이너
healthcheck(celery-worker·grader)는 그 파일이 90초 안에 갱신됐는지만 본다. 스레드가 산다는 신호지 태스크
소비를 증명하지는 않는다. **`beat` 신호(#1344)**는 스레드가 아니라 beat 가 30초마다 쏘는 작업(`core.beat_heartbeat`)이 worker 안에서 돌 때
갱신한다(redis 키 TTL 120초, 파일 `/tmp/codemit-heartbeat-beat`) — worker 는 살아 있고 beat 만 죽으면(`-B` 는 같은 컨테이너) 이 신호만 끊겨
`/api/health` 가 503 `failed:["beat"]`, celery-worker healthcheck 도 120초 뒤 unhealthy 다. 30초 주기·120초 한도는 틱 셋을 놓친
뒤에야 울리게 한 값이다(한 틱이 worker 가 바빠 밀려도 거짓 경보가 없다). 개발·CI 는 요구하지 않는다. **`?scope=ready`** 는 db·redis 만 본다 — 배포 롤링·`deploy.sh health`·세 앱의
`/healthz` 프로브가 이것을 쓴다(워커가 죽어도 api 가 배포에서 빠지지 않게). 공개 도메인의 **`https://<도메인>/api/health`**(공개 앱
`app/api/health/route.ts`, GET 만)가 backend 의 전체 점검(워커 포함)을 돌려준다 — 외부 감시(Gatus)용. 코드는 200·503
만, 본문은 `status`·`failed`(알려진 점검 이름만)로 걸러 내고, backend 에 못 닿으면 503 `failed:["backend"]`. `/healthz` 는
`?scope=ready` 그대로다(롤링·부팅 가드). 개발·CI 스택은
`HEALTH_REQUIRED_WORKERS` 가 비어 워커를 요구하지 않는다. 되돌리려면 compose 의 그 환경변수 한 줄을 지운다.

**살아 있는지는 oracle 의 Prometheus 가 본다**(2026-09-21). 그 전에는 **prod 가 죽어도
아무도 몰랐다** — GlitchTip 은 오류가 **도착해야** 아는 장치라 프로세스가 죽거나 디스크가
차서 응답을 못 하면 조용하다. 감시 스택은 **이 저장소 밖**이다: oracle 의
`/server/prometheus`(별도 compose — Prometheus 30일·Grafana·node-exporter·cadvisor, work 같은
다른 호스트도 같이 보는 공용 스택)에 사람이 손으로 둔다. Jenkins·GlitchTip 과 같은 취급이다.

- **무엇을 보나**: blackbox 프로브 3개(prod 의 공개 앱 `/contests`·강의실 `/login`·
  운영자 앱) — `/contests` 는 서버 렌더링이 백엔드를 불러야 200 이라 **백엔드·DB 생존까지**
  본다. 호스트 지표는 세 호스트(oracle·home·work)의 node-exporter, 컨테이너 재시작은 oracle
  의 cadvisor(**prod 만** — home 는 CI 러너와 배포가 컨테이너를 늘 만들고 지워 재시작이
  정상이다).
- **언제 울리나**(`prometheus/alerts.yml`, 12개): 응답 없음 2분 · home 호스트 다운 2분 ·
  루트 디스크 85%(경고)/95%(위험) · 가용 메모리 10% 미만 5분 · 스왑 90% 이상, 그리고 아래
  「LLM 채점」의 `codemit-llm` 그룹 6개. `codemit-containers` 그룹(컨테이너 재시작)은 지금 규칙이
  비어 있다. prod 는 `critical` 이다(예전에는 staging 이 `warning` 이었다).
- **어디로**: Alertmanager 가 **빌드 알림과 같은 Discord 채널**로 보낸다(채널을 늘리면 안
  보는 채널이 생긴다). 웹훅은 `alertmanager/discord_webhook`(chmod 600)에만 있고 설정
  파일에는 없다 — 바꾸려면 그 파일 한 줄을 고친다(재시작 불필요, 보낼 때마다 읽는다).
- **감시자가 prod 위에 있다는 사각지대**는 GlitchTip(home) 의 uptime 모니터가 교차로 본다 —
  oracle 이 통째로 죽으면 Prometheus 도 같이 죽기 때문이다. 반대로 home 가 죽으면 위
  `HostDown` 이 잡는다. 서로가 서로를 본다.
- **한 화면에서 본다** — Grafana 대시보드 **「Codemit prod」**(`/d/codemit-prod`, 저장소 밖
  `/server/prometheus/grafana/dashboards/codemit-prod.json` 을 프로비저닝이 30초마다 다시 읽는다).
  줄 다섯이다: 서비스 생존(프로브·지금 울리는 경보) · prod 백엔드 요청(초당·상태코드·지연
  p50/95/99·5xx 비율·경로별 상위) · 호스트 자원 · prod 컨테이너(메모리·재시작) · prod 로그(서비스별
  줄 수·오류·**요청 id 로 찾기** — GlitchTip 오류의 `request_id` 태그 값을 맨 위 입력칸에 넣는다).
  호스트 일반 지표는 원래 있던 node-exporter·cadvisor 대시보드가 맡으므로 여기에는 codemit 에만
  있는 것을 둔다. **오류 패널은 우리 서비스만 본다** — 처음에 「exception」으로 넓게 걸었더니
  OpenSearch 의 JVM 기동 인자(`-XX:+ShowCodeDetailsInExceptionMessages`)가 걸려, Django JSON 의
  ERROR 이상·파이썬 `Traceback`·Celery `: ERROR/` 로 좁혔다.
- **닿는지 확인하는 법**: Alertmanager 에 시험 경보를 넣는다(`POST /api/v2/alerts`, 3분 뒤
  해소 메시지가 한 번 더 온다). 2026-09-21 에 그렇게 확인했다 — 발송 1·실패 0.

**호스트 재부팅 때 세 앱은 backend 가 듣기를 기다렸다가 뜬다**(#869, 오류 75·83). 재부팅이면
도커 데몬이 `restart: unless-stopped` 컨테이너를 `depends_on` 을 지키지 않고 한꺼번에 올린다.
backend 는 collectstatic 과 gunicorn 때문에 8000 을 듣기까지 컨테이너 시작 뒤 **약 36초**
(2026-11-04 측정, 앱 Ready 뒤 16.9초)가 걸려 BFF 재시도 예산(15.75초)을 넘겼고, 그 틈에 들어온
요청이 500 이었다. 그래서 frontend·operator·classroom 이미지의 진입점
(`docker/entrypoint/wait-for-backend.cjs`)이 `CODEMIT_API_BASE_URL` 의 `/api/health?scope=ready`
가 HTTP 응답을 줄 때까지(상태 코드는 보지 않는다) `node server.js` 를 띄우지 않는다 — 그동안
앱 포트는 닫혀 있어 프록시가 연결 거부로 받는다. **상한은 `CODEMIT_BACKEND_WAIT_SECONDS`
(기본 120초, 0 이면 대기 없음)** 이고, 넘기면 로그 한 줄(`[entrypoint] backend 가 … 안에
응답하지 않는다`)을 남기고 앱을 그대로 띄운다 — backend 가 죽어 있어도 앱은 뜨고(예전처럼
BFF 가 재시도 뒤 오류를 낸다), 끝없이 매달리지 않는다. 배포 때 앱 교체는 backend 가 이미
듣고 있어 첫 시도에 끝난다(dev 측정: 대기 없음 0.36초 → 있음 0.34초).

**컨테이너 로그는 무제한으로 쌓이지 않는다**(2026-09-21). 도커 기본 json-file 은 크기
제한이 없어 home 에는 이 저장소 밖의 컨테이너 로그가 319M·106M 쌓여 있었다. 두 배포
compose 의 서비스 11개 전부에 `x-logging`(20MB × 5개)을 걸었다 — **다음 배포의 컨테이너
교체부터** 적용된다. 두 호스트의 `/etc/docker/daemon.json` 에도 같은 기본값을 써 두었지만
**데몬이 다시 떠야 읽힌다** — 두 호스트 모두 `live-restore` 가 꺼져 있어 데몬 재시작이 곧
전 컨테이너 재시작이라 일부러 하지 않았다(다음 재부팅·도커 업그레이드 때 적용된다).
**prod 로그는 배포해도 남는다 — 30일**(2026-09-21). 컨테이너를 바꿔 끼우면 그 로그
파일도 지워지므로, 예전에는 배포 한 번이 사후 진단을 끊었다. 지금은 oracle 의 같은 감시
스택에 **Loki**(30일, 메모리 상한 1GB)와 수집기 **Alloy**(도커 소켓으로 `codemit-prod-*`
컨테이너만 따라간다)가 있어, 로그가 나오는 대로 Loki 로 간다. Grafana 의 Loki 데이터소스에서
`{service="backend"}`·`{container="codemit-prod-events-1"}` 처럼 찾는다(라벨은 `container`·
`service`·`env`). home 는 CI 러너가 컨테이너를 늘 만들고 지워 모으지 않는다.

**배포 환경에서 Django 가 찍는 로그는 한 줄 JSON 이고, 요청마다 id 가 붙는다**(2026-09-21).
gunicorn 자신의 줄(워커 기동 등)과 Celery 자신의 줄은 각자 포맷 그대로다 — 그 둘은 Django 의
LOGGING 을 지나지 않는다.
`config/settings.py` 의 LOGGING 이 배포 여부(`IS_DEPLOYED_ENVIRONMENT`)로 포매터를 고른다 —
prod 는 `core.json_logging.JsonFormatter`(`time`·`level`·`logger`·`message`·
`request_id`, 예외는 같은 줄의 `exc`), dev 는 지금처럼 사람이 읽는 한 줄 포맷이다. Loki 에서는
`{service="backend"} | json | request_id="…"` 로 한 요청의 줄만 뽑는다.

- **요청 id 는 세 곳에 같은 값이다**(`core/request_id.py`): 그 요청 동안의 **모든 로그 레코드**
  (필터가 아니라 레코드 팩토리가 붙여 어느 핸들러로 가든 빠지지 않는다), **GlitchTip 태그**
  `request_id`, **응답 헤더** `X-Request-ID`. 그래서 GlitchTip 오류 하나에서 태그 값을 복사해
  Loki 로 그 요청의 앞뒤 로그를 찾는다. 앞단이 모양이 맞는 `X-Request-ID`(영숫자·`._-`, 64자
  이하)를 주면 그대로 잇고, 아니면 새로 만든다 — 모양만 막아 로그 주입을 끊는다.
- **id 는 요청이 완전히 끝날 때(`request_finished`) 지운다** — 미들웨어가 돌아올 때 지우면,
  Django 가 4xx·5xx 경고(`django.request` 의 「Not Found」 등)를 **체인이 끝난 뒤에** 찍기
  때문에 사후 진단에서 제일 먼저 찾는 그 줄이 id 없이 나간다(실제로 테스트가 그렇게 잡았다).

**요청 없는 연결이 워커를 묶는다 — backend 는 gthread 워커로 돈다**(2026-10-15, #725).
예전 sync 워커는 연결 하나를 받으면 요청 머리가 올 때까지 그 연결에 묶여 다른 연결을 받지
못했다. BFF 의 undici 가 남긴 빈 연결(#723, `docs/ops/ci.md`)이 워커 수만큼 쌓이면 그동안
아무도 응답을 못 받았다(prod 포함). 지금은 `config/gunicorn.conf.py` 가 `worker_class =
"gthread"`·`threads = 4` 를 두고 prod·PR CI 둘이 모두 그 파일을 `-c` 로 읽는다(워커
수만 compose 에 — 둘 다 4). 빈 연결은 스레드 하나만 쥐고 주 루프는 계속 받는다.
`tests/test_gunicorn_idle_connections.py` 가 실제 gunicorn 으로 빈 연결을 워커 수만큼 쥔 채 다음
요청이 1초 안에 오는 것을, `--worker-class sync` 로 덮으면 묶이는 것을 함께 본다.

- **남는 틈**: gunicorn 26 은 새 연결이 데이터를 보내지 않으면 스레드를 **5초**(코드 고정값)
  쥐다가 폴러로 넘긴다. 워커는 스레드가 다 차도 연결을 계속 받아 줄 세우므로, 한 워커에 빈
  연결이 4개 몰리면 그 워커가 받은 요청은 그만큼 기다린다.
- **`timeout = 30` 의 뜻이 바뀌었다**: sync 에서는 요청 하나가 30초를 넘기면 워커를 죽였지만,
  gthread 의 주 루프는 요청과 상관없이 1초마다 살아 있다고 알리므로 이제는 주 루프가 멈춘
  워커만 거둔다. 요청 안의 벤더 호출(공모전 채점·요구사항 대화·채점 모델 시험 호출)은 제
  타임아웃 20초를 따로 들고, `call_internal` 은 30초에 부른 쪽이 끊는다. 요청 안의 SQL 문은
  `core/db_timeouts.py` 가 `statement_timeout` 25초·`lock_timeout` 5초로 끊는다(#745 — 문마다
  `SET LOCAL` 을 함께 실어 트랜잭션 모드 풀러에서도 그 문에만 걸린다. celery 태스크 본체·관리
  명령·마이그레이션에는 걸리지 않지만, **요청으로 도는 내부 HTTP 스캔(`/api/internal/scans/*`)과
  e2e 시드에는 걸린다** — 스캔이 잠금을 5초 넘게 기다리면 500 이고 태스크는 재시도하지 않아 다음
  beat 로 밀린다. 그게 정상인 스캔은 지금 없다(#747). 값은
  `CODEMIT_REQUEST_STATEMENT_TIMEOUT_MS`·`CODEMIT_REQUEST_LOCK_TIMEOUT_MS`).
  같은 접두가 **`jit = off`** 도 건다(#958) — 한 번도 ANALYZE 되지 않은 작은 표 탓에 계획 비용
  추정이 부풀면 몇 ms 짜리 문이 실행마다 JIT 컴파일에 2초를 썼다(「내 공모전」 2행에 2.2초).
  요청 밖(celery 태스크 본체·관리 명령)은 서버 기본값(`jit = on`) 그대로다.
  끊긴 요청은 500 이고 GlitchTip 에 `OperationalError: canceling statement due to statement
  timeout`(잠금이면 `… due to lock timeout`)으로 잡힌다. 10초를 넘긴 요청 수는
  `sum(rate(codemit_http_request_duration_seconds_count[5m])) - sum(rate(codemit_http_request_duration_seconds_bucket{le="10.0"}[5m]))`
  — 히스토그램은 끝난 요청만 세므로, 끝나지 않고 걸린 요청은 여기에 안 보인다.
- **`keepalive = 5`**: sync 는 응답마다 연결을 닫았지만 gthread 는 살려 둔다. 서버가 BFF 의
  undici(쉬는 연결을 4초 뒤 버린다, Node 22 기본값)보다 먼저 닫으면 막 닫힌 연결에 요청이 실려
  `other side closed` 로 떨어지므로 서버가 더 길게 둔다. 쉬는 연결은 스레드를 쥐지 않는다.
- **세 앱의 `/healthz` 는 전역 fetch 로 backend 를 치지 않는다**: 프로브가 3초에 끊기면 undici 가
  끊긴 연결 자리에 다음 요청용 연결을 곧바로 새로 맺어 두고 그 연결은 요청 없이 4초 열려 있다
  (Node 22·26 모두 실제 소켓으로 쟀다, `connection: close` 머리는 fetch 가 무시한다). backend 가
  느릴수록 빈 연결이 늘어 더 느려지는 되먹임이라, 프로브는 `@codemit/bff-shared` 의
  `probeBackendHealth`(`node:http`, 연결 풀 없음)로 친다 — 끝나거나 끊기면 그 연결을 닫는다.
- **DB 연결 셈**: 스레드마다 Django 연결이 하나고 `CONN_MAX_AGE` 가 0 이라 요청이 끝나면 닫는다.
  모두 트랜잭션 모드 pgbouncer 를 거친다.

  | 쓰는 쪽 | prod | 근거 |
  | --- | --- | --- |
  | backend(워커 × 스레드) | 4 × 4 = 16 | 예전 sync 는 4 |
  | celery-worker(prefork) | 2 | `--concurrency 2`(#859, 전에는 미지정 → 코어 수 4). beat 는 이 안에서 `-B` 로 돈다 |
  | grader DB 스레드 | 1 | |
  | events(ASGI) | 따로 세지 않았다 | 스트림을 여는 요청만 DB 를 쓴다 |
  | **풀러 클라이언트 상한** | `max_client_conn` 200 | `docker/pgbouncer/docker-entrypoint.sh` |
  | **풀러 → DB 서버 연결** | `default_pool_size` 20 | PostgreSQL `max_connections` 기본 100 안 |

  클라이언트 쪽 최악(모두 동시에)은 prod 약 22 로 200 에 한참 못 미친다. 서버 연결 20 은
  트랜잭션 동안만 쓰이므로(`ATOMIC_REQUESTS` 없음, 쿼리마다 자동 커밋) 동시에 DB 안에 있는
  스레드가 20을 넘을 때만 풀러가 줄 세운다 — 오류가 아니라 대기다.
- **스레드 안전성**(2026-10-15 판정): 요청 경로의 가변 상태는 모두 Redis(호출 상한
  `classroom/mcp.py` 의 `cache.add`+`incr`, 조회수 `contests/view_tracking.py`)·잠금이 있는
  LocMem(채점 모델 시험 호출의 통과 기록)·스레드 로컬(`core/events.py` 의 커밋 뒤 발행)·요청마다
  만드는 객체(요구사항 대화 어댑터, `safe_outbound` 의 `requests.Session`)에 있다. 지표는
  prometheus_client 가 값마다 잠그고 multiprocess 파일은 pid 단위라 같은 워커의 스레드가 함께
  쓴다. Sentry 사용자 표시는 SDK 의 요청별 격리 범위(contextvars)에 들어간다. 모듈 수준 가변
  전역은 테스트 전용 `FakeEventBus._queues`(배포는 Redis 버스) 하나다.

**prod 백엔드의 요청량·지연·상태코드는 `/metrics` 로 나간다**(2026-09-21, `core/metrics.py`).
**대시보드용**이다 — 경보는 걸지 않는다(5xx 는 GlitchTip 이 이미 울린다).

- **내부 이름으로 온 요청에만 답한다** — Host 가 `INTERNAL_SERVICE_HOSTS`(`backend`·`events`)가
  아니면 404(존재를 알려주지 않는다). 공개 프록시는 공개 도메인을 Host 로 넘기고, 세 앱의 BFF
  허용목록에 이 경로가 없고, 백엔드 포트는 호스트 127.0.0.1 에만 열려 있다 — 세 겹 중 이
  파일이 마지막 하나를 지킨다. 감시 스택은 compose 네트워크 안에서 `backend:8000` 으로 긁는다 —
  그래서 oracle 의 prometheus 컨테이너가 **prod 네트워크(`codemit-prod_default`)에도 붙어 있다**.
  그 동안에는 prod 에서 `docker compose down` 을 하면 그 네트워크를 지우지 못한다는 경고가 난다
  (배포는 `up -d` 만 써서 영향이 없다). 배포 직후 요청이 가장 많은 경로는 헤더 알림 벨의
  `api/notifications/unread-count` 폴링이었다(2026-09-21 실측) — 백엔드 부하를 볼 때 첫 자리다.
- **gunicorn 워커 넷을 합산한다**(워커 안의 스레드는 pid 가 같아 한 파일을 함께 쓴다) — prod compose 가 backend 에만 `PROMETHEUS_MULTIPROC_DIR`
  를 주고 뜰 때마다 비우며, 죽은 워커 정리는 `config/gunicorn.conf.py` 의 `child_exit` 가
  한다(워커가 각자 카운터를 들면 긁을 때마다 무작위 워커 하나의 값이 와서 튄다). 워커 넷에
  40번 보낸 뒤 긁으면 세 번 모두 같은 합계가 나오는 것을 실측으로 확인했다.
- **라벨은 URL 패턴이다, 실제 경로가 아니다** — `resolver_match.route`(`api/contests/
  <int:contest_id>` 꼴)로 세고 맞지 않은 요청은 `unmatched` 하나로 모은다. 실제 경로를 쓰면
  공모전 수만큼 시계열이 생긴다.

**LLM 채점 호출은 지표·호출별 로그·경보로 본다**(2026-10-14, #585, `core/llm_metrics.py`). 벤더로 나가는
왕복은 `OpenAIScoringAdapter.score`(동기)·`score_async`(grader) 두 곳뿐이고 공모전·강의실이 둘 다
거기를 지나므로 계측도 거기 하나다.

- **지표**(prod 에서 긁는다). 라벨은 닫힌 집합이다 — 제품 `classroom`·`contest`, 모델(호환 서버의 자유
  문자열 모델은 `custom` 하나로 접는다), 결과. **클래스·제출·강사 id 는 라벨에 없다**(시험이 못 박는다):
  - `codemit_llm_calls_total{product,model,result}` — 결과는 `ok`·`timeout`·`rate_limited`·
    `quota_exhausted`·`auth`·`server_error`·`other`. 새로 판정하지 않고 기존 예외 계층을 옮긴다(401·403→
    `auth`, 429 `insufficient_quota`→`quota_exhausted`, 그 밖의 429→`rate_limited`, 5xx→`server_error`,
    타임아웃→`timeout`). **호환 서버의 읽기 타임아웃은 `other` 로 센다**(안전한 바깥 호출이 `response_failed` 로
    접어 던진다) — OpenAI 직접 호출의 타임아웃은 `timeout`.
  - `codemit_llm_call_duration_seconds{product,model}` — 히스토그램, 버킷 0.5~240초(강의실 벤더 한도 180초).
  - `codemit_llm_tokens_total{product,model,direction}` — `input`·`output`(벤더 `usage`).
  - `codemit_llm_in_flight{product}` — 지금 벤더 응답을 기다리는 호출 수(게이지). grader 에서는 비동기
    동시성 그대로다(전역 상한 64).
  - `codemit_llm_queue_wait_seconds{product="classroom"}` — 「큐에 넣은 시각」(`scoring_queued_at`, 즉시 채점·
    스캔이 찍는다) → grader 가 임대를 집은 시각. 공모전에는 큐 시각이 없어 이 지표가 없다.
- **여러 프로세스는 어디서 합산하나 — 호출이 도는 곳이 둘이고 각자 한 번에 긁힌다.**
  ① 강의실 채점은 **grader 한 프로세스(asyncio)** 안이다 → `manage.py grader` 가 `CLASSROOM_GRADER_METRICS_PORT`
  (prod compose 9102, 호스트에 열지 않음)로 작은 `/metrics` 를 열고 프로세스 하나의 값을 그대로 낸다 — 합산할
  것이 없다. ② 공모전 채점은 Celery 가 아니라 **내부 API 를 부른 gunicorn 워커**(`scoring/api.py` 의 스캔
  엔드포인트)에서 돈다 → 위 `/metrics` 의 `PROMETHEUS_MULTIPROC_DIR` 합산이 그대로 태운다. 게이지는 `livesum`
  이라 죽은 워커의 값은 더하지 않는다. Celery 워커는 벤더를 부르지 않아 노출이 없다.
- **호출별 로그**(Loki): 호출마다 `codemit.llm` 로거가 한 줄 JSON 을 남긴다 — `product`·`class_id`·`problem_id`·
  `submission_id`(공모전은 `contest_id`)·`model`·`reasoning_effort`·`duration_seconds`·`input_tokens`·
  `output_tokens`·`total_tokens`·`result`·`error_class`·`error_status`·`error_type`·`error_code`.
  grader 의 줄은 `{service="grader"} | json | logger="codemit.llm"`, 공모전은 `{service="backend"}` 로 찾는다.
  `result != "ok"` 는 WARNING. 오류 `type`/`code` 는 벤더가 고정된 값만 쓰는 열거형이고 **프롬프트·소스·응답
  본문·키·벤더의 `error.message` 는 어떤 필드에도 없다**(시험이 비밀 문자열이 줄에 없음을 못 박는다).
  예) 크레딧 소진 429 를 가려내려면 `| json | result="quota_exhausted"`.

**대시보드·경보·긁기 대상은 저장소 밖(oracle `/server/prometheus`)에 2026-10-14 에 적용했다** — 아래가 들어간
그대로다. 바꾸기 전 파일은 같은 자리에 `*.bak-20261014-*` 로 남겼다. 대시보드는 「prod 백엔드 요청」과 「호스트 자원」
사이의 「LLM 채점」 줄이고, 경보는 `alerts.yml` 의 `codemit-llm` 그룹(6개)이다. 고칠 때는 이 절과 그 파일을 같이 고친다.
**같은 여섯 규칙을 #830 부터 codemit 이 직접 검사해 디스코드로 보낸다**(아래 「운영 경보」) — `alerts.yml` 의
그룹을 걷는 것은 저장소 밖 일이라 대장이 맡는다. 걷기 전까지는 두 곳에서 울릴 수 있다. 일곱째 규칙
`ClassroomGraderUnreachable`(#1318)은 codemit 검사에만 있다 — 에이전트 실행기 호출은 prometheus 지표를 내지 않는다.

1. **긁기 대상**(`prometheus.yml`) — grader 는 prod 네트워크의 `grader:9102` 다(prometheus 컨테이너가 이미
   `codemit-prod_default` 에 붙어 있다). 백엔드 대상은 이미 있어 공모전 지표는 따로 할 일이 없다. grader 는
   배포 때마다 새 컨테이너가 되므로 서비스 이름(`grader`)으로 긁는다.

   ```yaml
     - job_name: codemit-grader
       metrics_path: /metrics
       static_configs:
         - targets: ["grader:9102"]
           labels: { env: prod, service: grader }
   ```

   배포한 뒤 한 번 `curl -s http://grader:9102/metrics | grep codemit_llm_` (prometheus 컨테이너 안에서)로 줄이
   나오는지 본다.
2. **「Codemit prod」 대시보드 패널**(「LLM 채점」 줄, 패널 PromQL):
   - 결과별 호출률(누적 막대): `sum by (product, result) (rate(codemit_llm_calls_total[5m]))`
   - 응답 시간 p50 / p95: `histogram_quantile(0.5|0.95, sum by (le, product) (rate(codemit_llm_call_duration_seconds_bucket[5m])))`
   - 토큰률: `sum by (product, direction) (rate(codemit_llm_tokens_total[5m]))`
   - 동시 채점: `sum by (product) (codemit_llm_in_flight)`
   - 큐 대기 p95: `histogram_quantile(0.95, sum by (le) (rate(codemit_llm_queue_wait_seconds_bucket[5m])))`
3. **경보 규칙**(`prometheus/alerts.yml` 의 `codemit-llm` 그룹, 기존 Discord 채널로). 임계값 근거:

   ```yaml
   - name: codemit-llm
     rules:
       - alert: LLMTimeoutRatioHigh
         expr: |
           sum(increase(codemit_llm_calls_total{result="timeout"}[15m]))
             / sum(increase(codemit_llm_calls_total[15m])) > 0.2
           and sum(increase(codemit_llm_calls_total{result="timeout"}[15m])) >= 2
         for: 5m
         labels: { severity: warning }
         annotations: { summary: "LLM 채점 호출의 20% 이상이 타임아웃 (15분)" }
       - alert: LLMQuotaExhausted
         expr: sum(increase(codemit_llm_calls_total{result="quota_exhausted"}[10m])) > 0
         labels: { severity: warning }
         annotations: { summary: "채점 키의 크레딧이 소진된 호출이 있다 — 강사가 충전해야 풀린다" }
       - alert: LLMRateLimited
         expr: sum(increase(codemit_llm_calls_total{result="rate_limited"}[10m])) >= 5
         labels: { severity: warning }
         annotations: { summary: "벤더 빈도 제한 429 가 10분에 5건 이상" }
       - alert: LLMAuthRejected
         expr: sum(increase(codemit_llm_calls_total{result="auth"}[30m])) > 0
         labels: { severity: info }
         annotations: { summary: "채점 키 거부(401·403) — 해당 강사의 키 상태가 거부됨으로 옮겨졌다" }
       - alert: ClassroomScoringQueueSlow
         expr: |
           histogram_quantile(0.95, sum by (le) (rate(codemit_llm_queue_wait_seconds_bucket[10m]))) > 300
           and sum(rate(codemit_llm_queue_wait_seconds_count[10m])) > 0
         for: 10m
         labels: { severity: warning }
         annotations: { summary: "강의실 채점 큐 대기 p95 가 5분을 넘는다 (10분 지속)" }
       - alert: GraderMetricsDown
         expr: up{job="codemit-grader"} == 0
         for: 3m
         labels: { severity: warning }
         annotations: { summary: "grader 지표를 못 긁는다 — grader 가 죽었으면 강의실 채점이 멈춘다" }
   ```

   **임계값 근거.** 타임아웃은 한 건이 180초라 호출이 적으면 낱개 하나로도 비율이 튀므로(12-01 1/3 경보, #1548) timeout 2건 이상일 때만, 15분
   창에서 20% 와 5분 지속을 둔다(#581 의 타임아웃 몰림이 이 모양이었다). 크레딧 소진은 **한 건도 정상이
   아니다** — 그 클래스는 확인 간격(`QUOTA_RECHECK_INTERVAL`)마다 한 건씩만 다시 쳐서 경보가 반복돼도 시끄럽지
   않다. 빈도 제한은 `RATE_LIMIT_UNCOUNTED_ATTEMPTS`(60)번까지 실패에 세지 않아 조용히 쌓이므로 10분 5건에서
   먼저 본다. 큐 대기는 정상일 때 grader 폴링 간격(0.5초)과 동시성(64) 안쪽이라 초 단위이고, 벤더 한도가
   180초이므로 p95 300초는 「한 바퀴 이상 밀렸다」는 뜻이다. 모두 시작값이다 — 첫 일주일 값을 보고 조인다.

**같은 LLM 채점 지표가 1분 집계로 DB 에도 쌓여 운영자 콘솔 `/ops` 에 보인다**(2026-10-30, #827, 앱
`ops_metrics`). oracle 의 prometheus·grafana 스택을 콘솔로 옮기는 첫 단계라, 전환 기간에는 위 prometheus
계측을 **지우지 않고 나란히** 둔다.

- **기록.** 호출이 끝날 때(`llm_metrics._Call.finish` 뒤)와 grader 가 큐 대기를 잴 때, 그 분(UTC 분 시작
  epoch 초)의 Redis 해시 `ops:<종류>:<분>` 에 한 번의 왕복(Lua 하나)으로 더한다 — 동기 경로는 redis-py,
  grader 는 `redis.asyncio`. 종류는 `llm`(필드 `<product>|<model>|<result>|<n·ms·in·out·b<i>>`)과
  `llmq`(`<product>|<n·ms·b<i>·max_inflight>`)다. 라벨은 위와 같은 닫힌 집합이고 히스토그램 경계도 같은
  상수다. Redis 는 기존 인스턴스의 **DB 3**(`OPS_METRICS_REDIS_URL`, compose 가 준다), 키 TTL 은 사흘
  (`OPS_METRICS_KEY_TTL_SECONDS`). **Redis 가 실패해도 채점은 막히지 않는다** — 그 기록을 버리고 실패가
  이어지는 동안 `codemit.ops_metrics` 경고를 한 번 남긴다. 소켓 한도는 0.25초다.
- **옮기기.** celery beat 가 매분 `ops_metrics.flush_minutes` 를 돌려 **닫힌 분**(지금 분보다 앞선 분)의
  해시를 `LlmMinute`·`LlmQueueMinute` 행으로 옮긴다. 해시를 읽고 지우는 것이 원자적(`MULTI` 안의
  `HGETALL`+`DEL`)이라 두 번 돌아도 두 배가 되지 않고, DB 에는 더하므로 분이 닫힌 뒤 늦게 닿은 기록도 같은
  행에 합쳐진다. DB 쓰기가 실패하면 읽은 값을 해시에 되돌린다.
- **보관.** 매일 03:40(서울) `ops_metrics.purge_old_minutes` 가 90일(`OPS_METRICS_RETENTION_DAYS`)보다 오래된
  행을 지운다.
- **grader 생존 신호.** grader 가 30초마다 `ops:heartbeat:grader` 에 epoch 초를 쓴다(TTL 10분). 같은 때에
  지금의 동시 채점 수를 그 분의 최댓값 후보로 남긴다.
- **읽기.** `GET /api/operator/ops-metrics?range=1h|24h|7d`(운영자 전원) 가 결과별 호출 수·지연 p50/p95·토큰·
  큐 대기 p95·동시 채점 최댓값을 합계와 시간대 버킷(1분·15분·1시간)으로 낸다. 분위수는 버킷에서 prometheus
  `histogram_quantile` 과 같은 선형 보간으로 계산한다. 지금 분은 아직 옮기지 않아 기간의 끝은 지금 분의 시작이다.
- **요청 지표(#828).** `core.metrics.MetricsMiddleware` 가 prometheus 와 나란히 요청마다 메서드 · URL 패턴
  (`resolver_match.route`, 맞는 것이 없으면 `unmatched`) · 상태코드별 수와 지연 칸(prometheus 와 같은 경계)을
  `ops:req:<분>` 에 더한다. `/metrics` 는 세지 않는다. **요청 경로에는 Redis 왕복이 없다** — 프로세스 안 버퍼에
  더하고(미들웨어가 더하는 시간 약 2µs), 배경 스레드가 5초(`OPS_METRICS_REQUEST_FLUSH_SECONDS`)마다 분 하나에 Lua
  한 번으로 보낸다. 요청마다 보내면 왕복이 116~300µs 이고 Redis 가 패킷을 삼키면 0.25초가 요청마다 붙어서다.
  워커가 정상으로 내려가면 gunicorn `worker_exit` 훅이 남은 버퍼를 보내고, SIGKILL·OOM 이면 마지막 5초 이하를
  잃는다. 보내기가 실패하면 그 묶음을 버린다. 옮긴 행은 `RequestMinute`, API 의 `requests` 영역이 초당 요청·
  상태코드별 수·5xx 비율·지연 p50/p95 를 합계와 버킷으로, 경로별 상위 10(수와 p95)을 합계로 낸다 — DB 가
  `date_bin` 으로 접어 기간이 길어도 쿼리 둘이다.
- **운영 경보(#830, `ops_metrics.alerts`).** celery beat 가 매분 `ops_metrics.check_alerts` 를 돌린다(밀려 55초를
  넘긴 것은 버린다). 규칙과 「지속」(연속으로 참인 검사 수):

  | 규칙 | 조건 | 지속 |
  | --- | --- | --- |
  | `LLMTimeoutRatioHigh` | 15분 timeout 2건 이상 그리고 timeout ÷ 전체 > 20% | 5회 |
  | `LLMQuotaExhausted` | 10분 `quota_exhausted` > 0 | 1회 |
  | `LLMRateLimited` | 10분 `rate_limited` ≥ 5 | 1회 |
  | `LLMAuthRejected` | 30분 `auth` > 0 | 1회 |
  | `ClassroomScoringQueueSlow` | 10분 강의실 큐 대기 p95 > 300초(대기가 있을 때) | 10회 |
  | `GraderDown` | grader 생존 신호가 180초 넘게 없음(키가 없어도) | 1회 |
  | `ClassroomGraderUnreachable` | 15분 `grader_unreachable` > 0 — 강의실 채점이 에이전트 실행기나 그 모델 호출 프록시에 닿지 못함(#1318·#1326) | 1회 |

  **입력은 DB 집계 행 + 아직 옮기지 않은 Redis 분 해시다.** 「N분」 창은 지금 분(쓰는 중)과 그 앞의 N−1 개
  닫힌 분이다 — 지금 분을 넣어야 `> 0` 규칙이 첫 거부가 난 그 분에 울리고(flush 를 기다리면 1분 늦다),
  N−1 개만 더해야 부분인 지금 분과 합쳐 N분을 넘지 않는다. 분마다 DB 행과 Redis 해시를 **둘 다** 더해 flush
  가 아직 못 옮긴 분과 이미 옮긴 분에 늦게 닿은 기록을 함께 센다(`take` 가 원자적이라 두 번 세지 않는다).
  Redis 를 읽지 못하면 DB 만 본다(경고 로그). 상태는 규칙마다 `AlertState` 한 행(상태 firing/resolved ·
  연속 참 횟수 · 시작 · 마지막 확인 · 해소 · 값 · 기준 · 아직 못 보낸 알림)이다. 울리기 시작할 때
  `🔥 [Codemit] <규칙> 발생 — 값 · 기준 · <CODEMIT_OPERATOR_ORIGIN>/ops`, 해소될 때 `✅ [Codemit] <규칙> 해소 —
  <지속 시간> 지속` 을 **한 번씩** 보낸다 — 이미 울리는 규칙은 다시 보내지 않는다. 전송이 실패하면 경고 로그를
  남기고 다음 검사가 다시 보낸다. 「발생」이 닿기 전에 해소되면 둘 다 버린다. 웹훅(`OPS_ALERT_DISCORD_WEBHOOK_URL`)이
  비면 보내지 않고 상태만 기록한다. 둘째 알림 목적지(`OPS_ALERT_NOTICE_WEBHOOK_URL`, #1364)가 있으면 같은 본문이 나란히 간다 — 디스코드가 실패해도 가고, 다음 검사의 디스코드 재시도에는 다시 가지 않는다(알림마다 한 번). 겹쳐 돈 검사는 advisory 잠금을 못 잡아 건너뛴다. 지금 울리는 목록은 같은
  `GET /api/operator/ops-metrics` 의 `alerts`(기간과 무관)로 콘솔 `/ops` 맨 위 패널에 보인다.
- **발송 실패 경보(#1123, `ops_metrics.notification_dispatch_alert`).** 스캔 `notification-dispatch-alert`(5분 주기)가 같은 `AlertState`·디스코드 길로 규칙 둘을 본다 — `notification-dispatch-failures`(최근 창 안 실패 이력 ≥ 문턱)와 `notification-zero-reach`(한 알림 유형이 최소 건수 이상인데 성공 이력 0). 기본값: 창 60분(`NOTIFICATION_ALERT_WINDOW_MINUTES`), 실패 문턱 5건(`NOTIFICATION_ALERT_FAILURE_THRESHOLD`), 수신자 0 최소 3건(`NOTIFICATION_ALERT_ZERO_REACH_MIN`). 발생·해소를 한 번씩만 보내고 웹훅이 비면 조용하다. 글에는 건수·채널·알림 유형만 있고 수신자·주소는 없다.
- **운영 스위치 경보(#1221, `ops_metrics.switch_alert`).** 운영 스위치(`policies.runtime_settings` 의 `switch` 종류 — 지금
  `CONTEST_AI_SCORING`·`CONTEST_AI_QUALITY_REVIEW`, 앞으로 더해질 것 포함)가 바뀐 채 오래 남으면 매일 10:00(서울)
  `ops_metrics.check_switch_alert_daily` 가 같은 디스코드 길(`OPS_ALERT_DISCORD_WEBHOOK_URL`, 비면 보내지 않는다)로 **하루 한 번**
  묶어 보낸다. 대상: (가) 지금 값이 기본값과 다르다, (나) 마지막 변경이 on → off 다(끈 값이 기본값과 같아도 잡는다 — 11-19
  완성도 리뷰를 끈 채 이틀을 몰랐다). 둘 다 **마지막 변경 뒤 N 일**(운영 설정 `SWITCH_ALERT_AFTER_DAYS`, 기본 2)이 지나야 한다.
  글: 키·라벨·지금 값/기본값·마지막 변경 시각(서울)·운영자 계정 id — 이름·이메일은 없다. **멈추는 길은 운영자 앱 설정 화면의
  「이대로 둔다」**(상위 등급) — 변경 이력에 `ack`(누가·언제)로 남고, 그 뒤 새 변경(저장·지우기)이 오면 효력을 잃고 다시 대상이 된다.
  일부러 켜 둔 스위치는 이것으로 조용해진다. 전송이 실패하면 경고 로그만 남고 다음 날 다시 대상이다. 판정은 `policies.switch_watch`.
- **느린 경로 경고(#971, `ops_metrics.slow_route_check`).** 요청 지표(`RequestMinute` + 아직 옮기지 않은 Redis 분)를
  **경로(메서드 + URL 패턴)마다** 보고, 느리면 디스코드가 아니라 **GlitchTip 에 `warning` 경고**를 올린다 — 자동 진단이
  집는다(아래 「GlitchTip 자동 진단」). 판정은 순수 함수 `ops_metrics.slow_routes` 하나다(재생 스크립트도 같은 함수).

  | 판정 | 언제 | 창 | 조건 | 해소 |
  | --- | --- | --- | --- | --- |
  | 1분 | `check_alerts` 안(같은 잠금) | 지금 분 + 앞 29분 | 3건 이상 · 중앙값 ≥ 1초 · 평소 중앙값 × 5 이상 | 60번(1시간) 연속 괜찮을 때 |
  | 하루 | 매일 00:10(서울) `ops_metrics.check_slow_routes_daily` | 어제(서울) 하루 | 1건 이상 · 나머지 같음 | 다음 날 괜찮을 때 |

  「평소」는 창 바로 앞 14일의 같은 경로다(평소가 없는 새 경로는 울리지 않는다). 중앙값은 요청 시간 칸
  (`core.metrics.DURATION_BOUNDS`)을 보간한 근삿값이다. 평소 대비로 보는 까닭: 원래 느린 경로(LLM·업로드)가
  울리지 않게, 제외 목록을 손으로 들지 않게. 전체 평균을 쓰지 않는 까닭: 하루 몇 건짜리 경로가 묻힌다
  (`api/contests/mine` 이 11-11 부터 2초대였는데 아무도 몰랐다, #958). 하루 판정은 그런 경로(1분 창에 3건이
  안 모이는)를 잡는 몫이다. 수치는 운영 기록(10-30~11-19)에 돌려 정했다 — `scripts/slow_route_replay.py`
  (운영 DB 는 읽기 전용으로 내보낸다, CSV 는 저장소에 넣지 않는다). 그 기간 1분 판정 6번·하루 판정 2번
  울렸고, contests/mine 은 둘 다 잡혔다(하루 11-17 00:10, 1분 11-19 17:38).

  상태는 경로마다 `AlertState` 한 행(`slow-route:<경로>`·`slow-route-daily:<경로>`, 운영자 「경보」 목록에는
  나오지 않는다). **울리기 시작할 때 한 번만** 보낸다 — 해소는 보내지 않는다(SDK 로는 이슈를 닫을 수 없다).
  지문은 `["slow-route", "<메서드> <URL 패턴>"]` 이라 1분·하루 판정이 같은 경로를 보면 이슈 하나에 모이고,
  해소 뒤 다시 울리면 같은 이슈에 이벤트가 붙는다(해결된 이슈면 GlitchTip 이 다시 연다). 메시지는
  `느린 경로 GET api/contests/mine — 중앙값 2.17초, 평소 40ms의 54배 (최근 30분 6건)`, 태그 `alert=slow-route`·
  `slow_route`·`slow_route_check=realtime|daily`, 맥락 `slow_route`(중앙값·평소·배수·요청 수·기간·기준). URL 패턴
  (`resolver_match.route`)과 수치뿐이다 — 실제 경로·사용자는 없다.

  `manage.py slow_routes` 는 지금(30분)과 어제의 판정을 찍기만 한다(상태·전송 없음). `--send-sample` 은 지문
  `["slow-route", "sample"]`·태그 `slow_route_sample=1` 인 시험 경고 하나를 올린다(DB 에 쓰지 않는다) — 자동 진단이
  집는지 볼 때 쓰고, 진단 세션은 이것을 보면 「집혔다」만 보고하고 멈춘다. 끄려면 `check_alerts` 의
  `slow_route_check.check_realtime` 한 줄과 beat 항목 `ops-metrics:slow-routes-daily` 를 뺀다.

**로그 소음 둘을 걷었다**(2026-09-21, Loki 로 처음 보였다). pgbouncer 가 트랜잭션 모드에서
연결·끊김마다 한 줄씩 **시간당 492줄**(prod 전체의 절반 가까이)을 찍어 `log_connections`·
`log_disconnections` 를 껐다(분당 stats 줄은 남긴다). 그리고 모을 정적 파일이 없어 `STATIC_ROOT`
가 만들어지지 않자 WhiteNoise 가 프로세스마다 `No directory at` 경고를 찍어, settings 가 빈
디렉터리를 만든다.

**오류는 자체 GlitchTip 으로 모인다**(2026-09-16). 예전에는 백엔드 로그가 컨테이너
stdout 에만 남고 세 앱에는 오류를 받을 자리조차 없어(`error.tsx` 도 없었다), 배포된
5xx 가 아무도 모르는 채로 며칠 났다. 지금은 Sentry SDK 로 보내는데 받는 쪽이
sentry.io 가 아니라 **우리가 띄운 GlitchTip**
(주소는 `GLITCHTIP_URL`·DSN 이 가리킨다, 저장소 밖에서 사람이 띄웠다)이다 — 수업
제출물·이름·이메일을 다루는 서버라 오류 본문이 바깥 업체로 나가지 않는 편이 낫다.
프로젝트는 **앱마다 하나**(backend·frontend·operator·classroom)고 DSN 도 그만큼 있다.

- **DSN 이 없으면 꺼진 채로 돈다** — dev·CI 는 주지 않는다. 그래서 테스트가 네트워크를
  치지 않고, 잊고 배포해도 부팅은 막히지 않는다(오류 수집이 없어도 서비스는 돌아야
  한다). `SENTRY_DSN_BACKEND`·`SENTRY_DSN_FRONTEND`·`SENTRY_DSN_OPERATOR`·
  `SENTRY_DSN_CLASSROOM` 을 `.env.prod` 가 채운다(`docker/prod.env.example` 에
  자리가 있다). 세 앱은 compose 가 그 줄을 실행 env `CODEMIT_PUBLIC_SENTRY_DSN` 으로 넣고,
  서버 초기화는 그것을 읽고 브라우저는 루트 레이아웃이 넘긴 같은 값을 쓴다(#711,
  `<앱>/lib/public-config.ts`) — 한 줄이라 브라우저와 서버가 갈리지 않고, 바꾸면 배포가
  컨테이너를 다시 띄우는 것으로 끝난다(이미지를 다시 굽지 않는다). 다시 띄울지는 `deploy.sh plan` 이
  떠 있는 컨테이너의 설정 해시와 견줘 정하고, 견주지 못하면 그 이유를 로그에 남기고 다시 띄운다(#727).
- **첫 요청에서 루트 레이아웃이 죽으면 브라우저 쪽은 보내지 않는다**(#727). `app/global-error.tsx` 는
  클라이언트 컴포넌트라 공개 설정을 실을 수 없어 브라우저 Sentry 가 DSN 없이 꺼져 있다 — 그 오류는
  서버 `onRequestError` 가 올리므로 잃는 것은 브라우저 쪽 사본뿐이다.
- **백엔드 이미지 하나로 도는 다섯 프로세스 전부가 켜진다** — `settings.py` 가 부르는
  `core.observability.configure_sentry()` 한 줄이라 gunicorn·events(ASGI)·celery
  worker·beat·관리 명령이 모두 같은 설정을 받는다.
- **보내지 않는 것**: 세션 리플레이와 성능 추적을 켜지 않았다(GlitchTip 은 리플레이를
  아예 받지 못하고, 리플레이는 화면을 통째로 녹화해 개인정보가 함께 나간다). 사용자
  식별은 **내부 id 하나**뿐이고(`accounts.middleware`·`core.operator_auth` 가 붙인다)
  이메일·IP·요청 본문·쿠키는 보내지 않는다. **세 앱에서는 그 약속을 `sendDefaultPii:
  false` 가 지키지 못했다**(#460, 2026-09-18) — 서버 쪽 `onRequestError` 경로로 올라온
  이벤트에는 요청이 그대로 붙어 `codemit_access`·`codemit_refresh` JWT 가 **평문으로**
  나갔다(refresh 수명 14일이라 그 값 하나로 로그인이 된다). 지금은
  `lib/observability/sentry-options.ts` 의 `beforeSend`(`scrubSensitiveRequestData`)가
  쿠키·요청 본문을 통째로 지우고, **헤더는 차단 목록**이다 — `CREDENTIAL_HEADERS`
  (`cookie`·`set-cookie`·`authorization`·`proxy-authorization`·`x-internal-token`·
  `x-operator-origin`, 대소문자 무시)만 지우고 나머지 헤더는 그대로 보낸다. 백엔드
  `core.observability._CREDENTIAL_HEADERS` 와 같은 목록이다. **차단 목록이라 자격증명을
  싣는 헤더를 새로 만들면 두 자리(세 앱의 사본과 백엔드)에 함께 더해야 한다** — 빠뜨리면
  그 값이 GlitchTip 에 평문으로 실린다. 세 앱의 여섯 진입점이 전부
  `buildSentryOptions` 를 지나므로 그 한 자리가 서버·브라우저 양쪽을 덮고, 두 앱의
  `sentry-options.test.ts` 가 그 동작을 고정한다(운영자 앱은 테스트 파일이 없다).
  **백엔드는 스택 프레임의 지역 변수를 보내지 않는다**(#590, 2026-10-06) — Python SDK 의
  기본값은 프레임마다 지역 변수를 싣는데, 그 길로 강사 OpenAI 키(채점 경로의 `raw_key`·
  `headers`), `X-Internal-Token`(`call_internal`), 이용자 로그인 토큰(요청 객체)이 평문으로
  나갔다(GlitchTip 오류 67~91, 사람이 지웠다). 이름 목록으로 골라 지우지 않고
  `include_local_variables=False` 로 통째로 끄며, `core.observability.before_send` 가
  쿠키·요청 본문·인증 헤더(`Authorization`·`X-Internal-Token` 등, SDK 기본 필터는
  `X-Internal-Token` 을 모른다)와 프레임 변수를 보내기 직전에 한 번 더 지운다.
  잃은 진단 정보는 채점·스캔·제출 진입점이 **식별자만**(클래스·문제·제출 번호, 채점
  모델, 스캔 이름) 태그·컨텍스트로 메운다(`tag_error_scope`) — 그리고 `request_id` 태그로
  Loki 로그를 찾는다. `backend/core/tests/test_observability_secrets.py` 가 운영과 같은 설정에
  전송만 흉내 내 「보내질 이벤트에 키·토큰이 없다」를 고정한다. 세 앱의 Node SDK 는
  지역 변수를 기본으로 싣지 않는다(`includeLocalVariables` 기본 꺼짐). **의도한 4xx 도 보내지 않는다** — 422·404·
  403 은 우리가 일부러 내는 응답이라, 그걸 다 보내면 진짜 5xx 가 소음에 묻힌다
  (`core.observability.drop_expected_error`, `backend/core/tests/test_observability.py` 가
  그 규칙을 고정한다). **`manage.py shell` 로 손으로 친 명령의 예외도 보내지 않는다**
  (#893, GlitchTip 오류 107) — 이벤트 스택에 Django `shell` 명령 프레임이 있으면
  `drop_expected_error` 가 버린다. 다른 관리 명령·웹·celery 는 그대로 보낸다.
  **남의 코드가 던진 것도 보내지 않는다**(#471, 2026-09-20) —
  브라우저 확장의 콘텐츠 스크립트가 던진 예외를 전역 핸들러가 잡아 강의실 프로젝트로
  보냈고, 하루 만에 prod 미해결 목록이 그 예외 하나로 통째로 찼다(GlitchTip 오류
  62·63, 합쳐 14건). 그 프레임은 `app:///` 로 시작하지만 `/_next/` 아래가 아니다 —
  `app:///` 는 SDK 가 오리진을 떼어낸 흔적이지 우리 번들이라는 뜻이 아니다
  (`chrome-extension://<id>/…` 도 같은 모양이 된다). 지금은 `beforeSend` 가
  **스택이 전부 `/_next/` 밖인 브라우저 이벤트**를 버린다 — 스택이 아예 없거나
  이름 없는 프레임이 섞인 것은 **남긴다**(교차 오리진의 `Script error.` 를 잃지
  않으려고 좁게 막았다). 서버 이벤트는 이 판정을 받지 않는다: 그 프레임은
  `.next/server`·`node_modules` 라 함께 보면 우리 서버 오류가 통째로 버려진다 —
  그래서 여섯 진입점이 `buildSentryOptions` 에 자기가 어느 쪽인지(`"browser"`·
  `"server"`)를 적는다.
- **어느 커밋에서 났는지가 release 태그다** — `deploy.sh` 가 배포하는 커밋 SHA 를
  `SENTRY_RELEASE` 로 내보내고, compose 가 백엔드 환경변수와 세 앱의 `CODEMIT_PUBLIC_SENTRY_RELEASE`
  로 넘긴다(#711 — 앱의 release 도 이제 실행 env 다). 그래서 위 「최신 이벤트의 release 가 수정을
  포함하는가」 판정이 배포 커밋으로 선다. #707 이 이미지에 「빌드 문맥을 마지막으로 바꾼 커밋」을
  굽던 임시 결정은 거뒀다 — release 가 빌드 인자가 아니니 문맥 해시와 엮이지 않는다. 코드가 안 바뀐
  앱은 `deploy.sh` 가 다시 띄우지 않으므로 그 앱의 release 는 그 앱을 마지막으로 띄운 배포 커밋이다.
  소스맵은 올리지 않는다(프론트 스택은 압축된 이름으로 보인다).
- **닿는지 확인하는 법**: 설정이 틀려도 조용히 아무 일도 안 일어나는 것이 오류 수집의
  기본 실패 모양이라, 배포 뒤 한 번 쏴 보고 GlitchTip 에서 눈으로 본다.

```bash
# home 안에서 ssh oracle
ssh oracle 'docker exec codemit-prod-backend-1 python manage.py sentry_smoke'
```

**모델 단가 표 대조 알림은 GlitchTip 경고로 간다**(2026-10-28, #798). 매일 04:10(서울) beat 가
`classroom.check_price_drift` 를 돌려 `classroom/scoring_cost.py` 의 `PRICES` 를 LiteLLM 단가 파일과
견주고, (a) 최근 7일 채점에 쓰였는데 표에 없는 모델 (b) 상대 차이 1% 초과 (c) 파일을 못 받음·형식 바뀜이면
`PriceDriftAlert` 경고 하나를 보낸다(지문 `["price-drift", 종류]`, 태그 `alert=price-drift` — 같은 종류는 이슈
하나로 묶인다). 다 맞으면 로그 한 줄뿐이다. 오류 수집기가 꺼진 dev·CI 에서는 바깥에 나가지 않는다. **표는
자동으로 고치지 않는다** — 사람이 공식 가격 페이지를 보고 고친다. 자동 진단은 예외 이름으로 이것을 거른다.

**그 오류를 에이전트가 집어 진단한다**(2026-09-18, 지금 모양은 2026-11-07·11-19).
Orca automation 「GlitchTip prod 오류 진단」이 매분 precheck 를 돌려 **prod 의 미해결·미클레임
오류 하나**를 고르고(프로젝트 slug 가 `codemit-` 인 것만 — 같은 GlitchTip 조직에 다른 서비스의
프로젝트도 있다), 집힌 것이 있을 때만 이 머신에 세션을 띄운다(워크트리는 실행마다 새로,
`origin/main` 기준). **지금 도는 것은 저장소 밖에 있다**(`orca automations list` 로 실측, 2026-11-19):

| | 지금 도는 것 | 저장소 |
| --- | --- | --- |
| precheck | `ops-shared/glitchtip/pick.py --service codemit --project-prefix codemit- --repo <주 체크아웃>` (서비스 공용, 같은 조직의 다른 서비스 자동화 여섯도 이것을 쓴다) | 없다 — 저장소의 사본(`scripts/glitchtip_pick.py`)은 걷었다(#981) |
| 지시서 | automation 의 프롬프트(`ops-shared/glitchtip/codemit-prompt.md` 와 같은 꼴) | `.claude/skills/glitchtip-triage/` — 지시서가 1·2단계만 따르라고 한다 |
| 상태 자리 | `~/.sandcorp/glitchtip/codemit/` 의 `current.json`·`regressions.json`·`reported.json`(세션이 쓰는 24시간 묶기 장부)·`lock` | 옛 `~/.codemit/glitchtip-*` |
| 보고 | 운영 담당 Orca 메일(`scripts/notify-ops.sh`) — **GitHub 티켓은 열지 않는다** | 옛 모드는 티켓 |

**대장 경유 모드**(2026-11-07 대표 결정): 자동화 세션은 **진단만** 한다 — 스킬의 1단계(이벤트 읽기)와
2단계(영역이 무엇으로 정해졌는지 읽기)만 따르고, 코드 수정·커밋·push·PR·티켓·GlitchTip 상태 변경·운영 쓰기를
하지 않는다. 수정 지시는 대장이 조율자에게 따로 내린다. 아래 불릿은 **고르는 규칙·토큰·재발 판정**의 근거(공용
`pick.py` 도 그대로 쓴다)와, **사람이 직접 스킬을 부를 때의 옛 전 단계 모드**(재현·수정·티켓·PR)를 함께 말한다 —
「세션」이 고치고 티켓을 연다는 서술은 후자다.

**진입 스크립트(#1252).** precheck 도 세션도 주 체크아웃(`~/workspace/codemit`)에서 도는데 그것을 따라잡는 장치가 없어 26커밋 묵은 코드를 읽은 적이 있다. precheck 를 `scripts/automation-run.sh glitchtip-triage --ok 0,1 -- <pick.py 명령>` 으로 감싸면 체크아웃을 `origin/main` 으로 따라잡은 뒤 부르고(더럽거나 앞선 체크아웃은 건드리지 않고 대장에게 알린다), `--ok` 밖의 종료 코드는 대장 메일함에 드러난다 — 「제보 전달」 자동화와 같은 장치다(`docs/ops/feedback-relay.md`). `--ok` 는 `pick.py` 가 정상으로 쓰는 코드에 맞춘다(없음·있음 둘이면 0,1). 설정 바꾸기(`orca automations edit`)는 조율자 몫이다.

**precheck 의 정본은 `ops-shared` 판 하나다**(저장소의 사본과 그 시험은 #981 에서 걷었다 — 고쳐도 자동화에 닿지 않는데 맞는 것처럼 보였다). 공개 저장소 CI 는 `ops-shared` 를 볼 수 없어 판정 시험도 저장소에 없다 — 시험은 `ops-shared/glitchtip/tests/test_pick.py` 에 있고 고치는 것은 대장 몫이다. 이 저장소의 코드가 걸려 있는 것은 하나뿐이다: 의도된 예외 이름 목록 `DELIBERATE_EXCEPTION_TYPES`(`PriceDriftAlert`) — 예외 이름을 바꾸면 대장에게.

- **고르는 쪽과 판단하는 쪽을 가른다.** 이슈 제목·스택트레이스는 공개 DSN 으로 누구나
  넣을 수 있는 값이다. 무엇을 집을지와 GlitchTip 쓰기는 스크립트가 끝내고, 세션에는
  읽기 전용 토큰(`GLITCHTIP_TOKEN`)만 준다 — 인젝션된 텍스트가 이슈 상태를 바꾸거나
  코멘트를 남길 길이 없다. 쓰기 토큰은 `GLITCHTIP_TOKEN_FOR_AUTOMATION`(스코프
  `event:write` 하나, 루트 `.env`)이고 `project:read` 를 **일부러 안 줬다**.
- **다만 읽기 토큰은 한 자리를 흘린다.** `list_alerts`(REST 로는
  `/projects/{org}/{project}/alerts/`)가 **Discord 웹훅 URL 을 평문으로 돌려준다** —
  읽기 토큰으로는 열리고 쓰기 토큰으로는 403 이다(둘 다 실측, 2026-09-18). 스코프를 더
  가른 토큰을 만들지 않고, 스킬의 「하지 않는 것」이 그 경로를 명시적으로 금지하는 쪽을
  골랐다(세션이 쓰는 경로는 `issues/{id}` 아래 셋뿐이다). 토큰을 더 쪼개려면 `event:read`
  만 가진 세 번째 토큰을 GlitchTip 화면에서 만들어 `GLITCHTIP_TOKEN` 을 그것으로 바꾼다.
- **읽기 토큰은 `~/.claude/settings.json` 의 `env` 에 있다**(저장소 밖, chmod 600) — 그래야
  automation 이 띄우는 세션에도 붙는다. 셸 프로필에 두면 비대화형 셸에서 안 읽힌다.
  `.mcp.json` 은 그 값을 `${GLITCHTIP_TOKEN}` 으로 **참조만** 한다(GlitchTip 6.2.6 의 내장
  MCP, 도구 17개) — 그래서 그 파일은 커밋돼도 비밀이 없다. MCP 가 안 붙어도 세션은 같은
  일을 curl 로 한다.
- **「손 댔다」는 GlitchTip 코멘트다.** 이슈 목록 응답의 `numComments` 가 그 값이라 목록
  API 한 번으로 갈리고, 사람이 같은 사실을 GlitchTip 화면에서 본다. 새 상태 상자를 만들지
  않았다. **판정은 내용이 아니라 개수다** — 쓰기 토큰으로는 코멘트를 달 수만 있고 읽을
  수 없다(`GET issues/{id}/comments/` 가 `Permission denied`, 실측). **그런데 이슈를
  지울 수는 있다** — `DELETE issues/{id}/` 가 이 토큰으로 204 였다(2026-10-06, #590 에서
  비밀이 실린 이슈 11개를 지울 때 실측). 스코프는 `event:write` 하나뿐인데도 그렇다 —
  코멘트를 달려면 그 스코프가 있어야 하므로 「코멘트만 쓰는」 토큰은 없다. 그래서 토큰을
  그대로 두고, 그 토큰을 쥐는 것이 세션이 아니라 스크립트 둘(공용판 `pick.py` 는
  코멘트, `glitchtip-resolve.sh` 는 해결 표시 — 둘 다 지우는 호출이 없다)이라는
  데 기댄다 — 세션에는 여전히 읽기 토큰만 준다. 루트 `.env` 의 이 값은
  이슈를 지울 수 있는 값으로 다룬다. 그래서 **코멘트가
  하나라도 있으면 집지 않는다**: 사람이 메모를 달아 둔 오류를 자동화가 가져가지 않는 것이
  오히려 맞다. 대가는 무심코 단 코멘트가 그 오류를 영구히 빼는 것이고, 되돌리려면 사람이
  화면에서 지워야 한다(`event:admin` 이 필요하고 이 토큰에는 일부러 없다 — 실제로 한 번
  그렇게 막혔다).
- **예외 하나 — 고친 코드에서 재발한 것은 다시 집는다**(2026-09-22). 위 규칙은 재발을
  생각하지 않고 정했다: 자동 진단이 고치고 CI 가 닫은 오류가 고친 코드에서 또 나면
  GlitchTip 이 스스로 미해결로 되살리는데, 클레임 코멘트가 남아 **자동화가 영영 다시 보지
  않았다**(오류 64). 지금은 main 에 그 오류의 `GlitchTip:` 수정 커밋이 있고 **최신
  이벤트의 release 가 그 최신 수정을 포함하면** 재발로 보고 다시 집는다 — 포함하지 않으면
  수정이 배포되기 전의 옛 코드에서 난 것이라 재발이 아니다(그걸 재발로 보면 배포 대기
  5~10분 사이에 이미 고친 오류를 또 집는다). 수정 커밋이 없으면(사람의 메모·사람에게
  넘긴 것) 원래 규칙대로 건너뛴다. 같은 재발을 매분 또 집지 않도록 「이 발생 시각에서
  이미 다시 집었다」를 `~/.codemit/glitchtip-regressions.json` 에 적는다 — 새 이벤트가
  오면 시각이 바뀌어 또 집힌다. **재발한 그 이벤트가 production 이어야 한다** — 이슈의
  환경 집합은 「prod 에서 난 적이 있는가」라, 처음 판은 (그때 있던) staging 배포 창의 이벤트를 prod
  재발로 집었다(오류 74, 2026-09-22). 세션은 클레임 파일의 `regression_of`(지난 수정 커밋)를
  받아 **처음부터가 아니라 그 수정이 무엇을 놓쳤는지부터** 본다.
- **동시 하나는 잠금 파일이 지킨다**(`~/.codemit/glitchtip-lock`). 세션이 끝낼 때 지우고,
  죽었으면 45분에 저절로 풀린다. `orca automations runs` 의 status 값을 보지 않는 이유는
  그 문자열 목록이 어디에도 문서화돼 있지 않아서다 — 추측하면 가드가 **항상 통과하고도
  조용하다**.
- **환경 판정은 집합이다.** 같은 예외가 (staging 이 있던 때) staging·prod 에서 함께 나면 GlitchTip 이 이슈
  하나로 묶고 태그에 두 값을 다 담는다(실측: issue 1). 「첫 값이 production 인가」로 보면
  순서에 따라 prod 오류가 조용히 빠진다.
- **우리가 일부러 던지는 예외는 집지 않는다.** `SentrySmokeError`(`manage.py
  sentry_smoke`)가 도착한 것은 **오류 수집이 닿는다는 성공 신호**다 — 그걸 집으면 세션
  하나가 「사고가 아니다」라고 스스로 적힌 예외를 재현하려 애쓴다. 판정은
  `metadata.type`(예외 클래스 이름)으로 한다, 제목 문자열이 아니다 — 그 메시지는
  한국어라 바뀌면 조용히 샌다. 목록은 `DELIBERATE_EXCEPTION_TYPES` 한 자리다.
  `PriceDriftAlert`(#798, 아래 「모델 단가 표 대조」)도 같은 목록에 있다.
  **느린 경로 경고(#971)는 이 목록에 없다 — 집히는 것이 목적이다.** 예외가 아니라 메시지라 `metadata.type`
  이 없고, precheck 는 `is:unresolved` 만 걸고 등급을 보지 않는다. 자동화 세션은 스킬의 「느린 경로 경고」 절의
  1~3단계(이벤트 맥락·경로 코드·운영 DB 읽기 전용 확인)로 원인을 추정해 **대장 메일함으로 보고**한다.
  재현·수정·티켓은 사람이 직접 부를 때 몫이다.
  **시험 경고도 보고가 나간다**(`slow_route_sample=1` 태그, `manage.py slow_routes --send-sample`): 배달 경로를
  확인하는 것이 시험의 목적이라 보고 없이 끝내면 시험이 되지 않는다. 원인 분석 없이 「[시험]」으로 보낸다.
  실측(2026-11-19, 시험 이슈 GlitchTip 126·`CODEMIT-BACKEND-1T`, warning): 20:23:12 KST `--send-sample` →
  20:23:49 자동화가 집음 → 20:24:20 대장 메일 #1311, 약 70초. 126 은 미해결로 둔다.
- **해결 표시는 PR 병합이 한다**(2026-10-02). 세션은 커밋 메시지 마지막 줄에
  `GlitchTip: <id>` 를 적고 **분기를 push 해 PR 을 연다**(`main` 에 직접 넣지 않는다). Actions PR 검사가
  시험하고, 초록이면 세션이 squash 로 병합한다(2026-11-05 #873 — 그 전에는 열차 `codemit/ci-train`
  이 병합하며 표시했다). 병합 뒤 release 가 검사·이미지를 지나 `production` 을 앞당기면 그 push 가 깨운 배포 잡이 배포를
  마친 뒤(배포 표식 다음) **직전 성공 배포 → 이 커밋 범위**의 줄을 읽어 이슈를 resolved 로 돌린다
  (`scripts/ci/glitchtip-resolve.sh` — oracle 에서 git·curl 로, 토큰은 `docker/.env.prod` 의 `GLITCHTIP_TOKEN_FOR_AUTOMATION`,
  #938. 그 전에는 빌드 노드의 `build-images.sh` 가 Jenkins 자격증명 `glitchtip-automation-token` 으로 `glitchtip_resolve.py` 를 불렀다)
  — 「고친 것 같다」와 「고쳤다」를 가르는 자리다. squash 병합 커밋의 메시지에 그 줄이 있어야 하므로 PR 본문(`--fill`)에
  남긴다. 범위가 배포 하나로 닫히므로 옛 방식의 두 문제가 없다: push 와 표시 사이의 5~10분
  공백(그래서 두던 `glitchtip-ack` 예고 코멘트)과, 연달아 push 할 때 취소된 실행이 범위를
  놓치던 것(오류 75 — 그래서 범위를 「직전에 그 잡이 성공한 실행 이후」로 잡았다,
  지금은 그 파이썬 스크립트를 걷고 셸 하나다).
- **배경 세션은 「지금」을 말하는 문서를 고칠 수 없다.** 평소 티켓이라면 「티켓을 닫는
  기준」이 `CLAUDE.md`(`docs/ops/`)·`CONTEXT.md`·`docs/features/` 를 같은 커밋에서 고치라고 하는데,
  아무도 보고 있지 않은 세션에는 그 규칙을 적용하지 않는다 — 그 셋(과 `docs/adr/`)이
  틀렸을 때 대신 참을 말해 줄 것이 저장소에 없다. 그런 변경이 필요하면 세션은 **코드만
  분기에 push 하고 `ready-for-human` 티켓**으로 넘긴다(고칠 문장의 초안은 티켓 본문에
  적는다 — 적는 것은 되고 커밋하는 것은 안 된다). 재현하지 못한 오류도 `needs-info`
  티켓을 연다 — 클레임 때문에 다시 집히지 않으므로 티켓이 그 진단이 사람에게 닿는
  유일한 길이다.
- **그 게이트를 `.githooks/pre-commit` 이 기계로도 막는다.** 브랜치가 `auto-` 로
  시작하거나(Orca automation 이 실행마다 만드는 브랜치가 `auto-<이름>-run-<n>-<시각>`
  이다, 실측) `CODEMIT_UNATTENDED=1` 이면 그 네 경로가 staged 된 커밋을 거절한다.
  `--no-verify` 로 넘어가므로 벽이 아니라 감속방턱이다 — 인젝션에 대한 벽은 읽기 전용
  토큰과 경로 울타리이고, 이 검사가 잡는 것은 **정직한 생각없는 수정**이다.
- **precheck 가 청소도 한다 — 그리고 그 청소가 한 번 도는 세션을 죽였다**(#459).
  automation 은 세션이 뜨는 실행마다 워크트리와 브랜치(`auto-<이름>-run-<n>-<시각>`)를
  만들고 끝나도 치우지 않는다 — 안에 `node_modules`·`.venv` 가 각각 들어서므로 몇 건만
  쌓여도 이 머신의 디스크를 먹는다. 매분 도는 것이 precheck 하나뿐이라 그것이
  `origin/main` 에 머지된 `auto-*` 워크트리를 걷는데, **첫 판은 「머지됨」 판정을
  `merge-base --is-ancestor` 하나로 했다** — 막 만들어져 아직 커밋이 없는 분기는 팁이
  곧 `origin/main` 이라 그 판정을 통과했고, 진단 중인 세션이 첫 커밋 전에 다음 분
  precheck 에 워크트리째 사라졌다. 지금은 문이 셋이다:
  **(1)** 잠금이 살아 있으면 청소를 아예 하지 않는다(청소가 잠금 확인 **뒤로** 갔다),
  **(2)** 제 커밋이 없는 분기는 「아무것도 안 했다」로 보고 건드리지 않되
  `--lock-ttl-minutes`(기본 45분)보다 오래 식은 것만 걷는다(재현 실패로 커밋 없이 끝난
  워크트리가 영원히 남지 않게), **(3)** 머지 안 된 것은 그대로 남긴다 — 게이트에 걸려
  사람에게 넘긴 분기가 정확히 그 모양이다.
  사람 워크트리(`chain-*`·`int-*`)는 접두어가 달라 대상이 아니다. `--no-tidy` 로 끈다.
  **분기 이름은 마지막 경로 조각으로 본다**(2026-10-19) — Orca 가 `farrar142/auto-…` 처럼 사용자
  접두어를 붙인 뒤로 전체 이름이 `auto-` 로 시작하는지만 보던 판정이 하나도 맞지 않아 다섯 개가
  쌓여 있었다.
  **「머지됨」은 sha 가 아니라 변경으로 본다**(2026-10-03, `_branch_state`) — 열차가 PR 을
  rebase 병합해 `main` 의 커밋 sha 가 분기와 달라서, 옛 `merge-base --is-ancestor` 판정으로는
  병합된 자동 진단 분기가 하나도 걷히지 않았다. 지금은 `git cherry` 로 분기 커밋이 전부 같은
  변경으로 `main` 에 들어갔는지 본다(공용판 시험 `ops-shared/glitchtip/tests/test_pick.py` 가 고정한다).
- **precheck 는 `ops-shared` 의 스크립트를 돈다 — 저장소를 고쳐도 자동화는 안 바뀐다.** 절대 경로로
  `/home/sandring/workspace/ops-shared/glitchtip/pick.py` 를 부른다(`--repo` 로 이 저장소의 주 체크아웃을 가리켜
  재발 판정에 쓴다). 그래서 이 저장소의 PR 은 precheck 에 닿지 않고, 지시서(프롬프트)도
  automation 이 들고 있어 저장소 문서를 바꿔도 따라오지 않는다 — 둘 다 대장 몫이다. 스킬은 실행마다
  `origin/main` 에서 새 워크트리를 만들어 늘 최신이다(`--repo` 체크아웃은 재발 판정의 `git` 조회에만 쓰이고
  저절로 앞서 나가지 않는다).
- **GlitchTip 을 눈으로 읽을 때는 `scripts/glitchtip_get.py` 를 쓴다 — `curl` 로 치지
  않는다.** GlitchTip 의 오류 응답은 `{"detail": "Permission denied"}`·`{"detail":
  "Not Found"}` 라서, 그대로 파싱해 필드를 찾으면 **빈 값이 나오고 그것을 「값이 없다」로
  읽게 된다.** 이 저장소에서 실제로 세 번 그렇게 잘못 읽었다(코멘트가 비어 있다 → 실은
  권한 거부, 쿠키가 사라졌다 → 실은 이슈가 삭제됨). 이 도구는 **2xx 가 아니면 필드를
  보여주지 않고 상태와 본문만 적고 죽는다** — 「값이 없다」와 「물어볼 수 없었다」가 같은
  모양으로 나오지 않는다. 자격증명 자리(`cookies`·`data`·`cookie` 헤더)는 값을 찍지
  않고 **있다는 사실만** 알린다. 읽기 전용 토큰만 쓰고 알림 규칙 경로는 지원하지 않는다.

```bash
scripts/glitchtip_get.py issues            # 미해결 목록 (--all 로 해결된 것까지)
scripts/glitchtip_get.py event 60          # 최신 이벤트 요약 (--raw 로 전문)
scripts/glitchtip_get.py tags 60           # 환경·release
```

- **무엇이 집힐지 눈으로 보려면** 공용판으로 필터를 풀어 dry-run 한다(클레임도 잠금도 남기지 않고,
  청소도 하지 않는다):

```bash
ops-shared/glitchtip/pick.py --service codemit --project-prefix codemit- --dry-run --any-status --any-environment
```
