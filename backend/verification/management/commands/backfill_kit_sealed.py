"""키트 암호화 새 칸(`*_sealed`)을 옛 칸(Fernet)에서 채운다 — 스펙 #1553 T12 1단계.

마이그레이션 `accounts 0007`·`verification 0003` 과 같은 일이다. 운영에서 키 묶음(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)을
마이그레이션보다 **나중에** 넣었을 때 쓴다 — 그때 마이그레이션은 키가 없어 건너뛰었다. 멱등이고 중간에 끊겨도 다시 돌리면
이어진다(옛 칸은 차 있고 새 칸이 빈 행만 건드린다). 옛 칸을 풀 수 없는 행은 건너뛰고 세어 알린다.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from accounts.models import PhoneContact
from core.kit_privacy import DEFAULT_BATCH, SealedColumn, backfill_sealed, sealing_enabled
from verification.models import Verification

TARGETS = [
    (PhoneContact, [SealedColumn("phone_number_encrypted", "phone_number_sealed")]),
    (
        Verification,
        [
            SealedColumn("real_name_encrypted", "real_name_sealed"),
            SealedColumn("birth_date_encrypted", "birth_date_sealed"),
            SealedColumn("ci_encrypted", "ci_sealed"),
            SealedColumn("di_encrypted", "di_sealed"),
        ],
    ),
]


class Command(BaseCommand):
    help = "키트 암호화 새 칸을 옛 칸에서 일괄로 채운다(멱등)."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)

    def handle(self, *args, **options) -> None:
        if not sealing_enabled():
            raise CommandError(
                "키 묶음이 없다 — 환경변수 KIT_ENCRYPTION_KEYS·KIT_BLIND_INDEX_KEY 를 넣고 재시작한 뒤 다시 돌린다."
            )
        failed = 0
        for model, columns in TARGETS:
            result = backfill_sealed(model, columns, batch_size=options["batch_size"])
            failed += result.undecryptable
            self.stdout.write(
                f"{model._meta.label}: 훑은 행 {result.scanned} · 채운 행 {result.filled} · 풀 수 없어 건너뜀 {result.undecryptable}"
            )
        if failed:
            raise CommandError(f"옛 칸을 풀 수 없는 칸이 {failed}개 있다 — 로그 core.kit_privacy_backfill_undecryptable 를 본다.")
