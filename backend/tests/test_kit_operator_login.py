"""운영자 로그인을 키트 세션으로 (#1561, spec #1553 T07) — 스위치 `KIT_OPERATOR_LOGIN=legacy|kit`(기본 legacy).

`kit` 은 키트 `auth.session` 이 로그인 판단·잠금(같은 아이디 실패 5회/15분)·감사를 맡는다. 단일 실패 문구·401/403 구분·쿠키명·Origin
검사·운영자 서로소는 그대로이고, 잠금만 새로 생긴다(429 `login_locked`). 감사에는 입력한 아이디 원문이 남지 않는다(`LOGIN_ID_IN_AUDIT=hash`).
"""

from __future__ import annotations

import json
import os
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.cache import SessionStore
from django.core import checks
from django.core.management import call_command
from django.test import Client, override_settings

from sandcorp_kit.audit.models import AuditEvent
from sandcorp_kit.auth.models import LoginFailure

pytestmark = pytest.mark.django_db

PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
LOGIN = "/api/operator/login"
ME = "/api/operator/me"
FAILED = "아이디 또는 비밀번호가 올바르지 않습니다."
User = get_user_model()
BOTH = pytest.mark.parametrize("mode", ["legacy", "kit"])


@pytest.fixture
def kit_login():
    with override_settings(KIT_OPERATOR_LOGIN="kit"):
        yield


def _operator(username: str = "lock-op") -> None:
    call_command("create_operator", username, password=PW, stdout=StringIO())


def _post(client, username="lock-op", password=PW):
    return client.post(
        LOGIN,
        data={"username": username, "password": password},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )


def _fail(username: str, times: int) -> None:
    for _ in range(times):
        assert _post(Client(), username, "wrong-9134-xyz").status_code == 401


def test_default_login_mode_is_legacy():
    assert settings.KIT_OPERATOR_LOGIN == "legacy"
    assert settings.AUTHENTICATION_BACKENDS == [
        "accounts.auth_backends.OperatorOnlyBackend",
        "django.contrib.auth.backends.ModelBackend",
    ]


def test_five_failures_in_window_lock_even_correct_password(kit_login):
    _operator()
    _fail("lock-op", 4)
    assert _post(Client()).status_code == 200  # 네 번까지는 맞는 비밀번호가 통한다(그리고 잠금 기록이 지워진다)
    _fail("lock-op", 5)

    response = _post(Client())  # 맞는 비밀번호도 막힌다

    assert response.status_code == 429
    assert settings.SESSION_COOKIE_NAME not in response.cookies


def test_locked_response_is_429_with_login_locked_code(kit_login):
    _operator()
    _fail("lock-op", 5)

    response = _post(Client())

    assert response.status_code == 429
    body = response.json()
    assert body["code"] == "login_locked"
    assert body["detail"] == "로그인 실패가 많아 잠시 로그인할 수 없습니다. 잠시 뒤에 다시 시도하세요."


def test_lock_expires_after_window_and_login_succeeds_again(kit_login, clock):
    _operator()
    _fail("lock-op", 5)
    assert _post(Client()).status_code == 429

    clock.advance(minutes=14)
    assert _post(Client()).status_code == 429  # 아직 창 안이다
    clock.advance(minutes=2)

    assert _post(Client()).status_code == 200


def test_lock_does_not_reveal_unknown_username(kit_login):
    _operator()
    _fail("lock-op", 5)
    _fail("ghost-user", 5)

    known = _post(Client(), "lock-op")
    unknown = _post(Client(), "ghost-user")

    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json()) == (429, known.json())
    assert LoginFailure.objects.count() == 10  # 없는 아이디도 같은 길로 센다


def test_non_staff_correct_password_is_401_single_message_no_session_and_counts_as_failure(kit_login):
    User.objects.create_user(username="plain-user", password=PW)

    response = _post(Client(), "plain-user")

    assert response.status_code == 401 and response.json() == {"detail": FAILED}
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    assert LoginFailure.objects.count() == 1
    (event,) = AuditEvent.objects.filter(action="auth.login.failed")
    assert event.kind == "security" and event.meta["reason"] == "bad_password"
    assert not AuditEvent.objects.filter(action="auth.login.succeeded").exists()


def test_non_staff_failures_lock_like_any_other_username(kit_login):
    User.objects.create_user(username="plain-user", password=PW)
    for _ in range(5):
        assert _post(Client(), "plain-user").status_code == 401  # 올바른 비밀번호지만 운영자가 아니다

    assert _post(Client(), "plain-user").status_code == 429


