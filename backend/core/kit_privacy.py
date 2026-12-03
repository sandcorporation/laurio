"""키트 암호화 새 칸 — 백필·점검 (스펙 #1553 T12, 배포 B1 이후).

신원 칸(`Verification` 실명·생년월일·CI·DI, `PhoneContact` 전화번호)은 새 칸(`*_sealed`, 키트 `EncryptedField`, AES-256-GCM)에서만 읽고
쓴다. 옛 Fernet 칸(`*_encrypted`)은 칸 정의로만 남아 있고(B2 가 지운다) 새로 쓰이지 않는다 — 새 행에는 빈 문자열이, 값을 다시 쓴
옛 행에는 빈 문자열이 들어간다. 파기는 새 칸을 비우고, 운영 데이터에 아직 남은 옛 칸 값도 함께 비운다(`Verification.erase_*`).

이 모듈에는 B2 직전 점검에 쓰는 도구만 남았다: `backfill_sealed`(옛 칸은 차 있고 새 칸이 빈 행을 채운다 — 멱등)와 `check_sealed`(두 칸을
견주는 읽기 전용 점검). 옛 칸을 지워도 잃는 것이 없는지는 「옛 칸에 값이 있는 모든 행에서 새 칸이 같은 값이다」로 정의한다.

`ci_hash`(HMAC)·Fernet 키(`VERIFICATION_ENCRYPTION_KEY`)는 건드리지 않는다. 새 칸은 별개의 키 묶음
(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)을 쓰고, 운영은 그 묶음 없이 부팅하지 못한다(`config/settings.py`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Length

from core.crypto import DecryptionError, decrypt

logger = logging.getLogger(__name__)

DEFAULT_BATCH = 500


def sealing_enabled() -> bool:
    """키 묶음이 있는가 — 운영은 주입된 키 묶음이 있어야 부팅하고, 그 밖의 환경은 개발 키로 늘 켠다(`config/settings.py`)."""

    return bool(getattr(settings, "KIT_PRIVACY_SEALING", False))


@dataclass(frozen=True)
class SealedColumn:
    """옛 칸(Fernet) → 새 칸(키트) 한 쌍. `read` 는 옛 칸 값을 새 칸에 쓸 문자열로 되돌린다."""

    old: str
    new: str
    read: Callable[[str], str] = decrypt


@dataclass
class BackfillResult:
    scanned: int = 0
    filled: int = 0
    undecryptable: int = 0
    skipped: bool = False


def backfill_sealed(
    model,
    columns: Sequence[SealedColumn],
    *,
    batch_size: int = DEFAULT_BATCH,
    using: str = "default",
) -> BackfillResult:
    """옛 칸은 차 있고 새 칸이 빈 행을 일괄로 채운다 — 멱등이고, 되풀이해도 같은 결과다.

    행을 `pk` 순서로 `batch_size` 개씩 읽어(`pk > 마지막 pk`, 오프셋 없음) 칸마다 조건부 UPDATE 로 쓴다 — 한 번에 표 전체를
    올리지 않고 쓰기 잠금도 배치(짧은 트랜잭션) 안에서만 잡는다. 동시에 파기가 끼어도 새 칸에 옛 신원을 되살리지 않는다. 옛 칸을 풀 수 없는 행(키가 바뀌었거나 값이 깨졌다)은 건너뛰고 세어 둔다.
    키 묶음이 없는 운영(`sealing_enabled()` 가 거짓)에서는 아무것도 하지 않고 `skipped` 로 돌려준다.
    """

    result = BackfillResult()
    if not sealing_enabled():
        result.skipped = True
        return result

    # 봉인한 열에는 `exact` 조회를 못 건다(`FieldError`) — 저장된 글자 수로 「비었다」를 묻는다(DB 가 센다).
    annotations = {f"_len_{column.new}": Length(column.new) for column in columns}
    pending = Q()
    for column in columns:
        pending |= ~Q(**{column.old: ""}) & Q(**{f"_len_{column.new}": 0})

    manager = model._default_manager.using(using)
    last_pk = 0
    while True:
        rows = list(manager.annotate(**annotations).filter(pending, pk__gt=last_pk).order_by("pk")[:batch_size])
        if not rows:
            break
        last_pk = rows[-1].pk
        result.scanned += len(rows)
        # 읽은 뒤 쓰기 전에 파기·재확인이 커밋될 수 있다 — 읽기(잠금 없음)와 쓰기 사이를 믿지 않고, 쓰기를 칸마다
        # 「옛 칸이 읽은 값 그대로이고 새 칸이 아직 비었을 때만」 하는 조건부 UPDATE 로 한다(PostgreSQL 은 행 잠금을 기다린 뒤
        # 이 조건을 다시 본다). 파기가 옛 칸을 비웠으면 0행이 갱신돼 새 칸에 옛 신원이 되살아나지 않는다.
        # 배치 하나가 한 트랜잭션이라 행 잠금은 배치 동안만 잡힌다(마이그레이션은 `atomic = False` 로 이 단위를 지킨다).
        with transaction.atomic(using=using):
            for row in rows:
                touched = False
                for column in columns:
                    old_value = getattr(row, column.old)
                    if not old_value or getattr(row, column.new):
                        continue
                    try:
                        new_value = column.read(old_value)
                    except (DecryptionError, ValueError):
                        result.undecryptable += 1
                        logger.warning(
                            "core.kit_privacy_backfill_undecryptable model=%s pk=%s column=%s",
                            model._meta.label,
                            row.pk,
                            column.old,
                        )
                        continue
                    updated = (
                        manager.annotate(_len_new=Length(column.new))
                        .filter(pk=row.pk, _len_new=0, **{column.old: old_value})
                        .update(**{column.new: new_value})
                    )
                    touched = touched or bool(updated)
                if touched:
                    result.filled += 1
    return result


@dataclass
class ColumnCheck:
    column: SealedColumn
    missing: int = 0  # 옛 칸에 값, 새 칸 빔 — 옛 칸을 지우면 신원을 잃는다
    leftover: int = 0  # 옛 칸 빔, 새 칸에 값 — B1 이후 새로 쓴(또는 다시 쓴) 행이다. 잃는 것이 없어 점검을 막지 않고 수만 센다
    differs: int = 0
    undecryptable: int = 0

    @property
    def clean(self) -> bool:
        """옛 칸을 지워도 되는가 — 옛 칸에 값이 있는 행은 모두 새 칸이 같은 값이다(`leftover` 는 따지지 않는다)."""

        return not (self.missing or self.differs or self.undecryptable)


def check_sealed(
    model,
    columns: Sequence[SealedColumn],
    *,
    batch_size: int = DEFAULT_BATCH,
    using: str = "default",
) -> list[ColumnCheck]:
    """모든 행의 옛 칸과 새 칸을 견주어 칸마다 센다 — **읽기만** 한다.

    옛 칸을 지워도 되는지(B2)는 이 전수 대조가 말한다. 키 묶음이 있어야 한다(새 칸은 행을 읽는 순간 풀린다).
    """

    checks = [ColumnCheck(column) for column in columns]
    manager = model._default_manager.using(using)
    last_pk = 0
    while True:
        rows = list(manager.filter(pk__gt=last_pk).order_by("pk")[:batch_size])
        if not rows:
            return checks
        last_pk = rows[-1].pk
        for row in rows:
            for check in checks:
                old_token = getattr(row, check.column.old)
                sealed = getattr(row, check.column.new)
                if not old_token:
                    kind = "leftover" if sealed else None
                elif not sealed:
                    kind = "missing"
                else:
                    try:
                        kind = "differs" if check.column.read(old_token) != sealed else None
                    except (DecryptionError, ValueError):
                        kind = "undecryptable"
                if kind is None:
                    continue
                setattr(check, kind, getattr(check, kind) + 1)
                if kind == "leftover":
                    continue  # B1 이후의 새 행은 모두 이 꼴이다 — 행마다 경고를 남기지 않는다
                logger.warning(
                    "core.kit_privacy_check model=%s column=%s pk=%s kind=%s",
                    model._meta.label,
                    check.column.new,
                    row.pk,
                    kind,
                )
