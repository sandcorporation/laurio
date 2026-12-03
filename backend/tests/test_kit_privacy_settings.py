"""키트 암호화 키 묶음과 운영 부팅 (스펙 #1553 T12, 1단계).

운영에서 키 묶음(`KIT_ENCRYPTION_KEYS`·`KIT_BLIND_INDEX_KEY`)이 없어도 부팅은 죽지 않는다 — 새 칸을 비워 두고 키트의 시스템 검사
`kit_core.E173` 만 가린다. 키가 있으면 가리지 않아 키가 틀렸을 때 부팅이 막힌다. 개발·CI·시험은 개발 키로 늘 켠다.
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


def _boot(**env: str) -> str:
    result = boot_process.run(["-c", _PRINT], {**_production_env(), **env})
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_dev_and_ci_always_seal_with_the_kit_dev_key():
    assert settings.IS_PRODUCTION_DEPLOYMENT is False
    assert settings.KIT_PRIVACY_SEALING is True
    assert settings.SANDCORP_KIT["ALLOW_FAKE"] is True
    assert "kit_core.E173" not in settings.SILENCED_SYSTEM_CHECKS


def test_production_without_keys_boots_with_sealing_off_and_only_e173_silenced():
    assert _boot(KIT_ENCRYPTION_KEYS="", KIT_BLIND_INDEX_KEY="") == "False ['kit_core.E173'] False"


def test_production_with_only_one_of_the_two_keys_still_counts_as_no_keys():
    """블라인드 인덱스 키 없이는 키트가 봉인하지 못한다(`crypto.keys`) — 반쪽 설정을 켜진 것으로 보지 않는다."""
    assert _boot(KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY="") == "False ['kit_core.E173'] False"


def test_production_with_both_keys_turns_sealing_on_and_silences_nothing():
    assert (
        _boot(KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY=_FAKE_INDEX_KEY)
        == "True [] False"
    )


# 시험이 보는 것은 키 검사(`models` 태그의 `kit_core.E173`)와 배포 보안 경고(`security`)와 이 저장소의 부팅 검사(`codemit`)다 —
# 태그 없이 `check` 를 부르면 URLconf 적재(라우터 179개의 스키마, CPU 0.5초+)가 따라온다(`test_deployment_config._run_check` 와 같은 이유).
_TAGS = "tags=['models', 'security', 'codemit']"

_DEPLOY_CHECK = (
    "import django; django.setup(); from django.core.management import call_command; "
    f"call_command('check', {_TAGS}, deploy=True, fail_level='WARNING')"
)


def test_production_check_deploy_is_clean_without_the_keys():
    result = boot_process.run(["-c", _DEPLOY_CHECK], _production_env())
    assert result.returncode == 0, result.stderr


# 키가 있는 쪽의 `check --deploy` 는 PR 검사의 정적 단계(`scripts/ci/deploy-check.env` 의 가짜 키)가 매번 돈다.


def test_production_with_a_malformed_key_does_not_boot_clean():
    """키가 주입됐는데 틀렸으면 E173 이 가려지지 않아 점검이 실패한다 — 틀린 키로 조용히 뜨지 않는다."""
    code = (
        "import django; django.setup(); from django.core.management import call_command; "
        f"call_command('check', {_TAGS}, fail_level='ERROR')"
    )
    result = boot_process.run(
        ["-c", code], {**_production_env(), "KIT_ENCRYPTION_KEYS": "ci1:not-a-key", "KIT_BLIND_INDEX_KEY": _FAKE_INDEX_KEY}
    )
    assert result.returncode != 0
    assert "kit_core.E173" in result.stderr + result.stdout


# --- 읽기 전환 스위치 `CODEMIT_KIT_IDENTITY_READ` (2단계, #1569) --------------------------

_IMPORT_SETTINGS = (
    "import django; django.setup(); from django.conf import settings; print(settings.KIT_IDENTITY_READ)"
)


def _identity_read_boot(**env: str):
    return boot_process.run(["-c", _IMPORT_SETTINGS], {**_production_env(), **env})


def test_production_boots_on_legacy_without_keys():
    result = _identity_read_boot(KIT_ENCRYPTION_KEYS="", KIT_BLIND_INDEX_KEY="", CODEMIT_KIT_IDENTITY_READ="legacy")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "legacy"


def test_production_boots_on_kit_with_both_keys():
    result = _identity_read_boot(
        KIT_ENCRYPTION_KEYS=_FAKE_ENCRYPTION_KEYS, KIT_BLIND_INDEX_KEY=_FAKE_INDEX_KEY, CODEMIT_KIT_IDENTITY_READ="kit"
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "kit"


def test_production_on_kit_without_keys_does_not_boot_instead_of_falling_back_to_legacy():
    """설정 모듈에서 막는다 — gunicorn·celery 는 시스템 검사를 돌리지 않는다."""
    for keys, index in [("", ""), (_FAKE_ENCRYPTION_KEYS, "")]:
        result = _identity_read_boot(
            KIT_ENCRYPTION_KEYS=keys, KIT_BLIND_INDEX_KEY=index, CODEMIT_KIT_IDENTITY_READ="kit"
        )
        assert result.returncode != 0
        assert "CODEMIT_KIT_IDENTITY_READ=kit" in result.stderr


def test_an_unknown_identity_read_value_does_not_boot():
    result = _identity_read_boot(CODEMIT_KIT_IDENTITY_READ="both")
    assert result.returncode != 0
    assert "CODEMIT_KIT_IDENTITY_READ" in result.stderr
