"""지급 연락처 `Seller.phone_number` 의 키트 암호화 새 칸 — 이중 쓰기·파기·백필·되돌림 (스펙 #1553 T12c, 1단계).

옛 칸(`phone_number_encrypted`, Fernet)이 정본이고 새 칸(`phone_number_sealed`, 키트 `EncryptedField`)은 같은 값을 더 쓴 사본이다.
이 시험은 (1) 두 칸에 같은 값이 쓰이는가(`save(update_fields=…)` 경로 포함), (2) 읽기는 옛 칸뿐이라 새 칸이 비어도 동작이 같은가,
(3) 연락처를 지우면 두 칸이 같이 비는가, (4) 키 묶음이 없는 운영에서 쓰기가 죽지 않는가, (5) 백필 명령이 일괄·멱등이고 `--check` 가
어긋남을 세는가, (6) 칸을 더한 마이그레이션이 옛 칸을 건드리지 않고 되돌려지는가를 지킨다. `RetainedIdentity` 쪽은
`verification/tests/test_kit_sealed_retained.py`.
"""

from datetime import UTC, date, datetime, timedelta
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings

from accounts.models import DeveloperProfile
from core.crypto import encrypt
from core.kit_privacy import SealedColumn, backfill_sealed
from payouts.models import Seller
from payouts.services import submit_seller_contact
from verification.models import RetainedIdentity

User = get_user_model()

_PHONE = "01012345678"
_PAIRS = [SealedColumn("phone_number_encrypted", "phone_number_sealed")]


def _profile(name: str = "s1") -> DeveloperProfile:
    return DeveloperProfile.objects.create(user=User.objects.create_user(username=name, password="pw-12345678"))


def _seller_with_phone(name: str = "s1", phone: str = _PHONE) -> Seller:
    seller = Seller(developer=_profile(name))
    seller.phone_number = phone
    seller.save()
    return seller


def _legacy_only_seller(name: str, phone: str = _PHONE) -> Seller:
    """새 칸을 모르던 시절의 행 — 옛 칸만 차 있고 새 칸은 빈 문자열이다."""
    return Seller.objects.create(developer=_profile(name), phone_number_encrypted=encrypt(phone))


def _raw(column: str, pk: int) -> str:
    """DB 에 저장된 그대로(봉인 해제 없이)."""
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM payouts_seller WHERE id = %s', [pk])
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
def test_the_phone_number_setter_writes_the_same_value_into_both_columns():
    seller = _seller_with_phone()

    old, sealed = _raw("phone_number_encrypted", seller.pk), _raw("phone_number_sealed", seller.pk)
    assert old and _PHONE not in old
    assert sealed.startswith("enc1:") and _PHONE not in sealed  # 키트 봉인 모양
    reloaded = Seller.objects.get(pk=seller.pk)
    assert reloaded.phone_number_sealed == _PHONE == reloaded.phone_number


@pytest.mark.django_db
def test_an_empty_phone_number_leaves_both_columns_blank():
    seller = _seller_with_phone()

    seller.phone_number = ""
    seller.save()

    assert _raw("phone_number_encrypted", seller.pk) == ""
    assert _raw("phone_number_sealed", seller.pk) == ""


@pytest.mark.django_db
def test_submitting_the_seller_contact_updates_both_columns_through_update_fields():
    """`submit_seller_contact` 는 `save(update_fields=…)` 로 쓴다 — 새 칸이 그 목록에 없으면 조용히 빠진다."""
    profile = _profile("submit")

    seller = submit_seller_contact(profile, phone_number=_PHONE, email="payout@example.com")

    assert _raw("phone_number_sealed", seller.pk).startswith("enc1:")
    assert Seller.objects.get(pk=seller.pk).phone_number_sealed == _PHONE
    # 다시 제출하면 두 칸이 같이 바뀐다 — 옛 값이 새 칸에 남지 않는다.
    seller = submit_seller_contact(profile, phone_number="01099998888")
    reloaded = Seller.objects.get(pk=seller.pk)
    assert reloaded.phone_number == "01099998888" == reloaded.phone_number_sealed


# --- (2) 되돌림: 읽기는 옛 칸뿐이다 ---------------------------------------------------


@pytest.mark.django_db
def test_reads_come_from_the_old_column_so_a_blank_sealed_column_changes_nothing():
    seller = _seller_with_phone()

    with connection.cursor() as cursor:
        cursor.execute("UPDATE payouts_seller SET phone_number_sealed = ''")

    assert Seller.objects.get(pk=seller.pk).phone_number == _PHONE


_SCHEMA_STEP = (("payouts", "0002_kit_sealed_columns"), ("payouts", "0001_initial"))


