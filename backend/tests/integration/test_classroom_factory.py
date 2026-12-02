"""강의실 준비 공장(`tests/world_factory.py` 「강의실」)이 HTTP 흐름과 같은 행을 남기는가 (#1575).

강의실 시험의 준비 — 클래스 만들기·문제 만들기·체크리스트·열기·참여 — 는 뷰가 부르는 서비스 함수로 짓는다. 이 시험은
같은 흐름을 HTTP 로 한 번, 공장으로 한 번 지어(같은 입력) 모든 테이블의 행을 대조한다. 뷰가 새 행을 더하거나 값을 바꿨는데 공장이
따라가지 않으면 여기서 빨갛다(`test_world_factory.py` 와 같은 장치).
"""

from __future__ import annotations

import pytest
from django.db import transaction

from tests import classroom_scenarios as scenarios
from tests import world_factory as factory
from tests.integration.test_world_factory import _normalised_rows

CLASSES = scenarios.CLASSES_URL


def _rows() -> dict[str, list[dict]]:
    rows = _normalised_rows()
    for row in rows.get("classroom.Class", []):
        row.pop("join_code")  # 클래스마다 무작위로 정해지는 참가 코드
    return rows


def _by_http(client):
    owner = scenarios.login(client, "owner")
    learner = scenarios.login(client, "learner")
    created = client.post(
        CLASSES,
        data={"name": "웹 스터디", "instructor_display_name": "강사"},
        content_type="application/json",
        **scenarios.auth_header(owner["access"]),
    )
    assert created.status_code == 201, created.content
    class_id = created.json()["id"]
    scenarios.set_key(client, owner["access"], class_id)

    def post(url, data=None):
        response = client.post(
            url, data=data or {}, content_type="application/json", **scenarios.auth_header(owner["access"])
        )
        assert response.status_code in (200, 201), response.content
        return response.json()

    problem = post(
        f"{CLASSES}/{class_id}/problems",
        {"title": "1주차", "submission_formats": ["repository"], "syntax_check_enabled": True},
    )
    for label, required in (("테스트가 있다", True), ("문서가 있다", True), ("README 가 있다", False)):
        post(f"{CLASSES}/{class_id}/problems/{problem['id']}/checklist-items", {"label": label, "required": required})
    post(f"{CLASSES}/{class_id}/problems/{problem['id']}/open")
    draft = post(
        f"{CLASSES}/{class_id}/problems",
        {"title": "초안", "submission_formats": ["source"], "syntax_check_enabled": False},
    )
    post(f"{CLASSES}/{class_id}/problems/{draft['id']}/checklist-items", {"label": "하나", "required": True})
    scenarios.join(
        client,
        learner["access"],
        scenarios.get_class(client, owner["access"], class_id)["join_code"],
        display_name="학생",
    )
    return class_id


def _by_factory(client):
    owner = scenarios.login(client, "owner")
    learner = scenarios.login(client, "learner")
    class_id = factory.classroom_class(owner["access"])
    scenarios.set_key(client, owner["access"], class_id)
    factory.classroom_open_problem(
        class_id,
        title="1주차",
        submission_formats=["repository"],
        required_labels=["테스트가 있다", "문서가 있다"],
        optional_labels=["README 가 있다"],
    )
    factory.classroom_open_problem(
        class_id,
        title="초안",
        submission_formats=["source"],
        required_labels=["하나"],
        optional_labels=[],
        syntax_check_enabled=False,
        open=False,
    )
    factory.classroom_join(learner["access"], class_id, display_name="학생")
    return class_id


@pytest.mark.django_db
def test_classroom_factory_builds_the_same_rows_as_the_http_flow(client, clock):
    snapshots = {}
    for label, build in (("http", _by_http), ("factory", _by_factory)):
        # 같은 입력으로 두 번 짓는다 — 각 길은 savepoint 안에서 짓고 되감는다.
        with transaction.atomic():
            assert build(client)
            snapshots[label] = _rows()
            transaction.set_rollback(True)

    http_rows, factory_rows = snapshots["http"], snapshots["factory"]
    assert factory_rows.keys() == http_rows.keys(), {
        "HTTP 에만": sorted(http_rows.keys() - factory_rows.keys()),
        "공장에만": sorted(factory_rows.keys() - http_rows.keys()),
    }
    for label in http_rows:
        differing = [
            {k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
            for a, b in zip(http_rows[label], factory_rows[label])
            if a != b
        ]
        assert not differing and len(http_rows[label]) == len(factory_rows[label]), (label, differing)
    assert "classroom.Problem" in http_rows and "classroom.ClassMember" in http_rows
