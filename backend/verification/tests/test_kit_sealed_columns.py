"""키트 암호화 칸 — 봉인·파기·백필 마이그레이션·키 분실 (스펙 #1553 T12, 배포 B2a 이후).

키트 칸(`*_sealed`, `EncryptedField`)이 정본이고 옛 Fernet 칸(`*_encrypted`)은 모델에서 지워졌다(DB 칸도 B2b 가 DROP 했다). 이 시험은
(1) 키트 칸이 봉인돼 채워지는가, (2) 칸을 더한 마이그레이션이 옛 칸 값을 건드리지 않고 되돌려지는가, (3) 신원을 지우면 칸이 지워지는가,
(4)·(5)·(6) 옛 마이그레이션이 부르는 백필(`core.kit_privacy.backfill_sealed`)이 키 없이 건너뛰고·일괄·멱등이고·파기를 되살리지 않는가,
(7) 키를 잃으면 읽지 못하는가를 지킨다. 백필은 옛 칸이 모델에 없으므로 **마이그레이션 시점의 모델**(`verification 0003`·`accounts 0007`)로 돈다.
읽기·쓰기가 키트 칸뿐이라는 것과 파기는 `test_kit_identity_sealed_only.py` 가 지킨다.
"""

from datetime import date

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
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
_PHONE_PAIRS = [SealedColumn("phone_number_encrypted", "phone_number_sealed")]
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


_OLD_COLUMNS = [
    ("verification_verification", "real_name_encrypted"),
    ("verification_verification", "birth_date_encrypted"),
    ("verification_verification", "ci_encrypted"),
    ("verification_verification", "di_encrypted"),
    ("accounts_phonecontact", "phone_number_encrypted"),
]


@pytest.fixture(scope="module")
def _legacy_state():
    loader = MigrationLoader(None)
    return loader.project_state([("verification", "0003_backfill_kit_sealed"), ("accounts", "0007_backfill_kit_sealed")]).apps


@pytest.fixture
def legacy_apps(_legacy_state, db):
    """옛 칸이 아직 있던 시점의 모델 상태 — 백필 마이그레이션(`verification 0003`·`accounts 0007`)이 보던 그대로다.

    B2b 가 DB 에서 칸을 지웠으므로 시험 안에서만 칸을 되살린다(B2a 뒤 모양: NOT NULL·기본값 '')."""
    with connection.cursor() as cursor:
        for table, column in _OLD_COLUMNS:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} varchar(500) NOT NULL DEFAULT ''")
    yield _legacy_state
    if not connection.in_atomic_block:  # transaction=True 시험은 되감기가 없어 직접 지운다(일반 시험은 롤백이 DDL 도 되감는다)
        with connection.cursor() as cursor:
            for table, column in _OLD_COLUMNS:
                cursor.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")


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
def test_verification_seals_the_values_into_the_sealed_columns():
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
    # 읽기는 새 칸이다.
    assert (reloaded.real_name, reloaded.birth_date.isoformat(), reloaded.ci, reloaded.di) == (
        reloaded.real_name_sealed,
        reloaded.birth_date_sealed,
        reloaded.ci_sealed,
        reloaded.di_sealed,
    )


@pytest.mark.django_db
def test_phone_contact_seals_the_normalized_value_into_the_sealed_column():
    contact = PhoneContact(user=_user())
    contact.phone_number = "010-1234-5678"  # 정규화를 거친 값이 들어간다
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


# --- (2) 마이그레이션 되돌림 -----------------------------------------------------------------


_SCHEMA_STEPS = [
    (("verification", "0002_kit_sealed_columns"), ("verification", "0001_initial")),
    (("accounts", "0006_kit_sealed_columns"), ("accounts", "0005_kit_operator_roles")),
]


def _legacy_only_verification(apps, user, *, name: str = _NAME, ci: str = _CI):
    """새 칸을 모르던 시절의 행 — 옛 칸만 차 있고 새 칸은 빈 문자열이다(마이그레이션 시점의 모델로 만든다)."""
    return apps.get_model("verification", "Verification").objects.create(
        user_id=user.pk,
        status="verified",
        real_name_encrypted=encrypt(name),
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
        ci_encrypted=encrypt(ci),
        di_encrypted=encrypt(_DI),
    )


