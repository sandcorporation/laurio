"""키트 암호화 새 칸의 이중 쓰기·백필 (스펙 #1553 T12, 1단계).

신원 칸(`Verification` 실명·생년월일·CI·DI, `PhoneContact` 전화번호)은 지금 Fernet 옛 칸(`*_encrypted`)이 정본이다.
1단계는 같은 값을 키트 `EncryptedField`(AES-256-GCM) 새 칸(`*_sealed`)에도 **더 쓴다** — 읽기는 계속 옛 칸이라 동작은
그대로다. 읽기 전환·옛 칸 삭제는 이후 배포의 몫이다(`docs/ops/kit.md` 「개인정보 암호화」).

**새 칸의 값은 언제나 「옛 칸과 같은 값」이거나 「빈 문자열」이다.** 키가 없는 운영(`KIT_PRIVACY_SEALING` 이 꺼진 상태)에서도 쓰기가
죽지 않도록, 그때는 새 칸에 빈 문자열을 쓴다(빈 값은 봉인하지 않아 키가 필요 없다). 파기는 옛 칸을 비울 때 새 칸도 같이 비운다 —
신원을 지웠는데 암호문이 새 칸에 남는 것이 이 이중 쓰기의 가장 큰 위험이다(개인정보 보호법 21조).

`ci_hash`(HMAC)·Fernet 키(`VERIFICATION_ENCRYPTION_KEY`)는 건드리지 않는다. 새 칸은 별개의 키 묶음
(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)을 쓴다.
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
    """새 칸을 채우는가 — 운영에서 키 묶음이 주입돼 있을 때(그 밖의 환경은 개발 키로 늘 켠다)."""

    return bool(getattr(settings, "KIT_PRIVACY_SEALING", False))


def sealed_value(plain: str) -> str:
    """새 칸에 쓸 값. 봉인은 필드가 저장할 때 하므로 여기서는 평문 그대로 또는 빈 문자열이다."""

    return plain if plain and sealing_enabled() else ""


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
