"""시험 시계 fixture `clock`(#1550, `tests/clock.py`)이 앱의 시각 주입점과 함께 움직이는가.

앱은 `core.clock.Clock.now()`(ADR-0003)와 `django.utils.timezone.now()`(직접 호출·`auto_now`) 두 곳에서
지금을 얻는다. 시험 시계를 옮기면 그 둘과 시험의 `tests.clock.now()` 가 같은 시각을 봐야 날짜 폭탄이
생기지 않는다(#1549 — 시험은 T0 로 옮겼는데 앱은 실제 지금을 적었다)."""

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from core.clock import Clock
from core.models import ScheduledStateDemo
from tests import clock as test_clock

T0 = datetime(2026, 11, 19, 20, 39, tzinfo=UTC)


@pytest.mark.django_db
def test_clock_moves_the_app_injection_points_together(clock):
    clock.set(T0)
    row = ScheduledStateDemo.objects.create(due_at=T0)

    assert clock.now() == T0
    assert test_clock.now() == T0
    assert Clock.now() == T0
    assert timezone.now() == T0  # noqa: TID251 - 앱이 보는 자리를 그대로 확인한다
    assert row.updated_at == T0

    clock.advance(days=6, hours=1)
    row.save()

    later = T0 + timedelta(days=6, hours=1)
    assert Clock.now() == later and test_clock.now() == later
    assert row.updated_at == later
    assert clock.today() == timezone.localdate(later)


def test_clock_refuses_naive_time(clock):
    with pytest.raises(ValueError):
        clock.set(datetime(2026, 11, 19, 20, 39))


def test_without_the_fixture_now_is_the_real_clock():
    before = datetime.now(UTC)  # noqa: TID251 - fixture 밖의 시험 시계가 실제 시각인지 실제 시각과 견준다
    assert before - timedelta(seconds=5) <= test_clock.now() <= before + timedelta(seconds=5)
