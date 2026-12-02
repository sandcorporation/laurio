"""운영자 역할을 공용 키트 `kit_perm` 에 **파생**으로 얹는다 (#1558, spec #1553 T04).

원천은 `is_staff`·`is_superuser`·`is_active` 다 — 역할은 거기서 파생되고, 두 원천을 두지 않는다(스펙 E4).
이 모듈의 `sync_operator_roles(user)` 가 파생의 **한 지점**이고 User `post_save`(`accounts.apps`)가 부른다.
`create_operator`·`deactivate_operator`·`reactivate_operator`·직접 저장이 모두 이 한 지점을 지난다.
`QuerySet.update`·`bulk_update` 는 신호가 없으므로 `manage.py sync_operator_roles --all` 이 잡는다.

규칙(멱등):

- `is_staff` 이면 기본 테넌트 `Membership` 을 **`active` 로** 만들거나 되돌린다.
- 원하는 역할 = `is_staff and is_active` 일 때만 `superoperator`(`is_superuser`) 또는 `operator`, 아니면 없음.
  두 키 밖의 배정은 건드리지 않는다.
- `is_staff` 가 거짓이면 두 역할 배정**만** 지운다. 멤버십은 지우지도 `disabled` 로 바꾸지도 않는다 — `disabled`
  멤버십은 단일 모드에서도 키트 `TenantForbidden` 으로 공개 API 까지 뷰 앞에서 거절한다(스펙 S14b).
- 키트 `owner` 역할은 쓰지 않는다(키트의 마지막 `owner` 보호가 앱의 「마지막 슈퍼유저」 규칙과 겹치지 않게).
- 일반 사용자(참가자)에게는 멤버십·역할을 만들지 않는다(E3).

스코프는 둘이다: `operator.access`(`OperatorAuth`) · `operator.manage`(`SuperuserOperatorAuth`).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction

from core.kit_authz import ACCESS_SCOPE, MANAGE_SCOPE  # noqa: F401 - 시험·호출부가 여기서도 가져다 쓴다
from sandcorp_kit.core.context import default_tenant
from sandcorp_kit.core.models import Membership
from sandcorp_kit.perm.models import Role, RoleAssignment
from sandcorp_kit.perm.sync import sync_roles

OPERATOR = "operator"
SUPEROPERATOR = "superoperator"
OPERATOR_KEYS = (OPERATOR, SUPEROPERATOR)

# 스코프 이름(`ACCESS_SCOPE`·`MANAGE_SCOPE`)은 판정 쪽(`core/kit_authz.py`)과 한 곳이다. 설정(`config/settings.py`)의 두 전역 역할과 데이터
# 마이그레이션(`accounts/migrations/0005_kit_operator_roles.py`)이 같은 값을 쓰는지 시험이 본다.

#: 원천이 바뀔 수 있는 칸 — `save(update_fields=…)` 가 이 중 하나도 안 건드리면 파생이 바뀔 일이 없다.
SOURCE_FIELDS = frozenset({"is_staff", "is_superuser", "is_active"})


def wanted_role_key(user) -> str | None:
    """원천 → 원하는 역할 키. 운영자가 아니거나 비활성이면 없음."""

    if not (user.is_staff and user.is_active):
        return None
    return SUPEROPERATOR if user.is_superuser else OPERATOR


def _role(key: str) -> Role:
    role = Role.objects.filter(tenant__isnull=True, key=key).first()
    if role is None:  # 마이그레이션 직후가 아닌 DB(flush 등) — 선언을 다시 옮긴다.
        sync_roles()
        role = Role.objects.get(tenant__isnull=True, key=key)
    return role


def _held(user) -> list[RoleAssignment]:
    return list(
        RoleAssignment.objects.filter(
            membership__user_id=user.pk, role__tenant__isnull=True, role__key__in=OPERATOR_KEYS
        ).select_related("role", "membership")
    )


@transaction.atomic
def _apply(user) -> bool:
    """파생을 맞춘다. 무엇이든 바꿨으면 True."""

    changed = False
    held = _held(user)
    if not user.is_staff:
        if held:
            RoleAssignment.objects.filter(pk__in=[a.pk for a in held]).delete()
            changed = True
        return changed

    tenant = default_tenant()
    membership, created = Membership.objects.get_or_create(
        tenant=tenant, user_id=user.pk, defaults={"status": Membership.Status.ACTIVE}
    )
    if created:
        changed = True
    elif membership.status != Membership.Status.ACTIVE:
        membership.status = Membership.Status.ACTIVE
        membership.save(update_fields=["status"])
        changed = True

    wanted = wanted_role_key(user)
    stale = [a.pk for a in held if a.role.key != wanted]
    if stale:
        RoleAssignment.objects.filter(pk__in=stale).delete()
        changed = True
    if wanted is not None and not any(a.role.key == wanted and a.membership_id == membership.pk for a in held):
        RoleAssignment.objects.get_or_create(membership=membership, role=_role(wanted))
        changed = True
    return changed


def sync_operator_roles(user) -> None:
    """User 한 명의 운영자 멤버십·역할을 원천(`is_staff`·`is_superuser`·`is_active`)에 맞춘다 — 멱등."""

    _apply(user)


def sync_all_operator_roles() -> int:
    """운영자 전부(와 역할을 잃어야 하는 옛 운영자)를 맞추고 바뀐 사용자 수를 돌려준다."""

    User = get_user_model()
    with_roles = RoleAssignment.objects.filter(
        role__tenant__isnull=True, role__key__in=OPERATOR_KEYS
    ).values_list("membership__user_id", flat=True)
    users = User.objects.filter(is_staff=True) | User.objects.filter(pk__in=with_roles)
    return sum(1 for user in users.distinct().order_by("pk") if _apply(user))


def sync_on_user_saved(sender, instance, created, update_fields, **kwargs) -> None:
    """User `post_save` — 생성이면 `is_staff` 일 때만, 수정이면 원천 칸을 건드렸을 때만 맞춘다.

    비운영자의 수정 저장은 배정 존재 확인 쿼리 한 번뿐이다(`_apply` 의 `_held`). 생성·로그인 시각 갱신 같은
    저장에는 쿼리가 늘지 않는다.
    """

    if kwargs.get("raw"):
        return
    if created:
        if instance.is_staff:
            _apply(instance)
        return
    if update_fields is not None and not (SOURCE_FIELDS & set(update_fields)):
        return
    _apply(instance)
