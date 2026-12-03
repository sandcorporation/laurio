"""문제 응답이 같은 체크리스트를 되풀이해 읽지 않는다(#1575) — 쿼리 수 단언.

`_serialize_problem` 은 달성률(`_problem_stats`)·열기 가능 여부(`available_transitions`)·응답 본문이 모두
체크리스트를 쓴다. 전에는 문제 하나에 세 번 물었다(`hide` 요청 18쿼리 → 16)."""

from __future__ import annotations

from django.db import connection
from django.test.utils import CaptureQueriesContext

from tests.classroom_scenarios import (
    CLASSES_URL,
    auth_header,
    create_class,
    create_open_problem,
    list_problems,
    login,
)


def _hide(client, access: str, class_id: int, problem_id: int):
    return client.post(
        f"{CLASSES_URL}/{class_id}/problems/{problem_id}/hide",
        content_type="application/json",
        **auth_header(access),
    )


def test_hiding_a_problem_reads_its_checklist_once(client, db):
    access = login(client)["access"]
    class_id = create_class(client, access)
    problem = create_open_problem(client, access, class_id, required_labels=["README 가 있다"])

    with CaptureQueriesContext(connection) as ctx:
        response = _hide(client, access, class_id, problem.id)

    assert response.status_code == 200, response.content
    checklist_reads = [q for q in ctx.captured_queries if "classroom_checklistitem" in q["sql"]]
    assert len(checklist_reads) == 1
    assert len(ctx.captured_queries) <= 16


def test_a_draft_still_reports_whether_it_can_be_opened(client, db):
    """응답 본문이 그대로다 — 필수 항목이 있으면 열 수 있고, 없으면 막힌 이유가 실린다."""

    access = login(client)["access"]
    class_id = create_class(client, access)
    with_required = create_open_problem(client, access, class_id, required_labels=["README 가 있다"], open=False)
    without_required = create_open_problem(
        client, access, class_id, title="2주차", required_labels=[], optional_labels=["보너스"], open=False
    )

    by_id = {p["id"]: p for p in list_problems(client, access, class_id)}
    reasons = {
        pid: {t["name"]: t["blocked_reason"] for t in by_id[pid]["available_transitions"]}
        for pid in (with_required.id, without_required.id)
    }

    assert reasons[with_required.id]["open"] is None
    assert reasons[without_required.id]["open"] == "no_required_item"
