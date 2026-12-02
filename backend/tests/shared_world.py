"""모듈 하나가 함께 보는 세계를 한 번만 만든다(#1575).

시험마다 같은 세계(사용자·학급·문제·초대…)를 HTTP API 로 새로 만들면 요청 수십 개가 시험마다 돈다 —
공동 강사 권한 표는 시험 187건이 세계를 187번 만들고 시험 본문은 요청 하나다. 이 도우미는 그 세계를
모듈에서 **바깥 트랜잭션 안에** 한 번 만들고, 시험마다 pytest-django 의 `db` 가 여는 트랜잭션은 그
안의 savepoint 가 된다. 시험이 세계를 바꿔도(쓰기 라우트) 시험이 끝나면 savepoint 로 되감겨 다음
시험은 갓 만든 세계를 본다 — 시험이 보증하는 격리는 그대로이고 준비만 한 번이다.

쓰는 법(시험 파일에서)::

    @pytest.fixture(scope="module")
    def _world_once(django_db_setup, django_db_blocker):
        with built_once(django_db_blocker, _build_world) as world:
            yield world

    @pytest.fixture
    def world(_world_once, db):
        return _world_once

`build` 는 `Client` 하나를 받아 세계를 만들고 **읽기 전용 값**(토큰·id)을 돌려준다. 되감기는 DB 만 한다 —
`conftest.py` 가 시험마다 비우는 프로세스 안 상태(흉내 어댑터의 클래스 변수·LocMem 캐시·이벤트 큐)에
세계가 기대면 안 된다. 그런 시험은 이 도우미를 쓰지 않는다.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

from django.db import transaction
from django.test import Client

T = TypeVar("T")


class _Outer:
    """바깥 트랜잭션 하나 — 모듈 끝, 또는 `transaction=True` 시험이 비우기(TRUNCATE) 전에 닫는다."""

    def __init__(self, django_db_blocker) -> None:
        self._blocker = django_db_blocker
        self._atomic = transaction.atomic()
        self.open = False

    def enter(self) -> None:
        self._atomic.__enter__()
        self.open = True

    def close(self) -> None:
        if not self.open:
            return
        self.open = False
        with self._blocker.unblock():
            transaction.set_rollback(True)
            self._atomic.__exit__(None, None, None)


_ACTIVE: list[_Outer] = []


@contextmanager
def built_once(django_db_blocker, build: Callable[[Client], T]) -> Iterator[T]:
    """`build(Client())` 를 바깥 트랜잭션 안에서 한 번 돌리고, 블록이 끝나면 전부 되감는다."""

    outer = _Outer(django_db_blocker)
    with django_db_blocker.unblock():
        outer.enter()
        _ACTIVE.append(outer)
        try:
            world = build(Client())
        except BaseException:
            _ACTIVE.remove(outer)
            outer.close()
            raise
    try:
        yield world
    finally:
        if outer in _ACTIVE:
            _ACTIVE.remove(outer)
        outer.close()


def release_before_transactional_test(item) -> None:
    """`transaction=True` 시험은 시험 뒤 테이블을 TRUNCATE 한다 — 바깥 트랜잭션이 열려 있으면 못 한다.
    pytest-django 는 그런 시험을 모듈의 맨 끝으로 보내므로(세계를 쓰는 시험은 이미 끝났다) 그 앞에서 닫는다.
    `conftest.py` 의 `pytest_runtest_setup`(tryfirst)이 부른다."""

    if not _ACTIVE:
        return
    marker = item.get_closest_marker("django_db")
    transactional = bool(marker and marker.kwargs.get("transaction")) or any(
        name in item.fixturenames for name in ("transactional_db", "django_db_reset_sequences")
    )
    if transactional:
        for outer in list(_ACTIVE):
            outer.close()
