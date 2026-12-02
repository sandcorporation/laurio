"""Payout 실행 — 토스 어댑터 · 멱등키 · 웹훅 · 신원 대기 (#15, ADR-0004, ADR-0007/0008).

핵심 대상:

- Escrow가 해제된(Handover.status==released) Contest에 대해서만 Developer가
  지급을 요청할 수 있다. 요청에는 멱등키가 붙고 재시도해도 새 Payout이 생기지
  않는다.
- 지급 확정 시 플랫폼 수수료·원천징수 공제가 분개로 남고, 원천징수는 예수금
  계정에 계상된다.
- 지급 API 타임아웃 후 실제로는 성공한 경우 조회로 확정하고 중복 지급하지 않는다
  (분개가 한 번만 남는다).
- `payout.changed` 웹훅으로 결과가 반영되고, 같은 웹훅을 두 번 받아도 한 번만
  반영된다.
- 주민등록번호는 지급이 확정된 뒤에만 받고, 별도 암호화 테이블에 평문이 아닌
  형태로 저장된다.
- 신원정보가 없으면 "지급 확정·신원 대기" 상태가 되고, 금액은 원장에 개발자
  미지급금으로 남아 사라지지 않는다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import override_settings
from tests import clock

from contests.models import Category, Contest, DeliverableType
from core.models import ClockOverride
from handovers.models import Handover
from payouts.adapters import FakePayoutAdapter, FakeSellerAdapter, SellerRegistrationResult
from payouts.models import Payout, Seller

TICK_URL = "/api/internal/tick"
CONTESTS_URL = "/api/contests"
PAYMENTS_URL = "/api/payments"
SUBMISSIONS_URL = "/api/submissions"
PAYOUTS_URL = "/api/payouts"


# --- 헬퍼 (test_handover.py와 같은 형식) ----------------------------------------


def _internal_headers():
    return {"HTTP_X_INTERNAL_TOKEN": settings.INTERNAL_API_TOKEN}


def _freeze(at):
    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": at})


def _unfreeze():
    """ClockOverride는 단일 행(pk=1)이라 한 Contest를 닫으며 건 고정이 그대로
    남아 있으면, 뒤이어 같은 테스트 안에서 실제 지금 시각 기준 마감을 가진 두
    번째 Contest에 제출이 "마감 지남"으로 막힌다. 독립된 두 번째
    `_ready_for_payout` 사이클을 시작하기 전에 실제 시각으로 되돌린다."""

    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": None})


def _login(client, uid="dev-1", email=None):
    email = email or f"{uid}@example.com"
    response = client.post(
        "/api/auth/social/kakao/login",
        data={"access_token": f"{uid}:{email}"},
        content_type="application/json",
    )
    assert response.status_code == 200
    return response.json()


def _auth_header(access: str) -> dict:
    return {"HTTP_AUTHORIZATION": f"Bearer {access}"}


def _verify(client, access: str, *, ci: str, name: str = "사람", birth: str = "1995-01-01") -> None:
    response = client.post(
        "/api/verification/verify",
        data={"verification_token": f"{name}|{birth}|{ci}|{ci}-di"},
        content_type="application/json",
        **_auth_header(access),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "verified"


def _verified_user(client, uid: str, ci: str) -> dict:
    pair = _login(client, uid=uid)
    _verify(client, pair["access"], ci=ci)
    me = client.get("/api/accounts/me", **_auth_header(pair["access"]))
    assert me.status_code == 200
    return {"access": pair["access"], "user_id": me.json()["id"]}


def _sign_payment(*, webhook_id: str, order_id: str, status: str) -> str:
    key = settings.PAYMENT_WEBHOOK_SECRET
    canonical = f"{webhook_id}:{order_id}:{status}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def _sign_payout(*, webhook_id: str, idempotency_key: str, status: str) -> str:
    key = settings.PAYOUT_WEBHOOK_SECRET
    canonical = f"{webhook_id}:{idempotency_key}:{status}".encode("utf-8")
    return hmac.new(key.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


def _publish_contest(
    client, *, category, deliverable_type, sponsor_uid="sponsor-1", deadline_at=None, prize=1_000_000
) -> tuple[dict, dict]:
    sponsor = _verified_user(client, sponsor_uid, f"{sponsor_uid}-ci")
    # 표시 이름이 없으면 결제 시작이 422로 막힌다(#447).
    profile_resp = client.post(
        "/api/accounts/sponsor-profile",
        data={"display_name": f"{sponsor_uid} 개최자"},
        content_type="application/json",
        **_auth_header(sponsor["access"]),
    )
    assert profile_resp.status_code == 200, profile_resp.content
    deadline_at = deadline_at or (clock.now() + timedelta(days=7))

    response = client.post(
        CONTESTS_URL,
        data={
            "title": f"{sponsor_uid}의 공모전",
            "category_id": category.id,
            "deliverable_type_ids": [deliverable_type.id],
            "prize": prize,
            "deadline_at": deadline_at.isoformat(),
            "requirements": [],
        },
        content_type="application/json",
        **_auth_header(sponsor["access"]),
    )
    assert response.status_code == 200, response.content
    contest = response.json()

    payment_resp = client.post(
        PAYMENTS_URL,
        data={"contest_id": contest["id"]},
        content_type="application/json",
        **_auth_header(sponsor["access"]),
    )
    assert payment_resp.status_code == 201
    payment = payment_resp.json()

    webhook_id = f"wh-{contest['id']}-{uuid.uuid4().hex}"
    body = {"webhook_id": webhook_id, "order_id": payment["order_id"], "status": "paid"}
    body["signature"] = _sign_payment(
        webhook_id=webhook_id, order_id=payment["order_id"], status="paid"
    )
    webhook_resp = client.post(
        f"{PAYMENTS_URL}/webhook", data=body, content_type="application/json"
    )
    assert webhook_resp.status_code == 200

    detail = client.get(f"{CONTESTS_URL}/{contest['id']}")
    contest = detail.json()
    assert contest["status"] == "published"
    return sponsor, contest


def _source_object_key(contest_id: int, developer_user_id: int) -> str:
    return f"submission:{contest_id}:{developer_user_id}:source/{uuid.uuid4().hex}"


def _submit(client, dev: dict, contest_id: int) -> dict:
    response = client.post(
        f"{CONTESTS_URL}/{contest_id}/submissions",
        data={"assets": [{"kind": "source", "value": _source_object_key(contest_id, dev["user_id"])}], "requirement_responses": []},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert response.status_code == 201, response.content
    return response.json()


def _close_contest(client, contest: dict, *, deadline) -> None:
    _freeze(deadline + timedelta(minutes=1))
    tick_resp = client.post(TICK_URL, **_internal_headers())
    assert tick_resp.status_code == 200
    assert Contest.objects.get(id=contest["id"]).status == Contest.Status.CLOSED


def _award(client, sponsor: dict, contest_id: int, submission_id: int) -> dict:
    resp = client.post(
        f"{CONTESTS_URL}/{contest_id}/award",
        data={"submission_id": submission_id},
        content_type="application/json",
        **_auth_header(sponsor["access"]),
    )
    assert resp.status_code == 200, resp.content
    return resp.json()


def _accept_handover(client, sponsor: dict, contest_id: int) -> dict:
    resp = client.post(
        f"{CONTESTS_URL}/{contest_id}/handover/accept", **_auth_header(sponsor["access"])
    )
    assert resp.status_code == 200, resp.content
    return resp.json()


def _ready_for_payout(
    client, category, landing_type, *, sponsor_uid="sponsor-1", dev_uid="dev-1", prize=1_000_000
):
    """Escrow까지 해제된 Contest 하나를 만들어 (sponsor, dev, contest, submission)를
    돌려준다."""

    deadline = clock.now() + timedelta(hours=1)
    sponsor, contest = _publish_contest(
        client, category=category, deliverable_type=landing_type,
        sponsor_uid=sponsor_uid, deadline_at=deadline, prize=prize,
    )
    dev = _verified_user(client, dev_uid, f"{dev_uid}-ci")
    submission = _submit(client, dev, contest["id"])
    _close_contest(client, contest, deadline=deadline)
    _award(client, sponsor, contest["id"], submission["id"])
    _accept_handover(client, sponsor, contest["id"])
    return sponsor, dev, contest, submission


def _request_payout(client, dev: dict, contest_id: int) -> dict:
    resp = client.post(f"{CONTESTS_URL}/{contest_id}/payout", **_auth_header(dev["access"]))
    assert resp.status_code == 201, resp.content
    return resp.json()


def _confirm_payout(client, dev: dict, idempotency_key: str, *, simulate=None, seller_simulate=None):
    body = {}
    if simulate is not None:
        body["simulate"] = simulate
    if seller_simulate is not None:
        body["seller_simulate"] = seller_simulate
    return client.post(
        f"{PAYOUTS_URL}/{idempotency_key}/confirm",
        data=body,
        content_type="application/json",
        **_auth_header(dev["access"]),
    )


def _retry_seller_registration(client, dev: dict, idempotency_key: str, *, simulate=None):
    return client.post(
        f"{PAYOUTS_URL}/{idempotency_key}/seller-registration",
        data={"simulate": simulate} if simulate is not None else {},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )


def _operator_client(username="payouts-op-1", *, superuser=False):
    """로그인된 Operator 용 클라이언트 (test_appeals._operator_client와 같은 관용구)."""

    from django.core.management import call_command
    from django.test import Client

    password = "Zx82!Codemit-Payouts-Secret"
    call_command("create_operator", username, password=password, superuser=superuser)
    operator = Client()
    response = operator.post(
        "/api/operator/login",
        data={"username": username, "password": password},
        content_type="application/json",
        HTTP_ORIGIN="http://testserver",
    )
    assert response.status_code == 200, response.content
    return operator


def _queue_rows(response) -> list[dict]:
    """운영자 지급 큐 응답의 행들. 페이지네이션이 붙어(#149) 본문이
    `{"items": [...], "count": N}` 이다 — 건수는 `response.json()["count"]` 로 따로 본다."""

    body = response.json()
    assert "items" in body, body
    return body["items"]


@pytest.fixture
def category(db):
    return Category.objects.create(name="라이프스타일")


@pytest.fixture
def landing_type(db):
    return DeliverableType.objects.create(name="랜딩·원페이지", minimum_prize=500_000)


# --- 요청 게이팅 · 멱등성 -------------------------------------------------------


@pytest.mark.django_db
def test_cannot_request_payout_before_escrow_released(client, category, landing_type):
    deadline = clock.now() + timedelta(hours=1)
    sponsor, contest = _publish_contest(
        client, category=category, deliverable_type=landing_type, deadline_at=deadline
    )
    dev = _verified_user(client, "dev-1", "dev-1-ci")
    submission = _submit(client, dev, contest["id"])
    _close_contest(client, contest, deadline=deadline)
    _award(client, sponsor, contest["id"], submission["id"])
    # Handover accept를 하지 않는다 — Escrow가 아직 해제되지 않았다.

    resp = client.post(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert resp.status_code == 409


@pytest.mark.django_db
def test_withholding_tax_is_4_4_percent_of_paid_amount_not_3_3_percent(
    client, category, landing_type
):
    """국세청 기준 공모전 상금(기타소득, 필요경비 80%)의 원천징수는 지급액의
    4.4%다 — 사업소득 세율인 3.3%가 아니다(#73/#75). 5,000,000원 상금에서
    3.3%(165,000원)와 4.4%(220,000원)는 55,000원 차이가 나므로, 이 값 하나가
    이전 세율 사용 여부를 갈라낸다."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, prize=5_000_000
    )

    payout = _request_payout(client, dev, contest["id"])

    assert payout["withholding_tax_amount"] == 220_000
    assert payout["withholding_tax_amount"] != 165_000  # 3.3% — 옛 세율은 아니다.
    assert payout["net_amount"] == 5_000_000 - payout["platform_fee_amount"] - 220_000


# --- 과세최저한 경계값(250,000원) -------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("prize", "withholding"),
    [(249_999, 0), (250_000, 0), (250_001, 11_000)],
    ids=["below", "at", "above"],
)
def test_withholding_is_zero_at_or_below_250000_won_and_nonzero_above_it(
    client, category, landing_type, prize, withholding
):
    """과세최저한(기타소득금액 5만원 이하 = 지급액 250,000원 이하)에서는
    원천징수가 없다. 250,000원 자체를 포함해 경계 셋(그 아래·그 값·그 위)을
    모두 친다(#75) — 코드와 테스트가 경계의 같은 쪽에 서야 한다. 경계마다 시험
    하나다 — 셋을 한 시험에서 끝까지 돌리면 CPU 한도에 붙었다(#1163)."""

    _, dev, contest, _ = _ready_for_payout(client, category, landing_type, prize=prize)
    payout = _request_payout(client, dev, contest["id"])

    assert payout["withholding_tax_amount"] == withholding
    assert payout["net_amount"] == prize - payout["platform_fee_amount"] - withholding


