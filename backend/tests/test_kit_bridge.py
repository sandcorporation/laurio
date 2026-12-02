"""기본 테넌트와 키트 `Principal` 다리 (#1556, spec #1553 T02).

참가자(JWT)는 키트 주체로 **보이게만** 하고 발급·회전·쿠키는 그대로다. 운영자(세션)는 키트 `TenantMiddleware` 가
주체를 만든다. 운영자 요청에만 테넌트·멤버십 조회가 생기고, 참가자·익명 요청의 쿼리 수는 그대로여야 한다.
"""

from __future__ import annotations

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext

from core.kit_bridge import PARTICIPANT_ISSUER, ParticipantPrincipalMiddleware, participant_principal
from sandcorp_kit.core.models import Membership, Tenant
from sandcorp_kit.core.principal import Principal

pytestmark = pytest.mark.django_db

PROBE = "/kit-probe"
ORIGIN = "http://testserver"
OPERATOR_PW = "operator-pw-9134-xyz"
BRIDGE_MIDDLEWARE = {
    "core.kit_bridge.ParticipantPrincipalMiddleware",
    "sandcorp_kit.core.middleware.TenantMiddleware",
}

probe = override_settings(ROOT_URLCONF="tests.kit_probe_urls")


def _participant(client: Client, uid: str = "kit-bridge") -> dict:
    response = client.post(
        "/api/auth/social/kakao/login",
        data={"access_token": f"{uid}:{uid}@example.com"},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def _operator(username: str = "kit-op") -> Client:
    call_command("create_operator", username, password=OPERATOR_PW)
    client = Client()
    response = client.post(
        "/api/operator/login",
        data={"username": username, "password": OPERATOR_PW},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )
    assert response.status_code == 200, response.content
    return client


def _bearer(access: str) -> dict:
    return {"HTTP_AUTHORIZATION": f"Bearer {access}"}


def _probe_queries(cookies=None, **headers) -> tuple[int, int]:
    """(키트 미들웨어가 있을 때, 없을 때) `/kit-probe` 한 번의 쿼리 수.

    Django 클라이언트는 첫 요청에 미들웨어 체인을 만들어 두고 쓴다 — 설정을 바꿔 비교하려면 클라이언트를 새로 만든다.
    같은 쿠키(세션)를 실어 둘의 로그인 상태를 같게 한다."""

    counts = []
    for kit_middleware in (True, False):
        with override_settings(
            ROOT_URLCONF="tests.kit_probe_urls",
            MIDDLEWARE=[m for m in settings.MIDDLEWARE if kit_middleware or m not in BRIDGE_MIDDLEWARE],
        ):
            fresh = Client()
            if cookies is not None:
                fresh.cookies = cookies
            with CaptureQueriesContext(connection) as captured:
                assert fresh.get(PROBE, **headers).status_code == 200
        counts.append(len(captured))
    return counts[0], counts[1]


def test_default_tenant_exists_after_migrate():
    tenants = list(Tenant.objects.filter(slug="default"))

    assert len(tenants) == 1
    assert tenants[0].name == "default"
    assert tenants[0].status == "active"


def test_participant_principal_fields():
    user = get_user_model().objects.create_user(username="kakao:principal", email="x@example.com")

    principal = participant_principal(user)

    assert principal == Principal(iss="codemit:web", sub=str(user.pk), kind="user", via="web", user_id=str(user.pk))
    assert PARTICIPANT_ISSUER == "codemit:web"
    assert isinstance(principal.user_id, str) and isinstance(principal.sub, str)
    assert principal.scopes == frozenset()
    assert principal.display == ""  # 아이디를 감사 칸에 싣지 않는다
    assert principal.tenant_id is None and principal.membership_id is None


@probe
def test_participant_request_gets_web_principal_without_extra_queries(client):
    pair = _participant(client)
    user_id = str(get_user_model().objects.get(username="kakao:kit-bridge").pk)

    body = client.get(PROBE, **_bearer(pair["access"])).json()
    assert body["principal"] == {
        "iss": "codemit:web",
        "sub": user_id,
        "kind": "user",
        "via": "web",
        "user_id": user_id,
        "client_id": None,
        "tenant_id": None,
        "membership_id": None,
        "scopes": [],
        "display": "",
    }

    with_kit, without_kit = _probe_queries(**_bearer(pair["access"]))
    assert with_kit == without_kit, "참가자 요청에 키트 때문에 쿼리가 늘었다"


@probe
def test_anonymous_request_has_no_principal(client):
    assert client.get(PROBE).json() == {"principal": None}
    # 무효한 Bearer 도 주체가 되지 않는다.
    assert client.get(PROBE, HTTP_AUTHORIZATION="Bearer not-a-token").json() == {"principal": None}

    with_kit, without_kit = _probe_queries()
    assert with_kit == without_kit, "익명 요청에 키트 때문에 쿼리가 늘었다"


@probe
def test_operator_request_has_session_principal_with_default_tenant():
    operator = _operator()
    user = get_user_model().objects.get(username="kit-op")
    default_tenant = Tenant.objects.get(slug="default")

    principal = operator.get(PROBE).json()["principal"]

    assert principal["iss"] == "kit:session"
    assert principal["kind"] == "user" and principal["via"] == "web"
    assert principal["user_id"] == str(user.pk) and principal["sub"] == str(user.pk)
    assert principal["tenant_id"] == default_tenant.pk
    # 운영자는 기본 테넌트의 활성 멤버십이 있다(T04, `accounts/kit_roles.py`).
    assert principal["membership_id"] == Membership.objects.get(user=user, tenant=default_tenant).pk
    assert principal["display"] == "kit-op"

    # 운영자 요청에만 테넌트·멤버십 조회가 생긴다.
    with_kit, without_kit = _probe_queries(cookies=operator.cookies)
    assert with_kit > without_kit


@probe
def test_operator_session_with_participant_bearer_is_rejected_at_the_boundary(client):
    """세션 쿠키와 Bearer 가 한 요청에 함께 오면 키트 `CredentialBoundary`(T07)가 먼저 400 으로 거절한다. 실제 표면은 섞지 않는다 —
    운영자 앱은 Bearer 를 안 보내고 참가자 BFF 는 쿠키를 넘기지 않는다. (다리의 「세션이 이긴다」는 아래 직접 호출 시험이 지킨다.)"""

    pair = _participant(client)
    operator = _operator()

    response = operator.get(PROBE, **_bearer(pair["access"]))

    assert response.status_code == 400 and response.json()["error"] == "ambiguous_credentials"


@probe
def test_single_tenant_mode_ignores_tenant_headers_and_subdomains(client):
    """단일 모드는 `TENANT_RESOLVERS` 를 부르지 않는다 — 클라이언트가 보낸 테넌트 값은 아무 일도 하지 않는다."""

    Tenant.objects.create(slug="other", name="other")
    operator = _operator()
    default_tenant = Tenant.objects.get(slug="default")

    with override_settings(ALLOWED_HOSTS=["*"]):
        response = operator.get(PROBE, HTTP_X_TENANT="other", HTTP_HOST="other.example.com")

    assert response.status_code == 200, response.content
    assert response.json()["principal"]["tenant_id"] == default_tenant.pk
    assert client.get(PROBE, HTTP_X_TENANT="nonexistent").status_code == 200


def test_operator_session_wins_over_participant_bearer():
    """직접 호출 — 세션 사용자가 있으면 주입하지 않고, 없고 `auth_user` 만 있으면 주입한다."""

    class _User:
        pk = 7
        is_authenticated = True

    class _Anonymous:
        is_authenticated = False

    class _Request:
        def __init__(self, *, auth_user, user):
            self.auth_user = auth_user
            self.user = user

    from sandcorp_kit.core.tenancy import TOKEN_PRINCIPAL_ATTR

    middleware = ParticipantPrincipalMiddleware(lambda request: request)

    session_wins = middleware(_Request(auth_user=_User(), user=_User()))
    assert not hasattr(session_wins, TOKEN_PRINCIPAL_ATTR)

    bearer_only = middleware(_Request(auth_user=_User(), user=_Anonymous()))
    assert getattr(bearer_only, TOKEN_PRINCIPAL_ATTR)().user_id == "7"

    nobody = middleware(_Request(auth_user=None, user=_Anonymous()))
    assert not hasattr(nobody, TOKEN_PRINCIPAL_ATTR)
