"""지급 전화번호·보관 신원의 읽기 전환 스위치·그림자 불일치·파기·백필 점검 (스펙 #1553 T12c 2단계, #1619).

`KIT_PAYOUT_IDENTITY_READ=legacy`(기본)는 옛 칸(Fernet)을 읽고, `kit` 은 새 칸(`*_sealed`)을 읽으며 옛 칸과 견주어 다르면 세고
로그를 남긴다(값은 남기지 않는다). 쓰기는 두 모드 모두 두 칸이라 `legacy` 로 되돌리면 곧바로 옛 값이 나온다.
대상은 `Seller.phone_number`·`RetainedIdentity.real_name`·`birth_date` 셋이다 — `payouts` 가 `verification` 을 쓰는 방향이라 시험이 여기에 있다.
"""

import logging
from datetime import UTC, date, datetime, timedelta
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

from accounts.models import DeveloperProfile
from payouts.models import Seller
from verification.dormancy import RETAINED_IDENTITY_PURGE_SCAN
from verification.models import RetainedIdentity

User = get_user_model()

_NAME, _BIRTH, _PHONE = "홍길동", date(1990, 1, 2), "01012345678"
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)
_LOGGER = "core.kit_payout_identity_mismatch"
_MODES = pytest.mark.parametrize("mode", ["legacy", "kit"])

# (모델, 새 칸, 속성, 저장한 값, 새 칸에 넣을 다른 값(저장 문자열), 그 다른 값이 속성에서 나오는 모양)
_COLUMNS = [
    (Seller, "phone_number_sealed", "phone_number", _PHONE, "01099998888", "01099998888"),
    (RetainedIdentity, "real_name_sealed", "real_name", _NAME, "다른이름", "다른이름"),
    (RetainedIdentity, "birth_date_sealed", "birth_date", _BIRTH, "1980-05-06", date(1980, 5, 6)),
]
_BY_COLUMN = pytest.mark.parametrize(
    ("model", "sealed", "attribute", "value", "other_raw", "other"), _COLUMNS, ids=[c[2] for c in _COLUMNS]
)


def _rows(name: str = "u1") -> dict:
    user = User.objects.create_user(username=name)
    seller = Seller(developer=DeveloperProfile.objects.create(user=user))
    seller.phone_number = _PHONE
    seller.save()
    retained = RetainedIdentity(
        user=User.objects.create_user(username=f"{name}-retained"),
        reason=RetainedIdentity.Reason.SPONSOR_PAID_CONTEST,
        retained_because_id=1,
        retained_until=_AS_OF + timedelta(days=365 * 5),
    )
    retained.real_name = _NAME
    retained.birth_date = _BIRTH
    retained.save()
    return {Seller: seller, RetainedIdentity: retained}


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
    return REGISTRY.get_sample_value(f"codemit_kit_payout_identity_read_{name}_total", labels) or 0.0


def _column_label(model, attribute: str) -> str:
    return f"{model._meta.label_lower}.{attribute}"


def _messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == _LOGGER]


# --- 스위치 --------------------------------------------------------------------------


def test_the_switch_defaults_to_legacy():
    assert settings.KIT_PAYOUT_IDENTITY_READ == "legacy"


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

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == other

    assert _metric("compared", column=column) == compared + 1
    assert _metric("mismatch", column=column, kind="differs") == mismatched + 1
    [message] = _messages(caplog)
    assert message == (
        f"core.kit_payout_identity_mismatch model={model._meta.label} column={attribute} pk={row.pk} kind=differs"
    )
    for secret in (str(value), other_raw):
        assert secret not in caplog.text


@pytest.mark.django_db
@_BY_COLUMN
def test_kit_counts_agreement_as_compared_only(model, sealed, attribute, value, other_raw, other, caplog):
    row = _rows()[model]
    column = _column_label(model, attribute)
    compared = _metric("compared", column=column)

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == value

    assert _metric("compared", column=column) == compared + 1
    assert _messages(caplog) == []


@pytest.mark.django_db
@_BY_COLUMN
def test_kit_counts_a_missing_sealed_value_and_does_not_lose_the_old_one(
    model, sealed, attribute, value, other_raw, other, caplog
):
    """새 칸이 비었는데 옛 칸에 값이 있다 — 불일치로 세고 옛 값을 돌려준다(한쪽만 비면 옛 칸을 읽는다)."""
    row = _rows()[model]
    _set(row, **{sealed: ""})
    column = _column_label(model, attribute)
    mismatched = _metric("mismatch", column=column, kind="sealed_missing")

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert getattr(_reload(row), attribute) == value

    assert _metric("mismatch", column=column, kind="sealed_missing") == mismatched + 1
    assert _messages(caplog)[0].endswith(f"pk={row.pk} kind=sealed_missing")