def test_login_audits_via_kit_audit_without_duplicates(kit_login):
    _operator()

    assert _post(Client(), "lock-op", "wrong-9134-xyz").status_code == 401
    assert _post(Client()).status_code == 200

    assert AuditEvent.objects.filter(action="auth.login.failed").count() == 1  # 앱 쪽 호출은 건너뛴다
    assert AuditEvent.objects.filter(action="auth.login.succeeded").count() == 1


def test_login_audit_never_contains_username_text(kit_login):
    name = "zeta-operator-77"
    _operator(name)
    _fail(name, 5)  # 실패 다섯
    assert _post(Client(), name).status_code == 429  # 잠금
    from sandcorp_kit.auth.models import LoginFailure as _LoginFailure

    _LoginFailure.objects.all().delete()
    assert _post(Client(), name).status_code == 200  # 성공

    rows = AuditEvent.objects.filter(action__startswith="auth.login")
    assert rows.count() >= 7
    dump = json.dumps(
        [[e.meta, e.actor_display, e.target_id, e.actor_sub, e.changes] for e in rows], ensure_ascii=False
    )
    assert name not in dump and name.split("-")[0] not in dump
    failed = rows.filter(action="auth.login.failed").first()
    assert len(failed.meta["username_hash"]) == 64  # 같은 아이디의 반복 시도는 묶인다(해시)
    assert len({e.meta["username_hash"] for e in rows.filter(action="auth.login.failed")}) == 1


def test_existing_session_survives_deploy():
    """적용 전(legacy) 세션 키로 스위치를 켠 뒤에도 호출이 성공한다."""

    _operator()
    client = Client()
    assert _post(client, "lock-op").status_code == 200
    cookie = client.cookies[settings.SESSION_COOKIE_NAME].value

    with override_settings(KIT_OPERATOR_LOGIN="kit"):
        other = Client()
        other.cookies[settings.SESSION_COOKIE_NAME] = cookie
        assert other.get(ME).status_code == 200


@BOTH
def test_login_stores_model_backend_path_in_both_modes(mode):
    _operator()
    client = Client()
    with override_settings(KIT_OPERATOR_LOGIN=mode):
        assert _post(client, "lock-op").status_code == 200

    data = SessionStore(session_key=client.cookies[settings.SESSION_COOKIE_NAME].value).load()
    assert data["_auth_user_backend"] == "django.contrib.auth.backends.ModelBackend"


@BOTH
def test_session_from_legacy_login_survives_t07_revert_settings(mode):
    """T07 을 되돌린 판(`AUTHENTICATION_BACKENDS` 에 `ModelBackend` 만, 스위치 legacy)에서도 이미 만든 세션이 산다."""

    _operator()
    client = Client()
    with override_settings(KIT_OPERATOR_LOGIN=mode):
        assert _post(client, "lock-op").status_code == 200

    with override_settings(
        KIT_OPERATOR_LOGIN="legacy", AUTHENTICATION_BACKENDS=["django.contrib.auth.backends.ModelBackend"]
    ):
        assert client.get(ME).status_code == 200


def test_unlock_operator_logins_command_reopens_locked_operator(kit_login):
    _operator("lock-op")
    _operator("other-op")
    _fail("lock-op", 5)
    _fail("other-op", 5)
    assert _post(Client(), "lock-op").status_code == 429

    out = StringIO()
    call_command("unlock_operator_logins", "--username", " Lock-OP ", stdout=out)  # 키트와 같은 정규화

    assert out.getvalue().strip() == "풀린 실패 기록: 5"
    assert _post(Client(), "lock-op").status_code == 200
    assert _post(Client(), "other-op").status_code == 429  # 다른 아이디는 그대로
    call_command("unlock_operator_logins", stdout=StringIO())
    assert _post(Client(), "other-op").status_code == 200


def test_legacy_login_has_no_lock_and_keeps_not_operator_audit_reason():
    """기본 `legacy` — 잠금이 없고(S8 현행) 감사 사유 구분도 그대로다."""

    User.objects.create_user(username="plain-user", password=PW)
    _operator()
    _fail("lock-op", 8)
    assert _post(Client()).status_code == 200
    assert _post(Client(), "plain-user").status_code == 401
    assert AuditEvent.objects.get(action="auth.login.failed", meta__reason="not_operator")
    assert not LoginFailure.objects.exists()


def test_system_check_clean_with_kit_auth_installed():
    silenced = set(settings.SILENCED_SYSTEM_CHECKS)
    messages = [m for m in checks.run_checks() if m.id not in silenced]
    assert [m.id for m in messages if m.level >= checks.ERROR] == []  # 역참조 이름 충돌(fields.E30x) 등 오류가 없다
    assert [m.id for m in messages if m.id and m.id.startswith("kit_")] == []


