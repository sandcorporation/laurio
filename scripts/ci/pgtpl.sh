#!/bin/bash
# PR CI pytest 잡의 시험 DB 템플릿 덤프 — 잡 사이로 살아남게 한다(#1575).
#
# 시험 DB 템플릿(`backend/tests/db_template.py`)은 스키마 파일의 내용 해시를 DB COMMENT 에 표로 적는다. PR 검사의
# postgres 는 잡마다 새 tmpfs 컨테이너라 늘 처음부터 마이그레이션한다(9~17초, 조각마다). 그래서 이 스크립트가
#   restore  — 지난 실행이 남긴 덤프(actions/cache 로 복원한 폴더)를 시험이 뜨기 전에 컨테이너에 되살린다.
#   save     — 시험 뒤 템플릿 DB 를 덤프로 남긴다(복원한 덤프가 있었으면 다시 쓰지 않는다).
#
# 맞는지는 이 스크립트가 따지지 않는다 — pytest 쪽 `ensure_template` 이 COMMENT 의 표와 지금의 해시를 견주고, 다르면
# 지우고 다시 마이그레이션한다. 그래서 낡은 덤프를 되살려도 틀린 스키마로 시험이 도는 일은 없다(느려질 뿐).
# 덤프에는 DB 이름(경로 해시)도 들어 있어, 체크아웃 경로가 다르면 이름이 달라 못 찾고 새로 만든다.
#
#   pgtpl.sh restore <pg 컨테이너> <폴더>
#   pgtpl.sh save    <pg 컨테이너> <폴더>
set -uo pipefail

cmd="${1:-}"; pg="${2:-}"; dir="${3:-}"
[ -n "$cmd" ] && [ -n "$pg" ] && [ -n "$dir" ] || { echo "사용: pgtpl.sh restore|save <pg 컨테이너> <폴더>" >&2; exit 2; }
dump="$dir/template.dump"
psql_pg() { docker exec -i "$pg" psql -qAt -U codemit -d postgres "$@"; }

case "$cmd" in
  restore)
    [ -s "$dump" ] || { echo "pgtpl: 덤프 없음 — 템플릿은 마이그레이션으로 만든다"; exit 0; }
    start=$SECONDS
    docker cp "$dump" "$pg:/tmp/template.dump" >/dev/null || exit 0
    # 되살리다 실패하면 반쯤 만든 DB 가 남는다 — 지워서 pytest 가 처음부터 만들게 한다(실패는 시험을 막지 않는다)
    if ! docker exec "$pg" pg_restore -U codemit -d postgres --create --exit-on-error /tmp/template.dump; then
      echo "pgtpl: 덤프를 되살리지 못했다 — 지우고 마이그레이션한다"
      for name in $(psql_pg -c "SELECT datname FROM pg_database WHERE datname LIKE 'test\_%\_tpl'"); do
        psql_pg -c "DROP DATABASE IF EXISTS \"$name\""
      done
    fi
    docker exec "$pg" rm -f /tmp/template.dump >/dev/null 2>&1 || true
    echo "pgtpl: 덤프 복원 $((SECONDS - start))초"
    ;;
  save)
    [ -s "$dump" ] && { echo "pgtpl: 복원한 덤프가 있어 다시 쓰지 않는다"; exit 0; }
    name=$(psql_pg -c "SELECT datname FROM pg_database WHERE datname LIKE 'test\_%\_tpl' LIMIT 1")
    [ -n "$name" ] || { echo "pgtpl: 템플릿 DB 가 없다 — 덤프를 남기지 않는다"; exit 0; }
    mkdir -p "$dir"
    docker exec "$pg" pg_dump -U codemit -Fc --create "$name" >"$dump.tmp" && mv "$dump.tmp" "$dump" \
      || { rm -f "$dump.tmp"; echo "pgtpl: 덤프를 남기지 못했다"; exit 0; }
    echo "pgtpl: 템플릿 덤프 저장 $(du -h "$dump" | cut -f1)"
    ;;
  *) echo "알 수 없는 명령: $cmd" >&2; exit 2 ;;
esac
