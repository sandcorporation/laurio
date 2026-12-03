"""요청 범위 시계(#1575) — 한 요청 안에서 `Clock.now()` 가 `ClockOverride` 행을 한 번만 읽는다.

시각의 뜻은 그대로다: 행이 비었으면 부를 때마다 `timezone.now()`, 값이 있으면 그 값. 요청 밖은 부를 때마다 읽는다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext

from core.clock import Clock, ClockRequestScopeMiddleware, request_scope
from core.models import ClockOverride
from tests.classroom_scenarios import create_class, get_class, login

pytestmark = pytest.mark.django_db

_AT = datetime(2031, 5, 6, 7, 8, 9, tzinfo=timezone.utc)


def _clock_reads(ctx: CaptureQueriesContext) -> int:
    return sum("core_clockoverride" in q["sql"] for q in ctx.captured_queries)


def test_outside_a_request_every_call_reads_the_row(django_assert_num_queries):
    with django_assert_num_queries(3):
        Clock.now()
        Clock.now()
        Clock.now()


def test_inside_a_request_scope_the_row_is_read_once(django_assert_num_queries):
    with django_assert_num_queries(1), request_scope():
        Clock.now()
        Clock.now()
        Clock.now()


def test_the_value_inside_a_scope_is_the_override_and_survives_repeated_calls():
    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": _AT})

    with request_scope():
        assert Clock.now() == _AT
        assert Clock.now() == _AT


def test_without_an_override_every_call_still_reads_the_live_clock():
    with request_scope():
        first = Clock.now()
        second = Clock.now()

    assert second >= first  # 행이 없으면 부를 때마다 새로 읽는 실제 시각 — 멈추지 않는다.


def test_saving_or_deleting_the_row_inside_a_scope_is_seen_by_the_next_call():
    with request_scope():
        live = Clock.now()
        ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": _AT})
        assert Clock.now() == _AT
        ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": _AT + timedelta(days=1)})
        assert Clock.now() == _AT + timedelta(days=1)
        ClockOverride.objects.filter(pk=1).delete()
        assert Clock.now() >= live


def test_a_new_request_does_not_inherit_the_previous_requests_value(django_assert_num_queries):
    middleware = ClockRequestScopeMiddleware(lambda request: HttpResponse(str(Clock.now())))
    request = RequestFactory().get("/anything")

    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": _AT})
    assert middleware(request).content.decode() == str(_AT)

    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": _AT + timedelta(hours=1)})
    assert middleware(request).content.decode() == str(_AT + timedelta(hours=1))


def test_the_scope_closes_with_the_request_even_when_the_view_raises(django_assert_num_queries):
    def boom(request):
        Clock.now()
        raise RuntimeError("뷰가 터졌다")

    with pytest.raises(RuntimeError):
        ClockRequestScopeMiddleware(boom)(RequestFactory().get("/x"))

    with django_assert_num_queries(2):  # 범위가 남았다면 0 — 요청 밖이라 매번 읽는다
        Clock.now()
        Clock.now()


def test_a_real_request_reads_the_clock_row_at_most_once(client):
    """강의실 상세(`GET /classes/{id}`)는 요청 하나에 시각을 둘 이상 읽었다(전 1.8 회 — 쿼리 수 단언)."""

    access = login(client, "instructor-1")["access"]
    class_id = create_class(client, access)

    with CaptureQueriesContext(connection) as ctx:
        get_class(client, access, class_id)

    assert _clock_reads(ctx) <= 1
