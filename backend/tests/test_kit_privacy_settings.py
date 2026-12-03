"""키트 암호화 키 묶음과 운영 부팅 (스펙 #1553 T12, 배포 B1 이후).

신원은 새 칸(키트 `EncryptedField`)에서만 읽고 쓴다 — 키 묶음(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)이 없으면 읽지도 쓰지도
못한다. 그래서 키 없는 운영은 **부팅이 실패한다**(설정 모듈에서 — gunicorn·celery 는 시스템 검사를 돌리지 않는다). 개발·CI·시험은
개발 키로 늘 켠다. 걷은 읽기 스위치 `CODEMIT_KIT_IDENTITY_READ` 가 환경에 남아 있어도 부팅은 깨지지 않는다.
(키 값은 이 시험 전용의 가짜다.)
"""

from django.conf import settings

from tests import boot_process
from tests.test_deployment_config import _production_env

# 32바이트를 base64url 로 쓴 CI 전용 가짜 값 — 어떤 운영 값과도 무관하다.
_FAKE_ENCRYPTION_KEYS = "ci1:Y2ktb25seS1raXQtZW5jLWtleS0wMDAxeHh4eHh4eHg"
_FAKE_INDEX_KEY = "ci1:Y2ktb25seS1raXQtaWR4LWtleS0wMDAxeHh4eHh4eHg"

_PRINT = (
    "import django; django.setup(); from django.conf import settings; "
    "print(settings.KIT_PRIVACY_SEALING, settings.SILENCED_SYSTEM_CHECKS, settings.SANDCORP_KIT.get('ALLOW_FAKE'))"
)


def _boot(**env: str):
    return boot_process.run(["-c", _PRINT], {**_production_env(), **env})


def test_dev_and_ci_always_seal_with_the_kit_dev_key():
    assert settings.IS_PRODUCTION_DEPLOYMENT is False
    assert settings.KIT_PRIVACY_SEALING is True
    assert settings.SANDCORP_KIT["ALLOW_FAKE"] is True
    assert "kit_core.E173" not in settings.SILENCED_SYSTEM_CHECKS


def test_production_with_both_keys_boots_with_sealing_on_and_silences_nothing():
    result = _boot(KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY=_FAKE_INDEX_KEY)

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True [] False"


def test_production_without_the_key_bundle_does_not_boot_instead_of_running_without_identity():
    """키가 없으면 신원을 읽고 쓸 수 없다 — 조용히 뜨지 않는다. 한 키만 있어도(블라인드 인덱스 키 없이는 봉인하지 못한다) 마찬가지다."""
    for keys, index in [("", ""), (_FAKE_ENCRYPTION_KEYS, ""), ("", _FAKE_INDEX_KEY)]:
        result = _boot(KIT_ENCRYPTION_KEYS=keys, KIT_BLIND_INDEX_KEY=index)

        assert result.returncode != 0, (keys, index)
        assert "KIT_ENCRYPTION_KEYS" in result.stderr and "KIT_BLIND_INDEX_KEY" in result.stderr


# 시험이 보는 것은 키 검사(`models` 태그의 `kit_core.E173`)와 배포 보안 경고(`security`)와 이 저장소의 부팅 검사(`codemit`)다 —
# 태그 없이 `check` 를 부르면 URLconf 적재(라우터 179개의 스키마, CPU 0.5초+)가 따라온다(`test_deployment_config._run_check` 와 같은 이유).
_TAGS = "tags=['models', 'security', 'codemit']"

# 키가 있는 쪽의 `check --deploy` 는 PR 검사의 정적 단계(`scripts/ci/deploy-check.env` 의 가짜 키)가 매번 돈다.


def test_production_with_a_malformed_key_does_not_boot_clean():
    """키가 주입됐는데 틀렸으면 키트의 `kit_core.E173` 으로 점검이 실패한다 — 틀린 키로 조용히 뜨지 않는다."""
    code = (
        "import django; django.setup(); from django.core.management import call_command; "
        f"call_command('check', {_TAGS}, fail_level='ERROR')"
    )
    result = boot_process.run(
        ["-c", code], {**_production_env(), "KIT_ENCRYPTION_KEYS": "ci1:not-a-key", "KIT_BLIND_INDEX_KEY": _FAKE_INDEX_KEY}
    )
    assert result.returncode != 0
    assert "kit_core.E173" in result.stderr + result.stdout


# --- 걷은 읽기 스위치 `CODEMIT_KIT_IDENTITY_READ` ------------------------------------------

_IMPORT_SETTINGS = "import django; django.setup(); from django.conf import settings; print(hasattr(settings, 'KIT_IDENTITY_READ'))"


def test_a_leftover_identity_read_switch_in_the_environment_does_not_break_boot_and_is_not_read():
    """값이 무엇이든 읽지 않는다 — 걷기 전에 부팅을 거부하던 잘못된 값(`both`)으로 한 번만 띄운다(부팅마다 CPU 가 든다)."""
    result = boot_process.run(
        ["-c", _IMPORT_SETTINGS],
        {
            **_production_env(),
            "KIT_ENCRYPTION_KEYS": _FAKE_ENCRYPTION_KEYS,
            "KIT_BLIND_INDEX_KEY": _FAKE_INDEX_KEY,
            "CODEMIT_KIT_IDENTITY_READ": "both",
        },
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


# --- 지급·보관 신원 읽기 스위치 `CODEMIT_KIT_PAYOUT_IDENTITY_READ` (T12c 2단계, #1619) --------

_PRINT_PAYOUT_READ = "import django; django.setup(); from django.conf import settings; print(settings.KIT_PAYOUT_IDENTITY_READ)"


def _payout_read_boot(**env: str):
    return boot_process.run(["-c", _PRINT_PAYOUT_READ], {**_production_env(), **env})


def test_production_boots_on_kit_with_both_keys():
    result = _payout_read_boot(
        KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY=_FAKE_INDEX_KEY, CODEMIT_KIT_PAYOUT_IDENTITY_READ="kit"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "kit"


def test_production_on_kit_without_keys_does_not_boot_and_names_the_switch():
    """키 없이 `kit` 이면 조용히 `legacy` 로 내려가지 않는다 — 설정 모듈에서 막는다(gunicorn·celery 는 시스템 검사를 돌리지 않는다)."""
    result = _payout_read_boot(KIT_ENCRYPTION_KEYS="", KIT_BLIND_INDEX_KEY="", CODEMIT_KIT_PAYOUT_IDENTITY_READ="kit")
    assert result.returncode != 0
    assert "CODEMIT_KIT_PAYOUT_IDENTITY_READ=kit" in result.stderr


def test_an_unknown_payout_identity_read_value_does_not_boot():
    result = _payout_read_boot(
        KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY=_FAKE_INDEX_KEY, CODEMIT_KIT_PAYOUT_IDENTITY_READ="both"
    )
    assert result.returncode != 0
    assert "CODEMIT_KIT_PAYOUT_IDENTITY_READ" in result.stderr
