"""신원 칸은 키트 새 칸만 남는다 — 배포 B2a (스펙 #1553 T12, #1569).

`PhoneContact.phone_number`·`Verification.{real_name,birth_date,ci,di}` 는 새 칸(`*_sealed`, 키트 `EncryptedField`)에서만 읽고 쓴다.
옛 Fernet 칸(`*_encrypted`)은 B2a 가 코드·모델 상태에서 지웠고, DB 에는 기본값을 단 채로 남아 있다(이전 이미지로 되돌려도 INSERT 가
깨지지 않게 — DB 에서 지우는 것은 B2b). 파기는 새 칸만 남은 상태에서도 신원을 지운다.
"""

from datetime import UTC, date, datetime

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from accounts.models import PhoneContact
from core.crypto import encrypt
from verification.models import RetainedIdentity, Verification
from verification.purge import purge_identity

User = get_user_model()

_NAME, _BIRTH, _CI, _DI, _PHONE = "홍길동", date(1990, 1, 2), "ci-value-1", "di-value-1", "01012345678"
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)

# (모델, DB 에 남은 옛 칸, 새 칸, 속성, 저장한 값, 새 칸에 저장된 문자열)
_COLUMNS = [
    (Verification, "real_name_encrypted", "real_name_sealed", "real_name", _NAME, _NAME),
    (Verification, "birth_date_encrypted", "birth_date_sealed", "birth_date", _BIRTH, _BIRTH.isoformat()),
    (Verification, "ci_encrypted", "ci_sealed", "ci", _CI, _CI),
    (Verification, "di_encrypted", "di_sealed", "di", _DI, _DI),
    (PhoneContact, "phone_number_encrypted", "phone_number_sealed", "phone_number", _PHONE, _PHONE),
]
_BY_COLUMN = pytest.mark.parametrize(
    ("model", "old", "sealed", "attribute", "value", "plain"), _COLUMNS, ids=[c[3] for c in _COLUMNS]
)


def _rows(name: str = "u1") -> dict:
    user = User.objects.create_user(username=name)
    verification = Verification(user=user, status=Verification.Status.VERIFIED)
    verification.real_name = _NAME
    verification.birth_date = _BIRTH
    verification.set_ci(_CI)
    verification.di = _DI
    verification.save()
    contact = PhoneContact(user=user)
    contact.phone_number = _PHONE
    contact.save()
    return {Verification: verification, PhoneContact: contact}


def _reload(row):
    return type(row).objects.get(pk=row.pk)


def _set(row, **columns) -> None:
    """한 칸만 어긋나게 만든다 — `update()` 는 setter 를 거치지 않고 새 칸은 필드가 봉인한다."""
    type(row).objects.filter(pk=row.pk).update(**columns)


