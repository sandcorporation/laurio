"""키트 암호화 새 칸 백필(스펙 #1553 T12, 1단계) — `Verification` 네 칸(실명·생년월일·CI·DI)을 옛 칸에서 채운다.

`accounts/0007_backfill_kit_sealed.py` 와 같은 규칙이다: 스키마와 따로, 500개씩 일괄, 키 묶음이 없는 운영에서는 건너뛴다
(`manage.py backfill_kit_sealed` 가 나중에 같은 일을 한다), 되돌림은 noop.
"""

from django.db import migrations

from core.kit_privacy import SealedColumn, backfill_sealed

COLUMNS = [
    SealedColumn("real_name_encrypted", "real_name_sealed"),
    SealedColumn("birth_date_encrypted", "birth_date_sealed"),
    SealedColumn("ci_encrypted", "ci_sealed"),
    SealedColumn("di_encrypted", "di_sealed"),
]


def backfill(apps, schema_editor):
    Verification = apps.get_model("verification", "Verification")
    backfill_sealed(Verification, COLUMNS, using=schema_editor.connection.alias)


class Migration(migrations.Migration):
    # 배치마다 짧은 트랜잭션(`backfill_sealed`)으로 쓴다 — 마이그레이션 전체를 한 트랜잭션으로 묶으면 행 잠금이 백필 끝까지
    # 쌓여 파기·탈퇴·재확인을 오래 막는다. 스키마 마이그레이션(0006·0002)은 그대로 atomic 이다.
    atomic = False

    dependencies = [("verification", "0002_kit_sealed_columns")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