# --- Payout이 적용된 요율을 스냅샷에 기록한다 -------------------------------------


@pytest.mark.django_db
def test_changing_the_policy_changes_new_payouts_but_not_past_ones(
    client, category, landing_type
):
    """정책의 요율을 바꾼 뒤: 새 Payout의 공제는 달라지고, 이미 만들어진
    Payout의 금액과 기록된 요율은 그대로다(#75) — 스냅샷이 실제로 스냅샷인지를
    묻는다. "요율 필드가 있다"에서 멈추지 않고 요율을 실제로 바꿔 확인한다.

    #76부터는 운영자 API로 바꾼다 — 직접 ORM을 건드리지 않는다(CLAUDE.md의
    HTTP 시임 하나 규율)."""

    # 정책을 건드리기 전에 만든 Payout — 기본값(수수료 10%, 원천징수 4.4%).
    sponsor_a, dev_a, contest_a, _ = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-a", dev_uid="dev-a"
    )
    before = _request_payout(client, dev_a, contest_a["id"])
    payout_before = Payout.objects.get(idempotency_key=before["idempotency_key"])
    assert payout_before.platform_fee_amount == 100_000
    assert payout_before.withholding_tax_amount == 44_000
    assert payout_before.platform_fee_bps == 1000
    assert payout_before.withholding_tax_bps == 440

    # 상위 등급 Operator가 운영자 API로 요율을 바꾼다.
    root = _operator_client("policy-root-1", superuser=True)
    current = root.get("/api/operator/policy", HTTP_ORIGIN="http://testserver")
    assert current.status_code == 200, current.content
    changed = root.post(
        "/api/operator/policy",
        data={
            "platform_fee_bps": 1500,
            "withholding_tax_bps": 500,
            "reason": "요율 조정 테스트(#76)",
            "expected_version": current.json()["version"],
        },
        content_type="application/json",
        HTTP_ORIGIN="http://testserver",
    )
    assert changed.status_code == 200, changed.content

    # 정책 변경 이후에 만든 새 Payout — 새 요율이 적용된다.
    _unfreeze()
    sponsor_b, dev_b, contest_b, _ = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-b", dev_uid="dev-b"
    )
    after = _request_payout(client, dev_b, contest_b["id"])
    payout_after = Payout.objects.get(idempotency_key=after["idempotency_key"])
    assert payout_after.platform_fee_amount == 150_000  # 1,000,000 * 15%
    assert payout_after.withholding_tax_amount == 50_000  # 1,000,000 * 5%
    assert payout_after.platform_fee_bps == 1500
    assert payout_after.withholding_tax_bps == 500

    # 정책 변경이 과거 Payout을 흔들지 않는다 — 금액도, 기록된 요율도 그대로다.
    payout_before.refresh_from_db()
    assert payout_before.platform_fee_amount == 100_000
    assert payout_before.withholding_tax_amount == 44_000
    assert payout_before.platform_fee_bps == 1000
    assert payout_before.withholding_tax_bps == 440


# --- 코드리뷰 지적 반영 (#75 후속) -------------------------------------------------


