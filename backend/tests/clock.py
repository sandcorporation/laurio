"""시험 시계(#1550) — 시험이 「지금」을 얻는 단 하나의 자리.

앱이 지금 시각을 얻는 주입점은 둘이다. `core.clock.Clock.now()`(ADR-0003 — `ClockOverride` 행이 없으면
`django.utils.timezone.now()` 로 떨어진다)와, 그것을 직접 부르는 앱 코드·`auto_now` 필드·세션 만료가 보는
`django.utils.timezone.now()` 다. 둘 다 끝에서는 `django.utils.timezone.now` 하나를 본다 — 이 모듈의
`now()`·`today()` 는 그 하나를 읽고, fixture `clock`(`backend/conftest.py`)은 그 하나를 멈춘다. 그래서
`clock.set(T0)` 뒤에는 시험의 `now()`, 앱의 `Clock.now()`·`timezone.now()`, `auto_now` 가 모두 T0 를 본다.

    from tests import clock          # 고정하지 않는 시험: clock.now() 는 실제 시각
    def test_x(clock):               # 고정하는 시험: fixture 가 같은 이름을 가린다
        clock.set(T0)
        clock.advance(days=6)

`ClockOverride` 행을 직접 채우면 `Clock.now()` 만 움직이고 `timezone.now()` 를 부르는 앱 코드는 실제 시각에
남는다 — 날짜 폭탄은 그 틈에서 났다(#1549). 시험 코드는 `datetime.now`·`timezone.now`·`date.today`·
`time.time` 을 직접 부르지 않는다 — `scripts/check_test_clock.py` 가 PR 검사에서 막는다.

`time.time()`·`datetime.now()` 를 직접 쓰는 라이브러리(JWT `exp` 검증, TLS 인증서 유효기간, 운영 지표
기록기의 벽시계 분)는 이 시계가 멈추지 못한다 — 그런 시험은 실제 시각에서 크게 벗어나게 옮기지 않는다.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.utils import timezone


def now() -> datetime:
    """앱이 보는 지금 — fixture `clock` 이 멈춰 두었으면 그 시각."""

    return timezone.now()  # noqa: TID251 - 시험 시계가 앱의 주입점을 읽는 단 하나의 자리다


def today() -> date:
    """앱이 보는 오늘(설정 시간대, `timezone.localdate`)."""

    return timezone.localdate(now())


class FrozenClock:
    """fixture `clock` 이 돌려주는 멈춘 시계 — `django.utils.timezone.now` 가 이것의 `now` 다."""

    def __init__(self, at: datetime) -> None:
        self._at = self._aware(at)

    @staticmethod
    def _aware(at: datetime) -> datetime:
        if timezone.is_naive(at):
            raise ValueError("시험 시계에는 시간대가 있는 시각만 넣는다")
        return at

    def now(self) -> datetime:
        return self._at

    def today(self) -> date:
        return timezone.localdate(self._at)

    def set(self, at: datetime) -> None:
        self._at = self._aware(at)

    def advance(self, delta: timedelta | None = None, **kwargs: float) -> None:
        self._at += delta if delta is not None else timedelta(**kwargs)
