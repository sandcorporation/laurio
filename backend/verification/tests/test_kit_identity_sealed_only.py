"""신원 옛 칸을 읽기·쓰기에서 뺀다 — 배포 B1 (스펙 #1553 T12, #1569).

`PhoneContact.phone_number`·`Verification.{real_name,birth_date,ci,di}` 는 새 칸(`*_sealed`, 키트 `EncryptedField`)에서만 읽고 쓴다.
옛 Fernet 칸(`*_encrypted`)은 B2 가 지울 때까지 **칸으로만** 남고, 새 행에는 빈 문자열이 들어간다. 파기는 새 칸을 비우고, 운영 데이터에
아직 남아 있는 옛 칸 값도 함께 비운다. `backfill_kit_sealed --check` 는 B2 직전 점검으로 두 칸을 견준다.
"""

from datetime import UTC, date, datetime
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.models import PhoneContact
from core.crypto import encrypt
from verification.models import RetainedIdentity, Verification
from verification.purge import purge_identity

User = get_user_model()

_NAME, _BIRTH, _CI, _DI, _PHONE = "홍길동", date(1990, 1, 2), "ci-value-1", "di-value-1", "01012345678"
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)

# (모델, 옛 칸, 새 칸, 속성, 저장한 값, 새 칸에 저장된 문자열)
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


def _legacy_rows(name: str = "legacy") -> dict:
    """B1 이전에 만들어진 행 — 옛 칸·새 칸에 같은 값이 들어 있다(운영 데이터의 모양)."""
    rows = _rows(name)
    Verification.objects.filter(pk=rows[Verification].pk).update(
        real_name_encrypted=encrypt(_NAME),
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
        ci_encrypted=encrypt(_CI),
        di_encrypted=encrypt(_DI),
    )
    PhoneContact.objects.filter(pk=rows[PhoneContact].pk).update(phone_number_encrypted=encrypt(_PHONE))
    return rows


def _reload(row):
    return type(row).objects.get(pk=row.pk)


def _set(row, **columns) -> None:
    """한 칸만 어긋나게 만든다 — `update()` 는 setter 를 거치지 않고 새 칸은 필드가 봉인한다."""
    type(row).objects.filter(pk=row.pk).update(**columns)


