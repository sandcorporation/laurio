#!/usr/bin/env bash
# 키트 롤백 리허설(#1565) — 이 워크트리의 dev 스택에서 backend 컨테이너만 판을 갈아 끼우며 세 롤백을 따로 연습한다.
# 운영·공유 dev 스택에는 닿지 않는다(`docker/dev-env.sh` 가 이 워크트리 전용 프로젝트·포트를 낸다). CI 에는 걸지 않는다.
#
#   scripts/kit-rollback-rehearsal.sh <새 판 backend/> <(b) revert 판 backend/> <(c) revert 판 backend/>
#
# 판 셋은 `git worktree add` 로 따로 만든 체크아웃의 `backend/` 다(체크아웃만 바꾸면 .pyc·마이그레이션 상태가 섞인다):
#   새 판   — 키트 T07 까지 들어간 커밋
#   (b)     — 그 위에서 T07(#1561) 을 revert 한 커밋 — `sandcorp_kit.auth` 가 INSTALLED_APPS·AUTHENTICATION_BACKENDS 에서 빠진다
#   (c)     — 그 위에서 T09 → T02 를 역순으로 revert 한 커밋(마이그레이션 파일 포함)
#
# 순서: ① 새 판을 legacy 모드로 올려 운영자 계정을 만들고 legacy 로그인 쿠키를 받는다 → kit 모드로 다시 올려 kit 로그인 쿠키를 받는다(둘 다 파일로).
#       ② (a) 스위치 legacy 복귀 → (b) revert 판 → (c) revert 판을 차례로 올리고, 단계마다 **처음 받은 그 쿠키 파일**로 /api/operator/me 를 부른다.
# 단계마다 판 SHA·명령·응답 코드를 한 줄씩 낸다. 끝나면 backend 컨테이너를 새 판·legacy 로 되돌리지 않고 그대로 두니 `down` 은 부른 쪽이 한다.
set -euo pipefail
cd "$(dirname "$0")/.."

[ $# -eq 3 ] || { sed -n '2,13p' "$0"; exit 2; }
SRC_NEW=$(cd "$1" && pwd); SRC_B=$(cd "$2" && pwd); SRC_C=$(cd "$3" && pwd)
eval "$(sh docker/dev-env.sh)"
URL="http://127.0.0.1:${CODEMIT_API_PORT}"
COOKIES=$(mktemp -d "${TMPDIR:-/tmp}/kit-rehearsal.XXXXXX")
USERNAME="rehearsal-op"
PASSWORD="Rh-$(openssl rand -hex 10)"   # 이 실행에서만 쓰는 dev 스택 안의 임시 계정

compose() {
  local src=$1 login=$2 auth=$3; shift 3
  CODEMIT_REHEARSAL_SRC="$src" CODEMIT_KIT_OPERATOR_LOGIN="$login" CODEMIT_KIT_OPERATOR_AUTH="$auth" \
    docker compose -f docker/compose.dev.yaml -f docker/compose.rehearsal.yaml "$@"
}
sha_of() { git -C "$1/.." rev-parse --short HEAD; }
say() { printf '%s\n' "$*"; }

swap() {  # <label> <src> <login> <auth>
  local label=$1 src=$2 login=$3 auth=$4
  compose "$src" "$login" "$auth" up -d --no-deps --force-recreate backend >/dev/null 2>&1
  for _ in $(seq 1 90); do
    [ "$(curl -s -o /dev/null -w '%{http_code}' "$URL/api/health" || true)" = 200 ] && break
    sleep 2
  done
  local code; code=$(curl -s -o /dev/null -w '%{http_code}' "$URL/api/health" || true)
  say "[$label] 판 $(sha_of "$src") · LOGIN=$login AUTH=$auth · docker compose up -d --no-deps --force-recreate backend · /api/health $code"
  [ "$code" = 200 ]
}
login_to() {  # <cookie file> — 응답 코드
  curl -s -o /dev/null -w '%{http_code}' -c "$1" -H "Origin: $URL" -H 'Content-Type: application/json' \
    -d "{\"username\":\"$USERNAME\",\"password\":\"$PASSWORD\"}" "$URL/api/operator/login"
}
me_with() { curl -s -o /dev/null -w '%{http_code}' -b "$1" "$URL/api/operator/me"; }
check_cookies() {  # <label>
  local a b
  a=$(me_with "$COOKIES/legacy.txt"); b=$(me_with "$COOKIES/kit.txt")
  say "[$1] 처음 받은 쿠키로 GET /api/operator/me — legacy 로그인 쿠키 $a · kit 로그인 쿠키 $b"
  [ "$a" = 200 ] && [ "$b" = 200 ]
}

say "== ① 새 판으로 올려 쿠키 둘을 받는다 =="
swap "새 판 legacy" "$SRC_NEW" legacy legacy
compose "$SRC_NEW" legacy legacy exec -T -e REHEARSAL_PW="$PASSWORD" backend sh -c "python manage.py create_operator $USERNAME --password \"\$REHEARSAL_PW\"" >/dev/null
say "[새 판 legacy] POST /api/operator/login → $(login_to "$COOKIES/legacy.txt")"
swap "새 판 kit" "$SRC_NEW" kit legacy
say "[새 판 kit] POST /api/operator/login → $(login_to "$COOKIES/kit.txt")"
check_cookies "새 판 kit"

say "== ② (a) 스위치를 legacy 로 — 재시작만 =="
swap "(a)" "$SRC_NEW" legacy legacy
check_cookies "(a)"
say "[(a)] 새로 로그인 → $(login_to "$COOKIES/a-new.txt")"

say "== (b) kit_auth 만 뺀 판 =="
swap "(b)" "$SRC_B" legacy legacy
check_cookies "(b)"
say "[(b)] 새로 로그인(앱 쪽 감사가 돌아온 길) → $(login_to "$COOKIES/b-new.txt")"
compose "$SRC_B" legacy legacy exec -T backend python manage.py shell -c \
  "from sandcorp_kit.audit.models import AuditEvent as A; print('[(b)] auth.login.succeeded 감사 행', A.objects.filter(action='auth.login.succeeded').count())"

say "== (c) 키트 전부 뺀 판 — kit_* 표와 django_migrations 잔여 행이 남은 DB =="
swap "(c)" "$SRC_C" legacy legacy
check_cookies "(c)"
say "[(c)] 새로 로그인 → $(login_to "$COOKIES/c-new.txt")"
compose "$SRC_C" legacy legacy exec -T backend python manage.py shell -c \
  "from django.db import connection as c; cur=c.cursor(); cur.execute(\"select count(*) from django_migrations where app like 'kit_%'\"); n=cur.fetchone()[0]; cur.execute(\"select to_regclass('kit_audit_event') is not null\"); t=cur.fetchone()[0]; print('[(c)] django_migrations 의 kit_* 잔여 행', n, '· kit_audit_event 표 남음', t)"
say "== 끝 — 쿠키 파일: $COOKIES (dev 스택 안의 임시 계정 쿠키, 지워도 된다) =="
