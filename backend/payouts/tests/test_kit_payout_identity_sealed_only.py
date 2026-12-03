"""지급 전화번호·보관 신원은 키트 새 칸만 남는다 — T12c 3단계 a (스펙 #1553, #1619).

`Seller.phone_number`·`RetainedIdentity.{real_name,birth_date}` 는 새 칸(`*_sealed`, 키트 `EncryptedField`)에서만 읽고 쓴다.
옛 Fernet 칸(`*_encrypted`)은 이 단계가 코드·모델 상태에서 지웠다 — DB 에는 기본값(`''`)을 단 채 남아 있고(이전 이미지가 옛 칸에
쓰므로) 다음 배포(3b)가 DROP 한다. 파기는 새 칸만 남은 상태에서도 신원을 지운다.
옛 마이그레이션(`payouts 0003`·`verification 0007`)이 부르는 백필은 **마이그레이션 시점의 모델**로 돈다.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.loader import MigrationLoader

from accounts.models import DeveloperProfile
from core.crypto import encrypt
from core.kit_privacy import SealedColumn, backfill_sealed
from payouts.models import Seller
from payouts.services import submit_seller_contact
from verification.dormancy import RETAINED_IDENTITY_PURGE_SCAN
from verification.models import RetainedIdentity, Verification
from verification.purge import purge_identity

User = get_user_model()

_PHONE = "01012345678"
_NAME, _BIRTH = "홍길동", date(1990, 1, 2)
_AS_OF = datetime(2026, 12, 3, 3, 0, tzinfo=UTC)

# (모델, DB 에 남은 옛 칸, 새 칸)
_COLUMNS = [
    (Seller, "phone_number_encrypted", "phone_number_sealed"),
    (RetainedIdentity, "real_name_encrypted", "real_name_sealed"),
    (RetainedIdentity, "birth_date_encrypted", "birth_date_sealed"),
]
_BY_COLUMN = pytest.mark.parametrize(("model", "old", "sealed"), _COLUMNS, ids=[c[1] for c in _COLUMNS])


def _user(name: str = "u1"):
    return User.objects.create_user(username=name, password="pw-12345678")


def _profile(name: str = "s1") -> DeveloperProfile:
    return DeveloperProfile.objects.create(user=_user(name))


def _seller(name: str = "s1", phone: str = _PHONE) -> Seller:
    seller = Seller(developer=_profile(name))
    seller.phone_number = phone
    seller.save()
    return seller


def _retained(user=None, *, name: str = _NAME, birth: date = _BIRTH, until=None) -> RetainedIdentity:
    retained = RetainedIdentity(
        user=user or _user("r1"),
        reason=RetainedIdentity.Reason.SPONSOR_PAID_CONTEST,
        retained_because_id=1,
        retained_until=until or _AS_OF + timedelta(days=365 * 5),
    )
    retained.real_name = name
    retained.birth_date = birth
    retained.save()
    return retained


def _stored(row, column: str) -> str:
    """DB 에 저장된 그대로(봉인 해제 없이)."""
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM {row._meta.db_table} WHERE id = %s', [row.pk])
        return cursor.fetchone()[0]


# --- 모델에서 지워졌다, DB 에는 기본값을 단 채 남았다 ---------------------------------------


@_BY_COLUMN
def test_the_old_columns_are_not_model_fields(model, old, sealed):
    assert old not in {field.column for field in model._meta.get_fields() if hasattr(field, "column")}
    assert not hasattr(model, old)


@pytest.mark.django_db
@_BY_COLUMN
def test_the_old_columns_stay_in_the_database_with_a_default(model, old, sealed):
    """이전 이미지가 옛 칸에 쓰므로(되돌리기) 칸은 DB 에 남아야 하고, 새 코드의 INSERT 가 옛 칸을 빼먹어도 NOT NULL 에 걸리면 안 된다."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_default FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
            [model._meta.db_table, old],
        )
        row = cursor.fetchone()
    assert row is not None, f"{old} 가 3a 에서 DB 칸까지 지워졌다 — 이전 이미지로 돌릴 수 없다"
    assert row[0] is not None and row[0].startswith("''"), f"{old} 에 DB 기본값 '' 가 없다: {row[0]!r}"


