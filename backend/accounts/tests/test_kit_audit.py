"""운영자 감사 (#1557, spec #1553 T03) — `kit_audit` 에 로그인·로그아웃·거절을 **새로** 기록한다.

앱의 기존 기록은 그대로다. 변경 기록은 업무와 같은 트랜잭션(실패하면 업무도 실패), 보안 기록은 별도 연결(실패해도
응답은 그대로) — `core/kit_audit.py` 의 공통 계약 ③. 해시 사슬이 켜져 있다.
"""

from __future__ import annotations

import json
import logging
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import OperationalError, transaction
from django.test import Client

from core.kit_audit import SECURITY_FAILURES
from sandcorp_kit.audit.models import AuditEvent

pytestmark = pytest.mark.django_db

PW = "operator-pw-9134-xyz"
ORIGIN = "http://testserver"
LOGIN = "/api/operator/login"
LOGOUT = "/api/operator/logout"
ME = "/api/operator/me"


class _Rollback(Exception):
    pass


def _operator(username="audited"):
    call_command("create_operator", username, password=PW, stdout=StringIO())
    return get_user_model().objects.get(username=username)


def _login(client, username="audited", password=PW):
    return client.post(
        LOGIN,
        data={"username": username, "password": password},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )


def _events(kind: str, action: str | None = None):
    rows = AuditEvent.objects.filter(kind=kind).order_by("at", "chain_seq", "id")
    return rows.filter(action=action) if action else rows


def test_operator_login_writes_audit_event(client):
    user = _operator()

    assert _login(client).status_code == 200

    (event,) = _events("change", "auth.login.succeeded")
    assert (event.target_type, event.target_id, event.result) == ("user", str(user.pk), "ok")
    assert event.meta["method"] == "password"
    assert event.changes == {}
    # 로그인 전이라 행위자는 익명이고 대상이 사용자다.
    assert (event.actor_kind, event.actor_sub, event.via) == ("anonymous", "", "web")
    assert event.request_id
    # 비밀번호·아이디 원문이 어디에도 없다.
    dumped = json.dumps([event.meta, event.changes, event.actor_display, event.target_id, event.ip])
    assert PW not in dumped and "audited" not in dumped


def test_operator_logout_writes_audit_event_with_the_operator_as_actor(client):
    user = _operator()
    _login(client)

    assert client.post(LOGOUT, HTTP_ORIGIN=ORIGIN).status_code == 200

    (event,) = _events("change", "auth.logout")
    assert (event.target_type, event.target_id) == ("user", str(user.pk))
    assert (event.actor_kind, event.actor_sub, event.via) == ("user", str(user.pk), "web")
    assert client.get(ME).status_code == 401  # 응답·동작은 그대로다


@pytest.mark.parametrize(
    ("setup", "reason"),
    [("missing", "invalid_credentials"), ("non_staff", "not_operator")],
)
def test_failed_login_writes_a_security_record_without_the_login_id(client, setup, reason):
    if setup == "non_staff":
        get_user_model().objects.create_user(username="plain-user", password=PW)
    attempted = "plain-user" if setup == "non_staff" else "ghost-user"

    response = _login(client, attempted)

    assert response.status_code == 401
    assert response.json()["detail"] == "아이디 또는 비밀번호가 올바르지 않습니다."  # 응답은 단일 문구
    (event,) = _events("security", "auth.login.failed")
    assert (event.result, event.meta["reason"]) == ("denied", reason)
    assert attempted not in json.dumps([event.meta, event.actor_display, event.target_id])


def test_operator_403_writes_security_record_that_survives_rollback(client):
    participant = get_user_model().objects.create_user(username="plain-session")
    client.force_login(participant)

    with pytest.raises(_Rollback), transaction.atomic():
        assert client.get(ME).status_code == 403
        _login_inside = Client()
        _operator("rolled-back")
        assert _login(_login_inside, "rolled-back").status_code == 200
        assert _events("change", "auth.login.succeeded").count() == 1
        raise _Rollback

    # 변경 기록은 업무와 함께 사라지고, 보안 기록은 별도 연결로 이미 커밋돼 남는다.
    assert _events("change", "auth.login.succeeded").count() == 0
    (event,) = _events("security", "operator.access")
    assert event.meta["reason"] == "not_staff"
    assert (event.actor_kind, event.actor_sub) == ("user", str(participant.pk))


