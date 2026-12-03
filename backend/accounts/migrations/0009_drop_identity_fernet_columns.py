"""전화번호 옛 Fernet 칸을 DB 에서 DROP 한다 — 배포 B2b (스펙 #1553 T12, #1569).

B2a(0008)가 상태에서 칸을 지우고 DB 에는 기본값만 달아 두었다. 여기서 DB 칸을 지운다 — 상태 연산은 없다.
되돌림은 B2a 뒤 모양(NOT NULL·기본값 '')으로 칸을 다시 더할 뿐 값은 못 되살린다(값은 DB 덤프 복원으로만).
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0008_remove_identity_fernet_columns"),
    ]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE accounts_phonecontact DROP COLUMN IF EXISTS phone_number_encrypted",
            reverse_sql="ALTER TABLE accounts_phonecontact ADD COLUMN IF NOT EXISTS phone_number_encrypted varchar(500) NOT NULL DEFAULT ''",
        ),
    ]
