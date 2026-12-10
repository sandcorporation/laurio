"""공개 여부 스캔의 GitHub 일시 실패는 경고, 오래 계속되면 오류(#1662). DB 없이 행 처리 함수만 본다."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core.cache import caches

from repositories import services
from repositories.adapters import GitHubAdapterError, GitHubRepositoryNotFoundError

ASSET = SimpleNamespace(id=987001, value="https://github.com/o/r", is_public_etag="")


class _Failing:
    def __init__(self, exc):
        self.exc = exc

    def check_visibility(self, url, *, etag=None):
        raise self.exc


@pytest.fixture(autouse=True)
def _clean():
    caches["rate_limits"].clear()
    yield
    caches["rate_limits"].clear()


def _run(exc, *, at=1_000_000.0):
    with patch.object(services, "get_github_adapter", return_value=_Failing(exc)), patch.object(
        services.time, "time", return_value=at
    ):
        return services._check_repository_visibility(ASSET, None, {})


def test_일시_실패는_경고로_남고_행은_다음_스캔에_맡긴다(caplog):
    with caplog.at_level(logging.WARNING, logger="repositories.services"):
        row = _run(GitHubAdapterError("status=503"))
    assert row["transient_failure"] is True
    assert [r.levelno for r in caplog.records] == [logging.WARNING]


def test_한도를_넘겨_계속되면_예외를_올려_실행기가_오류로_남긴다():
    _run(GitHubAdapterError("status=503"), at=1_000_000.0)
    with pytest.raises(GitHubAdapterError):
        _run(GitHubAdapterError("status=503"), at=1_000_000.0 + services._TRANSIENT_ESCALATE_AFTER_SECONDS)


def test_확정_실패_404는_그대로_올라간다():
    with pytest.raises(GitHubRepositoryNotFoundError):
        _run(GitHubRepositoryNotFoundError("404"))
