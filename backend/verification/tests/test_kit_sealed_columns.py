"""키트 암호화 새 칸 — 이중 쓰기·파기·백필·되돌림 (스펙 #1553 T12, 1단계).

옛 칸(Fernet `*_encrypted`)이 정본이고 새 칸(`*_sealed`, 키트 `EncryptedField`)은 같은 값을 더 쓴 사본이다. 이 시험은
(1) 새 칸이 옛 칸과 같은 값으로 봉인돼 채워지는가, (2) 읽기는 옛 칸뿐이라 새 칸이 비어도 동작이 같은가(되돌림),
(3) 신원을 지우면 새 칸도 지워지는가, (4) 키 묶음이 없는 운영에서 쓰기가 죽지 않는가, (5) 백필이 일괄·멱등인가를 지킨다.
"""

from datetime import date
from io import StringIO

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import override_settings

from accounts.models import PhoneContact
from core.crypto import encrypt
from core.kit_privacy import SealedColumn, backfill_sealed
from verification.models import Verification
from verification.purge import purge_identity

User = get_user_model()

_NAME = "홍길동"
_BIRTH = date(1990, 1, 2)
_CI = "ci-value-1"
_DI = "di-value-1"
_PHONE = "01012345678"

_VERIFICATION_PAIRS = [
    SealedColumn("real_name_encrypted", "real_name_sealed"),
    SealedColumn("birth_date_encrypted", "birth_date_sealed"),
    SealedColumn("ci_encrypted", "ci_sealed"),
    SealedColumn("di_encrypted", "di_sealed"),
]
_SEALED_COLUMNS = ["real_name_sealed", "birth_date_sealed", "ci_sealed", "di_sealed"]


def _user(name: str = "u1"):
    return User.objects.create_user(username=name, password="pw-12345678")


def _verified(user) -> Verification:
    verification = Verification(user=user, status=Verification.Status.VERIFIED)
    verification.real_name = _NAME
    verification.birth_date = _BIRTH
    verification.set_ci(_CI)
    verification.di = _DI
    verification.save()
    return verification


def _raw(table: str, column: str, pk: int) -> str:
    """DB 에 저장된 그대로(봉인 해제 없이)."""
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT "{column}" FROM {table} WHERE id = %s', [pk])
        return cursor.fetchone()[0]


def _raw_verification(column: str, pk: int) -> str:
    return _raw("verification_verification", column, pk)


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
def test_verification_writes_the_same_values_into_the_sealed_columns():
    verification = _verified(_user())

    for column in _SEALED_COLUMNS:
        stored = _raw_verification(column, verification.pk)
        assert stored.startswith("enc1:"), f"{column} 는 키트 봉인 모양이어야 한다: {stored!r}"
        assert _NAME not in stored and _CI not in stored

    reloaded = Verification.objects.get(pk=verification.pk)
    assert reloaded.real_name_sealed == _NAME
    assert reloaded.birth_date_sealed == _BIRTH.isoformat()
    assert reloaded.ci_sealed == _CI
    assert reloaded.di_sealed == _DI
    # 새 칸의 값은 옛 칸이 풀어 낸 값과 같다.
    assert (reloaded.real_name, reloaded.birth_date.isoformat(), reloaded.ci, reloaded.di) == (
        reloaded.real_name_sealed,
        reloaded.birth_date_sealed,
        reloaded.ci_sealed,
        reloaded.di_sealed,
    )


@pytest.mark.django_db
def test_phone_contact_writes_the_same_value_into_the_sealed_column():
    contact = PhoneContact(user=_user())
    contact.phone_number = "010-1234-5678"  # 정규화를 거쳐 옛 칸·새 칸에 같은 값이 들어간다
    contact.save()

    stored = _raw("accounts_phonecontact", "phone_number_sealed", contact.pk)
    assert stored.startswith("enc1:") and _PHONE not in stored
    reloaded = PhoneContact.objects.get(pk=contact.pk)
    assert reloaded.phone_number_sealed == _PHONE == reloaded.phone_number


@pytest.mark.django_db
def test_sealing_is_bound_to_the_column_so_a_moved_ciphertext_does_not_open():
    """AAD 가 `앱.모델.열` 이라 암호문을 다른 열로 옮기면 열리지 않는다 — 열 사이에 값이 섞이는 사고를 막는다."""
    verification = _verified(_user())
    name_sealed = _raw_verification("real_name_sealed", verification.pk)

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE verification_verification SET ci_sealed = %s WHERE id = %s", [name_sealed, verification.pk]
        )

    from sandcorp_kit.core.crypto import DecryptionFailed

    with pytest.raises(DecryptionFailed):
        Verification.objects.get(pk=verification.pk)