@pytest.mark.django_db
def test_inserting_without_the_old_columns_works_and_leaves_them_blank():
    seller = _seller()
    retained = _retained()

    assert _stored(seller, "phone_number_encrypted") == ""
    assert _stored(retained, "real_name_encrypted") == ""
    assert _stored(retained, "birth_date_encrypted") == ""


# --- 쓰기: 새 칸에만 ------------------------------------------------------------------


@pytest.mark.django_db
def test_the_phone_number_lands_only_in_the_sealed_column():
    seller = _seller()

    stored = _stored(seller, "phone_number_sealed")
    assert stored.startswith("enc1:") and _PHONE not in stored
    reloaded = Seller.objects.get(pk=seller.pk)
    assert reloaded.phone_number == _PHONE == reloaded.phone_number_sealed


@pytest.mark.django_db
def test_the_retained_identity_lands_only_in_the_sealed_columns():
    retained = _retained()

    for column in ("real_name_sealed", "birth_date_sealed"):
        assert _stored(retained, column).startswith("enc1:")
    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name, reloaded.birth_date) == (_NAME, _BIRTH)
    assert (reloaded.real_name_sealed, reloaded.birth_date_sealed) == (_NAME, _BIRTH.isoformat())


@pytest.mark.django_db
def test_an_empty_phone_number_leaves_the_column_blank():
    seller = _seller()

    seller.phone_number = ""
    seller.save()

    assert _stored(seller, "phone_number_sealed") == ""
    assert Seller.objects.get(pk=seller.pk).phone_number == ""


@pytest.mark.django_db
def test_submitting_the_seller_contact_writes_the_sealed_column_through_update_fields():
    """`submit_seller_contact` 는 `save(update_fields=…)` 로 쓴다 — 새 칸이 그 목록에 없으면 조용히 빠진다."""
    profile = _profile("submit")

    seller = submit_seller_contact(profile, phone_number=_PHONE, email="payout@example.com")

    assert _stored(seller, "phone_number_sealed").startswith("enc1:")
    assert Seller.objects.get(pk=seller.pk).phone_number == _PHONE
    seller = submit_seller_contact(profile, phone_number="01099998888")
    assert Seller.objects.get(pk=seller.pk).phone_number == "01099998888"


@pytest.mark.django_db
def test_rewriting_the_retained_identity_replaces_the_sealed_values():
    retained = _retained()

    retained.real_name = "김철수"
    retained.birth_date = date(1985, 5, 6)
    retained.save()

    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name, reloaded.birth_date) == ("김철수", date(1985, 5, 6))


# --- 읽기: 새 칸에서만 ------------------------------------------------------------------


@pytest.mark.django_db
def test_reads_ignore_whatever_is_left_in_the_old_columns():
    """옛 칸에 값이 남아 있어도(3b 전의 행) 읽기는 새 칸뿐이다 — 새 칸이 빈 행은 빈 값이다."""
    seller = _seller()
    retained = _retained()
    with connection.cursor() as cursor:
        cursor.execute("UPDATE payouts_seller SET phone_number_encrypted = %s", [encrypt("01000000000")])
        cursor.execute(
            "UPDATE verification_retainedidentity SET real_name_encrypted = %s, birth_date_encrypted = %s",
            [encrypt("다른사람"), encrypt("1970-01-01")],
        )

    assert Seller.objects.get(pk=seller.pk).phone_number == _PHONE
    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name, reloaded.birth_date) == (_NAME, _BIRTH)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE payouts_seller SET phone_number_sealed = ''")
    assert Seller.objects.get(pk=seller.pk).phone_number == ""


# --- 파기: 키트 칸만 남은 상태 -------------------------------------------------------------


@pytest.mark.django_db
def test_erase_contact_empties_the_sealed_column_and_keeps_the_registration():
    seller = _seller()
    seller.email = "payout@example.com"
    seller.seller_id = "vendor-id-1"
    seller.save()
    assert _stored(seller, "phone_number_sealed")

    seller.erase_contact()

    assert _stored(seller, "phone_number_sealed") == "", "탈퇴로 지운 전화번호의 암호문이 남았다"
    reloaded = Seller.objects.get(pk=seller.pk)
    assert (reloaded.phone_number, reloaded.email, reloaded.seller_id) == ("", "", "vendor-id-1")


