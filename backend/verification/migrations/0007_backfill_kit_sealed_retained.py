"""키트 암호화 새 칸 백필(스펙 #1553 T12c, 1단계) — `RetainedIdentity` 실명·생년월일을 옛 칸에서 채운다.

`payouts/0003_backfill_kit_sealed.py` 와 같은 규칙이다: 스키마(0006)와 따로, 500개씩 일괄, 키 묶음이 없는 운영에서는 건너뛴다
(`manage.py backfill_kit_sealed` 가 나중에 같은 일을 한다), 되돌림은 noop.
"""

from django.db import migrations

from core.kit_privacy import SealedColumn, backfill_sealed

COLUMNS = [
    SealedColumn("real_name_encrypted", "real_name_sealed"),
    SealedColumn("birth_date_encrypted", "birth_date_sealed"),
]


def backfill(apps, schema_editor):
    RetainedIdentity = apps.get_model("verification", "RetainedIdentity")
    backfill_sealed(RetainedIdentity, COLUMNS, using=schema_editor.connection.alias)


class Migration(migrations.Migration):
    # 배치마다 짧은 트랜잭션(`backfill_sealed`)으로 쓴다 — 행 잠금이 백필 끝까지 쌓이지 않게 한다(`verification 0003` 과 같다).
    atomic = False

    dependencies = [("verification", "0006_kit_sealed_retained_columns")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