@pytest.mark.django_db
def test_platform_policy_rejects_a_fee_bps_above_the_sane_upper_bound(db):
    """요율에 상한이 없으면 `platform_fee_bps=12000`(120%) 같은 오입력이
    저장되고, 한참 뒤 지급 요청 도중 `net_amount`가 음수라 500으로 죽는다 —
    원인이 여기(정책 저장 시점)인데 증상은 지급 경로에서 나타난다. 값을 바꾸는
    경로가 지금은 shell뿐이라(#76 전) 모델 자신이 막아야 한다.

    상한 CheckConstraint를 없애면 이 테스트가 빨간불이 된다 — 저장이 그냥
    성공해버리기 때문이다."""

    from django.db import IntegrityError, transaction

    from policies.models import PlatformPolicy

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            PlatformPolicy.objects.create(platform_fee_bps=12_000, withholding_tax_bps=440)


@pytest.mark.django_db
def test_platform_policy_rejects_fee_plus_withholding_bps_above_10000(db):
    """개별 상한 안에 있어도 둘의 합이 10000bp(100%)를 넘으면 net_amount가
    음수가 될 수 있다 — 합 제약이 따로 필요하다."""

    from django.db import IntegrityError, transaction

    from policies.models import PlatformPolicy

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            # 개별 상한(9000) 안이지만 합이 10000을 넘는다.
            PlatformPolicy.objects.create(platform_fee_bps=6_000, withholding_tax_bps=5_000)


@pytest.mark.django_db
def test_exempt_payout_records_zero_bps_and_an_explicit_exempt_flag_not_the_nominal_rate(
    client, category, landing_type
):
    """과세최저한으로 원천징수가 0원인데 정책의 명목 요율(440)을 그대로
    기록하면 "4.4%를 적용했다"는 기록과 "0원 뗐다"는 금액이 모순된다 — 나중에
    이 스냅샷으로 원천징수 명세를 만들면 뗀 적 없는 세금을 보고하게 된다.
    1/N 배분 몫은 250,000원 이하가 흔하므로 엣지 케이스가 아니다.

    적용된 bps를 0으로 되돌리면(면제인데도 정책의 명목 요율을 그대로 기록하면)
    이 테스트가 빨간불이 된다."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, prize=250_000
    )
    requested = _request_payout(client, dev, contest["id"])
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])

    assert payout.withholding_tax_amount == 0
    assert payout.withholding_exempt is True
    assert payout.withholding_tax_bps == 0  # 정책의 명목 요율(440)이 아니다.
    # 수수료는 면제 대상이 아니므로 그대로 기록된다 — 면제는 원천징수에만 적용.
    assert payout.platform_fee_bps == 1000


@pytest.mark.django_db
def test_non_exempt_payout_still_records_the_nominal_withholding_rate(
    client, category, landing_type
):
    """면제가 아닌 정상 케이스에서는 정책의 명목 요율이 그대로 기록되고
    withholding_exempt는 False다 — 위 면제 테스트와 대조."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, prize=1_000_000
    )
    requested = _request_payout(client, dev, contest["id"])
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])

    assert payout.withholding_tax_amount == 44_000
    assert payout.withholding_exempt is False
    assert payout.withholding_tax_bps == 440


@pytest.mark.django_db
def test_exempt_threshold_does_not_move_when_only_the_withholding_rate_changes(
    client, category, landing_type
):
    """원천징수 면제 임계값(250,000원)은 원천징수율(`withholding_tax_bps`)이
    아니라 필요경비율(`withholding_necessary_expense_bps`)에서만 유도된다 —
    누가 원천징수율만 330(사업소득 세율)으로 바꿔도, 그 값이 면제 임계값에
    관여하지 않으므로 250,000원 이하 건은 여전히 면제된다. 임계값이
    withholding_tax_bps에서 유도되도록(수정 전 상태로) 되돌리면 이 테스트가
    빨간불이 된다 — 330bp에서는 250,000 * 330 // 10000 = 8,250원이 걷혀
    withholding_tax_amount가 0이 아니게 된다."""

    from policies.models import PlatformPolicy

    # 원천징수율만 바꾼다 — 필요경비율(80%)은 그대로 둔다.
    PlatformPolicy.objects.update_or_create(pk=1, defaults={"withholding_tax_bps": 330})

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, prize=250_000
    )
    requested = _request_payout(client, dev, contest["id"])
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])

    assert payout.withholding_tax_amount == 0
    assert payout.withholding_exempt is True

    # 임계값 바로 위(250,001원)에서는 여전히 새 요율(330bp)로 걷힌다 —
    # 임계값 자체는 그대로이면서 요율만 바뀌었다는 것을 함께 증명한다.
    _unfreeze()
    _, dev2, contest2, _ = _ready_for_payout(
        client, category, landing_type, dev_uid="dev-330", prize=250_001
    )
    requested2 = _request_payout(client, dev2, contest2["id"])
    payout2 = Payout.objects.get(idempotency_key=requested2["idempotency_key"])
    assert payout2.withholding_tax_amount == 250_001 * 330 // 10_000
    assert payout2.withholding_exempt is False
    assert payout2.withholding_tax_bps == 330


# --- Seller 등록 — 지급 확정 후 등록과 두 대기의 구분 (#50, ADR-0020) -------------


@pytest.mark.django_db
def test_second_payout_reuses_seller_id_and_does_not_reregister(
    client, category, landing_type
):
    """sellerId가 Developer에 남아 두 번째 Payout이 재등록하지 않는다(#50 AC)."""

    deadline = clock.now() + timedelta(hours=1)
    sponsor, contest_a = _publish_contest(
        client, category=category, deliverable_type=landing_type,
        sponsor_uid="sponsor-a", deadline_at=deadline,
    )
    dev = _verified_user(client, "dev-repeat", "dev-repeat-ci")
    submission_a = _submit(client, dev, contest_a["id"])
    _close_contest(client, contest_a, deadline=deadline)
    _award(client, sponsor, contest_a["id"], submission_a["id"])
    _accept_handover(client, sponsor, contest_a["id"])

    requested_a = _request_payout(client, dev, contest_a["id"])
    _confirm_payout(client, dev, requested_a["idempotency_key"])

    payout_a = Payout.objects.get(idempotency_key=requested_a["idempotency_key"])
    developer_id = payout_a.handover.award.submission.contestsubmission.developer_id
    seller_after_first = Seller.objects.get(developer_id=developer_id)
    assert seller_after_first.status == Seller.Status.PARTIALLY_APPROVED
    first_seller_id = seller_after_first.seller_id

    # 같은 Developer가 두 번째 Contest도 이긴다. 첫 Contest를 마감시키며 시계를
    # 앞으로 감아 두었으므로(ClockOverride) 초기화하지 않으면 이 두 번째 마감이
    # 이미 지난 시각이 되어 제출 자체가 403으로 막힌다.
    ClockOverride.objects.filter(pk=1).delete()
    deadline2 = clock.now() + timedelta(hours=1)
    sponsor2, contest_b = _publish_contest(
        client, category=category, deliverable_type=landing_type,
        sponsor_uid="sponsor-b", deadline_at=deadline2,
    )
    submission_b = _submit(client, dev, contest_b["id"])
    _close_contest(client, contest_b, deadline=deadline2)
    _award(client, sponsor2, contest_b["id"], submission_b["id"])
    _accept_handover(client, sponsor2, contest_b["id"])

    requested_b = _request_payout(client, dev, contest_b["id"])
    # 두 번째 확정에 "거절" 시나리오를 실어 보내도 — 이미 부분 승인된 Seller가
    # 있으므로 재등록 자체가 일어나지 않아 이 값은 무시되고 곧장 신원 대기로
    # 넘어간다.
    resp = _confirm_payout(
        client, dev, requested_b["idempotency_key"], seller_simulate="rejected"
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_identity_pending"

    assert Seller.objects.filter(developer_id=developer_id).count() == 1
    seller_after_second = Seller.objects.get(developer_id=developer_id)
    assert seller_after_second.seller_id == first_seller_id
    assert seller_after_second.status == Seller.Status.PARTIALLY_APPROVED


# --- Operator 표면 — 두 대기 중 어느 쪽인지 조회 (#50 AC) -------------------------


@pytest.mark.django_db
def test_operator_sees_which_payouts_are_blocked_on_seller_vs_identity(
    client, category, landing_type
):
    sponsor, dev1, contest1, submission1 = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-op-1", dev_uid="dev-op-1"
    )
    requested1 = _request_payout(client, dev1, contest1["id"])
    _confirm_payout(client, dev1, requested1["idempotency_key"], seller_simulate="review_required")

    # 첫 Contest를 마감시키며 시계를 앞으로 감아 두었으므로(ClockOverride)
    # 초기화하지 않으면 두 번째 Contest의 마감이 이미 지난 시각이 된다.
    ClockOverride.objects.filter(pk=1).delete()
    _sponsor2, dev2, contest2, _submission2 = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-op-2", dev_uid="dev-op-2"
    )
    requested2 = _request_payout(client, dev2, contest2["id"])
    _confirm_payout(client, dev2, requested2["idempotency_key"])  # identity_pending

    operator = _operator_client()

    seller_blocked = operator.get("/api/operator/payouts?blocked_on=seller")
    assert seller_blocked.status_code == 200
    seller_keys = {row["idempotency_key"] for row in _queue_rows(seller_blocked)}
    assert requested1["idempotency_key"] in seller_keys
    assert requested2["idempotency_key"] not in seller_keys
    seller_row = next(
        row for row in _queue_rows(seller_blocked) if row["idempotency_key"] == requested1["idempotency_key"]
    )
    assert seller_row["blocked_on"] == "seller"
    assert seller_row["seller_status"] == "under_review"

    identity_blocked = operator.get("/api/operator/payouts?blocked_on=identity")
    assert identity_blocked.status_code == 200
    identity_keys = {row["idempotency_key"] for row in _queue_rows(identity_blocked)}
    assert requested2["idempotency_key"] in identity_keys
    assert requested1["idempotency_key"] not in identity_keys


