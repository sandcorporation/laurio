"""보관 신원 옛 Fernet 칸을 모델 상태에서 지운다 — T12c 3단계 a (스펙 #1553, #1619).

DB 칸은 그대로 두고(다음 배포 3b 가 DROP) 기본값(`''`)만 단다 — 새 코드의 INSERT 가 이 칸을 빼먹어도 NOT NULL 에 걸리지 않고,
이전 이미지로 되돌려도(코드만 되돌린다, `docs/ops/migrations.md`) 옛 칸에 쓰고 읽으며 돈다. `RemoveField` 하나로는 호환 검사가 거절한다.
"""

from django.db import migrations, models

_OLD = ["real_name_encrypted", "birth_date_encrypted"]


class Migration(migrations.Migration):
    dependencies = [
        ("verification", "0007_backfill_kit_sealed_retained"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.AlterField("retainedidentity", name, models.CharField(db_default="", max_length=500)) for name in _OLD
            ],
            state_operations=[migrations.RemoveField("retainedidentity", name) for name in _OLD],
        ),
    ]
