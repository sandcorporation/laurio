"""신원 읽기 전환 스위치·그림자 불일치·파기·백필 점검 (스펙 #1553 T12 2단계, #1569 배포 A).

`KIT_IDENTITY_READ=legacy`(기본)는 옛 칸(Fernet)을 읽고, `kit` 은 새 칸(`*_sealed`)을 읽으며 옛 칸과 견주어 다르면 세고 로그를 남긴다.
쓰기는 두 모드 모두 두 칸이라 `legacy` 로 되돌리면 곧바로 옛 값이 나온다.
"""

import logging
from datetime import UTC, date, datetime
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from prometheus_client import REGISTRY

from accounts.models import PhoneContact
from verification.models import RetainedIdentity, Verification
from verification.purge import purge_identity

User = get_user_model()

_NAME, _BIRTH, _CI, _DI, _PHONE = "홍길동", date(1990, 1, 2), "ci-value-1", "di-value-1", "01012345678"
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
_LOGGER = "core.kit_identity_mismatch"
_MODES = pytest.mark.parametrize("mode", ["legacy", "kit"])

# (모델, 새 칸, 속성, 저장한 값, 새 칸에 넣을 다른 값(저장 문자열), 그 다른 값이 속성에서 나오는 모양)
_COLUMNS = [
    (Verification, "real_name_sealed", "real_name", _NAME, "다른이름", "다른이름"),
    (Verification, "birth_date_sealed", "birth_date", _BIRTH, "1980-05-06", date(1980, 5, 6)),
    (Verification, "ci_sealed", "ci", _CI, "ci-other", "ci-other"),
    (Verification, "di_sealed", "di", _DI, "di-other", "di-other"),
    (PhoneContact, "phone_number_sealed", "phone_number", _PHONE, "01099998888", "01099998888"),
]
_BY_COLUMN = pytest.mark.parametrize(
    ("model", "sealed", "attribute", "value", "other_raw", "other"), _COLUMNS, ids=[c[2] for c in _COLUMNS]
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


def _metric(name: str, **labels) -> float:
    return REGISTRY.get_sample_value(f"codemit_kit_identity_read_{name}_total", labels) or 0.0


def _column_label(model, attribute: str) -> str:
    return f"{model._meta.label_lower}.{attribute}"


def _messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == _LOGGER]


# --- 스위치 --------------------------------------------------------------------------


def test_the_switch_defaults_to_legacy():
    assert settings.KIT_IDENTITY_READ == "legacy"


@pytest.mark.django_db
@_BY_COLUMN
def test_legacy_reads_the_old_column_and_compares_nothing(model, sealed, attribute, value, other_raw, other, caplog):
    row = _rows()[model]
    _set(row, **{sealed: other_raw})
    before = _metric("compared", column=_column_label(model, attribute))

    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == value

    assert _metric("compared", column=_column_label(model, attribute)) == before
    assert _messages(caplog) == []