# --- 주민등록번호가 새는 자리 (#74) -------------------------------------------
#
# 이 값은 저장할 때 암호화된다(위 테스트가 확인한다). 하지만 **저장에 이르지
# 못한 요청**이 남는 자리가 두 곳 더 있다: 검증 실패 응답과 로그. pydantic 은
# 기본적으로 검증 오류에 `input` 을 담고, django-ninja 는 그것을 그대로
# `detail` 로 내보낸다 — 사용자가 자릿수를 틀리는 순간 주민등록번호 전체가
# 응답 본문에, 그리고 그 응답을 찍는 어떤 로그에든 들어간다.


# --- 어댑터 선택이 resolve_adapter를 쓴다 (#83) --------------------------------


class _DottedPathTestPayoutAdapter(FakePayoutAdapter):
    """`PAYOUT_ADAPTER_MODE`에 dotted path로 지목됐을 때 실제로 이 클래스가
    쓰인다는 것을 증명하기 위한 테스트 전용 더블(#83).

    `FakePayoutAdapter`의 기본 시나리오(`simulate=None`)는 즉시 "paid"를
    돌려주는데, 이 더블은 그와 반대로 항상 "failed"를 돌려준다 — 그래서
    `simulate`를 전혀 넘기지 않은 confirm 호출이 실패로 끝나면, `resolve_adapter`가
    "fake" 별칭이 아니라 이 dotted path를 실제로 import해 썼다는 것을 HTTP 응답
    본문만으로 확인할 수 있다.
    """

    def confirm(self, request, *, simulate: str | None = None):
        from payouts.adapters import VendorResult

        return VendorResult(status="failed")


class _DottedPathTestSellerAdapter(FakeSellerAdapter):
    """`SELLER_ADAPTER_MODE`에 dotted path로 지목됐을 때 실제로 이 클래스가
    쓰인다는 것을 증명하기 위한 테스트 전용 더블(#83).

    `FakeSellerAdapter`의 나머지 동작(부분 승인/한도 초과/심사 필요/거절
    시나리오)은 그대로 물려받고, `seller_id`에만 이 클래스만 낼 수 있는 마커를
    남긴다 — `SELLER_ADAPTER_MODE="fake"`였다면 절대 나올 수 없는 값이므로,
    DB에 저장된 값만으로 `resolve_adapter`가 이 dotted path를 실제로 import해
    썼다는 것을 확인할 수 있다.
    """

    def register(self, registration, *, simulate: str | None = None) -> SellerRegistrationResult:
        result = super().register(registration, simulate=simulate)
        return SellerRegistrationResult(
            seller_id=f"dotted-path-marker-{registration.ref_seller_id.rsplit('-', 1)[-1]}",
            status=result.status,
            weekly_limit_amount=result.weekly_limit_amount,
        )


# --- #57: Seller.Status.APPROVAL_REQUIRED / APPROVED -----------------------------------


@pytest.mark.django_db
def test_second_payout_does_not_reregister_when_seller_is_approved(client, category, landing_type):
    """READY_STATUSES는 PARTIALLY_APPROVED뿐 아니라 APPROVED도 포함한다 — 이미
    APPROVED인 Seller는 두 번째 Payout에서도 재등록하지 않는다."""

    deadline = clock.now() + timedelta(hours=1)
    sponsor, contest_a = _publish_contest(
        client, category=category, deliverable_type=landing_type,
        sponsor_uid="sponsor-approved", deadline_at=deadline, prize=1_000_000,
    )
    dev = _verified_user(client, "dev-approved", "dev-approved-ci")
    submission_a = _submit(client, dev, contest_a["id"])
    _close_contest(client, contest_a, deadline=deadline)
    _award(client, sponsor, contest_a["id"], submission_a["id"])
    _accept_handover(client, sponsor, contest_a["id"])
    requested_a = _request_payout(client, dev, contest_a["id"])
    _confirm_payout(client, dev, requested_a["idempotency_key"], seller_simulate="approved")

    payout_a = Payout.objects.get(idempotency_key=requested_a["idempotency_key"])
    developer_id = payout_a.handover.award.submission.contestsubmission.developer_id
    seller_id_after_first = Seller.objects.get(developer_id=developer_id).seller_id

    ClockOverride.objects.filter(pk=1).delete()
    deadline2 = clock.now() + timedelta(hours=1)
    sponsor_b, contest_b = _publish_contest(
        client, category=category, deliverable_type=landing_type,
        sponsor_uid="sponsor-approved-2", deadline_at=deadline2, prize=1_000_000,
    )
    submission_b = _submit(client, dev, contest_b["id"])
    _close_contest(client, contest_b, deadline=deadline2)
    _award(client, sponsor_b, contest_b["id"], submission_b["id"])
    _accept_handover(client, sponsor_b, contest_b["id"])
    requested_b = _request_payout(client, dev, contest_b["id"])

    # "rejected"를 넘겨도 이미 APPROVED인 Seller는 어댑터를 다시 부르지 않으므로
    # 여전히 즉시 확정된다 — ensure_seller_registered가 READY_STATUSES에서
    # 곧바로 반환한다는 것을 증명한다.
    resp = _confirm_payout(client, dev, requested_b["idempotency_key"], seller_simulate="rejected")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_identity_pending"
    assert body["seller_status"] == "approved"

    seller_id_after_second = Seller.objects.get(developer_id=developer_id).seller_id
    assert seller_id_after_second == seller_id_after_first


# --- #57/#168: 연락처(전화번호·이메일) 제출 --------------------------------------------


def _submit_seller_contact(client, dev, idempotency_key, *, phone_number=None, email=None):
    body = {}
    if phone_number is not None:
        body["phone_number"] = phone_number
    if email is not None:
        body["email"] = email
    return client.post(
        f"{PAYOUTS_URL}/{idempotency_key}/seller-contact",
        data=body,
        content_type="application/json",
        **_auth_header(dev["access"]),
    )


# --- #57: 실물 토스 웹훅 --------------------------------------------------------------


_TEST_TOSS_SECURE_KEY = "b" * 64  # 64자 hex 더미 — 실제 TOSS_API_SECURE_KEY와 같은 형식.


