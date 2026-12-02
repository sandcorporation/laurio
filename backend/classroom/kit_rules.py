"""클래스 강사 판정을 공용 키트 `@rule` 로 감싸 **등록만** 한다 (#1562, spec #1553 T08).

아직 어떤 엔드포인트도 이 규칙으로 바뀌지 않았다 — 라우트의 문은 그대로 `classroom.instructor_scope`(`class_scope`)다. 규칙은
같은 질문의 키트 쪽 얼굴이고, 두 판정이 갈라지지 않는다는 보증은 동등 시험(`tests/test_classroom_kit_rules.py`)이 든다.
`@rule` 은 import 때 등록되고 등록되지 않은 규칙은 키트 `check` 가 통과시키므로, `classroom.apps.ClassroomConfig.ready()` 가
이 모듈을 import 한다.

규칙은 `Class.instructor` 를 직접 비교하지 않고 `classroom.instructors` 의 술어 짝(bool 판정·QuerySet)만 쓴다 — 「강사인가」의
정의가 한 곳에 있어야 하고, 우회 금지 구조 시험(`tests/test_classroom_instructor_scope_structure.py`)이 이 파일을 잡지 않는다.

| 스코프 | 뜻 | `test(principal, klass)` | `filter(principal, qs)` |
| --- | --- | --- | --- |
| `class_instructor.read` | 이 클래스의 강사(소유자·공동) | `is_instructor` | `classes_taught_by` 의 pk |
| `class_instructor.write` | 강사이고 보관 아님 | 위 + `archived_at is None` | 위 + `archived_at__isnull=True` |
| `class_instructor.owner` | 소유자 | `is_owner` | `classes_owned_by` 의 pk |

키트 `Principal.user_id` 는 문자열이라 `int` 로 바꿔 쓴다 — 숫자가 아니거나 없으면 아무 클래스도 통과하지 못한다.
문제 단위 판정(`problem_scope`)은 범위 밖이다.
"""

from __future__ import annotations

from django.db.models import QuerySet

from sandcorp_kit.core.principal import Principal
from sandcorp_kit.perm.rules import rule

from .instructors import classes_owned_by, classes_taught_by, is_instructor, is_owner
from .models import Class

READ = "class_instructor.read"
WRITE = "class_instructor.write"
OWNER = "class_instructor.owner"


def _uid(principal: Principal) -> int | None:
    raw = principal.user_id
    return int(raw) if raw is not None and raw.isdecimal() else None


@rule(READ, Class)
class ClassInstructorRead:
    @staticmethod
    def test(principal: Principal, klass: Class) -> bool:
        return is_instructor(klass, _uid(principal))

    @staticmethod
    def filter(principal: Principal, qs: QuerySet[Class]) -> QuerySet[Class]:
        uid = _uid(principal)
        if uid is None:
            return qs.none()
        return qs.filter(pk__in=classes_taught_by(uid).values("pk"))


@rule(WRITE, Class)
class ClassInstructorWrite:
    @staticmethod
    def test(principal: Principal, klass: Class) -> bool:
        return is_instructor(klass, _uid(principal)) and klass.archived_at is None

    @staticmethod
    def filter(principal: Principal, qs: QuerySet[Class]) -> QuerySet[Class]:
        return ClassInstructorRead.filter(principal, qs).filter(archived_at__isnull=True)


@rule(OWNER, Class)
class ClassInstructorOwner:
    @staticmethod
    def test(principal: Principal, klass: Class) -> bool:
        return is_owner(klass, _uid(principal))

    @staticmethod
    def filter(principal: Principal, qs: QuerySet[Class]) -> QuerySet[Class]:
        uid = _uid(principal)
        if uid is None:
            return qs.none()
        return qs.filter(pk__in=classes_owned_by(uid).values("pk"))
