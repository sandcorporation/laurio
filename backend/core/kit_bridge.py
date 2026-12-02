"""공용 키트 `Principal` 다리 (#1556, spec #1553 T02).

키트(`sandcorp_kit`)의 감사·권한은 「누가 했는가」를 `Principal` 로 읽는다. 앱의 요청 주체는 둘이다.

- **운영자(세션)** — 키트 `TenantMiddleware` 가 `kit:session` 주체를 만든다. 앱은 만들지 않는다.
- **참가자(JWT)** — 앱의 JWT 발급·회전·쿠키·탈퇴는 그대로이고, `request.auth_user` 를 키트 주체로 **보이게만** 한다.
  키트가 열어 둔 주입 자리(`request.kit_token_principal`, 값은 인자 없는 호출 가능 객체)에 걸어 두면
  `TenantMiddleware` 가 이것을 먼저 보고 요청 주체로 쓴다. 감사는 `request_principal(request)` 만 읽으므로
  이 주입 없이는 참가자의 행동이 익명으로 남는다.

참가자는 멤버십·역할을 갖지 않는다(스펙 E3) — 주체는 테넌트·멤버십·`display` 가 비어 있고 스코프도 없다.
아이디(`username`)를 감사 칸에 싣지 않으려는 뜻이다.
"""

from __future__ import annotations

from sandcorp_kit.core.principal import Principal
from sandcorp_kit.core.tenancy import TOKEN_PRINCIPAL_ATTR

#: 참가자 주체의 발급자 — 앱이 직접 발급한 JWT(웹 표면)라는 뜻이다. 키트 세션 주체는 `kit:session`.
PARTICIPANT_ISSUER = "codemit:web"


def participant_principal(user) -> Principal:
    """참가자(`auth.User`) → 키트 `Principal`. 순수 함수 — 쿼리·부작용이 없다.

    `user_id`·`sub` 는 문자열이다(사람 동일성은 문자열 `user_id` 로 비교한다).
    """

    pk = str(user.pk)
    return Principal(
        iss=PARTICIPANT_ISSUER,
        sub=pk,
        kind="user",
        via="web",
        user_id=pk,
    )


class ParticipantPrincipalMiddleware:
    """`request.auth_user`(JWT 가 인증한 참가자)를 키트 요청 주체로 건다.

    **세션 사용자가 있으면 아무것도 걸지 않는다** — 세션 주체(운영자)가 이긴다. 같은 요청에 운영자 쿠키와
    참가자 Bearer 가 함께 와도 행위자는 운영자 하나다. 익명 요청에는 건드릴 것이 없다.

    `JWTAuthenticationMiddleware` 뒤, 키트 `TenantMiddleware` 앞에 둔다(`config/settings.py` MIDDLEWARE).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "auth_user", None)
        if user is not None and not request.user.is_authenticated:
            # 호출 가능 객체로 건다 — 키트가 주체가 필요할 때 만든다(요청마다 객체를 미리 만들지 않는다).
            setattr(request, TOKEN_PRINCIPAL_ATTR, lambda: participant_principal(user))
        return self.get_response(request)