def _sign_toss_webhook(*, payload: bytes, transmission_time: str) -> str:
    """`payouts.adapters_toss.verify_toss_webhook_signature`가 검증하는 것과
    같은 스킴으로, 테스트가 실제 토스인 척 서명을 만든다.

    secure_key는 hex 디코드한 32바이트를 HMAC 키로 쓴다(코드리뷰 지적 11) —
    JWE 암호화와 같은 해석이다.
    """

    import base64

    secure_key = settings.TOSS_API_SECURE_KEY
    digest = hmac.new(
        bytes.fromhex(secure_key),
        f"{payload.decode()}:{transmission_time}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return f"v1:{base64.b64encode(digest).decode()}"


# --- 코드리뷰 후속(#57 2차) -------------------------------------------------------


class _TransferFailsOnceSellerReadyPayoutAdapter(FakePayoutAdapter):
    """실물 TossPayoutAdapter.confirm()의 두 갈래 동작을 재현하는 테스트
    더블 -- Seller가 아직 READY가 아니면(내부 확정 단계) 항상 "paid"를
    돌려주지만, Seller가 READY가 된 뒤(실이체를 실제로 시도하는 단계)에는
    항상 "failed"를 돌려준다. #57 코드리뷰 지적 1(실이체가 실패했는데도
    status만 보고 CONFIRMED로 잘못 전이하던 버그)을 검증하는 데 쓴다."""

    def confirm(self, request, *, simulate: str | None = None):
        from payouts.adapters import VendorResult

        # 수취인(request.seller_id)이 없으면 내부 확정 "paid", 있으면 실이체 거절 "failed".
        return VendorResult(status="failed" if request.seller_id else "paid")


class _AlwaysFailingSellerAdapter(FakeSellerAdapter):
    """실물 어댑터의 5xx/네트워크 장애를 흉내내는 테스트 더블(#57 코드리뷰
    지적 3/6) -- register()가 항상 SellerError를 던진다."""

    def register(self, registration, *, simulate: str | None = None):
        from payouts.adapters import SellerError

        raise SellerError("fake vendor 5xx")


class _TransferStaysPendingPayoutAdapter(FakePayoutAdapter):
    """수취인이 있으면 실이체가 영원히 pending 인 더블 -- 확정된 뒤 뒤늦게 웹훅으로 결과가
    도착하는 경로를 재현한다."""

    def confirm(self, request, *, simulate: str | None = None):
        from payouts.adapters import PayoutTimeoutError, VendorResult

        if not request.seller_id:
            return VendorResult(status="paid")
        raise PayoutTimeoutError("fake pending forever")

    def query_status(self, request):
        from payouts.adapters import VendorResult

        return VendorResult(status="pending")


# --- 코드리뷰 후속(#57 3차) -------------------------------------------------------


class _CountingPayoutAdapter(FakePayoutAdapter):
    """confirm() 호출 횟수를 센다 -- resolve_adapter가 dotted path마다 매번 새
    인스턴스를 만들기 때문에 클래스 속성(인스턴스가 아니라)에 누적한다(#57
    코드리뷰 지적 2, 3차 -- 이미 COMPLETED인 Payout에 다시 confirm()을
    부르면 안 된다는 것을 호출 횟수로 직접 증명한다)."""

    call_count = 0

    def confirm(self, request, *, simulate: str | None = None):
        from payouts.adapters import VendorResult

        type(self).call_count += 1
        return VendorResult(status="paid")


# --- 코드리뷰 후속(#57 4차) -------------------------------------------------------


_R4_SECURE_KEY_HEX = "c" * 64


@pytest.mark.django_db
class _VendorNoLongerRecognizesSellerAdapter(FakeSellerAdapter):
    """벤더가 우리 seller_id를 더는 인식하지 못하는 상황(GET 404)을 흉내내는
    테스트 더블(#57 코드리뷰 지적 6, 4차) -- register()를 몇 번을 다시
    불러도 항상 "pending"과 빈 seller_id를 돌려준다."""

    def register(self, registration, *, simulate: str | None = None):
        return SellerRegistrationResult(seller_id="", status="pending", weekly_limit_amount=None)


# --- 코드리뷰 후속(#57 5차) — attempt를 벤더 거래의 유일한 키로 끝까지 끌고 간다 ------
#
# 5차 코드리뷰의 성공 기준: "어떤 진입 경로 조합으로도 한 attempt에 벤더 POST가
# 한 번만 나가고, 그 결과가 정확히 그 attempt에 기록되며, 실패·중단 어느 쪽이든
# 회복 가능한 상태로 끝나는 것." 아래 세 테스트가 각각 재시도(attempt 증가),
# 웹훅 재전송(낡은 attempt 배달), 중단된 클레임(벤더에 닿기도 전에 끊긴 요청)을
# 다룬다 — 4차의 "두 경로가 동시에 발사돼도 requests.post가 한 번" 테스트를
# 그대로 넓힌 것이다.


# --- #91: 지급 화면·운영자 큐 정리 — #57 이 의도적으로 남긴 것들 ------------------


@pytest.fixture
def one_payout_in_the_operator_queue(db, client, category, landing_type):
    """질의 수를 처음 세는 상태(큐에 지급 하나)는 준비다 — 시험 본문의 CPU 한도 밖에서
    HTTP 로 만든다(#701)."""

    _sponsor1, dev1, contest1, _s1 = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-nplus1-1", dev_uid="dev-nplus1-1"
    )
    requested1 = _request_payout(client, dev1, contest1["id"])
    _confirm_payout(client, dev1, requested1["idempotency_key"], seller_simulate="review_required")
    return _operator_client(username="payouts-op-nplus1")


@pytest.mark.django_db
def test_operator_payout_queue_does_not_query_per_row(
    client, category, landing_type, one_payout_in_the_operator_queue
):
    """운영자 지급 큐는 행이 늘어도 질의 수가 늘지 않는다 (#91).

    `hold_of` 는 「조회를 내지 않는다 — 호출부가 Seller 와 신원 제출 여부를 미리
    가져온다」고 못 박아 두었는데(`payouts/progress.py`), 이 큐만 그 규율을 지키지
    않아 행마다 Seller 1회 + TaxIdentity 1회를 쳤다. 홈이 세 큐를 병렬로 부르므로
    그대로 3배가 된다.
    """

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    operator = one_payout_in_the_operator_queue

    with CaptureQueriesContext(connection) as one_row:
        resp = operator.get("/api/operator/payouts")
        assert resp.status_code == 200
    assert len(_queue_rows(resp)) == 1

    ClockOverride.objects.filter(pk=1).delete()
    _sponsor2, dev2, contest2, _s2 = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-nplus1-2", dev_uid="dev-nplus1-2"
    )
    requested2 = _request_payout(client, dev2, contest2["id"])
    _confirm_payout(client, dev2, requested2["idempotency_key"])  # identity_pending

    ClockOverride.objects.filter(pk=1).delete()
    _sponsor3, dev3, contest3, _s3 = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-nplus1-3", dev_uid="dev-nplus1-3"
    )
    requested3 = _request_payout(client, dev3, contest3["id"])
    _confirm_payout(client, dev3, requested3["idempotency_key"], seller_simulate="rejected")

    with CaptureQueriesContext(connection) as three_rows:
        resp = operator.get("/api/operator/payouts")
        assert resp.status_code == 200
    assert len(_queue_rows(resp)) == 3

    assert len(three_rows) == len(one_row), (
        "행이 1개에서 3개로 늘었는데 질의 수가 늘었다 — 행마다 조회하고 있다.\n"
        + "\n".join(q["sql"][:160] for q in three_rows)
    )


class _CountingSellerAdapter(FakeSellerAdapter):
    """`register()` 호출 횟수를 세는 테스트 전용 더블 (#91).

    등록이 READY 로 끝나지 않는 시나리오를 골라(`approval_required`)
    `ensure_seller_registered` 의 조기 반환에 걸리지 않게 한다 — 그래야
    「Payout 마다 벤더를 부른다」가 실제로 드러난다.
    """

    calls: list[str] = []

    def register(self, registration, *, simulate: str | None = None) -> SellerRegistrationResult:
        type(self).calls.append(registration.ref_seller_id)
        return super().register(registration, simulate="approval_required")


