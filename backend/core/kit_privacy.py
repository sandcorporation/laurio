"""키트 암호화 칸 — 이중 쓰기 값·백필·점검 (스펙 #1553 T12).

**신원 칸(`Verification`·`PhoneContact`)** 은 키트 칸(`*_sealed`, 키트 `EncryptedField`, AES-256-GCM)에서만 읽고 쓴다 — 옛 Fernet 칸은
코드·모델·DB 에서 지웠다(B2a·B2b). 이 모듈에서 그 옛 칸을 아는 것은 `backfill_sealed` 하나다 — `verification 0003`·`accounts 0007` 이
**마이그레이션 시점의 모델**로 부른다(새 DB 를 처음부터 올릴 때).

**지급 연락처(`payouts.Seller.phone_number_sealed`)·보관 신원(`verification.RetainedIdentity.{real_name,birth_date}_sealed`, T12c #1619)** 은
**1·2단계(이중 쓰기·읽기 전환)** 다 — 옛 Fernet 칸이 정본이고 새 칸은 같은 값을 더 쓴 사본이다(`sealed_value`). 읽기는 스위치
`KIT_PAYOUT_IDENTITY_READ`(`CODEMIT_KIT_PAYOUT_IDENTITY_READ`)가 고른다(`read_payout_identity`) — `legacy`(기본)는 옛 칸, `kit` 은 새 칸을
읽고 옛 칸과 견주어 어긋남을 센다. 쓰기는 두 모드 모두 두 칸이라 되돌리기는 `legacy` + 재시작이다. 백필 명령
(`manage.py backfill_kit_sealed`, `payouts` 앱)이 `backfill_sealed` 로 채우고 `check_sealed` 로 두 칸을 견준다(읽기 전용).
옛 칸 삭제는 다음 배포다(`docs/ops/kit.md`).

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
from prometheus_client import Counter

from core.crypto import DecryptionError, decrypt

logger = logging.getLogger(__name__)

DEFAULT_BATCH = 500

LEGACY = "legacy"
KIT = "kit"

mismatch_logger = logging.getLogger("core.kit_payout_identity_mismatch")

#: `kit` 읽기가 옛 칸과 견준 횟수 — 「불일치 0」은 이 값이 늘고 있어야 증거다.
PAYOUT_IDENTITY_READ_COMPARED = Counter(
    "codemit_kit_payout_identity_read_compared_total",
    "지급 전화번호·보관 신원 새 칸을 읽으며 옛 칸과 견준 횟수",
    ["column"],
)
#: 두 칸이 어긋난 횟수. `kind` 는 `sealed_missing`·`old_missing`·`differs`·`old_undecryptable`.
PAYOUT_IDENTITY_READ_MISMATCH = Counter(
    "codemit_kit_payout_identity_read_mismatch_total",
    "지급 전화번호·보관 신원 새 칸과 옛 칸이 어긋난 횟수",
    ["column", "kind"],
)


def sealing_enabled() -> bool:
    """키 묶음이 있는가 — 운영은 주입된 키 묶음이 있어야 부팅하고, 그 밖의 환경은 개발 키로 늘 켠다(`config/settings.py`)."""

    return bool(getattr(settings, "KIT_PRIVACY_SEALING", False))


def sealed_value(plain: str) -> str:
    """새 칸에 쓸 값. 봉인은 필드가 저장할 때 하므로 여기서는 평문 그대로 또는 빈 문자열이다."""

    return plain if plain and sealing_enabled() else ""


def read_payout_identity(instance, name: str) -> str:
    """`Seller`·`RetainedIdentity` 속성 `name` 의 평문 — 옛 칸 `<name>_encrypted`, 새 칸 `<name>_sealed`.

    `legacy` 는 옛 칸만 본다. `kit` 은 새 칸을 돌려주되 옛 칸과 견주어 어긋나면 세고 로그를 남긴다(칸·pk·종류만, 값은 없다).
    **두 칸의 「비었음」이 어긋나면 옛 칸을 따른다** — 새 칸이 빈데 옛 값이 있으면 그 옛 값을 돌려주고, 옛 칸이 비었으면 새 칸에
    남은 값이 있어도 빈 문자열이다(옛 칸만 아는 코드가 지운 신원을 새 칸에서 되살리지 않는다).
    """

    old_token = getattr(instance, f"{name}_encrypted")
    if getattr(settings, "KIT_PAYOUT_IDENTITY_READ", LEGACY) != KIT:
        return decrypt(old_token) if old_token else ""

    sealed = getattr(instance, f"{name}_sealed")
    column = f"{instance._meta.label_lower}.{name}"
    PAYOUT_IDENTITY_READ_COMPARED.labels(column=column).inc()

    def mismatch(kind: str) -> None:
        PAYOUT_IDENTITY_READ_MISMATCH.labels(column=column, kind=kind).inc()
        mismatch_logger.warning(
            "core.kit_payout_identity_mismatch model=%s column=%s pk=%s kind=%s",
            instance._meta.label,
            name,
            instance.pk,
            kind,
        )

    if not old_token:
        if sealed:
            mismatch("old_missing")
        return ""
    if not sealed:
        mismatch("sealed_missing")
        return decrypt(old_token)
    try:
        old = decrypt(old_token)
    except (DecryptionError, ValueError):
        mismatch("old_undecryptable")
        return sealed
    if old != sealed:
        mismatch("differs")
    return sealed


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
    missing: int = 0  # 옛 칸에 값, 새 칸 빔
    leftover: int = 0  # 옛 칸 빔, 새 칸에 값(지운 신원이 남았다)
    differs: int = 0
    undecryptable: int = 0

    @property
    def clean(self) -> bool:
        return not (self.missing or self.leftover or self.differs or self.undecryptable)


def check_sealed(
    model,
    columns: Sequence[SealedColumn],
    *,
    batch_size: int = DEFAULT_BATCH,
    using: str = "default",
) -> list[ColumnCheck]:
    """모든 행의 옛 칸과 새 칸을 견주어 칸마다 센다 — **읽기만** 한다.

    읽기를 새 칸으로 옮겨도 되는지, 옛 칸을 지워도 되는지는 이 전수 대조가 말한다. 키 묶음이 있어야 한다(새 칸은 행을 읽는 순간 풀린다).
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
                logger.warning(
                    "core.kit_privacy_check model=%s column=%s pk=%s kind=%s",
                    model._meta.label,
                    check.column.new,
                    row.pk,
                    kind,
                )
