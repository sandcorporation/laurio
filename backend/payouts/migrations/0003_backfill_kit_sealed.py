"""키트 암호화 새 칸 백필(스펙 #1553 T12c, 1단계) — `Seller.phone_number_sealed` 를 옛 칸에서 채운다.

스키마(0002)와 따로 둔다 — 같은 트랜잭션에서 열을 더하고 행을 고치지 않는다. 행 수가 적다고 가정하지 않는다:
`core.kit_privacy.backfill_sealed` 가 `pk` 순서 500개씩 일괄 처리한다(표 전체를 한 번에 올리지 않는다). 키 묶음이
없는 운영(`KIT_PRIVACY_SEALING` 꺼짐)에서는 아무것도 하지 않는다 — 키를 넣은 뒤 `manage.py backfill_kit_sealed` 가 같은 일을 한다.
되돌림은 noop 이다(새 칸은 0002 의 되돌림이 열째로 지운다 — 옛 칸이 정본이라 잃는 것이 없다).
"""

from django.db import migrations

from core.kit_privacy import SealedColumn, backfill_sealed


def backfill(apps, schema_editor):
    Seller = apps.get_model("payouts", "Seller")
    backfill_sealed(
        Seller,
        [SealedColumn("phone_number_encrypted", "phone_number_sealed")],
        using=schema_editor.connection.alias,
    )


class Migration(migrations.Migration):
    # 배치마다 짧은 트랜잭션(`backfill_sealed`)으로 쓴다 — 마이그레이션 전체를 한 트랜잭션으로 묶으면 행 잠금이 백필 끝까지
    # 쌓여 탈퇴(`erase_contact`)·연락처 제출을 오래 막는다. 스키마 마이그레이션(0002)은 그대로 atomic 이다.
    atomic = False

    dependencies = [("payouts", "0002_kit_sealed_columns")]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
