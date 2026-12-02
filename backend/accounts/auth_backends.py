"""운영자 로그인의 인증 백엔드 (#1561, spec #1553 T07).

**「운영자만 로그인」을 인증 단계에서 건다.** `OperatorOnlyBackend.authenticate` 는 비밀번호가 맞아도 `is_staff` 가 아니면
`PermissionDenied` 를 올린다 — Django `authenticate()` 는 이것을 받으면 뒤 백엔드를 시도하지 않고 `None` 을 돌려준다. 그래서 키트
`login_password` 가 비운영자의 올바른 비밀번호도 **실패 경로**(잠금 +1·`auth.login.failed`)로 태우고, 「성공시킨 뒤 로그아웃」 같은
성공 쪽 부작용이 없다.

**실패 한 건에 비밀번호 해시는 한 번이다.** 아이디·비밀번호가 왔는데 인증이 틀리면(틀린 비밀번호·없는 아이디·비활성) 같은 `PermissionDenied` 로 뒤
백엔드를 건너뛴다 — 안 그러면 둘째 `ModelBackend` 가 같은 계산을 되풀이한다.

`AUTHENTICATION_BACKENDS` 의 둘째 `ModelBackend` 는 **세션 복원용**이다 — 키트 `complete_login` 도, 앱의 `legacy` 로그인도 세션에
`ModelBackend` 경로를 박으므로(어느 모드에서든), 이 백엔드를 설정에서 걷어내는(revert) 판에서도 이미 만들어진 세션이 산다.

스위치 `KIT_OPERATOR_LOGIN` 이 `legacy`(기본)이면 이 백엔드는 `ModelBackend` 와 똑같이 행동한다 — 비운영자도 인증은 통과하고 앱의
로그인 뷰가 그 뒤에 거절한다(현행 동작·감사 사유 `not_operator` 그대로).
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied

MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


class OperatorOnlyBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            if username is not None and password is not None:
                # 이 백엔드가 아이디·비밀번호를 한 번 겨뤄 틀렸다 — 뒤 `ModelBackend` 가 같은 해시 계산을 되풀이하지 않게 여기서 끊는다
                # (`PermissionDenied` → `authenticate()` 가 None). 인증 없이 부르는 로그인 실패의 비용이 두 배가 되는 것을 막는다.
                raise PermissionDenied("아이디 또는 비밀번호가 올바르지 않다")
            return None
        if getattr(settings, "KIT_OPERATOR_LOGIN", "legacy") == "kit" and not user.is_staff:
            raise PermissionDenied("운영자가 아닌 계정은 이 로그인을 쓸 수 없다")
        return user
