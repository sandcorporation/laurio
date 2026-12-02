"""#1554 의 고정 시험을 키트 판정 스위치(`KIT_OPERATOR_AUTH="kit"`)로 되풀이한다 (#1560, spec #1553 T06).

`test_auth_behavior_pinned.py` 의 시험을 **고치지 않고** 그대로 가져와, 켜진 스위치 아래에서 같은 응답이 나오는지 본다
(S5·S11·S12·S13·S14·S14b 포함). 스위치 기본값(`legacy`)에서의 동작은 원본 파일이 그대로 지킨다.
"""

import pytest
from django.test import override_settings

from tests.test_auth_behavior_pinned import *  # noqa: F401,F403 - 시험 함수를 그대로 다시 수집한다
from tests.test_auth_behavior_pinned import _reset_rate_limits, pytestmark  # noqa: F401


@pytest.fixture(autouse=True)
def _kit_operator_auth_mode():
    with override_settings(KIT_OPERATOR_AUTH="kit"):
        yield


def test_pinned_operator_scenarios_pass_in_kit_mode():
    from django.conf import settings

    from core import kit_authz

    assert settings.KIT_OPERATOR_AUTH == "kit" and kit_authz.mode() == "kit"
