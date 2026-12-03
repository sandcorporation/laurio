"""보관 신원 `RetainedIdentity` 실명·생년월일의 키트 암호화 새 칸 — 이중 쓰기·보관·파기·백필 (스펙 #1553 T12c, 1단계).

옛 칸(`*_encrypted`, Fernet)이 정본이고 새 칸(`real_name_sealed`·`birth_date_sealed`, 키트 `EncryptedField`)은 같은 값을 더 쓴 사본이다.
이 시험은 (1) setter 가 두 칸에 같은 값을 쓰는가, (2) 읽기는 옛 칸뿐인가, (3) 거래가 있었던 사람의 파기가 두 칸을 채워 보관하고
(`purge_identity`) 보존 기간이 끝나면 두 칸이 같이 사라지는가, (4) 키 묶음이 없는 운영에서 쓰기가 죽지 않는가, (5) 백필·점검이 두 칸을
견주는가, (6) 칸을 더한 마이그레이션이 옛 칸을 건드리지 않고 되돌려지는가를 지킨다. 지급 연락처(`Seller`)는
`payouts/tests/test_kit_sealed_seller.py`, 백필 명령(`manage.py backfill_kit_sealed`)은 `payouts` 앱에 있어 명령 시험도 그쪽이다(`test_kit_sealed_seller.py`).
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings

from core.crypto import encrypt
from core.kit_privacy import SealedColumn, backfill_sealed
from verification.dormancy import RETAINED_IDENTITY_PURGE_SCAN
from verification.models import RetainedIdentity, Verification
from verification.purge import purge_identity

User = get_user_model()

_NAME, _BIRTH = "홍길동", date(1990, 1, 2)
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
_PAIRS = [
    SealedColumn("real_name_encrypted", "real_name_sealed"),
    SealedColumn("birth_date_encrypted", "birth_date_sealed"),
]


def _user(name: str = "u1"):
    return User.objects.create_user(username=name, password="pw-12345678")


def _retained(user=None, *, name: str = _NAME, birth: date = _BIRTH, until=None) -> RetainedIdentity:
    retained = RetainedIdentity(
        user=user or _user(),
        reason=RetainedIdentity.Reason.SPONSOR_PAID_CONTEST,
        retained_because_id=1,
        retained_until=until or _AS_OF + timedelta(days=365 * 5),
    )
    retained.real_name = name
    retained.birth_date = birth
    retained.save()
    return retained


def _legacy_only(user, *, name: str = _NAME) -> RetainedIdentity:
    """새 칸을 모르던 시절의 행 — 옛 칸만 차 있고 새 칸은 빈 문자열이다."""
    return RetainedIdentity.objects.create(
        user=user,
        reason=RetainedIdentity.Reason.DEVELOPER_CONFIRMED_PAYOUT,
        retained_because_id=2,
        retained_until=_AS_OF + timedelta(days=30),
        real_name_encrypted=encrypt(name),
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
    )


def _raw(column: str, pk: int) -> str:
    """DB 에 저장된 그대로(봉인 해제 없이)."""
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM verification_retainedidentity WHERE id = %s', [pk])
        return cursor.fetchone()[0]


@pytest.fixture
def no_keys_in_production(monkeypatch):
    """운영 조건 — 개발 키를 허용하지 않고 키 환경변수도 없다(`KIT_PRIVACY_SEALING` 꺼짐)."""
    monkeypatch.delenv("KIT_ENCRYPTION_KEYS", raising=False)
    monkeypatch.delenv("KIT_BLIND_INDEX_KEY", raising=False)
    with override_settings(
        KIT_PRIVACY_SEALING=False, SANDCORP_KIT={**settings.SANDCORP_KIT, "ALLOW_FAKE": False}
    ):
        yield


# --- (1) 이중 쓰기 ---------------------------------------------------------------


@pytest.mark.django_db
def test_the_setters_write_the_same_values_into_both_columns():
    retained = _retained()

    for column in ("real_name_encrypted", "birth_date_encrypted"):
        assert _NAME not in _raw(column, retained.pk) and "1990" not in _raw(column, retained.pk)
    for column in ("real_name_sealed", "birth_date_sealed"):
        stored = _raw(column, retained.pk)
        assert stored.startswith("enc1:"), f"{column} 는 키트 봉인 모양이어야 한다: {stored!r}"
        assert _NAME not in stored
    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert reloaded.real_name_sealed == _NAME == reloaded.real_name
    assert reloaded.birth_date_sealed == _BIRTH.isoformat() == reloaded.birth_date.isoformat()


@pytest.mark.django_db
def test_rewriting_the_values_replaces_both_columns_together():
    retained = _retained()

    retained.real_name = "김철수"
    retained.birth_date = date(1985, 5, 6)
    retained.save()

    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name, reloaded.real_name_sealed) == ("김철수", "김철수")
    assert (reloaded.birth_date.isoformat(), reloaded.birth_date_sealed) == ("1985-05-06", "1985-05-06")


# --- (2) 되돌림: 읽기는 옛 칸뿐이다 ---------------------------------------------------


@pytest.mark.django_db
def test_reads_come_from_the_old_columns_so_blank_sealed_columns_change_nothing():
    retained = _retained()

    with connection.cursor() as cursor:
        cursor.execute("UPDATE verification_retainedidentity SET real_name_sealed = '', birth_date_sealed = ''")

    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name, reloaded.birth_date) == (_NAME, _BIRTH)


_SCHEMA_STEP = (("verification", "0006_kit_sealed_retained_columns"), ("verification", "0005_drop_identity_fernet_columns"))


@pytest.mark.django_db(transaction=True)
def test_the_sealed_column_migration_rolls_back_and_forward_without_touching_the_old_columns():
    """새 칸을 더한 마이그레이션(verification 0006)을 되돌렸다 다시 적용해도 옛 칸 값은 그대로이고, 백필이 다시 채운다."""
    retained = _retained()
    olds = {column: _raw(column, retained.pk) for column in ("real_name_encrypted", "birth_date_encrypted")}

    loader = MigrationExecutor(connection).loader
    migration = loader.graph.nodes[_SCHEMA_STEP[0]]
    before = loader.project_state(_SCHEMA_STEP[1], at_end=True)
    sealed = (
        "SELECT count(*) FROM information_schema.columns WHERE table_name = 'verification_retainedidentity'"
        " AND column_name IN ('real_name_sealed', 'birth_date_sealed')"
    )

    with connection.schema_editor(atomic=migration.atomic) as editor:
        migration.unapply(loader.project_state(_SCHEMA_STEP[0], at_end=True), editor)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sealed)
            assert cursor.fetchone()[0] == 0
        assert {column: _raw(column, retained.pk) for column in olds} == olds
    finally:
        with connection.schema_editor(atomic=migration.atomic) as editor:
            migration.apply(before, editor)

    assert _raw("real_name_sealed", retained.pk) == _raw("birth_date_sealed", retained.pk) == ""
    backfill_sealed(RetainedIdentity, _PAIRS)
    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name_sealed, reloaded.birth_date_sealed) == (_NAME, _BIRTH.isoformat())


# --- (3) 보관과 파기 -----------------------------------------------------------------


@pytest.mark.django_db
def test_purging_a_person_with_transactions_retains_both_columns_and_erases_the_verification():
    user = _user("withdraws")
    verification = Verification(user=user, status=Verification.Status.VERIFIED)
    verification.real_name = _NAME
    verification.birth_date = _BIRTH
    verification.save()

    purge_identity(
        verification,
        as_of=_AS_OF,
        cause="dormancy",
        transaction_basis=(RetainedIdentity.Reason.SPONSOR_PAID_CONTEST, 7),
    )

    retained = RetainedIdentity.objects.get(user=user)
    assert (_raw("real_name_sealed", retained.pk)).startswith("enc1:")
    assert (retained.real_name, retained.real_name_sealed) == (_NAME, _NAME)
    assert (retained.birth_date.isoformat(), retained.birth_date_sealed) == (_BIRTH.isoformat(), _BIRTH.isoformat())
    # 살아 있는 신원은 비었다 — 보관본만 남는다.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT real_name_sealed, birth_date_sealed FROM verification_verification WHERE id = %s",
            [verification.pk],
        )
        assert cursor.fetchone() == ("", "")


@pytest.mark.django_db
def test_the_retention_scan_deletes_the_row_with_both_columns():
    expired = _retained(until=_AS_OF - timedelta(days=1))
    fresh = _retained(_user("fresh"), name="아직남은사람", until=_AS_OF + timedelta(days=1))

    for row in RETAINED_IDENTITY_PURGE_SCAN.candidates(_AS_OF, None):
        RETAINED_IDENTITY_PURGE_SCAN.handle_row(row, _AS_OF, None)

    with connection.cursor() as cursor:
        cursor.execute("SELECT id, real_name_sealed, birth_date_sealed FROM verification_retainedidentity")
        left = cursor.fetchall()
    assert [row[0] for row in left] == [fresh.pk], f"만료된 행 {expired.pk} 의 암호문이 남았다"
    assert all(value.startswith("enc1:") for value in left[0][1:])


# --- (4) 키 묶음이 없는 운영 -----------------------------------------------------------


@pytest.mark.django_db
def test_without_keys_in_production_the_write_leaves_the_sealed_columns_blank_and_does_not_fail(no_keys_in_production):
    retained = _retained()  # 키가 없어도 저장이 죽지 않는다

    assert _raw("real_name_sealed", retained.pk) == "" and _raw("birth_date_sealed", retained.pk) == ""
    assert RetainedIdentity.objects.get(pk=retained.pk).real_name == _NAME  # 옛 칸이 정본이라 동작이 같다


# --- (5) 백필·점검 -----------------------------------------------------------------


@pytest.mark.django_db
def test_backfill_fills_legacy_rows_in_batches_and_is_idempotent():
    rows = [_legacy_only(_user(f"b{i}"), name=f"이름{i}") for i in range(5)]
    assert all(_raw("real_name_sealed", row.pk) == "" for row in rows)

    first = backfill_sealed(RetainedIdentity, _PAIRS, batch_size=2)  # 5행을 2·2·1 로

    assert (first.scanned, first.filled, first.undecryptable) == (5, 5, 0)
    for index, row in enumerate(rows):
        reloaded = RetainedIdentity.objects.get(pk=row.pk)
        assert reloaded.real_name_sealed == f"이름{index}" == reloaded.real_name
        assert reloaded.birth_date_sealed == _BIRTH.isoformat()
    again = backfill_sealed(RetainedIdentity, _PAIRS, batch_size=2)
    assert (again.scanned, again.filled) == (0, 0)


@pytest.mark.django_db
def test_backfill_skips_what_it_cannot_decrypt_but_fills_the_other_column_of_the_row():
    row = RetainedIdentity.objects.create(
        user=_user("broken"),
        reason=RetainedIdentity.Reason.SPONSOR_PAID_CONTEST,
        retained_because_id=1,
        retained_until=_AS_OF,
        real_name_encrypted="not-a-fernet-token",
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
    )

    result = backfill_sealed(RetainedIdentity, _PAIRS)

    assert result.undecryptable == 1
    assert _raw("real_name_sealed", row.pk) == ""
    assert _raw("birth_date_sealed", row.pk).startswith("enc1:")
