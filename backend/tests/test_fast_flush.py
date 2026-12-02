"""`transaction=True` 시험의 뒷정리(`tests/fast_flush.py`)가 Django 의 flush 와 같은 끝 상태를 남기는지(#1575).

뒷정리를 시험 안에서 직접 부른다 — 시험 둘이 짝으로 이어지지 않아 순서를 바꿔 돌려도 같다.
"""

from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import connections
from django.test import TransactionTestCase

from tests import fast_flush

pytestmark = pytest.mark.django_db(transaction=True)


def _teardown() -> None:
    fast_flush._fixture_teardown(TransactionTestCase("__init__"))


def test_a_written_table_is_emptied_and_the_baseline_rows_stay():
    assert fast_flush._baseline is not None
    assert "django_content_type" in fast_flush._baseline  # post_migrate 몫은 기준이다 — 비우지 않는다
    content_types = ContentType.objects.count()
    get_user_model().objects.create(username="dirty-1")

    _teardown()

    assert not get_user_model().objects.exists()
    assert ContentType.objects.count() == content_types


def test_a_changed_baseline_table_falls_back_to_the_full_flush_and_the_new_state_is_the_baseline():
    content_types = ContentType.objects.count()
    ContentType.objects.filter(app_label="auth").delete()
    get_user_model().objects.create(username="dirty-2")
    assert ContentType.objects.count() < content_types

    _teardown()  # 지문이 달라 원래의 flush(+post_migrate)가 돈다

    assert not get_user_model().objects.exists()
    assert ContentType.objects.count() == content_types
    connection = connections["default"]
    assert fast_flush._fingerprints(connection, set(fast_flush._baseline)) == fast_flush._baseline  # 다음 시험은 다시 빠른 길
