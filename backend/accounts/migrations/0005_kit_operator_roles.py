"""공용 키트(#1553, T04) — 운영자 전역 역할과 기존 운영자의 멤버십·배정을 백필한다.

한 마이그레이션 안에서 순서대로 한다. ① 전역 역할 `operator`·`superoperator` 를 역사 모델로 **먼저 직접** 만든다 —
키트는 이 행을 `post_migrate` 에 만드는데, 그것은 같은 `migrate` 의 `RunPython` 뒤라 여기서 못 본다.
② `is_staff and is_active` 사용자마다 활성 멤버십과 역할 배정. 비활성 staff 는 멤버십만, 일반 사용자는 만들지 않는다(E3).
역할 값은 `SANDCORP_KIT["PERM"]["ROLES"]` 선언과 같다(시험이 맞춘다). 되돌림은 noop 이다.
"""

from django.conf import settings
from django.db import migrations

DEFAULT_TENANT_SLUG = "default"
ROLES = {
    "operator": ("운영자", ["operator.access"]),
    "superoperator": ("상위 운영자", ["operator.access", "operator.manage"]),
}


def backfill(apps, schema_editor):
    db = schema_editor.connection.alias
    Tenant = apps.get_model("kit_core", "Tenant")
    Membership = apps.get_model("kit_core", "Membership")
    Role = apps.get_model("kit_perm", "Role")
    RoleAssignment = apps.get_model("kit_perm", "RoleAssignment")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))

    tenant, _ = Tenant.objects.using(db).get_or_create(
        slug=DEFAULT_TENANT_SLUG, defaults={"name": DEFAULT_TENANT_SLUG}
    )
    roles = {}
    for key, (name, scopes) in ROLES.items():
        roles[key], _ = Role.objects.using(db).update_or_create(
            tenant=None, key=key, defaults={"name": name, "scopes": sorted(scopes), "system": False}
        )
    for user in User.objects.using(db).filter(is_staff=True).order_by("pk"):
        membership, _ = Membership.objects.using(db).get_or_create(
            tenant=tenant, user=user, defaults={"status": "active"}
        )
        if user.is_active:
            key = "superoperator" if user.is_superuser else "operator"
            RoleAssignment.objects.using(db).get_or_create(membership=membership, role=roles[key])


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("accounts", "0004_unique_non_empty_user_email"),
        ("core", "0012_default_kit_tenant"),
        ("kit_core", "0001_initial"),
        ("kit_perm", "0002_granted_at_kit_clock"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
