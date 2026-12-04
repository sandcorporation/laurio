"""키트 롤백 안전 (#1565, spec #1553 T11) — 되돌려도 운영자가 다시 로그인하지 않는다.

세 가지를 시험으로 고정한다. 단계별 실제 리허설(판 교체·`INSTALLED_APPS` 에서 앱 빼기·`kit_*` 잔여 DB)은 `docs/ops/kit.md` 「롤백 리허설」의 기록이 증명한다.
(b) `kit_auth` 를 뺀 판의 설정에서 이미 만들어진 세션이 산다, (b) 그 설정에서 legacy 로그인이 돈다,
(a) 스위치가 `legacy` 면 `kit_*` 행이 있든 없든 응답이 같다.
"""

from __future__ import annotations

from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, override_settings

from sandcorp_kit.audit.models import AuditEvent
from sandcorp_kit.auth.models import LoginFailure
from sandcorp_kit.core.models import Membership, Tenant
from sandcorp_kit.perm.models import Role, RoleAssignment

pytestmark = pytest.mark.django_db

PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
LOGIN = "/api/operator/login"
ME = "/api/operator/me"
OPERATORS = "/api/operator/operators"
BOTH = pytest.mark.parametrize("mode", ["legacy", "kit"])

# `INSTALLED_APPS` 에서 `sandcorp_kit.auth` 를 빼는 것은 시험 안에서 못 한다 — 앱 레지스트리를 다시 채우면 앱의 스캔 등록이 겹쳐 터진다(`core/scans.py`).
# 앱 목록이 실제로 빠진 부팅은 `docs/ops/kit.md` 「롤백 리허설」(b)가 증명하고, 여기서는 그 판의 나머지 설정(백엔드·미들웨어·스위치)을 건다.
WITHOUT_KIT_AUTH = {
    "AUTHENTICATION_BACKENDS": ["django.contrib.auth.backends.ModelBackend"],
    "MIDDLEWARE": [m for m in settings.MIDDLEWARE if m != "sandcorp_kit.auth.middleware.CredentialBoundary"],
    "KIT_OPERATOR_LOGIN": "legacy",
    "SILENCED_SYSTEM_CHECKS": [],
}


def _post_login(client, username="rb-op", password=PW):
    return client.post(
        LOGIN,
        data={"username": username, "password": password},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )


def _operator(username="rb-op", *, superuser=False) -> None:
    call_command("create_operator", username, password=PW, superuser=superuser, stdout=StringIO())


@BOTH
def test_session_created_with_kit_auth_installed_restores_with_kit_auth_removed(mode):
    _operator()
    client = Client()
    with override_settings(KIT_OPERATOR_LOGIN=mode):
        assert _post_login(client).status_code == 200
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value

    with override_settings(**WITHOUT_KIT_AUTH):
        restored = Client()
        restored.cookies[settings.SESSION_COOKIE_NAME] = cookie
        response = restored.get(ME)

    assert response.status_code == 200 and response.json()["username"] == "rb-op"


def test_app_boots_and_operator_login_works_with_kit_auth_removed():
    """`sandcorp_kit.auth` 만 뺀 설정 + 스위치 `legacy` — core·audit·perm·미들웨어·`kit_roles` 는 그대로. 로그인·로그아웃·거절과 앱 쪽 감사가 돈다."""

    _operator()
    with override_settings(**WITHOUT_KIT_AUTH):
        assert "sandcorp_kit.auth.middleware.CredentialBoundary" not in settings.MIDDLEWARE
        assert settings.AUTHENTICATION_BACKENDS == ["django.contrib.auth.backends.ModelBackend"]
        client = Client()
        assert _post_login(client).status_code == 200
        assert client.get(ME).status_code == 200
        assert _post_login(Client(), "rb-op", "wrong-9134-xyz").status_code == 401  # 단일 문구
        assert client.post("/api/operator/logout", HTTP_ORIGIN=ORIGIN).status_code == 200
        assert client.get(ME).status_code == 401

    # T03 의 앱 쪽 로그인 감사가 돌아와 있다(키트 로그인이 아니라 앱 뷰가 남긴다).
    assert AuditEvent.objects.filter(action="auth.login.succeeded").count() == 1
    assert AuditEvent.objects.filter(action="auth.login.failed").count() == 1
    assert AuditEvent.objects.filter(action="auth.logout").count() == 1


def _snapshot(clients: dict[str, Client]) -> dict[str, tuple[int, dict]]:
    """같은 요청 몇 개의 (상태, 본문)."""

    out: dict[str, tuple[int, dict]] = {}
    for name, (client, method, url) in {
        "root-me": (clients["root"], "get", ME),
        "root-list": (clients["root"], "get", OPERATORS),
        "ordinary-me": (clients["ordinary"], "get", ME),
        "ordinary-list": (clients["ordinary"], "get", OPERATORS),  # 슈퍼유저가 아니라 403
        "plain-me": (clients["plain"], "get", ME),  # 비운영자 세션 403
        "anonymous-me": (Client(), "get", ME),
    }.items():
        response = getattr(client, method)(url)
        out[name] = (response.status_code, response.json())
    return out


def test_legacy_switches_make_kit_tables_irrelevant():
    """두 스위치가 `legacy` 면 `kit_*` 행 유무와 무관하게 응답이 같다 — 키트 표를 비워도(롤백 뒤 잔여 포함) 앱은 앱 판정 그대로다."""

    assert settings.KIT_OPERATOR_AUTH == "legacy" and settings.KIT_OPERATOR_LOGIN == "legacy"
    _operator("rb-root", superuser=True)
    _operator("rb-ordinary")
    get_user_model().objects.create_user(username="rb-plain")
    clients = {"root": Client(), "ordinary": Client(), "plain": Client()}
    assert _post_login(clients["root"], "rb-root").status_code == 200
    assert _post_login(clients["ordinary"], "rb-ordinary").status_code == 200
    clients["plain"].force_login(get_user_model().objects.get(username="rb-plain"))
    with_rows = _snapshot(clients)

    RoleAssignment.objects.all().delete()
    Membership.objects.all().delete()
    Role.objects.all().delete()
    LoginFailure.objects.all().delete()
    AuditEvent.objects.all().delete()
    Tenant.objects.all().delete()  # 기본 테넌트까지 — 키트가 첫 쓰기에 다시 만든다
    without_rows = _snapshot(clients)

    assert with_rows == without_rows
    assert with_rows["root-me"][0] == 200 and with_rows["ordinary-list"][0] == 403 and with_rows["plain-me"][0] == 403
    # 새 로그인도 같다.
    assert _post_login(Client(), "rb-ordinary").status_code == 200
