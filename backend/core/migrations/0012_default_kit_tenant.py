"""공용 키트(#1553, T02) — 기본 테넌트 한 행.

키트도 첫 쓰기에 `get_or_create` 로 만들지만(`sandcorp_kit.core.context.default_tenant`), 요청 중 첫 쓰기가
생기지 않도록 미리 만든다. 단일 테넌트(`SANDCORP_KIT["TENANCY"] = "single"`)라 앱 코드는 테넌트를 모른다.
되돌림은 없다(noop) — 행은 무해하고, 이미 감사·역할이 이 테넌트를 가리킬 수 있다.
"""

from django.db import migrations

# `sandcorp_kit.core.context.DEFAULT_TENANT_SLUG` — 역사 모델로 만들므로 값을 여기 적는다(키트 판이 바뀌어도 이 행은 그대로).
DEFAULT_TENANT_SLUG = "default"


def create_default_tenant(apps, schema_editor):
    Tenant = apps.get_model("kit_core", "Tenant")
    Tenant.objects.using(schema_editor.connection.alias).get_or_create(
        slug=DEFAULT_TENANT_SLUG, defaults={"name": DEFAULT_TENANT_SLUG}
    )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_agent_run_token_drop_sub_model_columns"),
        ("kit_core", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_default_tenant, migrations.RunPython.noop),
    ]
