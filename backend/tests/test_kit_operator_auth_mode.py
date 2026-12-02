"""운영자 판정 전환 (#1560, spec #1553 T06) — `KIT_OPERATOR_AUTH=kit` 이면 원천과 파생이 **둘 다** 맞을 때만 허용한다.

앱 문구·401/403 구분은 그대로이고 키트 오류가 앱 라우터로 번지지 않는다. 기본값 `legacy` 에서는 동작이 바뀌지 않는다.
"""

from __future__ import annotations

from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, override_settings

from sandcorp_kit.audit.models import AuditEvent
from sandcorp_kit.perm.models import RoleAssignment

pytestmark = pytest.mark.django_db

PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
ME = "/api/operator/me"
LOGOUT = "/api/operator/logout"
NOT_OPERATOR = {"detail": "Operator 권한이 필요합니다."}
User = get_user_model()
BOTH_MODES = pytest.mark.parametrize("mode", ["legacy", "kit"])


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


def test_default_mode_is_legacy():
    assert settings.KIT_OPERATOR_AUTH == "legacy"


def test_kit_mode_demoted_operator_refused_next_request():
    client = _operator("k-demoted")
    with override_settings(KIT_OPERATOR_AUTH="kit"):
        assert client.get(ME).status_code == 200
        user = User.objects.get(username="k-demoted")
        user.is_staff = False
        user.save(update_fields=["is_staff"])

        response = client.get(ME)

    assert response.status_code == 403 and response.json() == NOT_OPERATOR


def test_kit_mode_role_without_is_staff_is_refused():
    """원천이 거짓인데 배정만 남은 사용자 — 신호 없는 길로 `is_staff` 만 껐다."""

    client = _operator("k-role-only")
    user = User.objects.get(username="k-role-only")
    User.objects.filter(pk=user.pk).update(is_staff=False)
    assert RoleAssignment.objects.filter(membership__user=user).exists()  # 배정은 그대로

    with override_settings(KIT_OPERATOR_AUTH="kit"):
        response = client.get(ME)

    assert response.status_code == 403 and response.json() == NOT_OPERATOR
    event = AuditEvent.objects.get(kind="security", action="operator.access")
    assert event.meta["reason"] == "not_staff"


def test_kit_mode_staff_without_role_is_refused():
    """원천은 참인데 배정만 지운 사용자 — legacy 는 허용하고 kit 은 거절한다."""

    client = _operator("k-staff-only")
    user = User.objects.get(username="k-staff-only")
    RoleAssignment.objects.filter(membership__user=user).delete()

    assert client.get(ME).status_code == 200  # legacy(기본)는 앱 판정 그대로
    with override_settings(KIT_OPERATOR_AUTH="kit"):
        response = client.get(ME)

    assert response.status_code == 403 and response.json() == NOT_OPERATOR  # 키트 오류가 아니라 앱 문구
    event = AuditEvent.objects.get(kind="security", action="operator.access")
    assert event.meta["reason"] == "scope"


def test_kit_mode_superuser_gate_needs_the_manage_scope_too():
    root = _operator("k-root", superuser=True)
    user = User.objects.get(username="k-root")
    # 상위 운영자 역할을 일반 운영자 역할로 바꿔 치기 — 원천(is_superuser)은 참, 파생(operator.manage)은 없다.
    from sandcorp_kit.perm.models import Role

    RoleAssignment.objects.filter(membership__user=user).update(role=Role.objects.get(tenant__isnull=True, key="operator"))

    assert root.get("/api/operator/operators").status_code == 200  # legacy
    with override_settings(KIT_OPERATOR_AUTH="kit"):
        response = root.get("/api/operator/operators")

    assert response.status_code == 403
    assert response.json() == {"detail": "Operator 를 관리하려면 상위 등급이 필요합니다."}


@BOTH_MODES
def test_kit_mode_public_requests_unaffected_and_logout_stays_403_for_demoted_session(mode):
    client = _operator("k-public")
    user = User.objects.get(username="k-public")
    user.is_staff = False
    user.save(update_fields=["is_staff"])

    with override_settings(KIT_OPERATOR_AUTH=mode):
        assert client.get("/api/health").status_code == 200  # 공개 API 는 뷰 앞에서 막히지 않는다
        logout = client.post(LOGOUT, HTTP_ORIGIN=ORIGIN)
        assert logout.status_code == 403 and logout.json() == NOT_OPERATOR  # 현행대로(S14b)
        participant = Client()
        pair = participant.post(
            "/api/auth/social/kakao/login",
            data={"access_token": f"pub-{mode}:p@example.com"},
            content_type="application/json",
        ).json()
        assert participant.get("/api/accounts/me", HTTP_AUTHORIZATION=f"Bearer {pair['access']}").status_code == 200


def test_invalid_switch_value_fails_the_boot(monkeypatch):
    import importlib

    import config.settings as settings_module

    monkeypatch.setenv("CODEMIT_KIT_OPERATOR_AUTH", "both")
    from django.core.exceptions import ImproperlyConfigured

    with pytest.raises(ImproperlyConfigured):
        importlib.reload(settings_module)
    monkeypatch.delenv("CODEMIT_KIT_OPERATOR_AUTH")
    importlib.reload(settings_module)
