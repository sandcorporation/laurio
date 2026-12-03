"""지급 전화번호 옛 Fernet 칸을 DB 에서 DROP 한다 — T12c 3단계 b (스펙 #1553, #1619).

3a(0004)가 상태에서 칸을 지우고 DB 에는 기본값만 달아 두었다. 여기서 DB 칸을 지운다 — 상태 연산은 없다.
되돌림은 3a 뒤 모양(NOT NULL·기본값 '')으로 칸을 다시 더할 뿐 값은 못 되살린다(값은 DB 덤프 복원으로만).
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("payouts", "0004_remove_seller_phone_fernet_column"),
    ]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE payouts_seller DROP COLUMN IF EXISTS phone_number_encrypted",
            reverse_sql="ALTER TABLE payouts_seller ADD COLUMN IF NOT EXISTS phone_number_encrypted varchar(500) NOT NULL DEFAULT ''",
        ),
    ]
