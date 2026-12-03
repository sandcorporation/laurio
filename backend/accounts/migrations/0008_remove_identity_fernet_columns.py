"""전화번호 옛 Fernet 칸을 모델 상태에서 지운다 — 배포 B2a (스펙 #1553 T12, #1569).

DB 칸은 그대로 두고(다음 배포 B2b 가 DROP) 기본값(`''`)만 단다 — 새 코드의 INSERT 가 이 칸을 빼먹어도 NOT NULL 에 걸리지 않고,
이전 이미지로 되돌려도(코드만 되돌린다, `docs/ops/migrations.md`) 돈다. `RemoveField` 하나로는 호환 검사가 거절한다.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_backfill_kit_sealed"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.AlterField(
                    "phonecontact", "phone_number_encrypted", models.CharField(db_default="", max_length=500)
                ),
            ],
            state_operations=[migrations.RemoveField("phonecontact", "phone_number_encrypted")],
        ),
    ]
