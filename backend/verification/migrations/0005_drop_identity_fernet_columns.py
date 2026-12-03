"""신원 옛 Fernet 칸을 DB 에서 DROP 한다 — 배포 B2b (스펙 #1553 T12, #1569).

B2a(0004)가 상태에서 칸을 지우고 DB 에는 기본값만 달아 두었다. 여기서 DB 칸을 지운다 — 상태 연산은 없다.
되돌림은 B2a 뒤 모양(NOT NULL·기본값 '')으로 칸을 다시 더할 뿐 값은 못 되살린다(값은 DB 덤프 복원으로만).
"""

from django.db import migrations

_COLUMNS = ["real_name_encrypted", "birth_date_encrypted", "ci_encrypted", "di_encrypted"]
_TABLE = "verification_verification"


class Migration(migrations.Migration):
    dependencies = [
        ("verification", "0004_remove_identity_fernet_columns"),
    ]

    operations = [
        migrations.RunSQL(
            f"ALTER TABLE {_TABLE} DROP COLUMN IF EXISTS {column}",
            reverse_sql=f"ALTER TABLE {_TABLE} ADD COLUMN IF NOT EXISTS {column} varchar(500) NOT NULL DEFAULT ''",
        )
        for column in _COLUMNS
    ]
