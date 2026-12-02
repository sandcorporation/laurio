"""공용 키트 설치 뼈대 (#1555, spec #1553 T01) — 설치만 했고 동작은 바뀌지 않았다.

키트(`sandcorp_kit`)는 저장소의 `vendor/` 에 고정한 휠이다. 여기서 보는 것: ① `kit_core` 가 설치돼 시스템 검사가 깨끗하다,
② 메일은 키트 가드를 거치되 안쪽은 지금과 같은 SMTP 다(`kit_core.E141`), ③ `vendor/` 의 파일이 `SHA256SUMS` 와 같다.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.test import override_settings

REPO = Path(__file__).resolve().parents[2]
VENDOR = REPO / "vendor"


def test_kit_core_installed_and_system_check_clean(capsys):
    from django.apps import apps
    from django.core import checks

    from sandcorp_kit.core.checks import mail_guard_problems

    assert apps.is_installed("sandcorp_kit.core")
    assert apps.get_app_config("kit_core")
    messages = checks.run_checks()
    assert [m.id for m in messages if m.id and m.id.startswith("kit_core.")] == []
    assert not any(m.id == "kit_core.E141" for m in messages)
    assert mail_guard_problems() == []
    call_command("check")  # 같은 검사를 명령으로도 — 오류가 있으면 SystemCheckError


def test_mail_backend_is_guarded_with_smtp_inside():
    """시험 환경은 가드 + locmem 이고(fixture), 배포 값은 가드 + SMTP 다 — 앱이 보내는 길은 바뀌지 않았다."""

    from config import settings as deployed
    from sandcorp_kit.core.checks import mail_guard_problems
    from sandcorp_kit.core.mail import GUARDED_BACKEND, GuardedBackend

    assert settings.EMAIL_BACKEND == GUARDED_BACKEND
    # fixture(`conftest._guarded_locmem_mail`)를 걷어낸, `config.settings` 에 적힌 그대로의 값.
    with override_settings(EMAIL_BACKEND=deployed.EMAIL_BACKEND, SANDCORP_KIT=deployed.SANDCORP_KIT):
        assert mail_guard_problems() == []
        assert deployed.EMAIL_BACKEND == GUARDED_BACKEND
        inner = GuardedBackend().inner
        assert type(inner).__module__ == "django.core.mail.backends.smtp"


def test_unwrapped_email_backend_fails_e141():
    from sandcorp_kit.core.checks import mail_guard_problems

    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        assert [m.id for m in mail_guard_problems()] == ["kit_core.E141"]


def test_kit_vendor_checksums_match():
    """`sha256sum -c` 와 같은 검사 — 빠짐·목록에 없는 파일·해시 다름이 없다. pyproject 가 가리키는 휠도 목록에 있다."""

    listed: dict[str, str] = {}
    for line in (VENDOR / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        listed[name] = digest
    actual = {
        p.relative_to(VENDOR).as_posix(): p
        for p in VENDOR.rglob("*")
        if p.is_file() and p != VENDOR / "SHA256SUMS"
    }
    assert sorted(listed) == sorted(actual), "SHA256SUMS 와 vendor/ 의 파일 목록이 다르다"
    for name, digest in listed.items():
        assert hashlib.sha256(actual[name].read_bytes()).hexdigest() == digest, name

    pyproject = tomllib.loads((REPO / "backend" / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = pyproject["tool"]["uv"]["sources"]["sandcorp-kit"]["path"]
    assert re.fullmatch(r"\.\./vendor/python/sandcorp_kit-[\d.]+-py3-none-any\.whl", wheel), wheel
    assert wheel.removeprefix("../vendor/") in listed


@pytest.mark.parametrize("dockerfile", ["backend", "ci"])
def test_images_copy_the_pinned_kit_wheel(dockerfile):
    """pyproject 의 휠 경로가 두 이미지의 `uv sync --locked` 앞에서 같은 자리로 복사된다."""

    pyproject = tomllib.loads((REPO / "backend" / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = Path(pyproject["tool"]["uv"]["sources"]["sandcorp-kit"]["path"]).name
    text = (REPO / "docker" / f"{dockerfile}.Dockerfile").read_text(encoding="utf-8")
    copy = f"COPY vendor/python/{wheel} "
    assert copy in text
    assert text.index(copy) < text.index("uv sync --locked")