@pytest.mark.django_db(transaction=True)
def test_the_sealed_column_migration_rolls_back_and_forward_without_touching_the_old_column():
    """새 칸을 더한 마이그레이션(payouts 0002)을 되돌렸다 다시 적용해도 옛 칸 값은 그대로이고, 백필 명령이 다시 채운다.

    실행 기록은 건드리지 않고 마이그레이션 하나를 직접 적용·되돌린다. 백필 마이그레이션은 되돌림이 noop 이라 따로 되돌리지 않는다."""
    seller = _seller_with_phone()
    old = _raw("phone_number_encrypted", seller.pk)

    loader = MigrationExecutor(connection).loader
    migration = loader.graph.nodes[_SCHEMA_STEP[0]]
    before = loader.project_state(_SCHEMA_STEP[1], at_end=True)
    column = "SELECT count(*) FROM information_schema.columns WHERE column_name = 'phone_number_sealed' AND table_name = 'payouts_seller'"

    with connection.schema_editor(atomic=migration.atomic) as editor:
        migration.unapply(loader.project_state(_SCHEMA_STEP[0], at_end=True), editor)
    try:
        with connection.cursor() as cursor:
            cursor.execute(column)
            assert cursor.fetchone()[0] == 0
            cursor.execute("SELECT phone_number_encrypted FROM payouts_seller WHERE id = %s", [seller.pk])
            assert cursor.fetchone()[0] == old
    finally:
        with connection.schema_editor(atomic=migration.atomic) as editor:
            migration.apply(before, editor)

    assert _raw("phone_number_sealed", seller.pk) == ""  # 다시 올린 새 칸은 DB 기본값으로 비어 있다
    call_command("backfill_kit_sealed", stdout=StringIO())
    assert Seller.objects.get(pk=seller.pk).phone_number_sealed == _PHONE


# --- (3) 파기 ----------------------------------------------------------------------


@pytest.mark.django_db
def test_erase_contact_clears_both_columns_and_keeps_the_registration():
    seller = _seller_with_phone()
    seller.email = "payout@example.com"
    seller.seller_id = "vendor-id-1"
    seller.save()

    seller.erase_contact()

    assert _raw("phone_number_encrypted", seller.pk) == ""
    assert _raw("phone_number_sealed", seller.pk) == "", "탈퇴로 지운 전화번호의 암호문이 새 칸에 남았다"
    reloaded = Seller.objects.get(pk=seller.pk)
    assert (reloaded.phone_number, reloaded.email, reloaded.seller_id) == ("", "", "vendor-id-1")


@pytest.mark.django_db
def test_erase_contact_clears_a_sealed_column_whose_old_column_is_already_blank():
    """옛 칸만 비고 새 칸에 값이 남은 행(어긋난 행)도 지운다 — 두 칸을 같이 비운다."""
    seller = _seller_with_phone()
    with connection.cursor() as cursor:
        cursor.execute("UPDATE payouts_seller SET phone_number_encrypted = '' WHERE id = %s", [seller.pk])

    Seller.objects.get(pk=seller.pk).erase_contact()

    assert _raw("phone_number_sealed", seller.pk) == ""


# --- (4) 키 묶음이 없는 운영 -----------------------------------------------------------


@pytest.mark.django_db
def test_without_keys_in_production_the_write_leaves_the_sealed_column_blank_and_does_not_fail(no_keys_in_production):
    seller = _seller_with_phone()  # 키가 없어도 저장이 죽지 않는다

    assert _raw("phone_number_sealed", seller.pk) == ""
    assert Seller.objects.get(pk=seller.pk).phone_number == _PHONE  # 옛 칸이 정본이라 동작이 같다


# --- (5) 백필·점검 -----------------------------------------------------------------


@pytest.mark.django_db
def test_backfill_fills_legacy_rows_in_batches_and_is_idempotent():
    rows = [_legacy_only_seller(f"b{i}", phone=f"0101234000{i}") for i in range(5)]
    assert all(_raw("phone_number_sealed", row.pk) == "" for row in rows)

    first = backfill_sealed(Seller, _PAIRS, batch_size=2)  # 5행을 2·2·1 로

    assert (first.scanned, first.filled, first.undecryptable) == (5, 5, 0)
    for index, row in enumerate(rows):
        reloaded = Seller.objects.get(pk=row.pk)
        assert reloaded.phone_number_sealed == f"0101234000{index}" == reloaded.phone_number
    again = backfill_sealed(Seller, _PAIRS, batch_size=2)
    assert (again.scanned, again.filled) == (0, 0)


@pytest.mark.django_db
def test_backfill_leaves_a_seller_without_a_phone_blank_and_skips_what_it_cannot_decrypt():
    blank = Seller.objects.create(developer=_profile("blank"))
    broken = Seller.objects.create(developer=_profile("broken"), phone_number_encrypted="not-a-fernet-token")

    result = backfill_sealed(Seller, _PAIRS)

    assert (result.scanned, result.filled, result.undecryptable) == (1, 0, 1)
    assert _raw("phone_number_sealed", blank.pk) == "" and _raw("phone_number_sealed", broken.pk) == ""


@pytest.mark.django_db
def test_the_command_backfills_and_reports_counts():
    seller = _legacy_only_seller("cmd")

    out = StringIO()
    call_command("backfill_kit_sealed", stdout=out)

    assert "payouts.Seller: 훑은 행 1 · 채운 행 1 · 풀 수 없어 건너뜀 0" in out.getvalue()
    assert Seller.objects.get(pk=seller.pk).phone_number_sealed == _PHONE


