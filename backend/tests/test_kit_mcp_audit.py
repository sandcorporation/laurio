"""MCP 호출 감사 연결 (#1563, spec #1553 T09) — 앱의 MCP 서버는 그대로 두고 `kit_audit` 에 기록만 잇는다.

쓰기 성공은 변경 기록 `mcp.tool.write`(`via=mcp`, 쓰기와 같은 트랜잭션 — 기록이 실패하면 쓰기도 되돌아간다), 쓰기 도구의 거절은
보안 기록 `mcp.tool.refused`(저장소 장애가 도구 결과를 바꾸지 않는다). `WriteResult`·`ConnectedAppWrite`·확인 표는 불변이다.
도구 인자 원문은 감사에 싣지 않는다.
"""

from __future__ import annotations

import json
import threading

import pytest
from django.core.cache import caches
from django.db import OperationalError, connection
from django.test import Client, override_settings

from classroom.models import ClassroomSubmission, ConnectedAppWrite  # noqa: F401
from classroom.tests.test_classroom_connected_apps import _call_list_my_classes, _connect, _rpc
from sandcorp_kit.audit.models import AuditEvent
from tests.classroom_scenarios import create_class, login, user_id

pytestmark = pytest.mark.django_db

SECRET = "비밀-문제-본문-QX7731"


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    caches["rate_limits"].clear()
    yield
    caches["rate_limits"].clear()


def _setup(client, uid="kma-owner"):
    owner = login(client, uid=uid)
    token = _connect(client, owner["access"])["access_token"]
    return owner, token


def _call(client, token, name, arguments):
    response = _rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    return response


def _writes():
    return AuditEvent.objects.filter(kind="change", action="mcp.tool.write").order_by("chain_seq")


def test_mcp_write_tool_emits_kit_audit_event_via_mcp(client):
    owner, token = _setup(client)

    response = _call(client, token, "create_class", {"name": "알고리즘 1기", "instructor_display_name": "박강사"})

    assert response.status_code == 200 and response.json()["result"]["isError"] is False
    (event,) = _writes()
    assert event.via == "mcp" and event.actor_kind == "user"
    assert event.actor_sub == str(user_id("kma-owner"))
    assert event.target_type == "tool" and event.target_id == "create_class"
    assert event.meta["app"] == "classroom" and event.meta["destructive"] is False
    assert event.request_id  # 요청 문맥의 id 를 이어 받았다
    assert ConnectedAppWrite.objects.filter(tool="create_class").count() == 1  # 앱의 기존 기록은 그대로
    assert owner  # 로그인 계정


def test_mcp_read_tool_writes_no_audit_event(client):
    _, token = _setup(client, "kma-reader")

    assert _call_list_my_classes(client, token).status_code == 200

    assert not AuditEvent.objects.filter(action__startswith="mcp.").exists()


def test_mcp_destructive_confirmation_denied_emits_security_record(client):
    owner, token = _setup(client, "kma-danger")
    class_id = create_class(client, owner["access"], name="지울 클래스", with_key=False)

    response = _call(client, token, "delete_class", {"class_id": class_id, "confirmation": "forged-ticket"})

    result = response.json()["result"]
    assert result["isError"] is True
    (event,) = AuditEvent.objects.filter(kind="security", action="mcp.tool.refused")
    assert (event.result, event.meta["reason"], event.via) == ("denied", "tool_input", "mcp")
    assert event.actor_sub == str(user_id("kma-danger"))
    assert not _writes().exists() and not ConnectedAppWrite.objects.exists()  # 쓰기 행이 없다
    assert "forged-ticket" not in json.dumps([event.meta, event.changes])  # 인자·예외 메시지는 싣지 않는다


def test_mcp_destructive_write_marks_destructive_in_meta(client):
    owner, token = _setup(client, "kma-destroy")
    class_id = create_class(client, owner["access"], name="지울 클래스", with_key=False)
    preview = _call(client, token, "delete_class", {"class_id": class_id}).json()["result"]["structuredContent"]
    assert preview["status"] == "needs_confirmation" and not _writes().exists()  # 미리보기는 기록하지 않는다

    done = _call(client, token, "delete_class", {"class_id": class_id, "confirmation": preview["confirmation"]})

    assert done.json()["result"]["isError"] is False
    (event,) = _writes()
    assert event.meta["destructive"] is True and event.target_id == "delete_class"