@pytest.mark.django_db
def test_purging_a_person_with_transactions_retains_the_sealed_columns_and_erases_the_verification():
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
    assert _stored(retained, "real_name_sealed").startswith("enc1:")
    assert (retained.real_name, retained.birth_date) == (_NAME, _BIRTH)
    assert _stored(verification, "real_name_sealed") == "" == _stored(verification, "birth_date_sealed")


@pytest.mark.django_db
def test_the_retention_scan_deletes_the_expired_row_with_its_sealed_columns():
    expired = _retained(until=_AS_OF - timedelta(days=1))
    fresh = _retained(_user("fresh"), name="아직남은사람", until=_AS_OF + timedelta(days=1))

    for row in RETAINED_IDENTITY_PURGE_SCAN.candidates(_AS_OF, None):
        RETAINED_IDENTITY_PURGE_SCAN.handle_row(row, _AS_OF, None)

    with connection.cursor() as cursor:
        cursor.execute("SELECT id, real_name_sealed, birth_date_sealed FROM verification_retainedidentity")
        left = cursor.fetchall()
    assert [row[0] for row in left] == [fresh.pk], f"만료된 행 {expired.pk} 의 암호문이 남았다"
    assert all(value.startswith("enc1:") for value in left[0][1:])


# --- 마이그레이션 시점 모델로 도는 백필(옛 마이그레이션이 부른다) -----------------------------------

_OLD_COLUMNS = [
    ("payouts_seller", "phone_number_encrypted", "varchar(500)"),
    ("verification_retainedidentity", "real_name_encrypted", "varchar(500)"),
    ("verification_retainedidentity", "birth_date_encrypted", "varchar(500)"),
]


@pytest.fixture(scope="module")
def _legacy_state():
    loader = MigrationLoader(None)
    return loader.project_state(
        [("payouts", "0003_backfill_kit_sealed"), ("verification", "0007_backfill_kit_sealed_retained")]
    ).apps


@pytest.fixture
def legacy_apps(_legacy_state, db):
    """옛 칸이 모델에 있던 시점의 상태 — 백필 마이그레이션이 보던 그대로다. DB 에서 칸이 사라진 뒤(3b)에도 시험 안에서만 되살린다."""
    with connection.cursor() as cursor:
        for table, column, kind in _OLD_COLUMNS:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {kind} NOT NULL DEFAULT ''")
    return _legacy_state


@pytest.mark.django_db
def test_the_historical_backfill_fills_the_sealed_columns_from_the_old_ones(legacy_apps):
    old_seller = legacy_apps.get_model("payouts", "Seller")
    old_retained = legacy_apps.get_model("verification", "RetainedIdentity")
    profile = _profile("legacy")
    legacy_seller = old_seller.objects.create(developer_id=profile.pk, phone_number_encrypted=encrypt(_PHONE))
    legacy_retained = old_retained.objects.create(
        user_id=_user("legacy-r").pk,
        reason="sponsor_paid_contest",
        retained_because_id=3,
        retained_until=_AS_OF + timedelta(days=30),
        real_name_encrypted=encrypt(_NAME),
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
    )

    seller_result = backfill_sealed(old_seller, [SealedColumn("phone_number_encrypted", "phone_number_sealed")])
    retained_result = backfill_sealed(
        old_retained,
        [SealedColumn("real_name_encrypted", "real_name_sealed"), SealedColumn("birth_date_encrypted", "birth_date_sealed")],
    )

    assert (seller_result.scanned, seller_result.filled) == (1, 1)
    assert (retained_result.scanned, retained_result.filled) == (1, 1)
    assert Seller.objects.get(pk=legacy_seller.pk).phone_number == _PHONE
    reloaded = RetainedIdentity.objects.get(pk=legacy_retained.pk)
    assert (reloaded.real_name, reloaded.birth_date) == (_NAME, _BIRTH)
    # 되풀이해도 같다(멱등).
    assert backfill_sealed(old_seller, [SealedColumn("phone_number_encrypted", "phone_number_sealed")]).filled == 0