# --- (2) 되돌림: 읽기는 옛 칸뿐이다 ---------------------------------------------------


@pytest.mark.django_db
def test_reads_come_from_the_old_columns_so_blank_sealed_columns_change_nothing():
    """새 칸을 비워도(옛 코드·열을 지운 뒤와 같다) 앱의 읽기 값은 그대로다 — 1단계의 되돌림 약속."""
    verification = _verified(_user())
    contact = PhoneContact(user=verification.user)
    contact.phone_number = _PHONE
    contact.save()

    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE verification_verification SET real_name_sealed = '', birth_date_sealed = '',"
            " ci_sealed = '', di_sealed = ''"
        )
        cursor.execute("UPDATE accounts_phonecontact SET phone_number_sealed = ''")

    reloaded = Verification.objects.get(pk=verification.pk)
    assert (reloaded.real_name, reloaded.birth_date, reloaded.ci, reloaded.di) == (_NAME, _BIRTH, _CI, _DI)
    assert Verification.find_by_ci(_CI).get() == reloaded
    assert PhoneContact.objects.get(pk=contact.pk).phone_number == _PHONE


_SCHEMA_STEPS = [
    (("verification", "0002_kit_sealed_columns"), ("verification", "0001_initial")),
    (("accounts", "0006_kit_sealed_columns"), ("accounts", "0005_kit_operator_roles")),
]


@pytest.mark.django_db(transaction=True)
def test_the_sealed_column_migrations_roll_back_and_forward_without_touching_the_old_columns():
    """새 칸을 더한 두 마이그레이션(verification 0002·accounts 0006)을 되돌렸다 다시 적용해도 옛 칸 값은 그대로다.

    실행 기록은 건드리지 않고 마이그레이션 하나씩 직접 적용·되돌린다(`classroom` 의 같은 꼴 시험과 같은 까닭). 백필 마이그레이션은
    되돌림이 noop 이라 따로 되돌리지 않는다."""
    verification = _verified(_user())
    contact = PhoneContact(user=verification.user)
    contact.phone_number = _PHONE
    contact.save()
    old_ci, old_phone = verification.ci_encrypted, contact.phone_number_encrypted

    loader = MigrationExecutor(connection).loader
    steps = [(loader.graph.nodes[node], loader.project_state(before, at_end=True)) for node, before in _SCHEMA_STEPS]
    sealed_columns = (
        "SELECT count(*) FROM information_schema.columns WHERE column_name IN ('ci_sealed', 'phone_number_sealed')"
    )

    def apply_each(backwards: bool) -> None:
        for migration, before in reversed(steps) if backwards else steps:
            with connection.schema_editor(atomic=migration.atomic) as editor:
                (migration.unapply if backwards else migration.apply)(before, editor)

    apply_each(backwards=True)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sealed_columns)
            assert cursor.fetchone()[0] == 0
            cursor.execute("SELECT ci_encrypted FROM verification_verification WHERE id = %s", [verification.pk])
            assert cursor.fetchone()[0] == old_ci
            cursor.execute("SELECT phone_number_encrypted FROM accounts_phonecontact WHERE id = %s", [contact.pk])
            assert cursor.fetchone()[0] == old_phone
    finally:
        apply_each(backwards=False)

    # 다시 올린 새 칸은 비어 있고(DB 기본값), 백필 명령이 옛 칸에서 채운다.
    assert _raw_verification("ci_sealed", verification.pk) == ""
    call_command("backfill_kit_sealed", stdout=StringIO())
    reloaded = Verification.objects.get(pk=verification.pk)
    assert reloaded.ci_sealed == _CI and reloaded.real_name == _NAME
    assert PhoneContact.objects.get(pk=contact.pk).phone_number_sealed == _PHONE


# --- (3) 파기 ----------------------------------------------------------------------


@pytest.mark.django_db
def test_purge_identity_erases_the_sealed_columns_with_the_old_ones():
    verification = _verified(_user())

    purge_identity(verification, as_of=date(2026, 12, 2), cause="dormancy", transaction_basis=None)

    for column in [
        "real_name_encrypted",
        "birth_date_encrypted",
        "ci_encrypted",
        "di_encrypted",
        "ci_hash",
        *_SEALED_COLUMNS,
    ]:
        assert _raw_verification(column, verification.pk) == "", f"{column} 가 파기 뒤에도 남았다"


