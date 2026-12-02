"""`transaction=True` 시험의 뒷정리를 「쓴 표만 비우는」 길로 바꾼다(#1575).

pytest-django 는 `transaction=True` 시험 뒤 Django 의 `flush` 를 부른다 — 표 145개를 전부 TRUNCATE(0.15초)하고
`post_migrate` 를 다시 쏜다(콘텐츠 타입·권한·키트 역할 행을 다시 만든다, 0.10초). 시험이 한 줄도 안 쓴 표까지 지우는 셈이라
시험 하나 뒤에 0.28초가 든다(약 40건).

여기서는 같은 끝 상태를 더 싸게 만든다:

1. 첫 `transaction=True` 시험을 열 때 **기준**을 잡는다 — 그때 DB 는 템플릿 그대로(비트랜잭션 시험은 되감겼다)라
   비어 있지 않은 표(콘텐츠 타입·권한 같은 `post_migrate` 몫)와 그 내용의 지문이 기준이다.
2. 시험 뒤에는 비어 있지 않은 표 가운데 **기준에 없는 표만** 비운다(DELETE — TRUNCATE 는 쓴 표를 가리키는 빈 표까지 CASCADE 로 건드려 표 수십 개 값이 든다).
3. 기준 표의 지문이 그대로면 끝 — 템플릿 그대로의 행이 남는다(Django 의 flush 는 `post_migrate` 가 안 만드는 행 — 키트 테넌트·운영 설정 —
   까지 지웠고 콘텐츠 타입 번호를 다시 매겼다. 그쪽이 틀린 것은 아니고 이쪽이 템플릿에 더 가깝다).
   지문이 달라졌으면(시험이 기준 표를 고쳤거나 DELETE 가 못 미룬 제약에 걸렸다) **원래의 `flush`** 로 돌아가고 그 뒤 상태를 새 기준으로 삼는다.

`reset_sequences`·`available_apps`·`serialized_rollback` 을 켠 시험과 `default` 가 아닌 DB 는 원래 길 그대로다.
"""

from __future__ import annotations

from django.db import connections, transaction
from django.test import TransactionTestCase

_ORIGINAL_SETUP = TransactionTestCase.__dict__["_fixture_setup"].__func__  # 클래스메서드의 함수
_ORIGINAL_TEARDOWN = TransactionTestCase._fixture_teardown

_ALIAS = "default"
_baseline: dict[str, str] | None = None  # 기준 표 → 내용 지문
_installed = False


def _quote(connection, name: str) -> str:
    return connection.ops.quote_name(name)


def _django_tables(connection) -> list[str]:
    return connection.introspection.django_table_names(only_existing=True, include_views=False)


def _nonempty(connection, tables: list[str]) -> set[str]:
    """비어 있지 않은 표 — 질의 하나(표 145개에 약 0.03초)."""

    if not tables:
        return set()
    query = " UNION ALL ".join(
        f"SELECT {connection.ops.quote_name(name).replace(chr(34), chr(39))} WHERE EXISTS (SELECT 1 FROM {_quote(connection, name)})"
        for name in tables
    )
    with connection.cursor() as cursor:
        cursor.execute(query)
        return {row[0] for row in cursor.fetchall()}


def _fingerprints(connection, tables: set[str]) -> dict[str, str]:
    """표마다 행 전체의 지문 — 기준 표는 콘텐츠 타입·권한·역할이라 작다."""

    result: dict[str, str] = {}
    with connection.cursor() as cursor:
        for name in sorted(tables):
            quoted = _quote(connection, name)
            cursor.execute(
                f"SELECT count(*), coalesce(md5(string_agg(t::text, ',' ORDER BY t::text)), '') FROM {quoted} AS t"
            )
            count, digest = cursor.fetchone()
            result[name] = f"{count}:{digest}"
    return result


def _fast_path_allowed(case) -> bool:
    return (
        not case.reset_sequences
        and case.available_apps is None
        and not case.serialized_rollback
        and _ALIAS in case._databases_names(include_mirrors=False)
        and case._databases_names(include_mirrors=False) == [_ALIAS]
    )


def _fixture_setup(cls) -> None:
    global _baseline
    if _baseline is None and _fast_path_allowed(cls):
        connection = connections[_ALIAS]
        tables = _django_tables(connection)
        _baseline = _fingerprints(connection, _nonempty(connection, tables))
    _ORIGINAL_SETUP(cls)


def _fixture_teardown(self) -> None:
    if _baseline is None or not _fast_path_allowed(self):
        return _ORIGINAL_TEARDOWN(self)
    connection = connections[_ALIAS]
    dirty = _nonempty(connection, _django_tables(connection)) - set(_baseline)
    if dirty:
        # TRUNCATE 는 쓴 표를 가리키는 (빈) 표까지 CASCADE 로 번져 표 수십 개를 건드린다(0.1초) — 행이 든 표만 DELETE 한다.
        # 외래키는 Django 가 DEFERRABLE INITIALLY DEFERRED 로 만들고, 한 트랜잭션 안이라 순서를 가리지 않는다.
        try:
            with transaction.atomic(using=_ALIAS), connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL DEFERRED")
                for name in sorted(dirty):
                    cursor.execute(f"DELETE FROM {_quote(connection, name)}")
        except Exception:  # noqa: BLE001 - 미룰 수 없는 제약 등 — 원래 길이 전부를 비운다
            return _full_flush(self, connection)
    if _fingerprints(connection, set(_baseline)) != _baseline:
        return _full_flush(self, connection)
    return None


def _full_flush(case, connection) -> None:
    """원래의 flush(+post_migrate) — 끝난 뒤의 상태가 새 기준이다(콘텐츠 타입 번호가 다시 매겨지므로)."""

    global _baseline
    _ORIGINAL_TEARDOWN(case)
    _baseline = _fingerprints(connection, _nonempty(connection, _django_tables(connection)))


def install() -> None:
    """한 번만 건다 — `backend/conftest.py` 가 부른다."""

    global _installed
    if _installed:
        return
    _installed = True
    TransactionTestCase._fixture_setup = classmethod(_fixture_setup)  # type: ignore[method-assign]
    TransactionTestCase._fixture_teardown = _fixture_teardown  # type: ignore[method-assign]