def test_mcp_write_audit_failure_rolls_back_the_write(client, monkeypatch):
    """변경 기록 장애 — 쓰기도 되돌아가고 응답은 성공이 아니다."""

    _, token = _setup(client, "kma-rollback")

    def broken(*args, **kwargs):
        raise OperationalError("변경 기록 장애(시험)")

    monkeypatch.setattr("core.mcp_server.record_change", broken)
    client.raise_request_exception = False
    failed = _call(client, token, "create_class", {"name": "사라질 클래스", "instructor_display_name": "강사"})

    assert failed.status_code >= 500
    assert not ConnectedAppWrite.objects.exists()
    monkeypatch.undo()
    listed = _call_list_my_classes(client, token).json()["result"]["structuredContent"]["classes"]
    assert listed == []  # 클래스도 만들어지지 않았다
    assert not _writes().exists()


def test_mcp_refusal_audit_failure_does_not_change_tool_result(client, monkeypatch):
    owner, token = _setup(client, "kma-refusal")
    class_id = create_class(client, owner["access"], name="클래스", with_key=False)
    arguments = {"class_id": class_id, "confirmation": "forged-ticket"}
    baseline = _call(client, token, "delete_class", arguments).json()

    import sandcorp_kit.audit.security as kit_security

    def broken():
        raise OperationalError("보안 기록 저장소 장애(시험)")

    monkeypatch.setattr(kit_security, "security_connection", broken)
    failing = _call(client, token, "delete_class", arguments)

    assert failing.status_code == 200
    assert failing.json()["result"] == baseline["result"]


def test_mcp_audit_meta_has_no_tool_arguments(client):
    owner, token = _setup(client, "kma-secret")

    ok = _call(client, token, "create_class", {"name": SECRET, "instructor_display_name": SECRET})
    assert ok.json()["result"]["isError"] is False
    refused = _call(client, token, "delete_class", {"class_id": 1, "confirmation": SECRET})
    assert refused.json()["result"]["isError"] is True

    rows = AuditEvent.objects.filter(action__startswith="mcp.")
    assert rows.count() == 2
    dump = json.dumps(
        [[e.meta, e.changes, e.actor_display, e.target_type, e.target_id, e.actor_sub] for e in rows], ensure_ascii=False
    )
    assert SECRET not in dump
    assert owner


@override_settings(CLASSROOM_MCP_CALLS_PER_MINUTE=2)
def test_mcp_rate_limit_unchanged(client, clock):
    _, token = _setup(client, "kma-rate")
    clock.set(clock.now().replace(second=5))
    for _ in range(2):
        assert _call_list_my_classes(client, token).status_code == 200

    limited = _call_list_my_classes(client, token)

    assert limited.status_code == 429 and limited.json()["error"]["code"] == -32000
    assert not AuditEvent.objects.filter(action__startswith="mcp.").exists()


@override_settings(CLASSROOM_MCP_CALLS_PER_MINUTE=2)
def test_mcp_rate_limit_holds_when_the_calls_straddle_a_minute_edge(client, clock):
    """분 경계 바로 앞(:59)에 멈춘 시각이어도 상한은 같다 — 시각에 기대지 않는다(#1605)."""

    _, token = _setup(client, "kma-rate-edge")
    clock.set(clock.now().replace(second=59))
    for _ in range(2):
        assert _call_list_my_classes(client, token).status_code == 200

    assert _call_list_my_classes(client, token).status_code == 429


@override_settings(CLASSROOM_MCP_CALLS_PER_MINUTE=2)
def test_mcp_rate_limit_reproduction_crossing_the_edge_is_the_old_flake(client, clock):
    """재현 — 호출 사이에 분이 넘어가면 버킷이 새로 열려 셋째가 200 이다(예전 거짓 실패의 모양)."""

    _, token = _setup(client, "kma-rate-cross")
    clock.set(clock.now().replace(second=59))
    for _ in range(2):
        assert _call_list_my_classes(client, token).status_code == 200
    clock.advance(seconds=1)

    assert _call_list_my_classes(client, token).status_code == 200


@pytest.mark.django_db(transaction=True)
def test_mcp_concurrent_writes_do_not_deadlock():
    """두 쓰기가 동시에 — 같은 사슬 머리 행 잠금에서 한 줄로 서고 둘 다 끝난다(사슬 번호가 1·2)."""

    seed = Client()
    owner = login(seed, uid="kma-concurrent")
    token = _connect(seed, owner["access"])["access_token"]
    ready = threading.Barrier(2, timeout=20)
    outcomes: dict[int, int] = {}

    def write(index: int) -> None:
        try:
            ready.wait()
            response = _rpc(
                Client(), token, "tools/call",
                {"name": "create_class", "arguments": {"name": f"동시 {index}", "instructor_display_name": "강사"}},
            )
            outcomes[index] = response.status_code
        finally:
            connection.close()

    threads = [threading.Thread(target=write, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert not any(t.is_alive() for t in threads), "교착 — 쓰기가 끝나지 않았다"
    assert outcomes == {0: 200, 1: 200}
    assert [e.chain_seq for e in _writes()] == [1, 2]
