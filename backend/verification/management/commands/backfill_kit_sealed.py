"""B2(옛 칸 삭제) 직전 점검 — 키트 암호화 새 칸(`*_sealed`)을 옛 칸(Fernet)에서 채우고, `--check` 로 두 칸을 견준다 — 스펙 #1553 T12.

B1 부터 신원은 새 칸에서만 읽고 쓴다. 이 명령은 **옛 칸에 값이 남은 행**(B1 이전에 쓴 행)을 새 칸으로 옮겨 두는 백필과, 옛 칸을 지워도 잃는
것이 없는지 보는 점검이다. 멱등이고 중간에 끊겨도 다시 돌리면 이어진다(옛 칸은 차 있고 새 칸이 빈 행만 건드린다). 옛 칸을 풀 수 없는 행은
건너뛰고 세어 알린다. B1 이후 쓴 행은 옛 칸이 비어 있어 건드리지 않는다.

`--check` 는 읽기 전용이다 — 모든 행의 두 칸을 견주어 칸마다 「새 칸 빔(옛 값을 잃는다)·옛 칸만 빔(B1 이후 쓴 행, 점검을 막지 않는다)·값 다름·옛
칸 못 풂」을 세고, 앞의 셋 중 하나라도 있으면 종료 코드 1. B2 를 시작하기 전에 돌려 0 인 것을 확인한다(`docs/ops/kit.md`).
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from accounts.models import PhoneContact
from core.kit_privacy import (
    DEFAULT_BATCH,
    SealedColumn,
    backfill_sealed,
    check_sealed,
    sealing_enabled,
)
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
    help = "키트 암호화 새 칸을 옛 칸에서 일괄로 채운다(멱등). --check 는 두 칸의 어긋남만 센다(읽기 전용)."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
        parser.add_argument("--check", action="store_true", help="채우지 않고 두 칸의 어긋남만 센다(읽기 전용)")

    def handle(self, *args, **options) -> None:
        if not sealing_enabled():
            raise CommandError(
                "키 묶음이 없다 — 환경변수 KIT_ENCRYPTION_KEYS·KIT_BLIND_INDEX_KEY 를 넣고 재시작한 뒤 다시 돌린다."
            )
        if options["check"]:
            self._check(options["batch_size"])
            return
        failed = 0
        for model, columns in TARGETS:
            result = backfill_sealed(model, columns, batch_size=options["batch_size"])
            failed += result.undecryptable
            self.stdout.write(
                f"{model._meta.label}: 훑은 행 {result.scanned} · 채운 행 {result.filled} · 풀 수 없어 건너뜀 {result.undecryptable}"
            )
        if failed:
            raise CommandError(f"옛 칸을 풀 수 없는 칸이 {failed}개 있다 — 로그 core.kit_privacy_backfill_undecryptable 를 본다.")

    def _check(self, batch_size: int) -> None:
        dirty = []
        for model, columns in TARGETS:
            for check in check_sealed(model, columns, batch_size=batch_size):
                name = f"{model._meta.label}.{check.column.new}"
                self.stdout.write(
                    f"{name}: 새 칸 빔 {check.missing} · 옛 칸만 빔 {check.leftover}"
                    f" · 값 다름 {check.differs} · 옛 칸 못 풂 {check.undecryptable}"
                )
                if not check.clean:
                    dirty.append(name)
        if dirty:
            raise CommandError(f"어긋난 칸이 있다: {', '.join(dirty)} — 로그 core.kit_privacy_check 를 본다.")
        self.stdout.write("두 칸이 모두 같다.")