@pytest.mark.django_db(transaction=True)
def test_the_sealed_column_migrations_roll_back_and_forward_without_touching_the_old_columns(legacy_apps):
    """새 칸을 더한 두 마이그레이션(verification 0002·accounts 0006)을 되돌렸다 다시 적용해도 옛 칸 값은 그대로다.

    실행 기록은 건드리지 않고 마이그레이션 하나씩 직접 적용·되돌린다(`classroom` 의 같은 꼴 시험과 같은 까닭). 백필 마이그레이션은
    되돌림이 noop 이라 따로 되돌리지 않는다. 옛 칸은 B2a 뒤로 모델에 없어 마이그레이션 시점의 모델로 만들고 SQL 로 읽는다."""
    user = _user()
    verification = _legacy_only_verification(legacy_apps, user)
    contact = legacy_apps.get_model("accounts", "PhoneContact").objects.create(
        user_id=user.pk, phone_number_encrypted=encrypt(_PHONE)
    )
    old_ci, old_phone = verification.ci_encrypted, contact.phone_number_encrypted
    assert old_ci and old_phone

    loader = MigrationExecutor(connection).loader
    steps = [(loader.graph.nodes[node], loader.project_state(before, at_end=True)) for node, before in _SCHEMA_STEPS]
    sealed_columns = (
        "SELECT count(*) FROM information_schema.columns WHERE column_name IN ('ci_sealed', 'phone_number_sealed')"
        " AND table_name IN ('verification_verification', 'accounts_phonecontact')"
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

    # 다시 올린 새 칸은 비어 있고(DB 기본값), 백필이 옛 칸에서 채운다.
    assert _raw_verification("ci_sealed", verification.pk) == ""
    backfill_sealed(legacy_apps.get_model("verification", "Verification"), _VERIFICATION_PAIRS)
    backfill_sealed(legacy_apps.get_model("accounts", "PhoneContact"), _PHONE_PAIRS)
    reloaded = Verification.objects.get(pk=verification.pk)
    assert reloaded.ci_sealed == _CI and reloaded.real_name == _NAME
    assert PhoneContact.objects.get(pk=contact.pk).phone_number_sealed == _PHONE


@pytest.mark.django_db
def test_a_row_inserted_after_the_drop_migrations_has_no_old_columns():
    """B2b(verification 0005·accounts 0009) 뒤 새 코드의 INSERT 는 옛 칸 없이 들어가고 DB 에도 그 칸이 없다."""
    user = _user()
    _verified(user)
    PhoneContact.objects.create(user=user, phone_number=_PHONE)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE (table_name, column_name) IN ((%s, %s), (%s, %s), (%s, %s), (%s, %s), (%s, %s))",
            [value for pair in _OLD_COLUMNS for value in pair],
        )
        assert cursor.fetchone()[0] == 0


# --- (3) 파기 ----------------------------------------------------------------------


@pytest.mark.django_db
def test_purge_identity_erases_the_sealed_columns():
    verification = _verified(_user())

    purge_identity(verification, as_of=date(2026, 12, 2), cause="dormancy", transaction_basis=None)

    for column in ["ci_hash", *_SEALED_COLUMNS]:
        assert _raw_verification(column, verification.pk) == "", f"{column} 가 파기 뒤에도 남았다"


@pytest.mark.django_db
def test_downgrade_to_underage_erases_ci_and_di():
    verification = _verified(_user())

    verification.erase_ci_di()
    verification.save()

    for column in ["ci_sealed", "ci_hash", "di_sealed"]:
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


# --- (4) 키 묶음이 없는 환경(운영은 부팅이 거부한다 — `tests/test_kit_privacy_settings.py`) -----------------------------------------------------------


@pytest.mark.django_db
def test_backfill_is_skipped_without_keys(no_keys_in_production, legacy_apps):
    verification = _legacy_only_verification(legacy_apps, _user())  # 빈 새 칸은 봉인하지 않아 키 없이도 저장된다

    result = backfill_sealed(legacy_apps.get_model("verification", "Verification"), _VERIFICATION_PAIRS)

    assert result.skipped and result.filled == 0
    assert _raw_verification("ci_sealed", verification.pk) == ""


# --- (5) 백필 -----------------------------------------------------------------------


@pytest.mark.django_db
def test_backfill_fills_old_rows_in_batches_and_is_idempotent(legacy_apps):
    old_verification = legacy_apps.get_model("verification", "Verification")
    rows = [_legacy_only_verification(legacy_apps, _user(f"b{i}"), ci=f"ci-{i}") for i in range(5)]
    assert all(_raw_verification("ci_sealed", row.pk) == "" for row in rows)

    first = backfill_sealed(old_verification, _VERIFICATION_PAIRS, batch_size=2)  # 5행을 2·2·1 로

    assert (first.scanned, first.filled, first.undecryptable) == (5, 5, 0)
    for index, row in enumerate(rows):
        reloaded = Verification.objects.get(pk=row.pk)
        assert reloaded.ci_sealed == f"ci-{index}" == reloaded.ci
        assert reloaded.real_name_sealed == _NAME
        assert reloaded.birth_date_sealed == _BIRTH.isoformat()
        assert reloaded.di_sealed == _DI

    again = backfill_sealed(old_verification, _VERIFICATION_PAIRS, batch_size=2)
    assert (again.scanned, again.filled) == (0, 0)


