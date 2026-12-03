"""주입 가능한 시각 제공자 (ADR-0003).

앱 코드는 `datetime.now()` / `datetime.utcnow()` / `django.utils.timezone.now()` 를
직접 부르지 않고, "현재 시각이 필요하다"는 모든 지점에서 이 모듈의 `Clock.now()` 를
거친다. 프로덕션에서는 실제 시각과 동일하게 동작하고, 테스트는 `ClockOverride` 행을
채워 시각을 고정하거나 임의로 전진시킬 수 있다.

테스트에서의 사용 예:

    from core.models import ClockOverride

    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": frozen_time})
    # ... Clock.now() 를 쓰는 코드는 이제 frozen_time 을 "지금"으로 본다 ...
    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": frozen_time + delta})
    # ... 시각을 임의로 전진시켰다 ...
"""

from contextlib import contextmanager
from contextvars import ContextVar

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.utils import timezone

from .models import ClockOverride

# 요청 범위 캐시(#1575) — `ClockOverride` 행(pk=1)을 **요청 하나 동안** 한 번만 읽는다. 값은 행이 정한
# `overridden_at`(없으면 None) 하나이고, 시각을 정하는 자리는 그대로다: 행이 비었거나 값이 없으면 부를 때마다
# `timezone.now()` 를 새로 읽고, 행에 값이 있으면 그 값이다. 바뀌는 것은 「요청 한가운데서 행이 바뀌면 그
# 요청은 처음 본 값을 본다」뿐이다 — 운영에서 행은 채워질 일이 없고, 시험은 요청 사이에서만 행을 만진다.
# 요청 밖(시험 본문·스캔·celery)은 범위가 없어 예전처럼 부를 때마다 읽는다. 모델 저장·삭제는 범위를 비운다
# (`core.apps.CoreConfig.ready` 가 신호를 건다 — queryset `.update()` 는 신호가 없다).
_UNSET = object()
_request_override: ContextVar[list | None] = ContextVar("clock_request_override", default=None)


@contextmanager
def request_scope():
    """이 안에서 `Clock.now()` 가 `ClockOverride` 행을 한 번만 읽게 한다 — 요청 미들웨어가 건다."""

    token = _request_override.set([_UNSET])
    try:
        yield
    finally:
        _request_override.reset(token)


def invalidate_request_scope(**_kwargs) -> None:
    """`ClockOverride` 저장·삭제 신호 — 열려 있는 요청 범위가 있으면 다시 읽게 비운다."""

    cell = _request_override.get()
    if cell is not None:
        cell[0] = _UNSET


class ClockRequestScopeMiddleware:
    """요청마다 `request_scope()` 를 건다(비동기 체인은 그대로 넘긴다 — 이 앱은 동기 뷰다)."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        self.get_response = get_response
        self._async = iscoroutinefunction(get_response)
        if self._async:
            markcoroutinefunction(self)

    def __call__(self, request):
        if self._async:
            return self.get_response(request)
        with request_scope():
            return self.get_response(request)


def _read_override():
    return ClockOverride.objects.filter(pk=1).values_list("overridden_at", flat=True).first()


class Clock:
    @staticmethod
    def now():
        cell = _request_override.get()
        if cell is None:
            overridden_at = _read_override()
        else:
            if cell[0] is _UNSET:
                cell[0] = _read_override()
            overridden_at = cell[0]
        return overridden_at or timezone.now()
