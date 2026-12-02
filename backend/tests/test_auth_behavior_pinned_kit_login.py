"""#1554 의 고정 시험을 키트 세션 로그인 스위치(`KIT_OPERATOR_LOGIN="kit"`)로 되풀이한다 (#1561, spec #1553 T07).

원본(`test_auth_behavior_pinned.py`)을 고치지 않고 그대로 가져와 같은 응답이 나오는지 본다. 유일한 예외가 잠금이다 — 원본의
`test_operator_login_has_no_lockout_today`(현행: 잠금 없음)는 스펙이 「다르다」고 적은 자리(S8)라 여기서는 빼고, 새 동작은
`test_kit_operator_login.py` 가 고정한다.
"""

import pytest
from django.test import override_settings

from tests.test_auth_behavior_pinned import *  # noqa: F401,F403 - 시험 함수를 그대로 다시 수집한다
from tests.test_auth_behavior_pinned import _reset_rate_limits, pytestmark  # noqa: F401

test_operator_login_has_no_lockout_today = None  # 키트 잠금(5회/15분)이 새로 생긴다 — test_kit_operator_login.py


@pytest.fixture(autouse=True)
def _kit_operator_login_mode():
    with override_settings(KIT_OPERATOR_LOGIN="kit"):
        yield


def test_pinned_login_scenarios_run_with_the_kit_session_login():
    from django.conf import settings

    assert settings.KIT_OPERATOR_LOGIN == "kit"
