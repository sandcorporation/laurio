"""신원 옛 Fernet 칸을 모델 상태에서 지운다 — 배포 B2a (스펙 #1553 T12, #1569).

DB 칸은 그대로 두고(다음 배포 B2b 가 DROP) 기본값(`''`)만 단다 — 새 코드의 INSERT 가 이 칸을 빼먹어도 NOT NULL 에 걸리지 않고,
이전 이미지로 되돌려도(코드만 되돌린다, `docs/ops/migrations.md`) 돈다. `RemoveField` 하나로는 호환 검사가 거절한다.
되돌림은 상태에 칸을 다시 얹고 기본값을 지운다(B2b 전까지만 뜻이 있다).
"""

from django.db import migrations, models

_OLD = [
    ("real_name_encrypted", dict(max_length=500)),
    ("birth_date_encrypted", dict(max_length=500)),
    ("ci_encrypted", dict(max_length=500, blank=True)),
    ("di_encrypted", dict(max_length=500, blank=True)),
]


class Migration(migrations.Migration):
    dependencies = [
        ("verification", "0003_backfill_kit_sealed"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.AlterField("verification", name, models.CharField(db_default="", **kwargs))
                for name, kwargs in _OLD
            ],
            state_operations=[migrations.RemoveField("verification", name) for name, _ in _OLD],
        ),
    ]
