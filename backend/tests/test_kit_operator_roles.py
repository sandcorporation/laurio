"""운영자 역할·실효 스코프 (#1558, spec #1553 T04) — 역할은 `is_staff`·`is_superuser`·`is_active` 의 파생이다.

원천은 앱의 User 칸이고, 키트 `kit_perm` 의 역할 배정은 User 저장 한 지점(`accounts/kit_roles.py`)에서 맞춘다. 멤버십은
`active` 로만 쓴다 — `disabled` 는 단일 모드에서도 공개 API 까지 뷰 앞에서 거절한다(S14b). 앱 동작은 불변이다.
"""

from __future__ import annotations

import importlib
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext

from accounts.kit_roles import ACCESS_SCOPE, MANAGE_SCOPE, OPERATOR, SUPEROPERATOR, sync_operator_roles
from sandcorp_kit.core.models import Membership, Tenant
from sandcorp_kit.perm.models import Role, RoleAssignment

pytestmark = pytest.mark.django_db

ORIGIN = "http://testserver"
PW = "operator-pw-9134-xyz"
PROBE = "/kit-probe"
User = get_user_model()


def _roles_of(user) -> set[str]:
    return set(
        RoleAssignment.objects.filter(membership__user=user, role__tenant__isnull=True).values_list(
            "role__key", flat=True
        )
    )


def _membership(user) -> Membership | None:
    return Membership.objects.filter(user=user, tenant__slug="default").first()


def _login(username: str) -> Client:
    client = Client()
    response = client.post(
        "/api/operator/login",
        data={"username": username, "password": PW},
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
    )
    assert response.status_code == 200, response.content
    return client


def _create(username: str, *, superuser: bool = False):
    call_command("create_operator", username, password=PW, superuser=superuser, stdout=StringIO())
    return User.objects.get(username=username)


def test_create_operator_creates_active_membership_and_role():
    plain = _create("op-plain")
    root = _create("op-root", superuser=True)

    for user, role in ((plain, OPERATOR), (root, SUPEROPERATOR)):
        membership = _membership(user)
        assert membership is not None and membership.status == "active"
        assert _roles_of(user) == {role}


def test_deactivate_operator_removes_role_keeps_membership_active():
    user = _create("op-gone")
    client = _login("op-gone")
    assert client.get("/api/operator/me").status_code == 200

    from accounts.operators import deactivate_operator

    deactivate_operator(user)

    assert _roles_of(user) == set()
    assert _membership(user).status == "active"
    assert client.get("/api/operator/me").status_code == 401  # 다음 요청부터


def test_reactivate_operator_restores_role():
    user = _create("op-back")
    client = _login("op-back")
    from accounts.operators import deactivate_operator, reactivate_operator

    deactivate_operator(user)
    assert client.get("/api/operator/me").status_code == 401
    reactivate_operator(user)

    assert _roles_of(user) == {OPERATOR}
    assert client.get("/api/operator/me").status_code == 200  # 같은 세션으로 다시 접근


def test_direct_demotion_removes_role_and_never_disables_membership():
    user = _create("op-demoted")
    client = _login("op-demoted")

    user.is_staff = False
    user.save(update_fields=["is_staff"])

    assert _roles_of(user) == set()
    assert _membership(user).status == "active"
    assert client.get("/api/operator/me").status_code == 403  # 앱 문구(S14b)
    assert client.get("/api/health").status_code == 200  # 공개 API 는 뷰 앞에서 막히지 않는다
    user.is_staff = True  # 다시 승격하면 역할이 돌아온다(원천이 진실)
    user.save()
    assert _roles_of(user) == {OPERATOR}


def test_promote_to_superuser_switches_role():
    user = _create("op-promoted")
    assert _roles_of(user) == {OPERATOR}

    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    assert _roles_of(user) == {SUPEROPERATOR}

    user.is_superuser = False
    user.save()
    assert _roles_of(user) == {OPERATOR}


def test_non_staff_save_adds_no_membership_and_no_queries():
    with CaptureQueriesContext(connection) as created:
        user = User.objects.create_user(username="kakao:participant")
    assert not any("kit_" in q["sql"] for q in created.captured_queries)

    with CaptureQueriesContext(connection) as touched:
        user.save(update_fields=["first_name"])
        user.save(update_fields=["last_login"])
    assert len(touched) == 2 and all("UPDATE" in q["sql"] for q in touched.captured_queries)

    with CaptureQueriesContext(connection) as full:
        user.first_name = "x"
        user.save()
    kit_reads = [q for q in full.captured_queries if "kit_" in q["sql"]]
    assert len(kit_reads) == 1 and kit_reads[0]["sql"].lstrip().startswith("SELECT")  # 배정 존재 확인 1회
    assert _membership(user) is None and _roles_of(user) == set()


def test_operator_scopes_resolve_in_a_real_request():
    _create("op-scope")
    _create("op-scope-root", superuser=True)
    participant = User.objects.create_user(username="kakao:scope")

    with override_settings(ROOT_URLCONF="tests.kit_probe_urls"):
        ordinary = _login("op-scope").get(PROBE).json()["principal"]
        root = _login("op-scope-root").get(PROBE).json()["principal"]
        bearer = Client()
        pair = bearer.post(
            "/api/auth/social/kakao/login",
            data={"access_token": "scope-user:s@example.com"},
            content_type="application/json",
        ).json()
        as_participant = bearer.get(PROBE, HTTP_AUTHORIZATION=f"Bearer {pair['access']}").json()["principal"]

    assert ordinary["scopes"] == [ACCESS_SCOPE]
    assert root["scopes"] == [ACCESS_SCOPE, MANAGE_SCOPE]
    assert ordinary["membership_id"] == _membership(User.objects.get(username="op-scope")).pk
    assert as_participant["scopes"] == [] and as_participant["membership_id"] is None
    assert participant.pk  # 참가자는 멤버십·역할이 없다
    assert not Membership.objects.filter(user__username__startswith="kakao:").exists()