@pytest.mark.django_db
@_BY_COLUMN
def test_kit_reads_the_sealed_column_and_counts_a_difference_without_logging_values(
    model, sealed, attribute, value, other_raw, other, caplog
):
    row = _rows()[model]
    _set(row, **{sealed: other_raw})
    column = _column_label(model, attribute)
    compared, mismatched = _metric("compared", column=column), _metric("mismatch", column=column, kind="differs")

    with override_settings(KIT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == other

    assert _metric("compared", column=column) == compared + 1
    assert _metric("mismatch", column=column, kind="differs") == mismatched + 1
    [message] = _messages(caplog)
    assert message == (
        f"core.kit_identity_mismatch model={model._meta.label} column={attribute} pk={row.pk} kind=differs"
    )
    for secret in (str(value), other_raw):
        assert secret not in caplog.text


@pytest.mark.django_db
@_BY_COLUMN
def test_kit_counts_agreement_as_compared_only(model, sealed, attribute, value, other_raw, other, caplog):
    row = _rows()[model]
    column = _column_label(model, attribute)
    compared = _metric("compared", column=column)

    with override_settings(KIT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == value

    assert _metric("compared", column=column) == compared + 1
    assert _messages(caplog) == []


@pytest.mark.django_db
@_BY_COLUMN
def test_kit_counts_a_missing_sealed_value_and_does_not_lose_the_old_one(
    model, sealed, attribute, value, other_raw, other, caplog
):
    """새 칸이 비었는데 옛 칸에 값이 있다 — 불일치로 세고 옛 값을 돌려준다(파기 경로가 빈 값을 법정 보관에 옮기면 안 된다)."""
    row = _rows()[model]
    _set(row, **{sealed: ""})
    column = _column_label(model, attribute)
    mismatched = _metric("mismatch", column=column, kind="sealed_missing")

    with override_settings(KIT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == value

    assert _metric("mismatch", column=column, kind="sealed_missing") == mismatched + 1
    assert _messages(caplog)[0].endswith(f"pk={row.pk} kind=sealed_missing")


@pytest.mark.django_db
def test_kit_does_not_bring_back_an_identity_that_only_the_old_column_forgot(caplog):
    """옛 칸만 비운 코드(1단계 이전 판)가 파기한 행 — 새 칸에 남은 값을 되살리지 않고 불일치로 센다."""
    verification = _rows()[Verification]
    _set(verification, ci_encrypted="")
    mismatched = _metric("mismatch", column="verification.verification.ci", kind="old_missing")

    with override_settings(KIT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _reload(verification).ci == ""

    assert _metric("mismatch", column="verification.verification.ci", kind="old_missing") == mismatched + 1


@pytest.mark.django_db
def test_kit_reads_the_sealed_value_when_the_old_column_no_longer_decrypts(caplog):
    verification = _rows()[Verification]
    _set(verification, real_name_encrypted="not-a-fernet-token")

    with override_settings(KIT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _reload(verification).real_name == _NAME

    assert _messages(caplog)[0].endswith("kind=old_undecryptable")


# --- 되돌림 ---------------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_switching_back_to_legacy_reads_the_old_value_again(model, sealed, attribute, value, other_raw, other):
    row = _rows()[model]
    _set(row, **{sealed: other_raw})

    with override_settings(KIT_IDENTITY_READ="kit"):
        assert getattr(_reload(row), attribute) == other
    with override_settings(KIT_IDENTITY_READ="legacy"):
        assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
def test_writes_made_under_kit_are_readable_after_switching_back():
    with override_settings(KIT_IDENTITY_READ="kit"):
        rows = _rows()

    assert _reload(rows[Verification]).real_name == _NAME
    assert _reload(rows[PhoneContact]).phone_number == _PHONE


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
@_MODES
def test_purge_identity_empties_both_generations_in_either_mode(mode):
    verification = _rows()[Verification]

    with override_settings(KIT_IDENTITY_READ=mode):
        purge_identity(_reload(verification), as_of=_AS_OF, cause="dormancy", transaction_basis=None)

    assert {column: _stored(verification, column) for column in _ERASED} == dict.fromkeys(_ERASED, "")


@pytest.mark.django_db
@_MODES
def test_erase_ci_di_empties_both_generations_in_either_mode(mode):
    verification = _rows()[Verification]

    with override_settings(KIT_IDENTITY_READ=mode):
        row = _reload(verification)
        row.erase_ci_di()
        row.save()

    for column in ["ci_encrypted", "ci_sealed", "ci_hash", "di_encrypted", "di_sealed"]:
        assert _stored(verification, column) == ""


@pytest.mark.django_db
@pytest.mark.parametrize("blank_sealed", [False, True], ids=["sealed_present", "sealed_missing"])
def test_purge_under_kit_keeps_the_legally_retained_name_and_birth_date(blank_sealed):
    verification = _rows()[Verification]
    if blank_sealed:
        _set(verification, real_name_sealed="", birth_date_sealed="")

    with override_settings(KIT_IDENTITY_READ="kit"):
        purge_identity(
            _reload(verification),
            as_of=_AS_OF,
            cause="withdrawal",
            transaction_basis=(RetainedIdentity.Reason.SPONSOR_PAID_CONTEST, 1),
        )

    retained = RetainedIdentity.objects.get(user=verification.user)
    assert (retained.real_name, retained.birth_date) == (_NAME, _BIRTH)
    assert _stored(verification, "real_name_encrypted") == "" == _stored(verification, "real_name_sealed")


# --- 백필 점검 `backfill_kit_sealed --check` --------------------------------------------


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
def test_check_passes_when_every_column_agrees():
    _rows()

    out, passed = _check()

    assert passed
    for model, _sealed, attribute, *_rest in _COLUMNS:
        assert _line(model, attribute) in out


@pytest.mark.django_db
def test_check_counts_each_kind_of_disagreement_fails_and_writes_nothing():
    first, second = _rows("a"), _rows("b")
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
def test_backfill_then_check_reaches_zero():
    rows = _rows()
    _set(rows[Verification], real_name_sealed="", birth_date_sealed="", ci_sealed="", di_sealed="")
    _set(rows[PhoneContact], phone_number_sealed="")
    assert not _check()[1]

    call_command("backfill_kit_sealed", stdout=StringIO())

    assert _check()[1]