@pytest.mark.django_db
def test_downgrade_to_underage_erases_ci_and_di_from_both_generations():
    verification = _verified(_user())

    verification.erase_ci_di()
    verification.save()

    for column in ["ci_encrypted", "ci_sealed", "ci_hash", "di_encrypted", "di_sealed"]:
        assert _raw_verification(column, verification.pk) == ""
    # 실명·생년월일은 그대로다.
    assert _raw_verification("real_name_sealed", verification.pk).startswith("enc1:")


@pytest.mark.django_db
def test_deleting_the_phone_contact_row_takes_the_sealed_copy_with_it():
    contact = PhoneContact(user=_user())
    contact.phone_number = _PHONE
    contact.save()

    PhoneContact.objects.filter(pk=contact.pk).delete()

    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM accounts_phonecontact WHERE phone_number_sealed <> ''")
        assert cursor.fetchone()[0] == 0


# --- (4) 키 묶음이 없는 운영 -----------------------------------------------------------


@pytest.mark.django_db
def test_without_keys_in_production_writes_leave_the_sealed_columns_blank_and_do_not_fail(no_keys_in_production):
    verification = _verified(_user())  # 키가 없어도 저장이 죽지 않는다
    contact = PhoneContact(user=verification.user)
    contact.phone_number = _PHONE
    contact.save()

    for column in _SEALED_COLUMNS:
        assert _raw_verification(column, verification.pk) == ""
    assert _raw("accounts_phonecontact", "phone_number_sealed", contact.pk) == ""
    reloaded = Verification.objects.get(pk=verification.pk)
    assert (reloaded.real_name, reloaded.ci) == (_NAME, _CI)  # 옛 칸이 정본이라 동작이 같다


@pytest.mark.django_db
def test_backfill_is_skipped_without_keys_and_the_command_says_why(no_keys_in_production):
    verification = _verified(_user())

    result = backfill_sealed(Verification, _VERIFICATION_PAIRS)

    assert result.skipped and result.filled == 0
    assert _raw_verification("ci_sealed", verification.pk) == ""
    with pytest.raises(Exception, match="키 묶음이 없다"):
        call_command("backfill_kit_sealed", stdout=StringIO())


# --- (5) 백필 -----------------------------------------------------------------------


def _legacy_only_verification(user, *, name: str = _NAME, ci: str = _CI) -> Verification:
    """새 칸을 모르던 시절의 행 — 옛 칸만 차 있고 새 칸은 빈 문자열이다."""
    return Verification.objects.create(
        user=user,
        status=Verification.Status.VERIFIED,
        real_name_encrypted=encrypt(name),
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
        ci_encrypted=encrypt(ci),
        di_encrypted=encrypt(_DI),
    )


@pytest.mark.django_db
def test_backfill_fills_old_rows_in_batches_and_is_idempotent():
    rows = [_legacy_only_verification(_user(f"b{i}"), ci=f"ci-{i}") for i in range(5)]
    assert all(_raw_verification("ci_sealed", row.pk) == "" for row in rows)

    first = backfill_sealed(Verification, _VERIFICATION_PAIRS, batch_size=2)  # 5행을 2·2·1 로

    assert (first.scanned, first.filled, first.undecryptable) == (5, 5, 0)
    for index, row in enumerate(rows):
        reloaded = Verification.objects.get(pk=row.pk)
        assert reloaded.ci_sealed == f"ci-{index}" == reloaded.ci
        assert reloaded.real_name_sealed == _NAME
        assert reloaded.birth_date_sealed == _BIRTH.isoformat()
        assert reloaded.di_sealed == _DI

    again = backfill_sealed(Verification, _VERIFICATION_PAIRS, batch_size=2)
    assert (again.scanned, again.filled) == (0, 0)


@pytest.mark.django_db
def test_backfill_leaves_blank_old_columns_blank_and_skips_what_it_cannot_decrypt():
    underage = Verification.objects.create(
        user=_user("minor"),
        status=Verification.Status.UNDERAGE,
        real_name_encrypted=encrypt(_NAME),
        birth_date_encrypted=encrypt("2015-01-01"),
    )  # CI·DI 가 없는 행
    broken = Verification.objects.create(
        user=_user("broken"),
        status=Verification.Status.VERIFIED,
        real_name_encrypted="not-a-fernet-token",
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
        ci_encrypted=encrypt(_CI),
    )

    result = backfill_sealed(Verification, _VERIFICATION_PAIRS)

    assert result.undecryptable == 1
    assert _raw_verification("ci_sealed", underage.pk) == "" and _raw_verification("di_sealed", underage.pk) == ""
    assert _raw_verification("real_name_sealed", underage.pk).startswith("enc1:")
    # 풀 수 없는 칸은 건너뛰되 같은 행의 나머지 칸은 채운다.
    assert _raw_verification("real_name_sealed", broken.pk) == ""
    assert _raw_verification("ci_sealed", broken.pk).startswith("enc1:")


