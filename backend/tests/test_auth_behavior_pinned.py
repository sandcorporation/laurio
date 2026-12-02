"""현행 인증·권한 동작을 고정한다 — 특성화 시험 (#1554, spec #1553, S1~S24).

공용 키트(`sandcorp_kit`)를 얹는 사슬 전체가 이 파일을 **고치지 않고** 통과해야 한다. 여기 있는 시험은
옳다고 주장하는 것이 아니라 「지금 이렇게 동작한다」를 못 박는다 — 이후 티켓이 이 가운데 하나를 깨뜨리면
동작이 바뀐 것이고, 의도한 변경이면 그 티켓이 스펙에서 「다르다」고 적은 자리뿐이다.

고정하는 시나리오: 참가자 S1~S6·S24, 운영자 S7~S14·S14b·S10, 외부 AI 도구 S15~S19·S20, 내부 틱 S21.
(결제 S22·S23 은 사슬 D 뒤까지 손대지 않으므로 여기 없다.) 시나리오 번호는 스펙 4절의 것이다.

시임은 마운트된 HTTP API 다 — ORM 으로 상태를 만들지 않는다. 운영자 계정은 `create_operator` 명령(앱의
부트스트랩 경로)으로 만들고, 참가자는 `FakeSocialAdapter` 로 로그인한다. 예외 둘: S14b 는 「직접 저장」이
시나리오 자체이고, 토큰 만료는 발급 시각을 과거로 옮겨 만든다(`jwt.decode` 가 실제 시각으로 만료를 본다).
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.management import call_command
from django.test import Client, override_settings

from classroom.models import ConnectedAppWrite
from classroom.tests.test_classroom_connected_apps import (
    APPS_URL,
    REVOKE_URL,
    TOKEN_URL,
    _call_list_my_classes,
    _connect,
    _rpc,
)
from tests.classroom_scenarios import (
    CLASSES_URL,
    auth_header,
    create_class,
    internal_headers,
    login,
)

pytestmark = pytest.mark.django_db

OPERATOR_PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
LOGIN_URL = "/api/operator/login"
LOGOUT_URL = "/api/operator/logout"
ME_URL = "/api/operator/me"
OPERATORS_URL = "/api/operator/operators"
TICK_URL = "/api/internal/tick"

LOGIN_FAILED = "아이디 또는 비밀번호가 올바르지 않습니다."
NOT_OPERATOR = "Operator 권한이 필요합니다."
NOT_SUPERUSER = "Operator 를 관리하려면 상위 등급이 필요합니다."
BAD_ORIGIN = "요청의 Origin이 유효하지 않아 거부되었습니다."


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    caches["rate_limits"].clear()
    yield
    caches["rate_limits"].clear()


# --- 도우미 ----------------------------------------------------------------------


def _make_operator(username: str = "alice", *, superuser: bool = False):
    call_command("create_operator", username, password=OPERATOR_PW, superuser=superuser)
    return get_user_model().objects.get(username=username)


def _post_login(client, username="alice", password=OPERATOR_PW, origin: str | None = ORIGIN):
    headers = {"HTTP_ORIGIN": origin} if origin is not None else {}
    return client.post(
        LOGIN_URL,
        data={"username": username, "password": password},
        content_type="application/json",
        **headers,
    )


def _operator_client(username: str = "alice", *, superuser: bool = False, **client_kwargs) -> Client:
    _make_operator(username, superuser=superuser)
    client = Client(**client_kwargs)
    assert _post_login(client, username).status_code == 200
    return client


def _bearer(access: str) -> dict:
    return {"HTTP_AUTHORIZATION": f"Bearer {access}"}


def _participant_login(client, token: str = "uid-pinned:pinned@example.com") -> dict:
    response = client.post(
        "/api/auth/social/kakao/login",
        data={"access_token": token},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    return response.json()


def _refresh(client, refresh: str):
    return client.post("/api/auth/refresh", data={"refresh": refresh}, content_type="application/json")


# --- S1~S6: 참가자 ----------------------------------------------------------------


def test_participant_social_login_issues_a_token_pair_without_a_session_cookie(client):
    """S1 — 쿠키 쌍은 BFF 가 구우므로 백엔드는 토큰만 돌려주고, 세션 쿠키는 만들지 않는다."""

    response = client.post(
        "/api/auth/social/kakao/login",
        data={"access_token": "uid-s1:s1@example.com"},
        content_type="application/json",
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"access", "refresh", "token_type"}
    assert body["token_type"] == "bearer"
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert client.get("/api/accounts/me", **_bearer(body["access"])).status_code == 200


def test_participant_logout_blacklists_access_and_refresh(client):
    """S2 — 로그아웃은 access·refresh 를 블랙리스트에 올리고, 둘 다 그 자리에서 거절된다."""

    pair = _participant_login(client)

    response = client.post(
        "/api/auth/logout",
        data={"refresh": pair["refresh"]},
        content_type="application/json",
        **_bearer(pair["access"]),
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.get("/api/accounts/me", **_bearer(pair["access"])).status_code == 401
    assert _refresh(client, pair["refresh"]).status_code == 401


def test_participant_refresh_rotation_and_blacklist(client):
    """S3 — 회전하면 새 쌍이 나오고, 쓴 refresh 는 블랙리스트에 올라 다시 못 쓴다."""

    pair = _participant_login(client)

    rotated = _refresh(client, pair["refresh"])

    assert rotated.status_code == 200
    new_pair = rotated.json()
    assert new_pair["access"] != pair["access"]
    assert new_pair["refresh"] != pair["refresh"]
    assert _refresh(client, pair["refresh"]).status_code == 401  # 재사용은 막힌다
    assert client.get("/api/accounts/me", **_bearer(new_pair["access"])).status_code == 200
    assert _refresh(client, new_pair["refresh"]).status_code == 200


def test_participant_expired_access_is_401_and_refresh_recovers(client, clock):
    """S3 — access(5분)가 만료되면 보호 API 는 401 이고, 유효한 refresh 로 회전한 뒤 성공한다."""

    real_now = clock.now()
    clock.set(real_now - timedelta(minutes=10))
    pair = _participant_login(client, "uid-s3-expired:s3@example.com")
    clock.set(real_now)

    assert client.get("/api/accounts/me", **_bearer(pair["access"])).status_code == 401

    rotated = _refresh(client, pair["refresh"])
    assert rotated.status_code == 200
    assert client.get("/api/accounts/me", **_bearer(rotated.json()["access"])).status_code == 200


def test_participant_expired_refresh_is_401(client, clock):
    """S4 — refresh(14일)도 만료되면 회전이 401 이고 보호 API 에도 새 토큰이 없다."""

    real_now = clock.now()
    clock.set(real_now - timedelta(days=15))
    pair = _participant_login(client, "uid-s4-expired:s4@example.com")
    clock.set(real_now)

    assert _refresh(client, pair["refresh"]).status_code == 401
    assert client.get("/api/accounts/me", **_bearer(pair["access"])).status_code == 401


def test_participant_token_cannot_reach_operator_api(client):
    """S5 — 참가자 JWT 는 운영자 경로에서 401 이다(세션이 없다)."""

    pair = _participant_login(client)

    assert client.get(ME_URL, **_bearer(pair["access"])).status_code == 401
    assert client.get(OPERATORS_URL, **_bearer(pair["access"])).status_code == 401


def test_participant_cannot_reach_another_instructors_class(client):
    """S6 — 남의 클래스 강사 API 는 404 다(있는지도 알리지 않는다). 감사 추가는 범위 밖."""

    owner = login(client, uid="s6-owner")
    stranger = login(client, uid="s6-stranger")
    class_id = create_class(client, owner["access"], name="남의 클래스", with_key=False)

    assert client.get(f"{CLASSES_URL}/{class_id}", **auth_header(stranger["access"])).status_code == 404
    assert client.get(f"{CLASSES_URL}/{class_id}", **auth_header(owner["access"])).status_code == 200


def test_participant_social_login_and_refresh_work_with_expired_or_missing_access(client, clock):
    """S24 — `social_login`·`refresh` 는 `auth=None` 이라 access 가 없거나 만료돼도 불린다."""

    real_now = clock.now()
    clock.set(real_now - timedelta(minutes=10))
    stale = _participant_login(client, "uid-s24:s24@example.com")
    clock.set(real_now)
    assert client.get("/api/accounts/me", **_bearer(stale["access"])).status_code == 401

    # 만료된 access 를 실어도, 아무것도 안 실어도 로그인은 된다.
    for headers in (_bearer(stale["access"]), {}):
        response = client.post(
            "/api/auth/social/kakao/login",
            data={"access_token": "uid-s24:s24@example.com"},
            content_type="application/json",
            **headers,
        )
        assert response.status_code == 200, response.content

    # refresh 도 만료된 access 헤더와 상관없이 회전한다.
    fresh = _participant_login(client, "uid-s24-b:s24b@example.com")
    assert _refresh(client, fresh["refresh"]).status_code == 200
    again = _participant_login(client, "uid-s24-b:s24b@example.com")
    assert client.post(
        "/api/auth/refresh",
        data={"refresh": again["refresh"]},
        content_type="application/json",
        **_bearer(stale["access"]),
    ).status_code == 200


# --- S7~S11: 운영자 로그인·세션·Origin -----------------------------------------------


def test_operator_login_issues_the_session_cookie_and_me_works(client):
    """S7 — 올바른 로그인은 200, 세션 쿠키(HttpOnly)가 발급되고 `/me` 가 신원을 답한다."""

    _make_operator()

    response = _post_login(client)

    assert response.status_code == 200
    assert response.json() == {"id": get_user_model().objects.get(username="alice").id, "username": "alice", "is_superuser": False, "is_active": True}
    assert settings.SESSION_COOKIE_NAME == "codemit_operator_session"
    assert response.cookies[settings.SESSION_COOKIE_NAME]["httponly"]
    assert client.get(ME_URL).status_code == 200


def test_operator_login_failure_message_is_single(client):
    """S8 — 틀린 비밀번호·없는 아이디·비활성·`is_staff` 아님 모두 401 이고 문구·본문이 같으며 쿠키가 없다."""

    _make_operator("known")
    inactive = _make_operator("inactive")
    inactive.is_active = False
    inactive.save(update_fields=["is_active"])
    get_user_model().objects.create_user(username="participant", password=OPERATOR_PW)  # staff 가 아니다

    attempts = [
        ("known", "wrong-9134-xyz"),
        ("nobody", "whatever-9134-xyz"),
        ("inactive", OPERATOR_PW),
        ("participant", OPERATOR_PW),
    ]
    bodies = []
    for username, password in attempts:
        anonymous = Client()
        response = _post_login(anonymous, username, password)
        assert response.status_code == 401, (username, response.content)
        assert settings.SESSION_COOKIE_NAME not in response.cookies, username
        assert "sessionid" not in response.cookies
        bodies.append(response.json())

    assert all(body == bodies[0] for body in bodies)
    assert bodies[0]["detail"] == LOGIN_FAILED


def test_operator_login_has_no_lockout_today(client):
    """S8 의 「현행」 — 잠금이 없다. 열 번 틀려도 429 가 아니라 계속 401 이고, 맞는 비밀번호는 통과한다.
    (키트 세션 로그인으로 바뀌면 이 시험의 「5회/15분 잠금」 부분이 달라지는 것이 스펙에 적힌 유일한 차이다.)"""

    _make_operator()

    for _ in range(10):
        assert _post_login(client, "alice", "wrong-9134-xyz").status_code == 401

    assert _post_login(client).status_code == 200


def test_operator_logout_ends_the_session_at_once(client):
    """S9 — 로그아웃 뒤 다음 요청부터 401, 쿠키가 비워진다."""

    _make_operator()
    _post_login(client)
    assert client.get(ME_URL).status_code == 200

    response = client.post(LOGOUT_URL, HTTP_ORIGIN=ORIGIN)

    assert response.status_code == 200
    assert response.json() == {"detail": "로그아웃되었습니다."}
    assert client.get(ME_URL).status_code == 401


def test_operator_session_keeps_the_model_backend_path_and_survives_a_fresh_client(client):
    """S10 — 적용 전 세션이 적용 뒤에도 산다: 세션은 `ModelBackend` 경로·해시와 함께 저장되고, 같은 쿠키만
    실은 새 클라이언트가 같은 신원으로 읽힌다. 인증 백엔드가 바뀌어도 이 세션은 다시 로그인시키지 않는다."""

    operator = _make_operator()
    _post_login(client)
    sessionid = client.cookies[settings.SESSION_COOKIE_NAME].value

    from django.contrib.sessions.backends.cache import SessionStore

    data = SessionStore(session_key=sessionid).load()
    assert data["_auth_user_id"] == str(operator.pk)
    assert data["_auth_user_backend"] == "django.contrib.auth.backends.ModelBackend"
    assert data["_auth_user_hash"]

    other = Client()
    other.cookies[settings.SESSION_COOKIE_NAME] = sessionid
    assert other.get(ME_URL).status_code == 200


def test_operator_post_with_wrong_origin_is_403(client):
    """S11 — 변경 요청의 Origin 이 다르거나 없으면 403 이고 세션은 살아 있다. 읽기는 검사하지 않는다."""

    _make_operator()
    _post_login(client)

    wrong = client.post(LOGOUT_URL, HTTP_ORIGIN="https://evil.example")
    missing = client.post(LOGOUT_URL)

    assert wrong.status_code == 403
    assert wrong.json() == {"detail": BAD_ORIGIN}
    assert missing.status_code == 403
    assert client.get(ME_URL, HTTP_ORIGIN="https://evil.example").status_code == 200
    # 로그인 자체도 변경 요청이라 Origin 을 본다.
    assert _post_login(Client(), origin="https://evil.example").status_code == 403
    assert _post_login(Client(), origin=None).status_code == 403


def test_operator_ninja_auth_callable_does_not_enforce_csrf_tokens():
    """운영자 API 는 ninja `auth` 콜러블이라 Django CSRF 토큰이 걸리지 않는다 — 방어는 SameSite+Origin
    하나다(ADR-0016, E5). `enforce_csrf_checks=True` 클라이언트가 토큰 없이도 로그인·변경에 성공한다.
    T07(키트 세션 로그인)이 이 성질에 기댄다."""

    _make_operator("root", superuser=True)
    strict = Client(enforce_csrf_checks=True)

    assert _post_login(strict, "root").status_code == 200  # 로그인(auth=None)에도 토큰이 없다
    created = strict.post(
        OPERATORS_URL,
        data={"username": "csrf-free", "password": OPERATOR_PW},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )
    assert created.status_code == 201, created.content
    assert strict.post(LOGOUT_URL, HTTP_ORIGIN=ORIGIN).status_code == 200


# --- S12~S14b: 운영자 판정 --------------------------------------------------------------


def test_operator_non_staff_session_gets_403_not_401(client):
    """S12 — 비운영자 세션은 401 이 아니라 403 `Operator 권한이 필요합니다.` 이다."""

    participant = get_user_model().objects.create_user(username="plain")
    client.force_login(participant)

    for url in (ME_URL, OPERATORS_URL):
        response = client.get(url)
        assert response.status_code == 403, url
        assert response.json() == {"detail": NOT_OPERATOR}


def test_operator_non_superuser_cannot_manage_operators(client):
    """S13 — 슈퍼유저가 아닌 운영자의 운영자 생성·목록·비활성화는 403 이다."""

    ordinary = _operator_client("ordinary")
    target = _make_operator("target")

    created = ordinary.post(
        OPERATORS_URL,
        data={"username": "smuggled", "password": OPERATOR_PW},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )
    assert created.status_code == 403
    assert created.json() == {"detail": NOT_SUPERUSER}
    assert ordinary.get(OPERATORS_URL).status_code == 403
    assert ordinary.post(f"{OPERATORS_URL}/{target.pk}/deactivate", HTTP_ORIGIN=ORIGIN).status_code == 403
    assert not get_user_model().objects.filter(username="smuggled").exists()
    assert ordinary.get(ME_URL).status_code == 200  # 운영자 자격은 그대로다


def test_operator_deactivated_loses_access_next_request(client):
    """S14 — 슈퍼유저가 API 로 비활성화하면 그 운영자는 다음 요청부터 401 이다."""

    root = _operator_client("root", superuser=True)
    victim = _operator_client("victim")
    victim_id = get_user_model().objects.get(username="victim").pk
    assert victim.get(ME_URL).status_code == 200

    response = root.post(f"{OPERATORS_URL}/{victim_id}/deactivate", HTTP_ORIGIN=ORIGIN)

    assert response.status_code == 200, response.content
    assert victim.get(ME_URL).status_code == 401
    assert _post_login(Client(), "victim").status_code == 401  # 새 로그인도 막힌다
    assert root.get(ME_URL).status_code == 200


def test_operator_reactivated_resumes_same_session(client):
    """S14 — 비활성 동안 401, 재활성화하면 **같은 쿠키**로 `/me` 가 200 이다(세션은 지워지지 않는다)."""

    root = _operator_client("root", superuser=True)
    victim = _operator_client("victim")
    victim_id = get_user_model().objects.get(username="victim").pk
    cookie = victim.cookies[settings.SESSION_COOKIE_NAME].value

    assert root.post(f"{OPERATORS_URL}/{victim_id}/deactivate", HTTP_ORIGIN=ORIGIN).status_code == 200
    assert victim.get(ME_URL).status_code == 401
    assert root.post(f"{OPERATORS_URL}/{victim_id}/reactivate", HTTP_ORIGIN=ORIGIN).status_code == 200

    assert victim.cookies[settings.SESSION_COOKIE_NAME].value == cookie
    assert victim.get(ME_URL).status_code == 200


def test_operator_demoted_by_direct_save_gets_403_on_operator_api_and_logout_public_api_passes(client):
    """S14b — `is_staff=False` 직접 저장(API 밖): 운영자 API 와 로그아웃은 403(앱 문구), 공개 API 는 통과한다.
    운영자 라우터 전체에 `OperatorAuth` 가 걸려 로그아웃에도 `auth=None` 이 없다."""

    victim = _operator_client("victim")
    user = get_user_model().objects.get(username="victim")
    assert victim.get(ME_URL).status_code == 200

    user.is_staff = False
    user.save(update_fields=["is_staff"])

    for response in (victim.get(ME_URL), victim.post(LOGOUT_URL, HTTP_ORIGIN=ORIGIN)):
        assert response.status_code == 403
        assert response.json() == {"detail": NOT_OPERATOR}
    # 공개 API 는 세션을 보지 않고 통과한다.
    assert victim.get("/api/health").status_code == 200


# --- S15~S20: 외부 AI 도구 ----------------------------------------------------------------


def test_connected_app_registration_consent_and_token_issue(client):
    """S15 — DCR·동의·코드 교환은 앱의 인가 서버 그대로다: 불투명 토큰, 1시간, 리프레시 토큰."""

    instructor = login(client, uid="s15-teacher")

    connected = _connect(client, instructor["access"])

    assert connected["token_type"] == "Bearer"
    assert connected["expires_in"] == 3600
    assert connected["access_token"].startswith("cmt_at_")
    assert connected["refresh_token"]
    assert _call_list_my_classes(client, connected["access_token"]).status_code == 200
    assert [row["name"] for row in client.get(APPS_URL, **auth_header(instructor["access"])).json()] == ["Claude"]


def test_connected_app_token_expires_after_one_hour(client, clock):
    """S16 — 1시간이 지나면 같은 토큰이 401 `invalid_token` 이다."""

    instructor = login(client, uid="s16-teacher")
    access = _connect(client, instructor["access"])["access_token"]
    assert _call_list_my_classes(client, access).status_code == 200

    clock.advance(hours=1, seconds=1)

    expired = _call_list_my_classes(client, access)
    assert expired.status_code == 401
    assert 'error="invalid_token"' in expired["WWW-Authenticate"]


def test_connected_app_revoked_is_refused_immediately(client):
    """S17 — 연결을 끊으면(`revoked_at`) 그 앱의 access·refresh 가 그 자리에서 거절된다. 폐기 엔드포인트도 같다."""

    instructor = login(client, uid="s17-teacher")
    connected = _connect(client, instructor["access"])
    app_id = client.get(APPS_URL, **auth_header(instructor["access"])).json()[0]["id"]

    assert client.delete(f"{APPS_URL}/{app_id}", **auth_header(instructor["access"])).status_code == 204

    assert _call_list_my_classes(client, connected["access_token"]).status_code == 401
    refreshed = client.post(
        TOKEN_URL,
        data=urlencode(
            {
                "grant_type": "refresh_token",
                "refresh_token": connected["refresh_token"],
                "client_id": connected["client_id"],
            }
        ),
        content_type="application/x-www-form-urlencoded",
    )
    assert refreshed.status_code == 400
    assert client.get(APPS_URL, **auth_header(instructor["access"])).json() == []

    second = _connect(client, instructor["access"])
    revoked = client.post(
        REVOKE_URL,
        data=urlencode({"token": second["access_token"], "client_id": second["client_id"]}),
        content_type="application/x-www-form-urlencoded",
    )
    assert revoked.status_code == 200
    assert _call_list_my_classes(client, second["access_token"]).status_code == 401


def _tool(client, token: str, name: str, arguments: dict) -> dict:
    response = _rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.content
    return response.json()["result"]


def test_mcp_read_write_and_irreversible_tools(client):
    """S18 — 읽기는 기록이 없고, 쓰기는 `ConnectedAppWrite` 한 줄, 되돌릴 수 없는 도구는 확인 표를 받은 뒤에야
    실행되어 기록이 남는다(미리보기는 기록하지 않는다)."""

    instructor = login(client, uid="s18-teacher")
    class_id = create_class(client, instructor["access"], name="웹 스터디", with_key=False)
    token = _connect(client, instructor["access"])["access_token"]

    # 읽기
    read = _tool(client, token, "list_my_classes", {})
    assert read["isError"] is False
    assert [row["id"] for row in read["structuredContent"]["classes"]] == [class_id]
    assert not ConnectedAppWrite.objects.exists()

    # 쓰기
    write = _tool(client, token, "create_class", {"name": "알고리즘 1기", "instructor_display_name": "박강사"})
    assert write["isError"] is False
    made_id = write["structuredContent"]["class"]["id"]
    ((tool, target),) = ConnectedAppWrite.objects.values_list("tool", "target_class_id")
    assert (tool, target) == ("create_class", made_id)

    # 되돌릴 수 없는 도구 — 미리보기(기록 없음) → 확인 표 → 실행(기록)
    preview = _tool(client, token, "delete_class", {"class_id": made_id})
    assert preview["structuredContent"]["status"] == "needs_confirmation"
    assert ConnectedAppWrite.objects.count() == 1
    done = _tool(
        client,
        token,
        "delete_class",
        {"class_id": made_id, "confirmation": preview["structuredContent"]["confirmation"]},
    )
    assert done["isError"] is False
    assert done["structuredContent"]["status"] == "done"
    assert list(ConnectedAppWrite.objects.order_by("id").values_list("tool", flat=True)) == [
        "create_class",
        "delete_class",
    ]


def test_mcp_write_records_connected_app_write_in_same_transaction(client, monkeypatch):
    """S18 — 쓰기와 그 기록은 한 트랜잭션이다: 기록이 실패하면 쓰기도 되돌아가고, 도구가 거절하면 기록도 없다."""

    instructor = login(client, uid="s18-atomic")
    token = _connect(client, instructor["access"])["access_token"]

    def _boom(*args, **kwargs):
        raise RuntimeError("기록 실패")

    monkeypatch.setattr("classroom.mcp.record_write", _boom)
    client.raise_request_exception = False
    failed = _rpc(client, token, "tools/call", {"name": "create_class", "arguments": {"name": "사라질 클래스", "instructor_display_name": "강사"}})
    assert failed.status_code >= 500 or failed.json().get("error")

    listed = _tool(client, token, "list_my_classes", {})
    assert listed["structuredContent"]["classes"] == []  # 쓰기가 같이 되돌아갔다
    assert not ConnectedAppWrite.objects.exists()


@override_settings(CLASSROOM_MCP_CALLS_PER_MINUTE=2)
def test_mcp_calls_over_the_per_minute_limit_get_429(client, clock):
    """S19 — 계정당 분당 상한을 넘으면 429·`Retry-After`, 다음 분에 풀린다."""

    instructor = login(client, uid="s19-teacher")
    access = _connect(client, instructor["access"])["access_token"]
    clock.set(clock.now().replace(second=5) + timedelta(minutes=1))

    for _ in range(2):
        assert _call_list_my_classes(client, access).status_code == 200
    limited = _call_list_my_classes(client, access)

    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == -32000
    assert limited["Retry-After"] == "55"

    clock.advance(minutes=1)
    assert _call_list_my_classes(client, access).status_code == 200


def test_mcp_modern_server_discover_is_answered(client):
    """S20 — modern 판(`server/discover`)과 legacy `initialize` 를 함께 받는다."""

    instructor = login(client, uid="s20-teacher")
    access = _connect(client, instructor["access"])["access_token"]

    discover = _rpc(
        client,
        access,
        "server/discover",
        {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}},
        headers={"HTTP_MCP_PROTOCOL_VERSION": "2026-07-28", "HTTP_MCP_METHOD": "server/discover"},
    )
    assert discover.status_code == 200, discover.content
    assert "2026-07-28" in discover.json()["result"]["supportedVersions"]

    init = _rpc(client, access, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})
    assert init.status_code == 200
    assert init.json()["result"]["protocolVersion"] == "2025-06-18"


# --- S21: 내부 틱 ---------------------------------------------------------------------------


def test_internal_tick_needs_the_internal_token_and_ignores_sessions(client):
    """S21 — `X-Internal-Token` 만 통한다: 토큰 없음·틀림 401, 운영자 세션·참가자 JWT 로는 못 부른다.
    반대로 내부 토큰으로는 운영자 경로에 닿지 못한다."""

    assert client.post(TICK_URL).status_code == 401
    assert client.post(TICK_URL, HTTP_X_INTERNAL_TOKEN="wrong-token").status_code == 401

    operator = _operator_client("alice")
    assert operator.post(TICK_URL, HTTP_ORIGIN=ORIGIN).status_code == 401
    participant = _participant_login(client)
    assert client.post(TICK_URL, **_bearer(participant["access"])).status_code == 401

    assert client.post(TICK_URL, **internal_headers()).status_code == 200
    assert client.get(ME_URL, **internal_headers()).status_code == 401