def test_superuser_only_refusal_writes_operator_manage_record():
    _operator("ordinary")
    ordinary = Client()
    assert _login(ordinary, "ordinary").status_code == 200

    response = ordinary.get("/api/operator/operators")

    assert response.status_code == 403
    (event,) = _events("security", "operator.manage")
    assert event.meta["reason"] == "not_superuser"


def test_hash_chain_rows_get_chain_seq_and_row_hash(client):
    _operator()
    _login(client)
    client.post(LOGOUT, HTTP_ORIGIN=ORIGIN)

    first, second = _events("change").order_by("chain_seq")

    assert settings.SANDCORP_KIT["AUDIT"] == {"HASH_CHAIN": True}
    assert first.chain == second.chain and first.chain.startswith("change:")
    assert (first.chain_seq, second.chain_seq) == (1, 2)
    assert len(first.row_hash) == 64 and len(second.row_hash) == 64
    assert second.prev_hash == first.row_hash


def test_audit_chain_verify_ok_and_detects_tamper(client):
    _operator()
    _login(client)
    client.post(LOGOUT, HTTP_ORIGIN=ORIGIN)

    out = StringIO()
    call_command("kit_audit_verify", stdout=out)
    assert out.getvalue().startswith("ok change:") and out.getvalue().strip().endswith(" 2")

    victim = _events("change").order_by("chain_seq").first()
    AuditEvent.objects.filter(pk=victim.pk).update(meta={"method": "forged"})

    broken = StringIO()
    with pytest.raises(CommandError):
        call_command("kit_audit_verify", stdout=broken)
    assert "BROKEN" in broken.getvalue()


def test_security_audit_failure_does_not_change_refusal_response(client, monkeypatch, caplog):
    """보안 기록 저장소 장애 — 거절 응답은 그대로이고 로그·지표만 남는다."""

    import sandcorp_kit.audit.security as kit_security

    participant = get_user_model().objects.create_user(username="plain-failing")
    client.force_login(participant)
    baseline = client.get(ME)
    assert baseline.status_code == 403

    def broken_connection():
        raise OperationalError("보안 기록 저장소 장애(시험)")

    monkeypatch.setattr(kit_security, "security_connection", broken_connection)
    before = SECURITY_FAILURES.labels(action="operator.access")._value.get()
    with caplog.at_level(logging.ERROR, logger="core.kit_audit_failed"):
        failing = client.get(ME)

    assert (failing.status_code, failing.json()) == (baseline.status_code, baseline.json())
    assert any(r.name == "core.kit_audit_failed" for r in caplog.records)
    assert SECURITY_FAILURES.labels(action="operator.access")._value.get() == before + 1


def test_change_audit_failure_fails_the_business_write(client, monkeypatch):
    """변경 기록이 실패하면 업무(`last_login`)도 되돌아가고 응답은 5xx — 세션 쿠키가 나가지 않는다."""

    user = _operator()

    def broken(*args, **kwargs):
        raise OperationalError("변경 기록 장애(시험)")

    monkeypatch.setattr("accounts.operator_api.record_change", broken)
    client.raise_request_exception = False
    response = _login(client)

    assert response.status_code == 500
    assert settings.SESSION_COOKIE_NAME not in response.cookies
    user.refresh_from_db()
    assert user.last_login is None  # 업무 행이 남지 않았다
    assert not _events("change").exists()
    assert client.get(ME).status_code == 401


@pytest.mark.parametrize("mode", ["legacy", "kit"])
def test_logout_audit_failure_still_ends_the_session(client, monkeypatch, caplog, mode):
    """로그아웃의 변경 기록이 실패해도 세션은 지워진다 — 같은 쿠키로 `/me` 가 401, 실패는 로그·지표로 남는다."""

    from django.test import override_settings

    from core.kit_audit import LOGOUT_AUDIT_FAILURES

    _operator()
    with override_settings(KIT_OPERATOR_LOGIN=mode):
        assert _login(client).status_code == 200
        assert client.get(ME).status_code == 200

        def broken(*args, **kwargs):
            raise OperationalError("변경 기록 장애(시험)")

        monkeypatch.setattr("accounts.operator_api.record_change", broken)
        before = LOGOUT_AUDIT_FAILURES._value.get()
        with caplog.at_level(logging.ERROR, logger="core.kit_audit_failed"):
            response = client.post(LOGOUT, HTTP_ORIGIN=ORIGIN)

    assert response.status_code == 200
    assert client.get(ME).status_code == 401  # 같은 쿠키로 더는 들어가지 않는다
    assert LOGOUT_AUDIT_FAILURES._value.get() == before + 1
    assert any(r.name == "core.kit_audit_failed" for r in caplog.records)
