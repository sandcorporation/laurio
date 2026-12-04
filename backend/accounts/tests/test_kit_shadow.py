"""운영자 판정 그림자 비교 (#1559, spec #1553 T05) — 키트 스코프 판정을 불러 견주기만 한다.

판정은 여전히 앱(`OperatorAuth`)이 한다. 실효 스코프는 **실제 요청**에서 `ScopeMiddleware` 가 역할로 채운다 — 이 시험들은
스코프를 손으로 주지 않는다. 불일치는 로그 `core.kit_shadow_mismatch` 와 지표로만 남고 응답은 바뀌지 않는다.
"""

from __future__ import annotations

import logging
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from core import kit_authz
from core.kit_authz import SHADOW_COMPARED, SHADOW_MISMATCH
from sandcorp_kit.perm.models import RoleAssignment

pytestmark = pytest.mark.django_db

PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
ME = "/api/operator/me"
OPERATORS = "/api/operator/operators"
User = get_user_model()


def _total(counter) -> float:
    return sum(s.value for metric in counter.collect() for s in metric.samples if s.name.endswith("_total"))


def _operator(username: str, *, superuser: bool = False) -> Client:
    call_command("create_operator", username, password=PW, superuser=superuser, stdout=StringIO())
    client = Client()
    response = client.post(
        "/api/operator/login",
        data={"username": username, "password": PW},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )
    assert response.status_code == 200, response.content
    return client


def test_shadow_agrees_for_staff_superuser_nonstaff_inactive(caplog):
    ordinary = _operator("sh-op")
    root = _operator("sh-root", superuser=True)
    demoted = _operator("sh-demoted")
    inactive = _operator("sh-inactive")
    participant = Client()
    participant.force_login(User.objects.create_user(username="sh-plain"))

    demoted_user = User.objects.get(username="sh-demoted")
    demoted_user.is_staff = False
    demoted_user.save(update_fields=["is_staff"])
    from accounts.operators import deactivate_operator

    deactivate_operator(User.objects.get(username="sh-inactive"))

    mismatch_before, compared_before = _total(SHADOW_MISMATCH), _total(SHADOW_COMPARED)
    with caplog.at_level(logging.WARNING, logger="core.kit_shadow_mismatch"):
        assert ordinary.get(ME).status_code == 200  # 스태프
        assert ordinary.get(OPERATORS).status_code == 403  # 슈퍼유저 아님 — manage 도 거절끼리 일치
        assert root.get(OPERATORS).status_code == 200  # 슈퍼유저
        assert participant.get(ME).status_code == 403  # 비스태프
        assert demoted.get(ME).status_code == 403  # 강등(원천·파생 둘 다 비었다)
        assert inactive.get(ME).status_code == 401  # 비활성 — 앱이 먼저 끊어 비교 자리가 없다

    assert _total(SHADOW_MISMATCH) == mismatch_before, "그림자가 불일치를 냈다"
    assert _total(SHADOW_COMPARED) == compared_before + 7  # ordinary 1+2, root 2, plain 1, demoted 1 (access·manage 각각)
    assert not [r for r in caplog.records if r.name == "core.kit_shadow_mismatch"]


def test_shadow_mismatch_is_counted_not_enforced(caplog):
    """배정만 지운 스태프 — 앱은 허용(200)하고 키트는 거부하니 불일치로 세되 응답은 앱 판정 그대로다."""

    client = _operator("sh-drift")
    user = User.objects.get(username="sh-drift")
    RoleAssignment.objects.filter(membership__user=user).delete()

    before = _total(SHADOW_MISMATCH)
    with caplog.at_level(logging.WARNING, logger="core.kit_shadow_mismatch"):
        response = client.get(ME)

    assert response.status_code == 200  # 강제하지 않는다
    assert _total(SHADOW_MISMATCH) == before + 1
    assert SHADOW_MISMATCH.labels(scope="operator.access", legacy="true", kit="false")._value.get() >= 1
    messages = [r.getMessage() for r in caplog.records if r.name == "core.kit_shadow_mismatch"]
    assert len(messages) == 1 and "core.kit_shadow_mismatch" in messages[0] and "legacy=True" in messages[0]


def test_operator_auth_response_unchanged_in_shadow_mode(monkeypatch):
    """키트 판정이 터져도 앱 응답은 그대로다 — 키트 오류가 라우터로 번지지 않는다."""

    client = _operator("sh-stable")
    baseline = client.get(ME)

    def boom(*args, **kwargs):
        raise RuntimeError("키트 판정 장애(시험)")

    monkeypatch.setattr(kit_authz, "check", boom)
    before = _total(SHADOW_MISMATCH)
    failing = client.get(ME)

    assert (failing.status_code, failing.json()) == (baseline.status_code, baseline.json()) == (200, baseline.json())
    assert _total(SHADOW_MISMATCH) == before + 1  # 판정할 수 없으면 닫힘으로 세어 불일치로 드러난다


def test_shadow_costs_no_extra_query_beyond_scope_middleware(monkeypatch):
    client = _operator("sh-queries")
    client.get(ME)  # 워밍업

    with CaptureQueriesContext(connection) as with_shadow:
        client.get(ME)
    monkeypatch.setattr("core.operator_auth.shadow_compare", lambda *a, **k: None)
    with CaptureQueriesContext(connection) as without_shadow:
        client.get(ME)

    assert len(with_shadow) == len(without_shadow)
