"""클래스 강사 `@rule` ↔ 앱 판정 동등 시험 (#1562, spec #1553 T08).

규칙은 등록만 했고 엔드포인트는 그대로다. 두 판정이 같은 사람에게 같은 답을 내는지(`test` ↔ `filter`, 규칙 ↔ 라우트의 문
`class_scope`)를 소유자·공동 강사·참여자·남 × 보관/비보관으로 고정한다. 모든 상태는 마운트된 HTTP API 로 만든다.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from ninja.errors import HttpError

from classroom.instructor_scope import class_scope
from classroom.kit_rules import OWNER, READ, WRITE
from classroom.models import Class
from sandcorp_kit.core.principal import Principal
from sandcorp_kit.perm.check import filter as kit_filter
from sandcorp_kit.perm.rules import rules_for
from tests.classroom_scenarios import add_co_instructor, archive_class, create_class, join_class, login, user_id

pytestmark = pytest.mark.django_db

SCOPES = (READ, WRITE, OWNER)
#: 스코프 → `class_scope` 의 인자 짝(write, owner)
GATE = {READ: (False, False), WRITE: (True, False), OWNER: (False, True)}


@pytest.fixture
def world(client):
    owner = login(client, uid="kr-owner")
    co = login(client, uid="kr-co")
    participant = login(client, uid="kr-participant")
    outsider = login(client, uid="kr-outsider")
    active = create_class(client, owner["access"], name="진행 중", with_key=False)
    archived = create_class(client, owner["access"], name="보관됨", with_key=False)
    for class_id in (active, archived):
        add_co_instructor(client, owner["access"], class_id, co["access"], display_name="공동")
    join_class(client, participant["access"], active, instructor_access=owner["access"])
    archive_class(client, owner["access"], archived)
    return {
        "classes": {"active": Class.objects.get(pk=active), "archived": Class.objects.get(pk=archived)},
        "users": {name: user_id(f"kr-{name}") for name in ("owner", "co", "participant", "outsider")},
    }


def _principal(uid: int) -> Principal:
    return Principal(iss="kit:session", sub=str(uid), kind="user", via="web", user_id=str(uid))


def _rule(scope: str):
    (found,) = rules_for(scope, Class)
    return found


def test_rule_test_and_filter_agree_for_owner_instructor_co_instructor_outsider(world):
    every = Class.objects.filter(pk__in=[c.pk for c in world["classes"].values()])
    for scope in SCOPES:
        rule = _rule(scope)
        for name, uid in world["users"].items():
            principal = _principal(uid)
            by_test = {c.pk for c in world["classes"].values() if rule.test(principal, c)}
            by_filter = set(rule.filter(principal, every).values_list("pk", flat=True))
            assert by_test == by_filter, (scope, name)
            # 키트의 `filter` 도우미(스코프 검사 포함)도 같은 집합이다 — 그 스코프를 가진 주체로 본다.
            scoped = replace(principal, scopes=frozenset({scope}))
            by_kit = set(kit_filter(scoped, scope, every).values_list("pk", flat=True))
            assert by_kit == by_filter, (scope, name)


def test_rules_agree_with_class_scope_outcomes(world):
    for scope, (write, owner) in GATE.items():
        rule = _rule(scope)
        for name, uid in world["users"].items():
            for label, klass in world["classes"].items():
                try:
                    class_scope(klass.pk, uid, write=write, owner=owner)
                    gate_allows = True
                except HttpError as exc:
                    assert exc.status_code in (403, 404), (scope, name, label, exc.status_code)
                    gate_allows = False
                assert rule.test(_principal(uid), klass) == gate_allows, (scope, name, label)


def test_rule_outcomes_have_the_expected_shape(world):
    """동등 시험이 둘 다 같은 쪽으로 틀리지 않도록 기대 값을 한 번 손으로 못 박는다."""

    users, classes = world["users"], world["classes"]
    active, archived = classes["active"], classes["archived"]

    def allowed(scope: str, who: str, klass: Class) -> bool:
        return _rule(scope).test(_principal(users[who]), klass)

    assert [allowed(READ, who, active) for who in ("owner", "co", "participant", "outsider")] == [True, True, False, False]
    assert allowed(WRITE, "owner", active) and allowed(WRITE, "co", active)
    assert not allowed(WRITE, "owner", archived) and not allowed(WRITE, "co", archived)  # 보관은 쓰기를 막는다
    assert allowed(READ, "co", archived)  # 읽기는 보관 뒤에도 열린다
    assert allowed(OWNER, "owner", archived) and not allowed(OWNER, "co", active)


def test_rules_are_registered_after_app_ready():
    for scope in SCOPES:
        assert rules_for(scope, Class), scope


def test_rule_ignores_a_principal_without_a_numeric_user_id(world):
    klass = world["classes"]["active"]
    no_user = Principal(iss="x", sub="s", kind="system", via="job")
    garbage = Principal(iss="x", sub="s", kind="user", via="web", user_id="not-a-number")
    every = Class.objects.all()
    for scope in SCOPES:
        for principal in (no_user, garbage):
            assert not _rule(scope).test(principal, klass)
            assert not _rule(scope).filter(principal, every).exists()


def test_rule_does_not_bypass_instructor_scope_structure():
    """우회 금지 구조 시험(`tests/test_classroom_instructor_scope_structure.py`)을 고치지 않았고, 규칙은 `Class.instructor` 를
    두드리지 않고 `classroom.instructors` 술어만 쓴다. (구조 시험 자체는 이 파일을 잡지 않고 초록이다 — 같은 실행에서 함께 돈다.)"""

    import ast
    from pathlib import Path

    import tests.test_classroom_instructor_scope_structure as structure

    assert "kit_rules" not in Path(structure.__file__).read_text(encoding="utf-8")  # 표(ALLOWLIST)를 늘리지 않았다
    tree = ast.parse((Path(__file__).resolve().parents[1] / "kit_rules.py").read_text(encoding="utf-8"))
    attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not attributes & {"instructor", "instructor_id", "co_instructors"}
    assert "objects" not in attributes  # `Class.objects` 를 직접 부르지 않는다
