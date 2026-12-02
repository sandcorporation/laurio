"""결제 웹훅은 본문을 믿지 않고 실물 PG 에 다시 묻는다 (#1567, 키트 `payments` 대조).

서명이 맞아도 실물 PG 어댑터에서는 본문의 `status` 만으로 원장 분개를 남기지 않는다. Fake PG 는 웹훅이 먼저
도착하는 장애 흐름을 시험하려고 이 조회를 건너뛴다(`test_payments.py` 가 그 길을 지킨다).
"""

import pytest
from django.test import override_settings

from contests.models import Contest
from ledger.pg import PGError, PGTimeoutError
from payments.models import Payment, WebhookDelivery
from payments.tests.test_payments import (  # noqa: F401 — 시험 도우미·fixture 를 같이 쓴다
    _draft_contest,
    _initiate_payment,
    _send_webhook,
    category,
    landing_type,
)

_ADAPTER = "payments.tests.test_webhook_pg_refetch.RealLikePG"


class RealLikePG:
    """클래스 이름이 Fake 로 시작하지 않아 `is_fake_adapter_binding` 이 실물로 본다. 조회 결과만 시험이 정한다."""

    payment_state: str | RuntimeError | None = "pending"
    refund_state: str | RuntimeError | None = "pending"
    calls: list[tuple[str, str]] = []

    def request_payment(self, *, order_id, amount):  # pragma: no cover — 쓰지 않는다
        raise AssertionError

    def query_status(self, *, order_id):
        type(self).calls.append(("payment", order_id))
        if isinstance(type(self).payment_state, Exception):
            raise type(self).payment_state
        return type(self).payment_state

    def query_refund_status(self, *, order_id):
        type(self).calls.append(("refund", order_id))
        if isinstance(type(self).refund_state, Exception):
            raise type(self).refund_state
        return type(self).refund_state


@pytest.fixture(autouse=True)
def _reset_double():
    RealLikePG.payment_state = "pending"
    RealLikePG.refund_state = "pending"
    RealLikePG.calls = []
    yield


def _requested_payment(client, category, landing_type):
    access, contest = _draft_contest(client, category=category, deliverable_type=landing_type)
    payment = _initiate_payment(client, access, contest["id"])
    return contest["id"], payment["order_id"]


@pytest.mark.django_db
def test_real_pg_paid_webhook_is_applied_only_when_the_pg_says_paid(client, category, landing_type):
    contest_id, order_id = _requested_payment(client, category, landing_type)
    RealLikePG.payment_state = "paid"

    with override_settings(PAYMENT_ADAPTER_MODE=_ADAPTER):
        response = _send_webhook(client, webhook_id="wh-real-1", order_id=order_id, status="paid")

    assert response.status_code == 200
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.PAID
    assert Contest.objects.get(id=contest_id).status == Contest.Status.PUBLISHED
    assert RealLikePG.calls == [("payment", order_id)]


@pytest.mark.django_db
def test_real_pg_forged_paid_webhook_is_rejected_when_the_pg_has_no_payment(client, category, landing_type):
    """서명이 맞아도(비밀을 아는 쪽) PG 에 결제가 없으면 원장에도 공개에도 반영되지 않는다."""

    contest_id, order_id = _requested_payment(client, category, landing_type)
    RealLikePG.payment_state = "pending"

    with override_settings(PAYMENT_ADAPTER_MODE=_ADAPTER):
        response = _send_webhook(client, webhook_id="wh-real-2", order_id=order_id, status="paid")

    assert response.status_code == 409
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.REQUESTED
    assert Contest.objects.get(id=contest_id).status == Contest.Status.DRAFT
    # 관찰 기록은 남는다 — 위조 시도를 나중에 사람이 볼 수 있게.
    assert WebhookDelivery.objects.filter(webhook_id="wh-real-2").count() == 1


@pytest.mark.django_db
def test_real_pg_failed_webhook_cannot_fail_a_payment_the_pg_says_is_paid(client, category, landing_type):
    _, order_id = _requested_payment(client, category, landing_type)
    RealLikePG.payment_state = "paid"

    with override_settings(PAYMENT_ADAPTER_MODE=_ADAPTER):
        response = _send_webhook(client, webhook_id="wh-real-3", order_id=order_id, status="failed")

    assert response.status_code == 409
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.REQUESTED


@pytest.mark.django_db
def test_real_pg_refund_webhooks_are_checked_against_the_refund_query(client, category, landing_type):
    _, order_id = _requested_payment(client, category, landing_type)
    RealLikePG.refund_state = "pending"

    with override_settings(PAYMENT_ADAPTER_MODE=_ADAPTER):
        refunded = _send_webhook(client, webhook_id="wh-real-4", order_id=order_id, status="refunded")
        refund_failed = _send_webhook(client, webhook_id="wh-real-5", order_id=order_id, status="refund_failed")

    assert refunded.status_code == 409
    assert refund_failed.status_code == 409
    assert RealLikePG.calls == [("refund", order_id), ("refund", order_id)]
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.REQUESTED


@pytest.mark.django_db
def test_real_pg_lookup_failures_ask_the_sender_to_retry(client, category, landing_type):
    _, order_id = _requested_payment(client, category, landing_type)

    with override_settings(PAYMENT_ADAPTER_MODE=_ADAPTER):
        RealLikePG.payment_state = PGTimeoutError("지연")
        timeout = _send_webhook(client, webhook_id="wh-real-6", order_id=order_id, status="paid")
        RealLikePG.payment_state = PGError("자격증명")
        broken = _send_webhook(client, webhook_id="wh-real-7", order_id=order_id, status="paid")

    assert timeout.status_code == 503
    assert broken.status_code == 502
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.REQUESTED


@pytest.mark.django_db
def test_fake_pg_keeps_applying_the_webhook_body_without_a_lookup(client, category, landing_type):
    """Fake PG(dev·시험)에서는 웹훅이 승인 응답보다 먼저 오는 장애 흐름이 그대로 된다 — 조회가 없다."""

    _, order_id = _requested_payment(client, category, landing_type)

    response = _send_webhook(client, webhook_id="wh-fake-1", order_id=order_id, status="paid")

    assert response.status_code == 200
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.PAID
    assert RealLikePG.calls == []


@pytest.mark.django_db
def test_signed_webhook_longer_than_the_delivery_columns_is_a_422_not_a_server_error(client, category, landing_type):
    """서명을 만들 수 있는 쪽이어도 `WebhookDelivery` 열보다 긴 값은 DB 오류(500)가 아니라 422 다."""

    _, order_id = _requested_payment(client, category, landing_type)

    long_id = _send_webhook(client, webhook_id="w" * 65, order_id=order_id, status="paid")
    long_status = _send_webhook(client, webhook_id="wh-long-1", order_id=order_id, status="x" * 17)

    assert long_id.status_code == 422
    assert long_status.status_code == 422
    assert WebhookDelivery.objects.count() == 0
    assert Payment.objects.get(order_id=order_id).status == Payment.Status.REQUESTED
