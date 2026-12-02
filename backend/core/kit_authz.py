"""운영자 판정의 키트 쪽 눈 — 그림자 비교(#1559)와 전환(#1560)이 함께 쓴다 (스펙 #1553 T05·T06).

앱의 운영자 판정은 `OperatorAuth`·`SuperuserOperatorAuth` 다(`core/operator_auth.py`). 키트는 같은 질문을 **스코프**로 한다 —
`operator.access`(운영자 표면)·`operator.manage`(운영자 관리). 스코프는 요청 시작에 `ScopeMiddleware` 가 역할에서 채워 놓았으므로
(질의 1회) 여기서의 `check()` 는 메모리 비교다. 키트의 `require_scope` 는 Django 뷰 데코레이터라 ninja `auth` 콜러블 안에서 못 쓰고,
`require` 는 키트 오류(`InsufficientScope`)를 올려 앱 응답 `{detail, code}` 를 깨므로 둘 다 쓰지 않는다 — `check()` 의
`Allowed`/`Denied` 로 판정만 받아 앱이 제 문구로 거절한다. `check()` 는 기록하지 않는다(감사는 앱이 `core.kit_audit.security` 로).
"""

from __future__ import annotations

import logging

from django.conf import settings
from prometheus_client import Counter

from sandcorp_kit.core.tenancy import request_principal
from sandcorp_kit.perm.check import Denied, check

ACCESS_SCOPE = "operator.access"
MANAGE_SCOPE = "operator.manage"

LEGACY = "legacy"
KIT = "kit"

logger = logging.getLogger("core.kit_shadow_mismatch")

#: 그림자 비교가 돈 횟수 — 불일치 0 을 「하루」 보려면 비교가 실제로 돌았다는 증거가 필요하다.
SHADOW_COMPARED = Counter(
    "codemit_kit_shadow_compared_total",
    "운영자 판정을 키트 스코프 판정과 견준 횟수",
    ["scope"],
)
#: 앱 판정과 키트 판정이 다른 횟수. 응답은 앱 판정이 정한다(그림자는 강제하지 않는다).
SHADOW_MISMATCH = Counter(
    "codemit_kit_shadow_mismatch_total",
    "운영자 판정이 앱과 키트에서 달랐던 횟수",
    ["scope", "legacy", "kit"],
)


def mode() -> str:
    """`legacy`(그림자 비교만, 기본) 또는 `kit`(키트 판정도 거절을 낸다)."""

    return KIT if getattr(settings, "KIT_OPERATOR_AUTH", LEGACY) == KIT else LEGACY


def kit_decision(request, scope: str) -> tuple[bool, str]:
    """요청 주체가 `scope` 를 가졌나. `(허용, 거부 까닭)` — 주체가 없으면 거부(`no_principal`).

    예외는 던지지 않는다 — 판정 장애가 앱 응답을 바꾸면 안 된다. 판정할 수 없으면 거부(닫힘)로 본다.
    """

    try:
        principal = request_principal(request)
        if principal is None:
            return False, "no_principal"
        decision = check(principal, scope)
        if isinstance(decision, Denied):
            return False, decision.reason
        return True, ""
    except Exception:  # noqa: BLE001 - 키트 오류가 앱 라우터로 번지면 `{detail, code}` 가 깨진다.
        logger.exception("키트 판정을 얻지 못했다: %s", scope)
        return False, "error"


def shadow_compare(request, scope: str, legacy_allowed: bool) -> None:
    """앱 판정(`legacy_allowed`)과 키트 판정을 견주어 세고 불일치만 로그로 남긴다. 응답은 바꾸지 않는다."""

    kit_allowed, reason = kit_decision(request, scope)
    SHADOW_COMPARED.labels(scope=scope).inc()
    if kit_allowed != legacy_allowed:
        SHADOW_MISMATCH.labels(scope=scope, legacy=str(legacy_allowed).lower(), kit=str(kit_allowed).lower()).inc()
        logger.warning(
            "core.kit_shadow_mismatch scope=%s legacy=%s kit=%s reason=%s",
            scope,
            legacy_allowed,
            kit_allowed,
            reason or "-",
        )