@pytest.mark.django_db
def test_submit_seller_contact_calls_the_vendor_once_no_matter_how_many_payouts(
    client, category, landing_type
):
    """연락처 제출 한 번이 Payout 개수만큼 벤더를 부르지 않는다 (#91, #168).

    Seller 는 Developer 단위 개념이라 등록도 한 번이면 된다. 그런데
    `submit_seller_contact` 은 대기 중인 Payout 마다 `retry_seller_registration` 을
    불렀고, 그 각각이 `ensure_seller_registered` 를 거쳐 최대 30초짜리 벤더 호출을
    했다 — 몫이 여럿인 Developer 의 제출 요청은 워커 타임아웃을 넘긴다.
    `advance_seller_pending_payouts` 가 이미 쓰는 모양(등록은 밖에서 한 번, 루프는
    `register_seller=False`)을 따른다.
    """

    _CountingSellerAdapter.calls = []

    with override_settings(SELLER_ADAPTER_MODE="payouts.tests.test_payouts._CountingSellerAdapter"):
        sponsor1, dev, contest1, _s1 = _ready_for_payout(
            client, category, landing_type, sponsor_uid="sponsor-phone-1", dev_uid="dev-phone-1"
        )
        requested1 = _request_payout(client, dev, contest1["id"])
        _confirm_payout(client, dev, requested1["idempotency_key"])

        ClockOverride.objects.filter(pk=1).delete()
        _sponsor2, dev_again, contest2, _s2 = _ready_for_payout(
            client, category, landing_type, sponsor_uid="sponsor-phone-2", dev_uid="dev-phone-1"
        )
        requested2 = _request_payout(client, dev_again, contest2["id"])
        _confirm_payout(client, dev_again, requested2["idempotency_key"])

        # 둘 다 Seller 대기에 걸려 있다 — 여기까지가 준비다.
        assert Payout.objects.filter(status=Payout.Status.CONFIRMED_SELLER_PENDING).count() == 2

        _CountingSellerAdapter.calls = []
        resp = client.post(
            f"{PAYOUTS_URL}/{requested1['idempotency_key']}/seller-contact",
            data={"phone_number": "01012345678"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    assert resp.status_code == 200, resp.content
    assert len(_CountingSellerAdapter.calls) == 1, (
        f"Payout 2건에 벤더 등록 호출이 {len(_CountingSellerAdapter.calls)}회 났다 — "
        "Seller 는 Developer 단위라 한 번이면 된다."
    )


# --- #149: 좁히기를 SQL 로 내린다 --------------------------------------------------


def _clone_blocked_payouts(count: int, *, contest_id: int, developer, status: str) -> list[Payout]:
    """막혀 있는 Payout 을 `count` 개 더 만든다 — 페이지네이션과 질의 수를 보기 위한
    부피용이다.

    HTTP 흐름(`_ready_for_payout`)을 스물몇 번 다시 태울 이유가 없다 — 여기서 확인할
    것은 개최·심사·선정이 아니라 **큐가 어떻게 좁히고 자르는가**다. 픽스처는 ORM 으로,
    단언은 HTTP 로(`test_contest_listing._publish` 와 같은 관용구).
    """

    from awards.models import Award
    from contests.models import Contest, ContestSubmission
    from handovers.models import Handover
    from submissions.models import Submission

    template = Contest.objects.get(id=contest_id)
    deliverable_types = list(template.deliverable_types.all())
    made: list[Payout] = []
    for index in range(count):
        contest = Contest.objects.create(
            sponsor=template.sponsor,
            title=f"{template.title} 사본 {index}",
            category=template.category,
            prize=template.prize,
            deadline_at=template.deadline_at,
            status=Contest.Status.CLOSED,
        )
        contest.deliverable_types.set(deliverable_types)
        submission = ContestSubmission.objects.create(
            user=developer.user,
            product=Submission.Product.CONTEST,
            contest=contest,
            developer=developer,
        )
        award = Award.objects.create(
            contest=contest, submission=submission, awarded_at=clock.now()
        )
        handover = Handover.objects.create(
            award=award,
            status=Handover.Status.RELEASED,
            release_deadline_at=clock.now() + timedelta(days=7),
        )
        made.append(
            Payout.objects.create(
                handover=handover,
                prize_amount=1_000_000,
                platform_fee_amount=100_000,
                withholding_tax_amount=44_000,
                net_amount=856_000,
                platform_fee_bps=1_000,
                withholding_tax_bps=440,
                status=status,
            )
        )
    return made


@pytest.mark.django_db
def test_operator_queue_ignores_payouts_that_are_not_blocked_at_all(
    client, category, landing_type
):
    """막혀 있지 않은 Payout 은 큐의 질의에도 응답에도 없다 (#149).

    이전에는 `Payout` 테이블 전체를 가져온 뒤 파이썬 루프가 걸렀다 — 아직
    REQUESTED 이거나 이미 CONFIRMED 인 행까지 전부 DB 에서 끌어와 Seller 를 찾고
    나서야 버렸다. 확정되지 않은 지급이 쌓일수록 운영자 홈이 느려지는데, 그 행들은
    운영자가 볼 것이 아니다.
    """

    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-1", dev_uid="dev-149-1"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer

    operator = _operator_client(username="payouts-op-149-1")
    with CaptureQueriesContext(connection) as before:
        resp = operator.get("/api/operator/payouts")
    assert [row["idempotency_key"] for row in _queue_rows(resp)] == [requested["idempotency_key"]]

    # 막혀 있지 않은 것들을 잔뜩 심는다 — 확정 전(REQUESTED)과 이미 끝난 것(CONFIRMED).
    _clone_blocked_payouts(
        10, contest_id=contest["id"], developer=developer, status=Payout.Status.REQUESTED
    )
    _clone_blocked_payouts(
        10, contest_id=contest["id"], developer=developer, status=Payout.Status.CONFIRMED
    )

    with CaptureQueriesContext(connection) as after:
        resp = operator.get("/api/operator/payouts")
    assert [row["idempotency_key"] for row in _queue_rows(resp)] == [requested["idempotency_key"]]
    assert resp.json()["count"] == 1, "막히지 않은 20건이 건수에 섞였다"
    assert len(after) == len(before), (
        "막혀 있지 않은 Payout 20건을 심었더니 질의 수가 달라졌다 — 큐가 그것들까지 "
        "가져오고 있다.\n" + "\n".join(q["sql"][:200] for q in after)
    )


@pytest.mark.django_db
def test_operator_queue_filter_narrows_the_query_not_just_the_response(
    client, category, landing_type
):
    """`blocked_on=identity` 가 DB 에서 오는 행 수를 실제로 줄인다 (#149).

    파이썬 `continue` 로 거를 때는 필터를 줘도 질의가 그대로였다 — 「지금 내가 처리할
    것은 어느 쪽인가」에 답하는 화면이 어느 쪽을 골라도 같은 비용을 냈다.
    """

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-2", dev_uid="dev-149-2"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        5,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_IDENTITY_PENDING,
    )

    operator = _operator_client(username="payouts-op-149-2")

    everything = operator.get("/api/operator/payouts")
    assert everything.json()["count"] == 6

    identity_only = operator.get("/api/operator/payouts?blocked_on=identity")
    assert identity_only.json()["count"] == 5
    assert requested["idempotency_key"] not in {
        row["idempotency_key"] for row in _queue_rows(identity_only)
    }

    seller_only = operator.get("/api/operator/payouts?blocked_on=seller")
    assert seller_only.json()["count"] == 1
    assert [row["idempotency_key"] for row in _queue_rows(seller_only)] == [
        requested["idempotency_key"]
    ]


@pytest.mark.django_db
def test_operator_queue_pages_without_losing_or_repeating_a_row(client, category, landing_type):
    """페이지가 갈려도 빠지거나 겹치는 행이 없다 (#149).

    `created_at` 만으로 정렬하면 같은 시각의 두 행 순서를 DB 가 보장할 이유가 없고,
    그러면 **같은 Payout 이 두 페이지에 나오고 다른 하나는 어느 페이지에도 안
    나온다**(#39 가 공개 목록에서 겪은 그것). 운영자 큐에서 그 누락은 「처리해야 할
    것을 못 본다」다 — 그래서 픽스처의 `created_at` 을 일부러 같은 값으로 맞춘다.
    """

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-3", dev_uid="dev-149-3"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        24,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )
    same_moment = clock.now()
    Payout.objects.all().update(created_at=same_moment)

    operator = _operator_client(username="payouts-op-149-3")

    first = operator.get("/api/operator/payouts")
    assert first.json()["count"] == 25
    first_keys = [row["idempotency_key"] for row in _queue_rows(first)]
    assert len(first_keys) == 20, "한 페이지가 20행이어야 한다"

    # 다음 묶음은 「마지막으로 본 행 다음부터」다(#151) — 「2페이지」가 아니다.
    second = operator.get(f"/api/operator/payouts?after={first.json()['next']}")
    second_keys = [row["idempotency_key"] for row in _queue_rows(second)]
    assert len(second_keys) == 5

    assert not set(first_keys) & set(second_keys), "같은 행이 두 페이지에 나왔다"
    assert len(set(first_keys) | set(second_keys)) == 25, "어느 페이지에도 없는 행이 있다"


@pytest.mark.django_db
def test_operator_queue_counts_answer_without_sending_the_rows(client, category, landing_type):
    """홈의 배지 숫자를 목록을 받아 세지 않는다 (#149) — 한 요청, 행 0개."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-4", dev_uid="dev-149-4"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        3,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_IDENTITY_PENDING,
    )
    # 막혀 있지 않은 것은 세지 않는다.
    _clone_blocked_payouts(
        7, contest_id=contest["id"], developer=developer, status=Payout.Status.REQUESTED
    )

    operator = _operator_client(username="payouts-op-149-4")
    resp = operator.get("/api/operator/payouts/counts")

    assert resp.status_code == 200, resp.content
    assert resp.json() == {"identity": 3, "seller": 1, "transfer": 0, "operator": 0}


@pytest.mark.django_db
def test_operator_queue_rejects_an_unknown_blocked_on_instead_of_saying_zero(
    client, category, landing_type
):
    """알 수 없는 `blocked_on` 은 빈 큐가 아니라 422 다 (#149).

    빈 큐는 「처리할 것이 없다」는 뜻이라, 오타 하나가 그렇게 읽히면 운영자가 밀린
    일을 못 본 채 지나간다(`contests.api.list_contests` 와 같은 규율).
    """

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-5", dev_uid="dev-149-5"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    operator = _operator_client(username="payouts-op-149-5")
    resp = operator.get("/api/operator/payouts?blocked_on=selller")

    assert resp.status_code == 422, resp.content


@pytest.mark.django_db
def test_operator_queue_resolves_seller_and_identity_for_the_distribution_path_too(
    client, category, landing_type
):
    """Seller·신원 주석이 두 지급 경로 모두에서 풀린다 (#149).

    `Payout` 은 Handover(Award 경로)나 DistributionShare(무응답 1/N 배분 경로) 중
    하나를 가리킨다. `with_hold_facts` 는 Developer 를 그 둘 중 채워진 쪽으로 찾는데,
    한쪽만 맞춰 두면 다른 경로의 Payout 은 Seller 가 있어도 NULL 로 읽혀 늘 「등록
    대기」로 분류된다 — 조용히 틀린 큐가 된다.
    """

    from contests.models import ContestSubmission
    from distributions.models import Distribution, DistributionShare
    from submissions.models import Submission

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-149-6", dev_uid="dev-149-6"
    )
    requested = _request_payout(client, dev, contest["id"])
    # Seller 를 READY 로 만들어 둔다 — 그래야 「seller 가 아니라 transfer」라는 구별이
    # 주석이 실제로 풀렸을 때만 나온다.
    _confirm_payout(client, dev, requested["idempotency_key"])
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    assert Seller.objects.get(developer=developer).status in Seller.READY_STATUSES

    # 배분은 **다른** Contest 에서 일어난다 — 같은 Developer 가 한 Contest 에 두 번
    # 제출할 수는 없다(unique_submission_per_contest_developer).
    template = Contest.objects.get(id=contest["id"])
    contest_row = Contest.objects.create(
        sponsor=template.sponsor,
        title="배분 경로 공모전",
        category=template.category,
        prize=template.prize,
        deadline_at=template.deadline_at,
        status=Contest.Status.CLOSED,
    )
    contest_row.deliverable_types.set(template.deliverable_types.all())
    distribution = Distribution.objects.create(
        contest=contest_row,
        cutline_percentage=0,
        total_prize=1_000_000,
        qualifying_count=1,
        share_amount=1_000_000,
    )
    share_submission = ContestSubmission.objects.create(
        user=developer.user,
        product=Submission.Product.CONTEST,
        contest=contest_row,
        developer=developer,
    )
    share = DistributionShare.objects.create(
        distribution=distribution, submission=share_submission, amount=1_000_000
    )
    distribution_payout = Payout.objects.create(
        distribution_share=share,
        prize_amount=1_000_000,
        platform_fee_amount=100_000,
        withholding_tax_amount=44_000,
        net_amount=856_000,
        platform_fee_bps=1_000,
        withholding_tax_bps=440,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )

    operator = _operator_client(username="payouts-op-149-6")
    resp = operator.get("/api/operator/payouts?blocked_on=transfer")

    keys = {row["idempotency_key"] for row in _queue_rows(resp)}
    assert str(distribution_payout.idempotency_key) in keys, (
        "Distribution 경로의 Payout 에서 Seller 상태가 안 풀렸다 — READY 인데 "
        "seller 대기로 분류됐다"
    )


# --- #151: 커서 페이지네이션 --------------------------------------------------------


@pytest.mark.django_db
def test_operator_queue_does_not_repeat_or_lose_a_row_when_the_list_grows(
    client, category, landing_type
):
    """1페이지를 받은 뒤 목록이 자라도 같은 행이 두 번 나오거나 빠지지 않는다 (#151).

    오프셋(`?page=N`)이던 시절에는 **머리 쪽에서** 새 행이 하나만 생겨도 경계가 한 칸
    밀려서, 2페이지가 1페이지의 마지막 행을 다시 돌려주고 원래 그 자리에 와야 했던 행은
    어느 페이지에도 안 나왔다. 운영자 큐는 스캔이 60초마다 Payout 을 확정하므로 「더 보기」를
    누르는 그 몇 초 사이에 실제로 일어난다.
    """

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-151-1", dev_uid="dev-151-1"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        24,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )

    operator = _operator_client(username="payouts-op-151-1")

    first = operator.get("/api/operator/payouts")
    assert first.status_code == 200, first.content
    first_body = first.json()
    first_keys = [row["idempotency_key"] for row in first_body["items"]]
    assert len(first_keys) == 20
    assert first_body["next"], "더 있는데 다음 커서를 주지 않았다"

    # **여기서 목록이 자란다** — 머리 쪽에 새 행이 셋 생긴다(스캔이 하는 일 그대로).
    _clone_blocked_payouts(
        3,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )

    second = operator.get(f"/api/operator/payouts?after={first_body['next']}")
    assert second.status_code == 200, second.content
    second_keys = [row["idempotency_key"] for row in second.json()["items"]]

    assert not set(first_keys) & set(second_keys), (
        "목록이 자란 뒤 2페이지가 1페이지의 행을 다시 돌려줬다"
    )
    # 1페이지 이후로 밀린 다섯(25건 중 나머지)은 그대로 나온다 — 새로 생긴 셋은 이미 지나간
    # 커서보다 앞이라 나오지 않는 것이 옳다(그건 다음 조회의 몫이다).
    assert len(second_keys) == 5, second_keys


@pytest.mark.django_db
def test_operator_queue_walks_every_blocked_row_exactly_once(client, category, landing_type):
    """끝까지 넘기면 그 시점에 막혀 있던 모든 행이 정확히 한 번씩 나온다 (#151)."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-151-2", dev_uid="dev-151-2"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        44,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )
    # 같은 시각이 섞여도 흔들리지 않아야 한다 — 정렬 마지막 키가 id 인 이유다.
    Payout.objects.all().update(created_at=clock.now())

    operator = _operator_client(username="payouts-op-151-2")

    seen: list[str] = []
    cursor = None
    for _ in range(10):  # 45건이면 세 번이면 끝난다 — 넉넉히 두고 무한 루프만 막는다
        url = "/api/operator/payouts" + (f"?after={cursor}" if cursor else "")
        body = operator.get(url).json()
        seen.extend(row["idempotency_key"] for row in body["items"])
        cursor = body["next"]
        if cursor is None:
            break

    assert cursor is None, "끝까지 못 갔다"
    assert len(seen) == 45, len(seen)
    assert len(set(seen)) == 45, "같은 행이 두 번 나왔다"
    assert set(seen) == set(
        str(key) for key in Payout.objects.values_list("idempotency_key", flat=True)
    )


@pytest.mark.django_db
def test_operator_queue_still_reports_the_total_count(client, category, landing_type):
    """전체 건수는 그대로 전체 건수다 (#151) — 커서로 바꾸면서 「막혀 있는 지급 N건」을
    잃지 않는다. 홈 배지와 이 숫자가 맞는다는 단언이 그 위에 서 있다."""

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-151-3", dev_uid="dev-151-3"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    developer = Payout.objects.get(idempotency_key=requested["idempotency_key"]).developer
    _clone_blocked_payouts(
        24,
        contest_id=contest["id"],
        developer=developer,
        status=Payout.Status.CONFIRMED_SELLER_PENDING,
    )

    operator = _operator_client(username="payouts-op-151-3")
    body = operator.get("/api/operator/payouts").json()

    assert body["count"] == 25
    assert len(body["items"]) == 20


@pytest.mark.django_db
def test_operator_queue_rejects_a_cursor_it_cannot_read(client, category, landing_type):
    """읽을 수 없는 커서는 조용히 처음부터가 아니라 422 다 (#151).

    조용히 1페이지를 돌려주면 「더 보기」를 눌렀는데 목록이 처음으로 되돌아간 화면이 되고,
    운영자는 무엇을 봤고 무엇을 못 봤는지 알 수 없게 된다.
    """

    sponsor, dev, contest, submission = _ready_for_payout(
        client, category, landing_type, sponsor_uid="sponsor-151-4", dev_uid="dev-151-4"
    )
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    operator = _operator_client(username="payouts-op-151-4")
    resp = operator.get("/api/operator/payouts?after=not-a-cursor")

    assert resp.status_code == 422, resp.content


# --- #170: 모르는 참조는 404 가 아니라 200 이다 -------------------------------------
#
# dev 와 staging 이 같은 토스 상점의 웹훅을 나눠 받는다(실측: 두 환경이 같은
# 보안 키로 서명한 요청을 둘 다 통과시킨다). 그러면 모든 이벤트가 양쪽에 다 가고
# 그 Payout 은 한쪽 DB 에만 있다 — 없는 쪽이 404 를 내면 벤더는 「전달 실패」로
# 보고 재전송하는데, 재전송해도 그 키는 영원히 없으니 무한히 반복된다. 그
# 재전송 로그는 진짜 결함과 같은 모양이라 원인을 가린다.


@pytest.mark.django_db
def test_toss_payout_webhook_answers_200_for_an_unknown_idempotency_key(client):
    """서명은 맞는데 그 idempotency_key 가 우리 DB 에 없다 — 「내 것이 아니다」다."""

    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {"refPayoutId": f"{uuid.uuid4()}-1", "status": "COMPLETED"},
        }
    ).encode("utf-8")
    transmission_time = "2024-01-01T00:00:00+09:00"

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=_sign_toss_webhook(
                payload=payload, transmission_time=transmission_time
            ),
        )

    assert resp.status_code == 200
    assert resp.json()["received"] is True


@pytest.mark.django_db
def test_toss_payout_webhook_answers_200_for_an_unknown_vendor_payout_id(client):
    """refPayoutId 가 읽히지 않아 벤더 식별자로 폴백했는데 그것도 모르는 값이다."""

    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {"refPayoutId": "읽을-수-없는-참조", "id": "someone-elses-payout", "status": "COMPLETED"},
        }
    ).encode("utf-8")
    transmission_time = "2024-01-01T00:00:00+09:00"

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=_sign_toss_webhook(
                payload=payload, transmission_time=transmission_time
            ),
        )

    assert resp.status_code == 200
    assert resp.json()["received"] is True


