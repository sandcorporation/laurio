"""공용 키트 감사 연결 (#1557, spec #1553 T03·공통 계약 ③).

감사 기록은 두 종류고 **실패하는 방식이 다르다**.

| 종류 | 키트 함수 | 연결 | 감사가 실패하면 |
|---|---|---|---|
| 변경 기록 | `record_change` | 업무와 같은 연결·트랜잭션 | **업무도 실패한다**(롤백) — 앱의 「기록이 실패하면 쓰기도 되돌아간다」(`core/mcp_server.py`)와 같은 방향. 호출부가 DB 예외를 삼키지 않는다 |
| 보안 기록 | `record_security` | 별도 연결(autocommit) | **응답은 그대로** — 이 모듈의 `security()` 하나를 거치고, 안에서 `Exception` 을 잡아 로그 `core.kit_audit_failed` 와 지표만 남긴다 |

**로그아웃은 예외다** — 세션을 지우는 것이 목적이라(지우지 못하면 로그아웃이 아니다) `auth.logout` 변경 기록이 실패해도 세션은 지워지고 응답은 200 이다.
기록 실패는 `note_logout_audit_failure()` 가 로그·지표(`codemit_kit_audit_logout_failures_total`)로 남긴다.

그래서 앱 코드가 보안 기록을 남길 때는 `sandcorp_kit.audit` 을 직접 부르지 않고 `security(action, reason, meta)` 를 쓴다.
변경 기록은 호출부가 `sandcorp_kit.audit.record.record_change` 를 그대로 부르고, 업무와 같은 `transaction.atomic()` 안에 둔다.
키트 안의 로그인 경로(T07)에서 직접 쓰는 보안 기록은 예외가 그대로 올라와 로그인이 5xx 가 된다 — 인증 앞단이라 닫히는 쪽으로 받아들인다.

`meta` 에 비밀번호·토큰·아이디 원문을 넣지 않는다.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from prometheus_client import Counter

logger = logging.getLogger("core.kit_audit_failed")

#: 보안 기록을 남기지 못한 횟수 — 0 이 아니면 감사 저장소(DB·별도 연결)를 본다.
SECURITY_FAILURES = Counter(
    "codemit_kit_audit_security_failures_total",
    "키트 보안 기록을 남기지 못한 횟수(응답은 그대로 나갔다)",
    ["action"],
)

#: 로그아웃의 변경 기록을 남기지 못한 횟수 — 세션은 지워졌고 기록만 빠졌다. 0 이 아니면 감사 저장소를 본다.
LOGOUT_AUDIT_FAILURES = Counter(
    "codemit_kit_audit_logout_failures_total",
    "로그아웃의 변경 기록을 남기지 못한 횟수(세션은 지워졌다)",
)


def note_logout_audit_failure() -> None:
    """로그아웃의 변경 기록 실패를 로그·지표로 남긴다 — `except` 안에서 부른다(스택이 로그에 실린다)."""

    LOGOUT_AUDIT_FAILURES.inc()
    logger.exception("로그아웃의 변경 기록을 남기지 못했다: auth.logout")


def security(action: str, reason: str, meta: Mapping[str, object] | None = None) -> None:
    """보안 기록 한 건(`result=denied`)을 남긴다. 실패해도 던지지 않는다 — 거절 응답이 그대로 나가야 한다."""

    try:
        from sandcorp_kit.audit.security import record_security

        record_security(action, reason, meta=meta)
    except Exception:  # noqa: BLE001 - 보안 기록 장애가 응답을 바꾸면 안 된다(공통 계약 ③).
        SECURITY_FAILURES.labels(action=action).inc()
        logger.exception("보안 기록을 남기지 못했다: %s/%s", action, reason)
