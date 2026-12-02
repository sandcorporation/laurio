"""Operator 로그인·세션 API (#43, ADR-0018).

`Operator` 는 비밀번호와 세션으로 인증한다 — 참가자의 소셜 로그인·JWT 와는 완전히
다른 경로다(ADR-0018 이 둘을 서로소로 둔 이유). 세션 레코드를 지우는 것이 곧 즉시
무효화이므로 별도의 토큰 블랙리스트를 두지 않는다.

이 라우터는 기본이 거부다 — `OperatorAuth` 가 라우터 전체에 걸려 있고, 로그인만
예외로 열려 있다. 그래서 여기 새 엔드포인트를 추가해도 인증을 잊는 실수가
성립하지 않는다.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from ninja import Router, Schema
from pydantic import Field
from ninja.errors import HttpError

from core.kit_audit import note_logout_audit_failure, security
from core.operator_auth import OperatorAuth, SuperuserOperatorAuth
from sandcorp_kit.audit.record import record_change
from sandcorp_kit.auth.errors import InvalidCredentials, LoginLocked
from sandcorp_kit.auth.session import login_password
from sandcorp_kit.auth.session import logout as kit_logout

from .auth_backends import MODEL_BACKEND

from .operators import (
    OperatorInvariantError,
    create_operator,
    deactivate_operator,
    reactivate_operator,
)

logger = logging.getLogger("core.kit_totp_unexpected")
#: 키트 세션 로그인이 TOTP 단계를 기다릴 때 세션에 두는 대기 표시의 키(`sandcorp_kit.auth.session._PENDING`). 운영자 TOTP 는 꺼져 있어 쓰일 일이 없다.
KIT_PENDING_KEY = "kit_auth_pending"

router = Router(tags=["operator"], auth=OperatorAuth())


class OperatorLoginIn(Schema):
    username: str
    password: str


class OperatorOut(Schema):
    id: int
    username: str
    is_superuser: bool
    # 유일한 관리 표면이므로 "지금 누가 활성인가"에 답할 수 있어야 한다. 비활성
    # Operator 를 되살리는 API 는 아직 없다 — 그건 이 티켓에 없던 기능이라 후속으로
    # 뗀다.
    is_active: bool = True


class OperatorCreateIn(Schema):
    # Django 기본 User.username 의 상한이 150자다. 경계를 두지 않으면 그 너머가
    # DataError 500 이 되는데, 4xx 여야 할 자리에서 500 이 나는 것은 이 저장소가
    # 반복해서 겪은 결함 모양이다. 빈 문자열도 여기서 막는다.
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=256)
    is_superuser: bool = False


class ErrorOut(Schema):
    detail: str
    # 화면이 `detail` 문구를 파싱해 분기하면, 문구를 다듬는 순간 조용히 깨진다.
    # 안정적인 식별자를 함께 준다(#47).
    code: str = "error"


# 계정 존재 여부를 드러내지 않는 단일 문구. 틀린 비밀번호·없는 계정·비활성 계정·
# Operator 가 아닌 계정이 전부 이 하나로 답한다 — 로그인 엔드포인트가 계정
# 오라클이 되면 안 된다.
_LOGIN_FAILED = "아이디 또는 비밀번호가 올바르지 않습니다."


# 같은 아이디의 실패가 많아 키트가 막은 로그인(`kit` 모드)의 단일 문구 — 아이디가 있는지와 무관하게 같다.
_LOGIN_LOCKED = "로그인 실패가 많아 잠시 로그인할 수 없습니다. 잠시 뒤에 다시 시도하세요."


def _operator_out(user) -> OperatorOut:
    return OperatorOut(
        id=user.id,
        username=user.username,
        is_superuser=user.is_superuser,
        is_active=user.is_active,
    )


@router.post("/login", response={200: OperatorOut, 401: ErrorOut, 429: ErrorOut}, auth=None)
def operator_login(request: HttpRequest, payload: OperatorLoginIn):
    """세션을 연다. `Origin` 검증은 미들웨어가 이미 통과시킨 뒤다.

    스위치 `KIT_OPERATOR_LOGIN`(기본 `legacy`)이 로그인 **판단**을 가른다 — `legacy` 는 아래 앱의 판단, `kit` 은 키트 세션 로그인
    (같은 아이디 실패 5회/15분 잠금이 새로 생긴다). 응답 문구·401/403 구분·쿠키명·Origin 검사는 어느 쪽이든 같다.
    """

    if getattr(settings, "KIT_OPERATOR_LOGIN", "legacy") == "kit":
        return _kit_login(request, payload)
    return _legacy_login(request, payload)


def _legacy_login(request: HttpRequest, payload: OperatorLoginIn):
    """`authenticate()` 는 비활성 계정에 대해 None 을 돌려준다(ModelBackend 의 `user_can_authenticate`) — 그래서 여기서 따로 막지 않는다."""

    user = authenticate(request, username=payload.username, password=payload.password)
    if user is None or not user.is_staff:
        # Operator 가 아닌 계정이 올바른 비밀번호를 냈더라도 같은 문구다. 참가자는
        # 애초에 비밀번호가 봉인되어 있지만(ADR-0013), 그 사실이 여기서 드러날
        # 이유는 없다. 감사에서만 둘을 가른다 — 응답은 단일 문구이고 아이디는 싣지 않는다(#1557).
        security("auth.login.failed", "invalid_credentials" if user is None else "not_operator")
        raise HttpError(401, _LOGIN_FAILED)

    # 변경 기록은 업무와 같은 트랜잭션이다 — 기록이 실패하면 `last_login` 도 되돌아가고 응답은 5xx 라
    # 세션 쿠키가 나가지 않는다. 로그인 전이라 행위자는 익명이고 대상이 사용자다.
    with transaction.atomic():
        # 세션에 박히는 인증 백엔드 경로는 어느 모드에서든 `ModelBackend` 다 — `OperatorOnlyBackend` 경로가 박히면 스위치·설정을 되돌린
        # 판에서 그 세션이 복원되지 않는다(`accounts/auth_backends.py`).
        login(request, user, backend=MODEL_BACKEND)
        record_change(
            "auth.login.succeeded",
            target_type="user",
            target_id=user.pk,
            changes={},
            meta={"method": "password"},
            tenant_id=None,
        )
    return 200, _operator_out(user)


def _kit_login(request: HttpRequest, payload: OperatorLoginIn):
    """키트 `login_password` 가 판단한다 — 잠금·실패 기록(`auth.login.failed`)·성공 기록(`auth.login.succeeded`)·세션 발급이 키트 몫이라
    앱 쪽 감사 호출은 건너뛴다(중복 금지). 키트 오류는 여기서 앱 모양(`{detail, code}`)으로 옮긴다 — 두면 `TenantMiddleware.process_exception`
    이 키트 오류 모양으로 답한다. 키트 안의 보안 기록이 실패하면 예외가 그대로 올라와 로그인이 5xx 다(인증 앞단이라 닫히는 쪽 실패)."""

    try:
        step = login_password(request, payload.username, payload.password)
    except InvalidCredentials:
        raise HttpError(401, _LOGIN_FAILED) from None
    except LoginLocked:
        return 429, ErrorOut(detail=_LOGIN_LOCKED, code="login_locked")
    if step != "ok":
        # 운영자 TOTP 는 켜지 않는다(E7) — 오면 안 되는 길이다. 대기 표시를 지우고 단일 실패 문구로 답한다.
        request.session.pop(KIT_PENDING_KEY, None)
        logger.error("core.kit_totp_unexpected: 운영자 로그인에서 TOTP 단계가 왔다")
        raise HttpError(401, _LOGIN_FAILED)
    return 200, _operator_out(request.user)


@router.post("/logout", response={200: dict})
def operator_logout(request: HttpRequest):
    """세션을 지운다 — 다음 요청부터 그 자리에서 막힌다. 세션 지우기는 감사 기록의 성패와 상관없다(실패는 로그·지표로 남긴다)."""

    try:
        # 기록은 안쪽 트랜잭션(세이브포인트)에서 — 실패해도 바깥 연결이 깨진 채로 남아 세션 삭제를 막지 않게 한다.
        with transaction.atomic():
            record_change(
                "auth.logout",
                target_type="user",
                target_id=request.auth.pk,
                changes={},
                meta={},
                tenant_id=None,
            )
    except Exception:  # noqa: BLE001 - 감사 장애가 로그아웃을 막으면 안 된다.
        note_logout_audit_failure()
    if getattr(settings, "KIT_OPERATOR_LOGIN", "legacy") == "kit":
        kit_logout(request)
    else:
        logout(request)
    return 200, {"detail": "로그아웃되었습니다."}


@router.get("/me", response={200: OperatorOut})
def operator_me(request: HttpRequest):
    user = request.auth
    return 200, OperatorOut(
        id=user.id,
        username=user.username,
        is_superuser=user.is_superuser,
        is_active=user.is_active,
    )


# --- Operator 계정 관리 (#45) --------------------------------------------------
#
# 등급을 나누는 이유는 무게가 다르기 때문이다 — 「돈을 움직일 수 있다」(is_staff)와
# 「돈을 움직일 권한을 나눠줄 수 있다」(is_superuser)는 같지 않다. 심판자 계정
# 하나가 뚫려도 공격자가 Operator 를 무한히 늘리지는 못해야 한다.
#
# 라우터 기본값은 이미 거부다. 여기서는 그 위에 등급을 더 얹는다.

_SUPERUSER = SuperuserOperatorAuth()


@router.get("/operators", response={200: list[OperatorOut]}, auth=_SUPERUSER)
def list_operators(request: HttpRequest):
    """Operator 목록. 자격증명과 관련된 것은 아무것도 나오지 않는다."""

    return 200, [
        OperatorOut(
            id=u.id,
            username=u.username,
            is_superuser=u.is_superuser,
            is_active=u.is_active,
        )
        for u in get_user_model().objects.filter(is_staff=True).order_by("username")
    ]


@router.post(
    "/operators",
    response={201: OperatorOut, 409: ErrorOut, 422: ErrorOut},
    auth=_SUPERUSER,
)
def create_operator_account(request: HttpRequest, payload: OperatorCreateIn):
    """새 Operator 를 만든다.

    부트스트랩 명령과 **같은 도메인 함수**를 쓴다(#42). 서로소 불변식과 비밀번호
    정책이 두 경로에 각각 구현되면 언젠가 한쪽만 고쳐진다 — 한쪽만 막으면 다른
    쪽으로 돌아 들어온다는 것이 이 불변식의 전체 요점이다.
    """

    try:
        operator = create_operator(
            payload.username, payload.password, superuser=payload.is_superuser
        )
    except OperatorInvariantError as exc:
        return 422, {"detail": str(exc), "code": "invalid"}
    except IntegrityError:
        # 같은 이름으로 동시에 두 번 들어온 경우. create_operator 의 사전 조회는
        # 순차적으로만 막으므로 DB 의 unique 제약이 최후의 방어선이고, 그것이
        # 500 으로 새어나가면 안 된다.
        return 409, {"detail": "이미 존재하는 사용자입니다.", "code": "duplicate"}

    return 201, OperatorOut(
        id=operator.id,
        username=operator.username,
        is_superuser=operator.is_superuser,
        is_active=operator.is_active,
    )


def _operator_or_none(operator_id: int):
    return get_user_model().objects.filter(id=operator_id, is_staff=True).first()


@router.post(
    "/operators/{operator_id}/deactivate",
    response={200: dict, 404: ErrorOut, 409: ErrorOut},
    auth=_SUPERUSER,
)
def deactivate_operator_account(request: HttpRequest, operator_id: int):
    """Operator 를 비활성화한다 — 다음 요청부터 그 자리에서 막힌다.

    **세션을 열거해 지우지 않는다.** 세션은 Redis 에 있고 사용자별로 조회할 수단이
    없다. 대신 `is_active=False` 가 그 일을 대신한다: Django 의 `ModelBackend.get_user`
    가 비활성 사용자에 대해 None 을 돌려주므로, 이미 로그인해 있던 사람도 다음
    요청에서 익명이 된다. 즉시 무효화라는 성질은 그대로이고, 그 사실을 테스트가
    직접 확인한다("이미 로그인한 클라이언트가 다음 요청에서 401").

    마지막 활성 superuser 는 비활성화할 수 없다. 화면도 없으므로 그 상태는 서버에
    들어가 관리 명령을 돌려야만 빠져나온다 — 되살리는 경로가 생겼어도(#47) 그것을
    부를 사람이 아무도 없어지기 때문이다.
    """

    target = _operator_or_none(operator_id)
    if target is None:
        return 404, {"detail": "Operator 를 찾을 수 없습니다.", "code": "not_found"}

    if target.is_superuser and target.is_active:
        remaining = (
            get_user_model()
            .objects.filter(is_staff=True, is_superuser=True, is_active=True)
            .exclude(id=target.id)
            .exists()
        )
        if not remaining:
            return 409, {
                "detail": (
                    "마지막 상위 등급 Operator 는 비활성화할 수 없습니다 — "
                    "아무도 Operator 를 만들 수 없는 상태가 됩니다."
                ),
                "code": "last_superuser",
            }

    deactivate_operator(target)
    return 200, {"detail": "비활성화되었습니다."}


@router.post(
    "/operators/{operator_id}/reactivate",
    response={200: dict, 404: ErrorOut, 422: ErrorOut},
    auth=_SUPERUSER,
)
def reactivate_operator_account(request: HttpRequest, operator_id: int):
    """비활성화된 Operator 를 되살린다 (#47).

    화면이 없으므로(ADR-0019) 이 경로가 없으면 실수로 비활성화한 계정을 되살리는
    유일한 방법이 서버에 들어가 shell 을 여는 것이었다.

    서로소 불변식을 다시 확인한다 — 비활성화된 사이에 그 계정에 소셜이 붙었을 수
    있다(`accounts.operators.reactivate_operator`).
    """

    target = _operator_or_none(operator_id)
    if target is None:
        return 404, {"detail": "Operator 를 찾을 수 없습니다.", "code": "not_found"}

    try:
        reactivate_operator(target)
    except OperatorInvariantError as exc:
        return 422, {"detail": str(exc), "code": "invalid"}

    return 200, {"detail": "다시 활성화되었습니다."}