@pytest.mark.django_db
def test_toss_seller_webhook_answers_200_for_an_unknown_seller(client):
    payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": "codemit-developer-99999999",
                "id": "someone-elses-seller",
                "status": "APPROVAL_REQUIRED",
            },
        }
    ).encode("utf-8")
    transmission_time = "2024-01-01T00:00:00+09:00"

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=_sign_toss_webhook(
                payload=payload, transmission_time=transmission_time
            ),
        )

    assert resp.status_code == 200
    assert resp.json()["received"] is True


@pytest.mark.django_db
def test_unknown_reference_does_not_weaken_signature_rejection(client):
    """모르는 참조에 200 을 주는 것이 위조 방어를 낮추지 않는다 — 서명이 먼저다.

    이 둘이 갈리지 않으면 「200 으로 조용히 끝낸다」가 「누구나 아무 본문이나
    보내도 된다」가 된다(#9 리뷰 지적 2가 세운 순서: 서명은 DB 를 건드리기 전에).
    """

    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "data": {"refPayoutId": f"{uuid.uuid4()}-1", "status": "COMPLETED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME="2024-01-01T00:00:00+09:00",
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE="v1:d3Jvbmc=",
        )

    assert resp.status_code == 401


@pytest.mark.django_db
def test_toss_webhooks_still_reject_a_body_we_cannot_read(client):
    """형식 자체를 못 읽는 본문은 여전히 422 다 — 「모르는 참조」와 다르다.

    이쪽은 **우리 추정이 틀렸다**는 신호이고(#57: 본문 구조는 벤더 문서를
    최선으로 추정한 것이지 실물로 확인되지 않았다), 그 신호까지 200 으로
    덮으면 #97 이 확인하려는 바로 그것이 조용해진다.
    """

    transmission_time = "2024-01-01T00:00:00+09:00"
    # 봉투 자체가 우리가 모르는 모양이다(#173 이후 상태 객체는 `entityBody` 에 온다) —
    # 「우리 추정이 또 틀렸다」는 신호이므로 200 으로 덮지 않는다.
    payload = json.dumps({"eventType": "payout.changed", "data": {}}).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=_sign_toss_webhook(
                payload=payload, transmission_time=transmission_time
            ),
        )
    assert resp.status_code == 422

    payload = json.dumps(
        # 이쪽은 봉투는 맞고 **상태 문자열**을 모르는 경우다 — 그것도 422 다.
        {"eventType": "seller.changed", "entityBody": {"refSellerId": "codemit-developer-1", "status": "무슨상태"}}
    ).encode("utf-8")
    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=_sign_toss_webhook(
                payload=payload, transmission_time=transmission_time
            ),
        )
    assert resp.status_code == 422