def test_scope_middleware_runs_after_tenant_middleware():
    middleware = settings.MIDDLEWARE
    tenant = middleware.index("sandcorp_kit.core.middleware.TenantMiddleware")
    scope = middleware.index("sandcorp_kit.perm.effective.ScopeMiddleware")
    assert tenant < scope < middleware.index("policies.middleware.PolicyScopeMiddleware")


def test_declared_roles_match_the_migration_backfill():
    migration = importlib.import_module("accounts.migrations.0005_kit_operator_roles")
    declared = settings.SANDCORP_KIT["PERM"]["ROLES"]
    for key in (OPERATOR, SUPEROPERATOR):
        assert migration.ROLES[key] == (declared[key]["name"], declared[key]["scopes"])
        role = Role.objects.get(tenant__isnull=True, key=key)
        assert (role.name, role.scopes, role.system) == (declared[key]["name"], sorted(declared[key]["scopes"]), False)
    # 키트 기본 역할 넷은 만들어지지만 아무도 배정받지 않는다.
    for key in ("owner", "admin", "staff", "viewer"):
        assert not RoleAssignment.objects.filter(role__key=key).exists()


def _run_backfill_on_empty_kit_tables():
    """전역 역할 행이 없는 상태(`post_migrate` 가 아직 못 돈 같은 `migrate` 안)에서 0005 하나만 적용한다."""

    RoleAssignment.objects.all().delete()
    Membership.objects.all().delete()
    Role.objects.all().delete()
    loader = MigrationLoader(connection)
    migration = loader.graph.nodes[("accounts", "0005_kit_operator_roles")]
    before = loader.project_state(
        [
            ("accounts", "0004_unique_non_empty_user_email"),
            ("core", "0012_default_kit_tenant"),
            ("kit_core", "0001_initial"),
            ("kit_perm", "0002_granted_at_kit_clock"),
        ],
        at_end=True,
    )
    with connection.schema_editor(atomic=migration.atomic) as editor:
        migration.apply(before, editor)


def test_migration_backfills_existing_staff_only():
    staff = _create("m-staff")
    root = _create("m-root", superuser=True)
    inactive = _create("m-inactive")
    inactive.is_active = False
    inactive.save(update_fields=["is_active"])
    plain = User.objects.create_user(username="kakao:m-plain")

    _run_backfill_on_empty_kit_tables()

    assert _roles_of(staff) == {OPERATOR} and _roles_of(root) == {SUPEROPERATOR}
    assert _membership(inactive).status == "active" and _roles_of(inactive) == set()  # 비활성 staff 는 멤버십만
    assert _membership(plain) is None and _roles_of(plain) == set()  # 일반 사용자는 만들지 않는다


def test_single_migrate_from_empty_db_creates_roles_and_backfills():
    _create("m-first")
    _run_backfill_on_empty_kit_tables()

    assert set(Role.objects.filter(tenant__isnull=True).values_list("key", flat=True)) == {OPERATOR, SUPEROPERATOR}
    assert _roles_of(User.objects.get(username="m-first")) == {OPERATOR}
    assert Tenant.objects.filter(slug="default").count() == 1


def test_sync_operator_roles_all_prints_the_changed_count():
    user = _create("s-drift")
    other = _create("s-fine")
    # 신호가 없는 길 — 원천만 바뀐다.
    User.objects.filter(pk=user.pk).update(is_superuser=True)
    assert _roles_of(user) == {OPERATOR}

    out = StringIO()
    call_command("sync_operator_roles", "--all", stdout=out)

    assert out.getvalue().strip() == "바뀐 수: 1"
    assert _roles_of(user) == {SUPEROPERATOR} and _roles_of(other) == {OPERATOR}
    again = StringIO()
    call_command("sync_operator_roles", "--all", stdout=again)
    assert again.getvalue().strip() == "바뀐 수: 0"  # 멱등

    User.objects.filter(pk=other.pk).update(is_staff=False)
    third = StringIO()
    call_command("sync_operator_roles", "--all", stdout=third)
    assert third.getvalue().strip() == "바뀐 수: 1" and _roles_of(other) == set()


def test_sync_is_idempotent_and_leaves_other_assignments_alone():
    user = _create("s-other-roles")
    staff_role = Role.objects.get(tenant__isnull=True, key="staff")
    RoleAssignment.objects.create(membership=_membership(user), role=staff_role)

    sync_operator_roles(user)
    sync_operator_roles(user)
    user.is_staff = False
    user.save()

    assert _roles_of(user) == {"staff"}  # 두 키 밖의 배정은 건드리지 않는다


def test_membership_is_never_written_non_active():
    a = _create("n-a")
    b = _create("n-b", superuser=True)
    from accounts.operators import deactivate_operator, reactivate_operator

    deactivate_operator(a)
    reactivate_operator(a)
    b.is_staff = False
    b.save()
    b.is_staff = True
    b.is_active = False
    b.save()
    call_command("sync_operator_roles", "--all", stdout=StringIO())

    assert not Membership.objects.exclude(status="active").exists()