def _stored(row, column: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM {row._meta.db_table} WHERE id = %s', [row.pk])
        return cursor.fetchone()[0]


def _put_old_value(row, column: str, plain: str) -> None:
    """B2b 가 DROP 하기 전까지 운영 DB 의 옛 칸에 남아 있는 값을 흉내 낸다 — ORM 은 이 칸을 모른다."""
    with connection.cursor() as cursor:
        cursor.execute(f'UPDATE {row._meta.db_table} SET "{column}" = %s WHERE id = %s', [encrypt(plain), row.pk])


# --- 모델에서 지워졌다, DB 에는 기본값을 단 채 남았다 ---------------------------------------


@pytest.mark.parametrize(("model", "old"), [(c[0], c[1]) for c in _COLUMNS], ids=[c[1] for c in _COLUMNS])
def test_the_old_columns_are_not_model_fields(model, old):
    assert old not in {field.column for field in model._meta.get_fields() if hasattr(field, "column")}


@pytest.mark.django_db
@pytest.mark.parametrize(("model", "old"), [(c[0], c[1]) for c in _COLUMNS], ids=[c[1] for c in _COLUMNS])
def test_the_old_columns_stay_in_the_database_with_a_default_so_an_insert_without_them_works(model, old):
    """B2b 전까지 DB 칸이 남는다 — NOT NULL 인 채 기본값이 없으면 새 코드의 INSERT 가 깨지고 이전 이미지로도 못 돌아간다."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT is_nullable, column_default FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
            [model._meta.db_table, old],
        )
        row = cursor.fetchone()

    assert row is not None, f"{old} 가 DB 에서 먼저 지워졌다 — 그것은 B2b 다"
    is_nullable, column_default = row
    assert is_nullable == "YES" or column_default is not None


# --- 쓰기: 새 칸에만 ------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_writes_land_only_in_the_sealed_column(model, old, sealed, attribute, value, plain):
    row = _rows()[model]

    assert not _stored(row, old), f"{old} 에 쓰면 안 된다"
    stored = _stored(row, sealed)
    assert stored.startswith("enc1:") and plain not in stored
    assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
@_BY_COLUMN
def test_rewriting_a_row_replaces_the_sealed_value(model, old, sealed, attribute, value, plain):
    row = _reload(_rows()[model])

    if model is Verification:
        row.real_name, row.birth_date, row.di = "다른이름", date(1980, 5, 6), "di-other"
        row.set_ci("ci-other")
    else:
        row.phone_number = "010-9999-8888"
    row.save()

    assert getattr(_reload(row), attribute) != value


# --- 읽기: 새 칸에서만 ------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_reads_come_from_the_sealed_column_and_ignore_a_value_left_in_the_old_one(
    model, old, sealed, attribute, value, plain
):
    row = _rows()[model]
    _put_old_value(row, old, "다른-옛-값" if attribute != "birth_date" else "1970-01-01")

    assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
@pytest.mark.parametrize("attribute", ["real_name", "ci", "di"])
def test_an_old_column_alone_is_not_read(attribute):
    row = _rows()[Verification]
    for column in ("real_name_encrypted", "ci_encrypted", "di_encrypted"):
        _put_old_value(row, column, "옛-값")
    _set(row, real_name_sealed="", ci_sealed="", di_sealed="")

    assert getattr(_reload(row), attribute) == ""


@pytest.mark.django_db
def test_find_by_ci_still_uses_the_hash():
    row = _rows()[Verification]

    assert Verification.find_by_ci(_CI).get() == row


@pytest.mark.django_db
def test_saving_other_fields_leaves_the_sealed_columns_and_a_leftover_old_value_alone():
    row = _rows()[Verification]
    _put_old_value(row, "ci_encrypted", _CI)
    reloaded = _reload(row)
    reloaded.reason = "x"
    reloaded.save()

    assert _stored(row, "ci_encrypted") != ""  # ORM 은 옛 칸을 모르므로 건드리지 않는다 — 지우는 것은 B2b 의 DROP
    assert _reload(row).ci == _CI


# --- 파기: 키트 칸만 남은 상태 -------------------------------------------------------------

_ERASED = ["real_name_sealed", "birth_date_sealed", "ci_sealed", "ci_hash", "di_sealed"]


@pytest.mark.django_db
def test_purge_identity_empties_the_sealed_columns_and_the_ci_hash():
    verification = _rows()[Verification]
    assert all(_stored(verification, column) for column in _ERASED)

    purge_identity(_reload(verification), as_of=_AS_OF, cause="dormancy", transaction_basis=None)

    assert {column: _stored(verification, column) for column in _ERASED} == dict.fromkeys(_ERASED, "")
    reloaded = _reload(verification)
    assert (reloaded.real_name, reloaded.ci, reloaded.di) == ("", "", "")
    assert reloaded.status == Verification.Status.EXPIRED


@pytest.mark.django_db
def test_purge_identity_for_withdrawal_empties_the_sealed_columns():
    verification = _rows()[Verification]

    purge_identity(_reload(verification), as_of=_AS_OF, cause="withdrawal", transaction_basis=None)

    assert {column: _stored(verification, column) for column in _ERASED} == dict.fromkeys(_ERASED, "")
    assert _reload(verification).status == Verification.Status.WITHDRAWN


@pytest.mark.django_db
def test_erase_ci_di_empties_ci_di_and_the_hash_but_keeps_the_name():
    verification = _rows()[Verification]

    row = _reload(verification)
    row.erase_ci_di()
    row.save()

    for column in ["ci_sealed", "ci_hash", "di_sealed"]:
        assert _stored(verification, column) == ""
    assert _stored(verification, "real_name_sealed").startswith("enc1:")
    assert _stored(verification, "birth_date_sealed").startswith("enc1:")


@pytest.mark.django_db
def test_purge_keeps_the_legally_retained_name_and_birth_date_read_from_the_sealed_columns():
    verification = _rows()[Verification]

    purge_identity(
        _reload(verification),
        as_of=_AS_OF,
        cause="withdrawal",
        transaction_basis=(RetainedIdentity.Reason.SPONSOR_PAID_CONTEST, 1),
    )

    retained = RetainedIdentity.objects.get(user=verification.user)
    assert (retained.real_name, retained.birth_date) == (_NAME, _BIRTH)
    assert _stored(verification, "real_name_sealed") == ""
