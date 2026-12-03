"""시험 DB 가 템플릿에서 복제돼 서는지(#755, `tests/db_template.py`·`conftest.py`).

워커마다 마이그레이션을 전부 도는 대신, 한 워커가 템플릿 DB 를 만들고 나머지는
`CREATE DATABASE … TEMPLATE` 로 복제한다. 여기서는 그 결과 — 지금 붙어 있는 DB 가
템플릿이 아닌 복제본이고, 템플릿에는 스키마 파일 내용 해시(표)가 붙어 있으며 연결이 남아 있지
않다는 것 — 와 「같은 표면 다시 만들지 않는다」는 잠금의 계약, 그리고 표가 스키마 파일의 내용에서
나온다는 것(#1575)을 본다.
"""

import importlib.util
from pathlib import Path

import pytest
from django.db import connections

from tests.db_template import (
    ensure_template,
    fingerprint_of,
    schema_files,
    schema_fingerprint,
    session_token,
    template_db_name,
)


def test_template_name_strips_the_worker_suffix():
    assert template_db_name("test_codemit_ab12_gw3", "gw3") == "test_codemit_ab12_tpl"
    assert template_db_name("test_codemit_ab12_gw12", "gw12") == "test_codemit_ab12_tpl"
    # 워커 없이(-n 0) 돌면 접미사가 없다 — 같은 템플릿 이름으로 간다.
    assert template_db_name("test_codemit_ab12", None) == "test_codemit_ab12_tpl"


@pytest.mark.django_db
def test_worker_db_is_a_clone_of_a_template_of_this_schema(request):
    conn = connections["default"]
    worker_id = getattr(request.config, "workerinput", {}).get("workerid")
    template = template_db_name(conn.settings_dict["NAME"], worker_id)
    assert conn.settings_dict["NAME"] != template

    with conn.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        assert cursor.fetchone()[0] == conn.settings_dict["NAME"]
        # 복제본에 마이그레이션 기록이 그대로 있다 — 템플릿이 마이그레이션된 DB 였다.
        cursor.execute("SELECT count(*) FROM django_migrations")
        assert cursor.fetchone()[0] > 0
        # 템플릿에는 지금 스키마 파일의 해시가 붙어 있다(다른 스키마가 남긴 것을 쓰지 않는다).
        cursor.execute(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
            [template],
        )
        assert cursor.fetchone()[0] == session_token(request.config)
        # 템플릿에 연결이 남아 있으면 다른 워커의 복제가 거절된다.
        cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", [template])
        assert cursor.fetchone()[0] == 0


@pytest.mark.django_db
def test_ensure_template_builds_once_per_token():
    # 잠금·표의 계약만 본다 — DB 를 새로 만들지 않고, 이 워커의 시험 DB(세션 끝에 지워진다)
    # 의 COMMENT 를 표 자리로 빌린다. `build` 는 이미 있는 DB 에 아무것도 하지 않는다.
    conn = connections["default"]
    name = conn.settings_dict["NAME"]
    calls: list[str] = []

    assert ensure_template(conn, name, "token-a", lambda: calls.append("build")) is True
    assert ensure_template(conn, name, "token-a", lambda: calls.append("again")) is False
    # 표가 다르면(마이그레이션이 바뀐 뒤의 템플릿) 다시 만든다.
    assert ensure_template(conn, name, "token-b", lambda: calls.append("rebuild")) is True
    assert calls == ["build", "rebuild"]


def test_fingerprint_follows_the_content_of_schema_files(tmp_path):
    app = tmp_path / "shop"
    (app / "migrations").mkdir(parents=True)
    (app / "migrations" / "0001_initial.py").write_text("operations = []\n")
    (app / "models.py").write_text("class A: ...\n")
    (app / "views.py").write_text("# 스키마와 무관\n")

    files = schema_files([app])
    assert [p.name for p in files] == ["0001_initial.py", "models.py"]
    before = fingerprint_of(files)
    assert fingerprint_of(schema_files([app])) == before

    # 스키마와 무관한 파일은 표를 바꾸지 않는다.
    (app / "views.py").write_text("# 바뀜\n")
    assert fingerprint_of(schema_files([app])) == before

    # 새 마이그레이션이 생기거나 내용이 바뀌면 표가 달라진다 — 템플릿을 다시 만든다.
    (app / "migrations" / "0002_more.py").write_text("operations = []\n")
    added = fingerprint_of(schema_files([app]))
    assert added != before
    (app / "migrations" / "0002_more.py").write_text("operations = [1]\n")
    assert fingerprint_of(schema_files([app])) not in (before, added)


def test_fingerprint_does_not_depend_on_where_the_checkout_lives(tmp_path):
    for root in ("a", "b"):
        app = tmp_path / root / "backend" / "shop"
        (app / "migrations").mkdir(parents=True)
        (app / "migrations" / "0001_initial.py").write_text("operations = []\n")
    first = fingerprint_of(schema_files([tmp_path / "a" / "backend" / "shop"]))
    second = fingerprint_of(schema_files([tmp_path / "b" / "backend" / "shop"]))
    assert first == second


def test_this_session_uses_the_fingerprint_of_the_installed_apps(request):
    workerinput = getattr(request.config, "workerinput", None)
    assert session_token(request.config) == (workerinput["codemit_test_db_token"] if workerinput else schema_fingerprint())
    assert len(schema_fingerprint()) == 32


def test_pgtpl_entry_point_builds_the_template_the_pytest_session_clones(request, monkeypatch):
    """main 의 덤프 캐시를 채우는 진입점(`scripts/ci/pgtpl_build.py`, #1609)은 시험을 거치지 않고 템플릿을 만든다 —
    그 표가 pytest 세션의 표와 같아야 PR 검사가 되살린 덤프를 다시 마이그레이션하지 않는다."""

    path = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "pgtpl_build.py"
    spec = importlib.util.spec_from_file_location("pgtpl_build", path)
    assert spec and spec.loader
    entry = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(entry)
    built = []
    monkeypatch.setattr(
        "tests.db_template.prebuild_template",
        lambda conns, *, token, verbosity: built.append((conns, token)),
    )

    entry.build()

    assert built == [(connections, session_token(request.config))]