@pytest.mark.django_db
def test_backfill_leaves_blank_old_columns_blank_and_skips_what_it_cannot_decrypt(legacy_apps):
    old_verification = legacy_apps.get_model("verification", "Verification")
    underage = old_verification.objects.create(
        user_id=_user("minor").pk,
        status="underage",
        real_name_encrypted=encrypt(_NAME),
        birth_date_encrypted=encrypt("2015-01-01"),
    )  # CI·DI 가 없는 행
    broken = old_verification.objects.create(
        user_id=_user("broken").pk,
        status="verified",
        real_name_encrypted="not-a-fernet-token",
        birth_date_encrypted=encrypt(_BIRTH.isoformat()),
        ci_encrypted=encrypt(_CI),
    )

    result = backfill_sealed(old_verification, _VERIFICATION_PAIRS)

    assert result.undecryptable == 1
    assert _raw_verification("ci_sealed", underage.pk) == "" and _raw_verification("di_sealed", underage.pk) == ""
    assert _raw_verification("real_name_sealed", underage.pk).startswith("enc1:")
    # 풀 수 없는 칸은 건너뛰되 같은 행의 나머지 칸은 채운다.
    assert _raw_verification("real_name_sealed", broken.pk) == ""
    assert _raw_verification("ci_sealed", broken.pk).startswith("enc1:")


@pytest.mark.django_db
def test_backfill_fills_phone_contacts(legacy_apps):
    user = _user("cmd")
    legacy_apps.get_model("accounts", "PhoneContact").objects.create(user_id=user.pk, phone_number_encrypted=encrypt(_PHONE))

    result = backfill_sealed(legacy_apps.get_model("accounts", "PhoneContact"), _PHONE_PAIRS)

    assert (result.scanned, result.filled) == (1, 1)
    assert PhoneContact.objects.get(user=user).phone_number_sealed == _PHONE


# --- (6) 백필 도중 파기·재판정이 끼어드는 경쟁 -------------------------------------------


def _purging_read(apps, pk: int, *, minor_only: bool = False):
    """옛 칸을 푸는 도중(읽기와 쓰기 사이) 다른 트랜잭션이 파기·재판정을 커밋한 것처럼 흉내 낸다 — 옛 칸·새 칸을 함께 비운다."""
    from core.crypto import decrypt

    def read(value: str) -> str:
        plain = decrypt(value)
        cleared = {"ci_encrypted": "", "ci_sealed": "", "ci_hash": "", "di_encrypted": "", "di_sealed": ""}
        if not minor_only:
            cleared |= {
                "real_name_encrypted": "",
                "real_name_sealed": "",
                "birth_date_encrypted": "",
                "birth_date_sealed": "",
            }
        apps.get_model("verification", "Verification").objects.filter(pk=pk).update(**cleared)
        return plain

    return read


@pytest.mark.django_db
def test_backfill_does_not_resurrect_an_identity_purged_between_read_and_write(legacy_apps):
    old_verification = legacy_apps.get_model("verification", "Verification")
    verification = _legacy_only_verification(legacy_apps, _user("race"))
    pairs = [SealedColumn(c.old, c.new, read=_purging_read(legacy_apps, verification.pk)) for c in _VERIFICATION_PAIRS]

    result = backfill_sealed(old_verification, pairs)

    assert result.filled == 0
    for column in ["real_name_encrypted", "ci_encrypted", *_SEALED_COLUMNS]:
        assert _raw_verification(column, verification.pk) == "", f"{column} 에 파기된 신원이 되살아났다"
    # 다시 돌려도 되살릴 것이 없다.
    assert backfill_sealed(old_verification, _VERIFICATION_PAIRS).filled == 0
    assert _raw_verification("ci_sealed", verification.pk) == ""


@pytest.mark.django_db
def test_backfill_does_not_write_ci_di_back_after_an_underage_reassessment_but_fills_the_rest(legacy_apps):
    verification = _legacy_only_verification(legacy_apps, _user("race-minor"))
    pairs = [
        SealedColumn(c.old, c.new, read=_purging_read(legacy_apps, verification.pk, minor_only=True))
        for c in _VERIFICATION_PAIRS
    ]

    backfill_sealed(legacy_apps.get_model("verification", "Verification"), pairs)

    assert _raw_verification("ci_sealed", verification.pk) == ""
    assert _raw_verification("di_sealed", verification.pk) == ""
    # 지워지지 않은 칸은 옛 칸과 같은 값으로 채워진다.
    reloaded = Verification.objects.get(pk=verification.pk)
    assert reloaded.real_name_sealed == _NAME and reloaded.birth_date_sealed == _BIRTH.isoformat()


# --- (7) 키를 잃으면 새 칸이 든 행을 읽지 못한다 -------------------------------------------------


@pytest.mark.django_db
def test_removing_the_keys_breaks_reads_of_rows_with_sealed_columns_so_the_keys_are_never_removed(monkeypatch):
    """`docs/ops/kit.md` — B1 부터 키트 칸이 정본이라 키를 잃으면 신원을 읽을 수 없다. 칸을 비워 복구할 옛 칸도 없다."""
    verification = _verified(_user("keyless"))
    assert _raw_verification("ci_sealed", verification.pk).startswith("enc1:")

    monkeypatch.delenv("KIT_ENCRYPTION_KEYS", raising=False)
    monkeypatch.delenv("KIT_BLIND_INDEX_KEY", raising=False)
    with override_settings(
        KIT_PRIVACY_SEALING=False, SANDCORP_KIT={**settings.SANDCORP_KIT, "ALLOW_FAKE": False}
    ):
        with pytest.raises(Exception, match=r"(?i)key|키"):
            Verification.objects.get(pk=verification.pk)