@pytest.mark.django_db
def test_backfill_command_fills_phone_contacts_and_verifications_and_reports_counts():
    user = _user("cmd")
    _legacy_only_verification(user)
    PhoneContact.objects.create(user=user, phone_number_encrypted=encrypt(_PHONE))

    out = StringIO()
    call_command("backfill_kit_sealed", stdout=out)

    assert "accounts.PhoneContact: 훑은 행 1 · 채운 행 1" in out.getvalue()
    assert "verification.Verification: 훑은 행 1 · 채운 행 1" in out.getvalue()
    assert PhoneContact.objects.get(user=user).phone_number_sealed == _PHONE


# --- (6) 백필 도중 파기·재판정이 끼어드는 경쟁 -------------------------------------------


def _purging_read(pk: int, *, minor_only: bool = False):
    """옛 칸을 푸는 도중(읽기와 쓰기 사이) 다른 트랜잭션이 파기·재판정을 커밋한 것처럼 흉내 낸다."""
    from core.crypto import decrypt

    def read(value: str) -> str:
        plain = decrypt(value)
        fresh = Verification.objects.get(pk=pk)
        if minor_only:
            fresh.erase_ci_di()
        else:
            fresh.erase_identity_columns()
        fresh.save()
        return plain

    return read


@pytest.mark.django_db
def test_backfill_does_not_resurrect_an_identity_purged_between_read_and_write():
    verification = _legacy_only_verification(_user("race"))
    pairs = [SealedColumn(c.old, c.new, read=_purging_read(verification.pk)) for c in _VERIFICATION_PAIRS]

    result = backfill_sealed(Verification, pairs)

    assert result.filled == 0
    for column in ["real_name_encrypted", "ci_encrypted", *_SEALED_COLUMNS]:
        assert _raw_verification(column, verification.pk) == "", f"{column} 에 파기된 신원이 되살아났다"
    # 다시 돌려도 되살릴 것이 없다.
    assert backfill_sealed(Verification, _VERIFICATION_PAIRS).filled == 0
    assert _raw_verification("ci_sealed", verification.pk) == ""


@pytest.mark.django_db
def test_backfill_does_not_write_ci_di_back_after_an_underage_reassessment_but_fills_the_rest():
    verification = _legacy_only_verification(_user("race-minor"))
    pairs = [SealedColumn(c.old, c.new, read=_purging_read(verification.pk, minor_only=True)) for c in _VERIFICATION_PAIRS]

    backfill_sealed(Verification, pairs)

    assert _raw_verification("ci_sealed", verification.pk) == ""
    assert _raw_verification("di_sealed", verification.pk) == ""
    # 지워지지 않은 칸은 옛 칸과 같은 값으로 채워진다.
    reloaded = Verification.objects.get(pk=verification.pk)
    assert reloaded.real_name_sealed == _NAME and reloaded.birth_date_sealed == _BIRTH.isoformat()


# --- (7) 키를 넣은 뒤 빼면 새 칸이 든 행을 읽지 못한다 --------------------------------------


@pytest.mark.django_db
def test_removing_the_keys_after_sealed_columns_were_written_breaks_reads_until_the_sealed_columns_are_emptied(monkeypatch):
    """`docs/ops/kit.md` 「되돌리기」 — 한 번 넣은 키는 빼지 않는다. 빼면 조회가 실패하고, 새 칸을 비워야 다시 읽힌다."""
    verification = _verified(_user("keyless"))
    assert _raw_verification("ci_sealed", verification.pk).startswith("enc1:")

    monkeypatch.delenv("KIT_ENCRYPTION_KEYS", raising=False)
    monkeypatch.delenv("KIT_BLIND_INDEX_KEY", raising=False)
    with override_settings(
        KIT_PRIVACY_SEALING=False, SANDCORP_KIT={**settings.SANDCORP_KIT, "ALLOW_FAKE": False}
    ):
        with pytest.raises(Exception, match=r"(?i)key|키"):
            Verification.objects.get(pk=verification.pk)

        # 문서의 복구 순서 — 쓰기를 멈춘 상태에서 새 칸을 비우면 옛 칸이 정본이라 다시 읽힌다.
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE verification_verification SET real_name_sealed = '', birth_date_sealed = '', ci_sealed = '', di_sealed = '' WHERE id = %s",
                [verification.pk],
            )
        assert Verification.objects.get(pk=verification.pk).ci == _CI