@pytest.mark.django_db
def test_the_command_check_counts_each_kind_of_mismatch_and_changes_nothing():
    missing = _legacy_only_seller("missing")
    differs = _seller_with_phone("differs")
    leftover = _seller_with_phone("leftover")
    broken = _seller_with_phone("broken")
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payouts_seller SET phone_number_encrypted = %s WHERE id = %s", [encrypt("01000000000"), differs.pk]
        )
        cursor.execute("UPDATE payouts_seller SET phone_number_encrypted = 'not-a-fernet-token' WHERE id = %s", [broken.pk])
        cursor.execute("UPDATE payouts_seller SET phone_number_encrypted = '' WHERE id = %s", [leftover.pk])

    out = StringIO()
    with pytest.raises(CommandError, match="payouts.Seller.phone_number_sealed"):
        call_command("backfill_kit_sealed", "--check", stdout=out)

    assert "payouts.Seller.phone_number_sealed: 새 칸 빔 1 · 옛 칸만 빔 1 · 값 다름 1 · 옛 칸 못 풂 1" in out.getvalue()
    assert _raw("phone_number_sealed", missing.pk) == ""  # 읽기 전용이다 — 채우지 않는다
    assert _raw("phone_number_sealed", broken.pk).startswith("enc1:")


@pytest.mark.django_db
def test_the_command_check_is_clean_once_the_backfill_has_run():
    _legacy_only_seller("clean")
    _seller_with_phone("clean2")
    Seller.objects.create(developer=_profile("nophone"))  # 전화번호가 없는 행은 어긋남이 아니다

    call_command("backfill_kit_sealed", stdout=StringIO())
    out = StringIO()
    call_command("backfill_kit_sealed", "--check", stdout=out)

    assert "두 칸이 모두 같다." in out.getvalue()


@pytest.mark.django_db
def test_backfill_is_skipped_without_keys_and_the_command_says_why(no_keys_in_production):
    seller = _legacy_only_seller("nokeys")

    assert backfill_sealed(Seller, _PAIRS).skipped
    assert _raw("phone_number_sealed", seller.pk) == ""
    with pytest.raises(CommandError, match="키 묶음이 없다"):
        call_command("backfill_kit_sealed", stdout=StringIO())


# --- (5b) 같은 명령이 보관 신원(`RetainedIdentity`)도 다룬다 ------------------------------------


def _legacy_only_retained(name: str) -> RetainedIdentity:
    return RetainedIdentity.objects.create(
        user=User.objects.create_user(username=name),
        reason=RetainedIdentity.Reason.DEVELOPER_CONFIRMED_PAYOUT,
        retained_because_id=2,
        retained_until=datetime(2031, 12, 3, tzinfo=UTC) + timedelta(days=1),
        real_name_encrypted=encrypt("홍길동"),
        birth_date_encrypted=encrypt(date(1990, 1, 2).isoformat()),
    )


@pytest.mark.django_db
def test_the_command_also_backfills_the_retained_identities():
    retained = _legacy_only_retained("retained-cmd")

    out = StringIO()
    call_command("backfill_kit_sealed", stdout=out)

    assert "verification.RetainedIdentity: 훑은 행 1 · 채운 행 1 · 풀 수 없어 건너뜀 0" in out.getvalue()
    reloaded = RetainedIdentity.objects.get(pk=retained.pk)
    assert (reloaded.real_name_sealed, reloaded.birth_date_sealed) == ("홍길동", "1990-01-02")


@pytest.mark.django_db
def test_the_command_check_counts_the_retained_identity_mismatches():
    missing = _legacy_only_retained("retained-missing")
    differs = _legacy_only_retained("retained-differs")
    backfill_sealed(
        RetainedIdentity,
        [SealedColumn("real_name_encrypted", "real_name_sealed"), SealedColumn("birth_date_encrypted", "birth_date_sealed")],
    )
    with connection.cursor() as cursor:
        cursor.execute("UPDATE verification_retainedidentity SET real_name_sealed = '' WHERE id = %s", [missing.pk])
        cursor.execute(
            "UPDATE verification_retainedidentity SET real_name_encrypted = %s WHERE id = %s",
            [encrypt("다른이름"), differs.pk],
        )
        cursor.execute("UPDATE verification_retainedidentity SET birth_date_encrypted = '' WHERE id = %s", [differs.pk])

    out = StringIO()
    with pytest.raises(CommandError, match="verification.RetainedIdentity"):
        call_command("backfill_kit_sealed", "--check", stdout=out)

    text = out.getvalue()
    assert "verification.RetainedIdentity.real_name_sealed: 새 칸 빔 1 · 옛 칸만 빔 0 · 값 다름 1 · 옛 칸 못 풂 0" in text
    assert "verification.RetainedIdentity.birth_date_sealed: 새 칸 빔 0 · 옛 칸만 빔 1 · 값 다름 0 · 옛 칸 못 풂 0" in text