@pytest.mark.django_db
def test_platform_policy_row_is_created_with_defaults_on_first_use(
    client, category, landing_type
):
    """PlatformPolicy 행이 없는 신선한 DB에서도 부팅과 첫 요청이 그냥
    동작한다(#75) — 행이 없으면 기본값으로 만들어진다."""

    from policies.models import PlatformPolicy

    assert PlatformPolicy.objects.count() == 0

    sponsor, dev, contest, submission = _ready_for_payout(client, category, landing_type)
    payout = _request_payout(client, dev, contest["id"])

    assert payout["platform_fee_amount"] == 100_000
    assert payout["withholding_tax_amount"] == 44_000

    policy = PlatformPolicy.objects.get(pk=1)
    assert policy.platform_fee_bps == 1000
    assert policy.withholding_tax_bps == 440


@pytest.mark.django_db
def test_invalid_policy_never_reaches_the_payout_request_path(
    client, category, landing_type
):
    """CheckConstraint가 막아 상한 초과 값이 애초에 저장되지 않으므로, 지급
    요청 경로가 (수정 전처럼) 중단된 트랜잭션 안에서 재조회하다
    TransactionManagementError로 원인이 덮이는 500을 만날 일이 없다 — 정상
    상태(1000/440)에서 지급 요청이 여전히 200대로 끝난다는 것으로 그 경로가
    깨지지 않았음을 확인한다."""

    from policies.models import PlatformPolicy

    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            PlatformPolicy.objects.create(pk=1, platform_fee_bps=12_000, withholding_tax_bps=440)

    # 위 시도가 거부되어 정책 행은 여전히 없다(또는 기본값이다) — 지급 요청은
    # 정상적으로 200대로 끝난다.
    assert not PlatformPolicy.objects.filter(pk=1).exists()

    sponsor, dev, contest, submission = _ready_for_payout(client, category, landing_type)
    payout = _request_payout(client, dev, contest["id"])
    assert payout["status"] == "requested"
