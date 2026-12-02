"""키트 미들웨어의 최종 순서 (#1556, spec #1553 「공통 계약 ①」).

티켓마다 자기 줄을 더한다 — 이 파일의 `FULL_ORDER` 가 스펙이 정한 최종 순서이고, 시험은 **지금 설치된 것**이
그 순서의 부분열인지, 그리고 `REQUIRED` 가 다 들어 있는지 본다. 다음 티켓이 미들웨어를 넣으면 `REQUIRED` 에 더한다.
"""

from django.conf import settings

FULL_ORDER = [
    "sandcorp_kit.auth.middleware.CredentialBoundary",  # T07 — SessionMiddleware 앞
    "django.contrib.sessions.middleware.SessionMiddleware",
    "core.operator_auth.OperatorOriginMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "accounts.middleware.JWTAuthenticationMiddleware",
    "core.kit_bridge.ParticipantPrincipalMiddleware",  # T02 — JWT 뒤, Tenant 앞
    "sandcorp_kit.audit.middleware.AuditMiddleware",  # T03 — Tenant 앞이어야 테넌트 거부도 기록한다
    "sandcorp_kit.core.middleware.TenantMiddleware",  # T02 — AuthenticationMiddleware 뒤
    "sandcorp_kit.perm.effective.ScopeMiddleware",  # T04 — Tenant 뒤
    "policies.middleware.PolicyScopeMiddleware",
]

#: 지금까지 들어간 키트 줄(T02·T03·T04). 다음 티켓이 더한다.
REQUIRED = [
    "core.kit_bridge.ParticipantPrincipalMiddleware",
    "sandcorp_kit.audit.middleware.AuditMiddleware",
    "sandcorp_kit.core.middleware.TenantMiddleware",
    "sandcorp_kit.perm.effective.ScopeMiddleware",
]


def test_installed_kit_middleware_follows_the_agreed_order():
    installed = [m for m in settings.MIDDLEWARE if m in FULL_ORDER]
    expected = [m for m in FULL_ORDER if m in installed]
    assert installed == expected, f"미들웨어 순서가 스펙과 다르다:\n{installed}\n{expected}"
    assert all(m in settings.MIDDLEWARE for m in REQUIRED)


def test_every_kit_middleware_in_settings_is_in_the_agreed_order():
    kit = [m for m in settings.MIDDLEWARE if m.startswith(("sandcorp_kit.", "core.kit_"))]
    assert all(m in FULL_ORDER for m in kit), kit