def test_dev_check_fail_level_warning_clean_with_kit_auth():
    assert settings.IS_PRODUCTION_DEPLOYMENT is False
    call_command("check", fail_level="WARNING", stdout=StringIO(), stderr=StringIO())  # CI `check --fail-level WARNING` 와 같다


def test_kit_auth_w001_is_deploy_only_and_nothing_is_silenced():
    # 키트 0.4.0(#133) — 세션 쿠키 Secure 경고는 `check --deploy` 에서만 난다. 그래서 개발·CI 의 일반 `check` 는 억제 없이 깨끗하고,
    # 운영 점검(`--deploy`)은 쿠키가 안전하지 않으면 여전히 울린다.
    assert settings.SILENCED_SYSTEM_CHECKS == []
    with override_settings(SESSION_COOKIE_SECURE=False):
        general = [m.id for m in checks.run_checks(tags=[checks.Tags.security])]
        deploy = [m.id for m in checks.run_checks(tags=[checks.Tags.security], include_deployment_checks=True)]
    assert "kit_auth.W001" not in general
    assert "kit_auth.W001" in deploy


def test_production_target_does_not_silence_kit_auth_w001():
    from tests import boot_process
    from tests.test_deployment_config import _production_env

    code = (
        "import django; django.setup(); from django.conf import settings; "
        "print(settings.SILENCED_SYSTEM_CHECKS, settings.SESSION_COOKIE_SECURE, settings.KIT_OPERATOR_LOGIN)"
    )
    # 개인정보 암호화 키가 없는 운영은 E173 하나만 가린다(`test_kit_privacy_settings`) — 키가 있으면 아무것도 가리지 않는다.
    keys = {
        "KIT_ENCRYPTION_KEYS": "ci1:Y2ktb25seS1raXQtZW5jLWtleS0wMDAxeHh4eHh4eHg",
        "KIT_BLIND_INDEX_KEY": "ci1:Y2ktb25seS1raXQtaWR4LWtleS0wMDAxeHh4eHh4eHg",
    }
    result = boot_process.run(["-c", code], {**os.environ, **_production_env(), **keys})

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[] True legacy"


@BOTH
def test_http_dev_login_keeps_non_secure_cookie(mode):
    _operator()
    with override_settings(KIT_OPERATOR_LOGIN=mode):
        response = _post(Client())

    cookie = response.cookies[settings.SESSION_COOKIE_NAME]
    assert response.status_code == 200 and not cookie["secure"] and cookie["httponly"]


def test_invalid_login_switch_value_fails_the_boot(monkeypatch):
    import importlib

    import config.settings as settings_module
    from django.core.exceptions import ImproperlyConfigured

    monkeypatch.setenv("CODEMIT_KIT_OPERATOR_LOGIN", "both")
    with pytest.raises(ImproperlyConfigured):
        importlib.reload(settings_module)
    monkeypatch.delenv("CODEMIT_KIT_OPERATOR_LOGIN")
    importlib.reload(settings_module)


@BOTH
@pytest.mark.parametrize("case", ["wrong_password", "unknown_user", "inactive"])
def test_one_failed_login_hashes_the_password_once(mode, case, monkeypatch):
    """백엔드가 둘이어도 실패 한 건에 비밀번호 해시 계산은 한 번이다 — 인증 없이 부르는 로그인의 실패 비용이 두 배가 되지 않게."""

    from django.contrib.auth import hashers

    _operator()
    User.objects.create_user(username="inactive-op", password=PW, is_active=False, is_staff=True)
    username = {"wrong_password": "lock-op", "unknown_user": "ghost-user", "inactive": "inactive-op"}[case]
    password = "wrong-9134-xyz" if case == "wrong_password" else PW
    calls = {"check": 0, "make": 0}
    real_check, real_make = hashers.check_password, hashers.make_password

    def counted_check(*args, **kwargs):
        calls["check"] += 1
        return real_check(*args, **kwargs)

    def counted_make(*args, **kwargs):
        calls["make"] += 1
        return real_make(*args, **kwargs)

    # `ModelBackend.authenticate` 는 `user.check_password`(→ `hashers.check_password`)를 부르고, 없는 아이디는 `User().set_password`
    # (→ `hashers.make_password`)로 시간을 맞춘다 — 어느 쪽이든 비밀번호 해시 한 번이다.
    monkeypatch.setattr(hashers, "check_password", counted_check)
    monkeypatch.setattr(hashers, "make_password", counted_make)
    monkeypatch.setattr("django.contrib.auth.base_user.check_password", counted_check)
    monkeypatch.setattr("django.contrib.auth.base_user.make_password", counted_make)

    with override_settings(KIT_OPERATOR_LOGIN=mode):
        assert _post(Client(), username, password).status_code == 401

    assert calls["check"] + calls["make"] == 1, calls