@pytest.mark.django_db
def test_kit_does_not_bring_back_a_phone_number_that_only_the_old_column_forgot(caplog):
    """옛 칸만 비운 코드(1단계 이전 판)가 지운 행 — 새 칸에 남은 값을 되살리지 않고 불일치로 센다."""
    seller = _rows()[Seller]
    _set(seller, phone_number_encrypted="")
    column = "payouts.seller.phone_number"
    mismatched = _metric("mismatch", column=column, kind="old_missing")

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _reload(seller).phone_number == ""

    assert _metric("mismatch", column=column, kind="old_missing") == mismatched + 1


@pytest.mark.django_db
def test_kit_reads_the_sealed_value_when_the_old_column_no_longer_decrypts(caplog):
    retained = _rows()[RetainedIdentity]
    _set(retained, real_name_encrypted="not-a-fernet-token")

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _reload(retained).real_name == _NAME

    assert _messages(caplog)[0].endswith("kind=old_undecryptable")


@pytest.mark.django_db
def test_kit_reads_blank_for_a_seller_without_a_phone_and_counts_nothing(caplog):
    seller = Seller.objects.create(developer=DeveloperProfile.objects.create(user=User.objects.create_user("none")))
    compared = _metric("compared", column="payouts.seller.phone_number")

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _reload(seller).phone_number == ""

    assert _metric("compared", column="payouts.seller.phone_number") == compared + 1
    assert _messages(caplog) == []


# --- 되돌림 ---------------------------------------------------------------------------


@pytest.mark.django_db
@_BY_COLUMN
def test_switching_back_to_legacy_reads_the_old_value_again(model, sealed, attribute, value, other_raw, other):
    row = _rows()[model]
    _set(row, **{sealed: other_raw})

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"):
        assert getattr(_reload(row), attribute) == other
    with override_settings(KIT_PAYOUT_IDENTITY_READ="legacy"):
        assert getattr(_reload(row), attribute) == value


@pytest.mark.django_db
def test_writes_made_under_kit_are_readable_after_switching_back():
    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"):
        rows = _rows()

    assert _reload(rows[Seller]).phone_number == _PHONE
    assert (_reload(rows[RetainedIdentity]).real_name, _reload(rows[RetainedIdentity]).birth_date) == (_NAME, _BIRTH)


# --- 파기·보관 만료 -------------------------------------------------------------------


@pytest.mark.django_db
@_MODES
def test_erase_contact_empties_both_generations_in_either_mode(mode):
    seller = _rows()[Seller]

    with override_settings(KIT_PAYOUT_IDENTITY_READ=mode):
        _reload(seller).erase_contact()

    assert _stored(seller, "phone_number_encrypted") == "" == _stored(seller, "phone_number_sealed")
    with override_settings(KIT_PAYOUT_IDENTITY_READ=mode):
        assert _reload(seller).phone_number == ""


@pytest.mark.django_db
@_MODES
def test_erase_contact_empties_a_sealed_column_whose_old_column_is_already_blank_in_either_mode(mode):
    seller = _rows()[Seller]
    _set(seller, phone_number_encrypted="")

    with override_settings(KIT_PAYOUT_IDENTITY_READ=mode):
        _reload(seller).erase_contact()

    assert _stored(seller, "phone_number_sealed") == ""


@pytest.mark.django_db
@_MODES
def test_the_retention_scan_deletes_both_generations_in_either_mode(mode):
    rows = _rows()
    expired = rows[RetainedIdentity]
    RetainedIdentity.objects.filter(pk=expired.pk).update(retained_until=_AS_OF - timedelta(days=1))

    with override_settings(KIT_PAYOUT_IDENTITY_READ=mode):
        for row in RETAINED_IDENTITY_PURGE_SCAN.candidates(_AS_OF, None):
            RETAINED_IDENTITY_PURGE_SCAN.handle_row(row, _AS_OF, None)

    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM verification_retainedidentity")
        assert cursor.fetchone()[0] == 0, "만료된 보관 행의 암호문이 두 칸 어느 쪽에든 남았다"


# --- 백필 점검 `backfill_kit_sealed --check` --------------------------------------------


def _check() -> tuple[str, bool]:
    out = StringIO()
    try:
        call_command("backfill_kit_sealed", "--check", stdout=out)
    except CommandError:
        return out.getvalue(), False
    return out.getvalue(), True


@pytest.mark.django_db
def test_the_check_still_sees_what_the_switch_compares_and_reads_only():
    rows = _rows()
    _set(rows[Seller], phone_number_sealed="")

    with override_settings(KIT_PAYOUT_IDENTITY_READ="kit"), CaptureQueriesContext(connection) as queries:
        out, passed = _check()

    assert not passed
    assert "payouts.Seller.phone_number_sealed: 새 칸 빔 1 · 옛 칸만 빔 0 · 값 다름 0 · 옛 칸 못 풂 0" in out
    assert all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries.captured_queries)