def _stored(row, column: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM {row._meta.db_table} WHERE id = %s', [row.pk])
        return cursor.fetchone()[0]


# --- 쓰기: 새 칸에만 ------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_writes_land_only_in_the_sealed_column(model, old, sealed, attribute, value, plain):
    row = _rows()[model]

    assert _stored(row, old) == "", f"{old} 에 더 쓰면 안 된다"
    stored = _stored(row, sealed)
    assert stored.startswith("enc1:") and plain not in stored
    assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
@_BY_COLUMN
def test_rewriting_a_legacy_row_replaces_the_value_and_drops_the_stale_old_column(
    model, old, sealed, attribute, value, plain
):
    """옛 칸에 낡은 값이 남아 새 값과 갈라지지 않는다 — 쓰는 순간 옛 칸은 빈 문자열이 된다."""
    rows = _legacy_rows()
    row = _reload(rows[model])

    if model is Verification:
        row.real_name, row.birth_date, row.di = "다른이름", date(1980, 5, 6), "di-other"
        row.set_ci("ci-other")
    else:
        row.phone_number = "010-9999-8888"
    row.save()

    reloaded = _reload(rows[model])
    assert _stored(reloaded, old) == ""
    assert getattr(reloaded, attribute) != value


# --- 읽기: 새 칸에서만 ------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_reads_come_from_the_sealed_column_and_ignore_the_old_one(model, old, sealed, attribute, value, plain):
    row = _legacy_rows()[model]
    _set(row, **{old: encrypt("다른-옛-값" if attribute != "birth_date" else "1970-01-01")})

    assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
@pytest.mark.parametrize("attribute", ["real_name", "ci", "di"])
def test_an_old_column_alone_is_not_read_so_the_backfill_must_be_finished_before_this_deploy(attribute):
    row = _legacy_rows()[Verification]
    _set(row, real_name_sealed="", ci_sealed="", di_sealed="")

    assert getattr(_reload(row), attribute) == ""


@pytest.mark.django_db
def test_find_by_ci_still_uses_the_hash():
    row = _rows()[Verification]

    assert Verification.find_by_ci(_CI).get() == row


@pytest.mark.django_db
def test_the_old_columns_are_not_touched_by_a_save_of_other_fields():
    """옛 칸 정의는 B2 까지 남는다 — 저장이 옛 칸을 건드리지(되살리지) 않는다."""
    rows = _legacy_rows()
    row = _reload(rows[Verification])
    row.reason = "x"
    row.save()

    assert _stored(row, "ci_encrypted") != ""


# --- 파기 -----------------------------------------------------------------------------

_ERASED = [
    "real_name_encrypted",
    "real_name_sealed",
    "birth_date_encrypted",
    "birth_date_sealed",
    "ci_encrypted",
    "ci_sealed",
    "ci_hash",
    "di_encrypted",
    "di_sealed",
]


@pytest.mark.django_db
@pytest.mark.parametrize("legacy", [False, True], ids=["new_row", "legacy_row_with_old_values"])
def test_purge_identity_empties_the_sealed_columns_and_any_old_values(legacy):
    verification = (_legacy_rows if legacy else _rows)()[Verification]
    if legacy:
        assert _stored(verification, "ci_encrypted") != ""

    purge_identity(_reload(verification), as_of=_AS_OF, cause="dormancy", transaction_basis=None)

    assert {column: _stored(verification, column) for column in _ERASED} == dict.fromkeys(_ERASED, "")


@pytest.mark.django_db
def test_purge_identity_empties_old_values_even_when_the_sealed_columns_are_already_empty():
    verification = _legacy_rows()[Verification]
    _set(verification, real_name_sealed="", birth_date_sealed="", ci_sealed="", di_sealed="")

    purge_identity(_reload(verification), as_of=_AS_OF, cause="withdrawal", transaction_basis=None)

    assert {column: _stored(verification, column) for column in _ERASED} == dict.fromkeys(_ERASED, "")


@pytest.mark.django_db
@pytest.mark.parametrize("legacy", [False, True], ids=["new_row", "legacy_row_with_old_values"])
def test_erase_ci_di_empties_both_generations(legacy):
    verification = (_legacy_rows if legacy else _rows)()[Verification]

    row = _reload(verification)
    row.erase_ci_di()
    row.save()

    for column in ["ci_encrypted", "ci_sealed", "ci_hash", "di_encrypted", "di_sealed"]:
        assert _stored(verification, column) == ""
    assert _stored(verification, "real_name_sealed").startswith("enc1:")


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
    assert _stored(verification, "real_name_encrypted") == "" == _stored(verification, "real_name_sealed")


# --- 백필 점검 `backfill_kit_sealed --check` — B2 직전 읽기 전용 점검 ------------------------------


def _check() -> tuple[str, bool]:
    out = StringIO()
    try:
        call_command("backfill_kit_sealed", "--check", stdout=out)
    except CommandError:
        return out.getvalue(), False
    return out.getvalue(), True


def _line(model, attribute: str, *, missing=0, leftover=0, differs=0, undecryptable=0) -> str:
    return (
        f"{model._meta.label}.{attribute}_sealed: 새 칸 빔 {missing} · 옛 칸만 빔 {leftover}"
        f" · 값 다름 {differs} · 옛 칸 못 풂 {undecryptable}"
    )


@pytest.mark.django_db
def test_check_passes_on_legacy_rows_where_both_columns_agree():
    _legacy_rows()

    out, passed = _check()

    assert passed
    for model, _old, _sealed, attribute, *_rest in _COLUMNS:
        assert _line(model, attribute) in out


@pytest.mark.django_db
def test_check_reports_rows_written_after_this_deploy_as_old_column_blank_without_failing():
    """B1 이후의 새 행은 옛 칸이 비고 새 칸만 찬다 — 옛 칸을 지워도 잃는 것이 없으니 점검을 막지 않는다. 수는 보여 준다."""
    _rows("a")
    _rows("b")

    out, passed = _check()

    assert passed
    for model, _old, _sealed, attribute, *_rest in _COLUMNS:
        assert _line(model, attribute, leftover=2) in out


@pytest.mark.django_db
def test_check_counts_each_kind_that_would_lose_data_fails_and_writes_nothing():
    first, second = _legacy_rows("a"), _legacy_rows("b")
    _set(first[Verification], real_name_sealed="", ci_sealed="ci-other")
    _set(second[Verification], real_name_sealed="", di_encrypted="", birth_date_encrypted="not-a-fernet-token")
    _set(first[PhoneContact], phone_number_sealed="")

    with CaptureQueriesContext(connection) as queries:
        out, passed = _check()

    assert not passed
    assert _line(Verification, "real_name", missing=2) in out
    assert _line(Verification, "ci", differs=1) in out
    assert _line(Verification, "di", leftover=1) in out
    assert _line(Verification, "birth_date", undecryptable=1) in out
    assert _line(PhoneContact, "phone_number", missing=1) in out
    assert all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries.captured_queries)
    for secret in (_NAME, _CI, "ci-other", _PHONE):
        assert secret not in out


@pytest.mark.django_db
def test_backfill_then_check_reaches_zero_on_legacy_rows():
    rows = _legacy_rows()
    _set(rows[Verification], real_name_sealed="", birth_date_sealed="", ci_sealed="", di_sealed="")
    _set(rows[PhoneContact], phone_number_sealed="")
    assert not _check()[1]

    call_command("backfill_kit_sealed", stdout=StringIO())

    assert _check()[1]
