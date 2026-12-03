"""Payout 실행 — 기본 세계 하나로 도는 시험 (#15, #1575).

`test_payouts.py` 의 시험 가운데 에스크로까지 풀린 공모전 하나(기본 세계: 개최자 `sponsor-1`·개발자 `dev-1`,
상금 1,000,000원)만 있으면 되는 것들이다. 그 세계는 모듈에서 한 번만 짓는다(`tests/shared_world.py`) — 시험마다
HTTP 요청 수십 개로 다시 짓지 않고, 시험이 지급·신원·셀러를 바꿔도 시험이 끝나면 savepoint 로 되감겨 다음 시험은 갓 만든
세계를 본다. 세계를 따로 짓거나 둘 이상 짓는 시험은 `test_payouts.py` 에 있다.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.test import override_settings
from tests import clock
from tests.shared_world import built_once

from contests.models import Category, Contest, DeliverableType
from ledger.services import contest_entries
from payouts.models import Payout, PayoutWebhookDelivery, Seller, TaxIdentity
from payouts.tests.test_payouts import (
    CONTESTS_URL,
    PAYOUTS_URL,
    _auth_header,
    _confirm_payout,
    _CountingPayoutAdapter,
    _freeze,
    _operator_client,
    _queue_rows,
    _R4_SECURE_KEY_HEX,
    _ready_for_payout,
    _request_payout,
    _retry_seller_registration,
    _sign_payout,
    _sign_toss_webhook,
    _submit_seller_contact,
    _TEST_TOSS_SECURE_KEY,
    _verified_user,
)


def _build_world(client):
    category = Category.objects.create(name="라이프스타일")
    landing_type = DeliverableType.objects.create(name="랜딩·원페이지", minimum_prize=500_000)
    return _ready_for_payout(client, category, landing_type)


@pytest.fixture(scope="module")
def _world_once(django_db_setup, django_db_blocker):
    with built_once(django_db_blocker, _build_world) as world:
        yield world


@pytest.fixture
def ready(_world_once, db):
    """(sponsor, dev, contest, submission) — 에스크로가 풀린 공모전 하나."""

    return _world_once



@pytest.mark.django_db
def test_only_awarded_developer_can_request_payout(client, ready):
    sponsor, dev, contest, submission = ready
    stranger = _verified_user(client, "stranger-1", "stranger-ci-1")

    resp = client.post(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(stranger["access"]))
    assert resp.status_code == 403


@pytest.mark.django_db
def test_payout_request_computes_fee_and_withholding_breakdown(client, ready):
    """기본 정책(수수료 10%, 원천징수 4.4%)에서 1,000,000원 상금의 공제액을
    손으로 계산한 값과 비교한다(#75) — 코드의 계산식을 재현하지 않는다."""

    sponsor, dev, contest, submission = ready

    payout = _request_payout(client, dev, contest["id"])

    assert payout["prize_amount"] == 1_000_000
    assert payout["platform_fee_amount"] == 100_000
    assert payout["withholding_tax_amount"] == 44_000
    assert payout["net_amount"] == 856_000
    assert payout["status"] == "requested"


@pytest.mark.django_db
def test_payout_records_the_platform_fee_and_withholding_rate_it_applied(client, ready):
    """Payout은 금액만이 아니라 적용된 요율 자체(bp 단위)를 자기 안에 기록한다
    (#75, ADR-0023) — 상금이 다르면 금액에서 요율을 역산할 수 없다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.platform_fee_bps == 1000
    assert payout.withholding_tax_bps == 440






@pytest.mark.django_db
def test_repeated_payout_requests_reuse_the_same_idempotency_key_and_no_duplicate_payout(client, ready):
    """지급 요청에 멱등키가 붙고 재시도해도 중복 지급되지 않는다 (AC #4)."""

    sponsor, dev, contest, submission = ready

    first = _request_payout(client, dev, contest["id"])
    second = _request_payout(client, dev, contest["id"])
    third = _request_payout(client, dev, contest["id"])

    assert first["idempotency_key"] == second["idempotency_key"] == third["idempotency_key"]
    assert Payout.objects.filter(handover__award__contest_id=contest["id"]).count() == 1

    # 확정까지 여러 번 재시도해도 원장 분개는 한 번만 남는다.
    _confirm_payout(client, dev, first["idempotency_key"])
    _confirm_payout(client, dev, first["idempotency_key"])
    _confirm_payout(client, dev, first["idempotency_key"])

    payout = Payout.objects.get(idempotency_key=first["idempotency_key"])
    entries = [
        e
        for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id)
        if e.id == payout.journal_entry_id
    ]
    assert len(entries) == 1


@pytest.mark.django_db
def test_confirm_posts_fee_and_withholding_ledger_entry_with_withholding_to_payable_account(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.status_code == 200
    body = confirm_resp.json()
    assert body["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is not None

    entries = [
        e
        for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id)
        if e.id == payout.journal_entry_id
    ]
    assert len(entries) == 1
    entry = entries[0]
    lines = list(entry.lines.all())

    withholding_lines = [
        l for l in lines if l.account == "withholding_tax_payable" and l.side == "credit"
    ]
    assert len(withholding_lines) == 1
    assert withholding_lines[0].amount == payout.withholding_tax_amount

    fee_lines = [l for l in lines if l.account == "platform_fee_revenue" and l.side == "credit"]
    assert len(fee_lines) == 1
    assert fee_lines[0].amount == payout.platform_fee_amount

    debit_total = sum(l.amount for l in lines if l.side == "debit")
    credit_total = sum(l.amount for l in lines if l.side == "credit")
    assert debit_total == credit_total
    assert debit_total == payout.platform_fee_amount + payout.withholding_tax_amount


@pytest.mark.django_db
def test_confirm_timeout_resolves_via_query_status_and_posts_entry_once(client, ready):
    """타임아웃 후 실제로는 성공한 경우 조회로 확정하고 중복 지급하지 않는다 (AC #5)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], simulate="timeout_then_success"
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    entries = [
        e
        for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id)
        if e.id == payout.journal_entry_id
    ]
    assert len(entries) == 1


@pytest.mark.django_db
def test_confirm_timeout_then_failed_requery_leaves_payout_requested_not_500(client, ready):
    """타임아웃 뒤 재확인(query_status) 자체가 또 실패하면 500 이 아니라 미확정으로
    남긴다 (#125) — 결제 확인(payments.api)이 #87 지적 3 으로 얻은 규율을 지급 확인도
    같이 갖는다. 실패도 타임아웃도 "아직 모른다"이지 "실패했다"가 아니다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], simulate="timeout_then_query_error"
    )
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "requested"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.REQUESTED
    assert payout.journal_entry_id is None


@pytest.mark.django_db
def test_confirm_failed_leaves_no_ledger_entry(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(client, dev, requested["idempotency_key"], simulate="failed")
    assert resp.status_code == 200
    assert resp.json()["status"] == "failed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is None


@pytest.mark.django_db
def test_payout_can_be_retried_after_failure_and_previous_attempt_stays_failed(client, ready):
    """FAILED로 끝난 시도가 재시도를 영구히 막지 않는다 — 그렇지 않으면 토스가
    거절한 순간 상금이 Escrow에 영구히 갇힌다(리뷰 지적 1)."""

    sponsor, dev, contest, submission = ready

    first = _request_payout(client, dev, contest["id"])
    failed_resp = _confirm_payout(client, dev, first["idempotency_key"], simulate="failed")
    assert failed_resp.status_code == 200
    assert failed_resp.json()["status"] == "failed"

    # 재시도 — 실패한 시도와 다른(새) idempotency_key를 받는다.
    second = _request_payout(client, dev, contest["id"])
    assert second["idempotency_key"] != first["idempotency_key"]
    assert second["status"] == "requested"

    # 실패한 첫 시도는 실패인 채로 그대로 남는다 — 되돌아가는 상태 전이가 아니다.
    first_payout = Payout.objects.get(idempotency_key=first["idempotency_key"])
    assert first_payout.status == Payout.Status.FAILED

    # 재요청은 새 idempotency_key로 새 REQUESTED 행을 만든다 — 실패한 시도를
    # 덮어쓰지 않는다. Handover 당 두 행(실패 하나 + 새로 요청된 하나)이
    # 존재해야 한다.
    assert Payout.objects.filter(handover__award__contest_id=contest["id"]).count() == 2

    # 재시도한 지급은 정상적으로 확정되어 원장에 분개가 남는다.
    confirm_resp = _confirm_payout(client, dev, second["idempotency_key"])
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "confirmed_identity_pending"

    second_payout = Payout.objects.get(idempotency_key=second["idempotency_key"])
    assert second_payout.journal_entry_id is not None

    # GET은 가장 최근(재시도로 살아있는) 시도를 돌려준다 — 이미 실패한 첫 시도가
    # 아니라.
    get_resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert get_resp.status_code == 200
    assert get_resp.json()["idempotency_key"] == second["idempotency_key"]


@pytest.mark.django_db
def test_repeated_requests_while_active_do_not_create_a_third_payout(client, ready):
    """활성(REQUESTED) 시도가 있는 동안 재요청은 새 행을 만들지 않는다 — 실패
    이후에만 새 시도가 허용된다."""

    sponsor, dev, contest, submission = ready

    first = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, first["idempotency_key"], simulate="failed")

    second = _request_payout(client, dev, contest["id"])
    third = _request_payout(client, dev, contest["id"])

    assert second["idempotency_key"] == third["idempotency_key"]
    assert Payout.objects.filter(handover__award__contest_id=contest["id"]).count() == 2


@pytest.mark.django_db
def test_webhook_confirms_payout_and_posts_ledger_entry(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    webhook_id = f"payout-wh-{uuid.uuid4().hex}"
    body = {
        "webhook_id": webhook_id,
        "idempotency_key": requested["idempotency_key"],
        "status": "paid",
    }
    body["signature"] = _sign_payout(
        webhook_id=webhook_id, idempotency_key=requested["idempotency_key"], status="paid"
    )
    resp = client.post(f"{PAYOUTS_URL}/webhook", data=body, content_type="application/json")
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is not None


@pytest.mark.django_db
def test_redelivered_webhook_applies_once(client, ready):
    """같은 웹훅을 두 번 받아도 한 번만 반영된다 (AC #6)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    webhook_id = f"payout-wh-{uuid.uuid4().hex}"
    body = {
        "webhook_id": webhook_id,
        "idempotency_key": requested["idempotency_key"],
        "status": "paid",
    }
    body["signature"] = _sign_payout(
        webhook_id=webhook_id, idempotency_key=requested["idempotency_key"], status="paid"
    )
    first = client.post(f"{PAYOUTS_URL}/webhook", data=body, content_type="application/json")
    second = client.post(f"{PAYOUTS_URL}/webhook", data=body, content_type="application/json")

    assert first.status_code == 200
    assert second.status_code == 200

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    entries = [
        e
        for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id)
        if e.id == payout.journal_entry_id
    ]
    assert len(entries) == 1


@pytest.mark.django_db
def test_webhook_rejects_missing_or_wrong_signature(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    body = {
        "webhook_id": "wh-no-sig",
        "idempotency_key": requested["idempotency_key"],
        "status": "paid",
        "signature": "not-the-real-signature",
    }
    resp = client.post(f"{PAYOUTS_URL}/webhook", data=body, content_type="application/json")
    assert resp.status_code == 401

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.REQUESTED
    assert payout.journal_entry_id is None


@pytest.mark.django_db
def test_webhook_arriving_before_sync_confirm_still_confirms_exactly_once(client, ready):
    """웹훅이 동기 confirm보다 먼저 도착해도 결과는 같고, 분개는 한 번만 남는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    webhook_id = f"payout-wh-{uuid.uuid4().hex}"
    body = {
        "webhook_id": webhook_id,
        "idempotency_key": requested["idempotency_key"],
        "status": "paid",
    }
    body["signature"] = _sign_payout(
        webhook_id=webhook_id, idempotency_key=requested["idempotency_key"], status="paid"
    )
    webhook_resp = client.post(f"{PAYOUTS_URL}/webhook", data=body, content_type="application/json")
    assert webhook_resp.status_code == 200

    confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    entries = [
        e
        for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id)
        if e.id == payout.journal_entry_id
    ]
    assert len(entries) == 1


@pytest.mark.django_db
def test_confirmed_without_identity_is_identity_pending_and_amount_stays_as_developer_payable(client, ready):
    """신원정보가 없으면 '지급 확정·신원 대기' 상태가 되고 금액이 미지급금으로
    남는다 (AC #8)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING
    assert not TaxIdentity.objects.filter(payout=payout).exists()

    from ledger.services import contest_balance

    balance = contest_balance(Contest.objects.get(id=contest["id"]).ledger_id)
    assert balance["is_balanced"] is True

    lines = [line for e in contest_entries(Contest.objects.get(id=contest["id"]).ledger_id) for line in e.lines.all()]
    developer_payable_credit = sum(
        l.amount for l in lines if l.account == "developer_payable" and l.side == "credit"
    )
    developer_payable_debit = sum(
        l.amount for l in lines if l.account == "developer_payable" and l.side == "debit"
    )
    outstanding = developer_payable_credit - developer_payable_debit
    assert outstanding == payout.net_amount


@pytest.mark.django_db
def test_identity_cannot_be_submitted_before_payout_confirmed(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": "9001011234567"},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert resp.status_code == 409


@pytest.mark.django_db
def test_identity_submission_finalizes_payout_and_is_encrypted_in_separate_table(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    rrn = "9001011234567"
    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": rrn},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED

    identity = TaxIdentity.objects.get(payout=payout)
    assert identity.resident_registration_number_encrypted != rrn
    assert rrn not in identity.resident_registration_number_encrypted

    from core.crypto import decrypt

    assert decrypt(identity.resident_registration_number_encrypted) == rrn


@pytest.mark.django_db
def test_repeated_identity_submission_is_idempotent(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    rrn = "9001011234567"
    first = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": rrn},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    second = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": rrn},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert first.status_code == 200
    assert second.status_code == 200

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert TaxIdentity.objects.filter(payout=payout).count() == 1


@pytest.mark.django_db
def test_identity_rejects_non_digit_or_wrong_length_values_with_422(client, ready):
    """길이만 보고 통과시키면 공백·기호가 섞인 13글자도 암호화되어 저장된다
    (리뷰 지적 4) — 숫자 13자리만 통과해야 한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    for bad_value in ["90010112345a", "9001-0112345", "900101123456", "90010112345678"]:
        resp = client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": bad_value},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )
        assert resp.status_code == 422, (bad_value, resp.content)

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert not TaxIdentity.objects.filter(payout=payout).exists()


@pytest.mark.django_db
def test_identity_can_be_corrected_after_a_typo(client, ready):
    """오타로 잘못 제출한 주민등록번호를 API로 정정할 수 있어야 한다(리뷰 지적
    4) — 이전 정책(이미 있으면 그대로 돌려주고 두 번째 값은 버림)은 오타를
    영영 못 고치게 만들었다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    typo = "9001011234567"
    corrected = "9001011234568"

    first = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": typo},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert first.status_code == 200

    second = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": corrected},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert second.status_code == 200
    assert second.json()["status"] == "confirmed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    identity = TaxIdentity.objects.get(payout=payout)
    assert TaxIdentity.objects.filter(payout=payout).count() == 1

    from core.crypto import decrypt

    assert decrypt(identity.resident_registration_number_encrypted) == corrected


@pytest.mark.django_db
def test_other_developer_cannot_submit_identity_for_someone_elses_payout(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    stranger = _verified_user(client, "stranger-2", "stranger-ci-2")
    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": "9001011234567"},
        content_type="application/json",
        **_auth_header(stranger["access"]),
    )
    assert resp.status_code == 403


@pytest.mark.django_db
def test_developer_can_view_payout_breakdown(client, ready):
    sponsor, dev, contest, submission = ready
    _request_payout(client, dev, contest["id"])

    resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert resp.status_code == 200
    body = resp.json()
    assert set(["prize_amount", "platform_fee_amount", "withholding_tax_amount", "net_amount"]) <= set(
        body.keys()
    )


@pytest.mark.django_db
def test_sponsor_cannot_view_developer_payout_breakdown(client, ready):
    sponsor, dev, contest, submission = ready
    _request_payout(client, dev, contest["id"])

    resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(sponsor["access"]))
    assert resp.status_code == 403


@pytest.mark.django_db
def test_seller_registration_does_not_start_before_payout_is_confirmed(client, ready):
    """제출·요청 시점에는 Seller가 아예 생기지 않는다 — 등록은 지급이 확정된
    뒤에만 시작된다(ADR-0020 핵심 규율)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert not Seller.objects.filter(developer_id=payout.handover.award.submission.contestsubmission.developer_id).exists()

    _confirm_payout(client, dev, requested["idempotency_key"])

    assert Seller.objects.filter(
        developer_id=payout.handover.award.submission.contestsubmission.developer_id
    ).exists()


@pytest.mark.django_db
def test_default_seller_registration_succeeds_and_reaches_identity_pending(client, ready):
    """기본(시나리오 미지정) 등록은 즉시 부분 승인되어 기존 흐름(확정 즉시
    신원 대기)을 그대로 유지한다 — 회귀 방지용."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_identity_pending"
    assert body["seller_status"] == "partially_approved"


@pytest.mark.django_db
def test_seller_pending_is_a_distinct_state_from_identity_pending(client, ready):
    """「지급 확정 · Seller 대기」는 「지급 확정 · 신원 대기」와 다른 상태다
    (#50 AC) — 하나는 세무(주민등록번호), 하나는 지급대행사 수취인 등록을
    기다린다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], seller_simulate="review_required"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["status"] != "confirmed_identity_pending"
    assert body["seller_status"] == "under_review"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_SELLER_PENDING


@pytest.mark.django_db
def test_limit_exceeded_seller_registration_is_under_review_not_failed(client, ready):
    """주간 한도를 넘으면 심사 대기이지 실패가 아니다(#50 AC) — 성공한
    Developer를 성공했다는 이유로 막지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], seller_simulate="limit_exceeded"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["status"] != "failed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status != Payout.Status.FAILED

    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status == Seller.Status.UNDER_REVIEW


@pytest.mark.django_db
def test_seller_rejection_leaves_confirmed_amount_in_the_ledger(client, ready):
    """등록이 거절되어도 확정된 금액은 원장에 개발자 미지급금으로 그대로
    남는다(#50 AC, ADR-0004) — 어느 경로로도 돈이 사라지지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="rejected")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is not None

    from ledger.services import contest_balance, contest_entries

    ledger_id = Contest.objects.get(id=contest["id"]).ledger_id
    balance = contest_balance(ledger_id)
    assert balance["is_balanced"] is True

    lines = [line for e in contest_entries(ledger_id) for line in e.lines.all()]
    developer_payable_credit = sum(
        l.amount for l in lines if l.account == "developer_payable" and l.side == "credit"
    )
    developer_payable_debit = sum(
        l.amount for l in lines if l.account == "developer_payable" and l.side == "debit"
    )
    outstanding = developer_payable_credit - developer_payable_debit
    assert outstanding == payout.net_amount

    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status == Seller.Status.REJECTED


@pytest.mark.django_db
def test_identity_can_be_submitted_while_seller_registration_is_still_pending(client, ready):
    """두 대기는 독립적이다 — Seller 등록이 안 끝났어도 신원은 먼저 제출할 수
    있고, 그래도 최종 확정(CONFIRMED)에는 이르지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": "9001011234567"},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["has_identity"] is True

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert TaxIdentity.objects.filter(payout=payout).exists()
    assert payout.status == Payout.Status.CONFIRMED_SELLER_PENDING


@pytest.mark.django_db
def test_retry_seller_registration_resolves_to_confirmed_when_identity_already_submitted(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
    client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": "9001011234567"},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )

    resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED


@pytest.mark.django_db
def test_retry_seller_registration_resolves_to_identity_pending_when_identity_missing(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_identity_pending"


@pytest.mark.django_db
def test_retry_seller_registration_can_still_come_back_under_review(client, ready):
    """재시도해도 여전히 승인되지 않을 수 있다 — 그래도 실패로 종결되지
    않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="limit_exceeded")

    resp = _retry_seller_registration(
        client, dev, requested["idempotency_key"], simulate="limit_exceeded"
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_seller_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status != Payout.Status.FAILED


@pytest.mark.django_db
def test_seller_registration_cannot_be_retried_outside_seller_pending(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])  # 기본 성공 -> identity_pending

    resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert resp.status_code == 409


@pytest.mark.django_db
def test_developer_sees_next_action_guidance_on_payout(client, ready):
    """침묵은 상금이 사라진 것으로 읽힌다 — Developer가 다음에 뭘 해야 하는지
    알 수 있어야 한다(#50 AC)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], seller_simulate="limit_exceeded"
    )
    body = resp.json()
    assert body["next_action_message"]
    assert "심사" in body["next_action_message"]

    get_resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert get_resp.status_code == 200
    assert get_resp.json()["next_action_message"]


@pytest.mark.django_db
def test_operator_payouts_surface_is_closed_to_non_operators(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    resp = client.get("/api/operator/payouts", **_auth_header(dev["access"]))
    assert resp.status_code in (401, 403)


@pytest.mark.django_db
def test_a_malformed_resident_number_never_comes_back_in_the_error_response(client, ready):
    """자릿수를 틀린 주민등록번호가 4xx 응답 본문에 되돌아오면 안 된다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    # 13자리가 아니라 패턴 검증에서 떨어진다 — 사용자가 실제로 흔히 내는 요청이다.
    malformed = "900101123456"

    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": malformed},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )

    assert resp.status_code == 422
    body = resp.content.decode()
    assert malformed not in body, (
        "검증 실패 응답이 입력한 주민등록번호를 그대로 되돌려줬다 — "
        f"본문: {body[:400]}"
    )
    # 앞 6자리(생년월일)만 새도 준식별자다.
    assert malformed[:6] not in body


@pytest.mark.django_db
def test_a_malformed_resident_number_never_reaches_the_logs(client, caplog, ready):
    """같은 요청이 로그에도 남으면 안 된다 — 응답만 막으면 절반이다."""

    import logging

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    malformed = "900101123456"

    with caplog.at_level(logging.DEBUG):
        client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": malformed},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    logged = chr(10).join(record.getMessage() for record in caplog.records)
    assert malformed not in logged
    assert malformed[:6] not in logged


@pytest.mark.django_db
def test_a_valid_resident_number_never_comes_back_in_the_success_response(client, ready):
    """성공 응답에도 되돌려주지 않는다 — 되돌려줄 이유가 없다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    rrn = "9001011234567"
    resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": rrn},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )

    assert resp.status_code == 200
    assert rrn not in resp.content.decode()
    assert rrn[:6] not in resp.content.decode()


@pytest.mark.django_db
def test_payout_adapter_mode_resolves_a_dotted_path_to_a_real_class(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.tests.test_payouts._DottedPathTestPayoutAdapter"
    ):
        resp = _confirm_payout(client, dev, requested["idempotency_key"])

    assert resp.status_code == 200
    assert resp.json()["status"] == "failed"


@pytest.mark.django_db
def test_seller_adapter_mode_resolves_a_dotted_path_to_a_real_class(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        SELLER_ADAPTER_MODE="payouts.tests.test_payouts._DottedPathTestSellerAdapter"
    ):
        resp = _confirm_payout(client, dev, requested["idempotency_key"])

    assert resp.status_code == 200

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.seller_id == f"dotted-path-marker-{developer_id}"


@pytest.mark.django_db
def test_approval_required_is_visible_and_distinct_from_pending(client, ready):
    """APPROVAL_REQUIRED("본인인증 대기")는 PENDING("응답 대기")과 화면에서
    다르게 읽혀야 한다(#57 추가 인수조건) — 하나는 Developer의 차례이고, 하나는
    아무도 할 일이 없는 상태다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], seller_simulate="approval_required"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["seller_status"] == "approval_required"
    assert "본인인증" in body["next_action_message"]

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status == Seller.Status.APPROVAL_REQUIRED


@pytest.mark.django_db
def test_approved_seller_is_ready_like_partially_approved(client, ready):
    """APPROVED(KYC 완료, 한도 없음)도 PARTIALLY_APPROVED처럼 곧바로 지급
    가능 상태로 취급된다 — 한도를 푼 Developer가 계속 부분 승인으로 남지
    않는다(#57 추가 인수조건)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    resp = _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approved")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_identity_pending"
    assert body["seller_status"] == "approved"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING


@pytest.mark.django_db
def test_seller_contact_submission_stores_encrypted_phone_and_plaintext_email(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    resp = _submit_seller_contact(
        client, dev, requested["idempotency_key"],
        phone_number="01055556666", email="payout@example.com",
    )
    assert resp.status_code == 200

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.phone_number == "01055556666"
    # DB 컬럼 자체는 평문이 아니어야 한다(TaxIdentity와 같은 원칙) — 이메일은
    # 반대로 평문이어야 한다(#168 구현 결정: 로그인 계정 이메일과 같은 취급).
    with connection.cursor() as cursor:
        cursor.execute("SELECT phone_number_sealed FROM payouts_seller WHERE id = %s", [seller.pk])
        stored = cursor.fetchone()[0]
    assert stored.startswith("enc1:") and "01055556666" not in stored
    assert seller.email == "payout@example.com"


@pytest.mark.django_db
def test_seller_contact_partial_submission_preserves_what_was_already_given(client, ready):
    """전화번호만, 이메일만 내도 낸 것은 보존된다(#168) — 한 번에 둘 다 못 낸다고
    이미 낸 쪽까지 버릴 이유가 없다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    resp = _submit_seller_contact(
        client, dev, requested["idempotency_key"], phone_number="01055556666"
    )
    assert resp.status_code == 200
    assert resp.json()["has_seller_phone"] is True
    assert resp.json()["has_seller_email"] is False

    resp2 = _submit_seller_contact(
        client, dev, requested["idempotency_key"], email="payout@example.com"
    )
    assert resp2.status_code == 200
    assert resp2.json()["has_seller_phone"] is True
    assert resp2.json()["has_seller_email"] is True

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.phone_number == "01055556666"
    assert seller.email == "payout@example.com"


@pytest.mark.django_db
def test_seller_contact_submission_retries_registration_when_seller_pending(client, ready):
    """Seller 등록이 대기 중이었다면(#50 심사 대기 시나리오), 연락처 제출
    직후 곧바로 재시도된다 — Developer가 연락처를 내고 나서 별도로 "다시 시도"
    버튼을 또 눌러야 한다면 그 자체가 침묵으로 읽힌다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_SELLER_PENDING

    resp = _submit_seller_contact(
        client, dev, requested["idempotency_key"],
        phone_number="01055556666", email="payout@example.com",
    )
    assert resp.status_code == 200
    body = resp.json()
    # FakeSellerAdapter는 이 값들을 쓰지 않으므로 재시도의 시나리오는
    # 기본값(성공)이다 — 곧바로 다음 단계로 넘어간다.
    assert body["status"] == "confirmed_identity_pending"


@pytest.mark.django_db
def test_seller_contact_rejects_malformed_phone(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    resp = _submit_seller_contact(client, dev, requested["idempotency_key"], phone_number="abc")
    assert resp.status_code == 422


@pytest.mark.django_db
def test_seller_contact_rejects_empty_submission(client, ready):
    """둘 다 안 내면 422 다 — 아무것도 안 낸 요청은 「낸 것을 보존한다」의 대상이
    아니다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    resp = _submit_seller_contact(client, dev, requested["idempotency_key"])
    assert resp.status_code == 422


@pytest.mark.django_db
def test_seller_contact_empty_string_email_is_rejected_not_treated_as_omitted(client, ready):
    """`email=""` 은 "안 보냄"(None)과 같이 취급되지 않는다(코드리뷰 지적) —
    허용하면 이미 낸 이메일을 빈 값으로 조용히 지워, 부분 제출이 "낸 것을
    보존한다"는 약속과 정반대가 된다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    first = _submit_seller_contact(client, dev, requested["idempotency_key"], email="a@example.com")
    assert first.status_code == 200
    assert first.json()["has_seller_email"] is True

    resp = _submit_seller_contact(client, dev, requested["idempotency_key"], email="")
    assert resp.status_code == 422

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.email == "a@example.com"


@pytest.mark.django_db
def test_next_action_message_asks_for_contact_when_seller_row_has_none(client, ready):
    """PENDING이면서 연락처(전화번호·이메일)도 없으면 "우리가 응답을 기다린다"가
    아니라 "Developer가 낼 것이 있다"는 뜻이어야 한다(#57 추가 인수조건) — 실물
    어댑터가 이 상태에 실제로 머무는 경로는 `test_payouts_toss_adapter.py`가
    이미 검증했으므로, 여기서는 그 상태에서 화면 문구가 올바른지만 확인한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    # 실물 어댑터가 연락처 없이 PENDING에 머무는 상황을 흉내낸다 — Fake는
    # 이 상태를 직접 만들 시나리오가 없으므로(#50 네 시나리오에는 없다) 여기서만
    # ORM으로 상태를 조정한다(동작을 구동하는 게 아니라 화면 문구를 확인하기
    # 위한 사전 조건 설정이다 — `_freeze`가 ClockOverride를 직접 다루는 것과
    # 같은 관용구).
    Seller.objects.filter(developer_id=developer_id).update(
        status=Seller.Status.PENDING, seller_id=""
    )

    resp = client.get(
        f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"])
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["seller_status"] == "pending"
    assert "연락처" in body["next_action_message"]


@pytest.mark.django_db
def test_next_action_message_asks_for_contact_when_only_email_is_missing(client, ready):
    """이메일만 없는 Payout 도 「Developer 의 차례」로 읽힌다 — 지금까지는
    「벤더의 차례」였다. 이 스펙에서 가장 중요한 회귀 방지선이다(#168)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    # 전화번호는 있고 이메일만 비어 있는 상태를 직접 만든다 — ORM 으로 상태를
    # 조정할 뿐 동작을 구동하지 않는다(위 `test_next_action_message_asks_for_
    # contact_when_seller_row_has_none` 과 같은 관용구). `submit_seller_contact`
    # 를 거치면 Fake 어댑터의 기본 관대함(연락처 없이도 시나리오대로 답한다,
    # #168 구현 결정)이 곧바로 등록을 성공시켜 이 상태를 관찰할 수 없게 된다.
    Seller.objects.filter(developer_id=developer_id).update(
        status=Seller.Status.PENDING, seller_id="", email=""
    )
    seller = Seller.objects.get(developer_id=developer_id)
    seller.phone_number = "01055556666"
    seller.save(update_fields=["phone_number_sealed"])

    resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert resp.status_code == 200
    body = resp.json()
    assert body["seller_status"] == "pending"
    assert body["has_seller_phone"] is True
    assert body["has_seller_email"] is False
    # "벤더의 차례"(예: "완료되면 자동으로") 가 아니라 여전히 "Developer 의 차례"다.
    assert "연락처" in body["next_action_message"]


@pytest.mark.django_db
def test_fake_seller_adapter_missing_contact_scenario_stays_pending(client, ready):
    """Fake 셀러 어댑터의 `missing_contact` 시나리오는 실물이 걷는 "연락처가
    없으면 벤더를 부르지 않는다" 경로를 재현한다(#168) — 등록 대기에 머물고
    원장 분개(금액)는 그대로 남는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    resp = _confirm_payout(
        client, dev, requested["idempotency_key"], seller_simulate="missing_contact"
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["seller_status"] == "pending"
    # 확정 자체(원장 분개)는 Seller 등록 결과와 무관하게 이미 남아 있다(ADR-0004/0020).
    assert body["net_amount"] == body["prize_amount"] - body["platform_fee_amount"] - body["withholding_tax_amount"]


@pytest.mark.django_db
def test_toss_payout_webhook_rejects_missing_or_wrong_signature(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"])

    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {
                # 벤더가 실제로 돌려주는 refPayoutId는 우리가 보낸 것과 같은
                # `{idempotency_key}-{transfer_attempt}` 형식이다(코드리뷰
                # 지적 1, 5차) — 접미어 없는 순수 UUID를 손으로 넣으면 이
                # 테스트가 실제로는 잡아야 할 파싱 결함을 가릴 수 있다.
                "refPayoutId": f"{requested['idempotency_key']}-0",
                "status": "COMPLETED",
            },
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

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING  # 건드리지 않았다


@pytest.mark.django_db
def test_toss_payout_webhook_confirms_and_is_idempotent_on_redelivery(client, ready):
    """실제 토스 서명 스킴으로 온 `payout.changed` 웹훅이 Payout을 확정하고,
    같은 웹훅이 재전송돼도 원장 분개가 두 번 남지 않는다(#57 AC)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    # confirm()을 부르지 않고 곧바로 웹훅으로 확정한다(REQUESTED에서 시작).
    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            # 접미어(-0)를 포함한 실제 벤더 참조 형식을 그대로 쓴다(코드리뷰
            # 지적 1, 5차 — 접미어 없는 순수 key로는 이 웹훅이 실제로는 늘
            # 422가 나던 결함을 이 테스트가 잡지 못했다). REQUESTED에서
            # confirm()을 거치지 않고 곧바로 웹훅으로 확정하므로
            # transfer_attempt는 아직 기본값 0이다.
            "entityBody": {"refPayoutId": f"{requested['idempotency_key']}-0", "status": "COMPLETED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        headers = dict(
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID="whid-1",
        )
        first = client.post(f"{PAYOUTS_URL}/webhook/toss", data=payload, **headers)
        assert first.status_code == 200
        assert first.json()["status"] == "confirmed_identity_pending"

        second = client.post(f"{PAYOUTS_URL}/webhook/toss", data=payload, **headers)
        assert second.status_code == 200

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is not None

    from ledger.services import contest_entries

    ledger_id = Contest.objects.get(id=contest["id"]).ledger_id
    fee_entries = [
        e for e in contest_entries(ledger_id)
        if "Payout 확정" in e.memo
    ]
    assert len(fee_entries) == 1


@pytest.mark.django_db
def test_toss_seller_webhook_advances_seller_pending_payout(client, ready):
    """`seller.changed` 웹훅이 Seller.status를 갱신하고, 그 즉시
    CONFIRMED_SELLER_PENDING이던 Payout을 다음 단계로 밀어준다(#57)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approval_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_SELLER_PENDING
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    ref_seller_id = f"codemit-developer-{developer_id}"

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": ref_seller_id,
                "id": seller.seller_id,
                "status": "PARTIALLY_APPROVED",
                "weeklyLimit": {"amount": 10_000_000},
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "partially_approved"

    seller.refresh_from_db()
    assert seller.status == Seller.Status.PARTIALLY_APPROVED
    assert seller.weekly_limit_amount == 10_000_000

    payout.refresh_from_db()
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING


@pytest.mark.django_db
def test_toss_seller_webhook_rejects_bad_signature(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approval_required")

    payload = json.dumps(
        {"eventType": "seller.changed", "entityBody": {"refSellerId": "x", "status": "APPROVED"}}
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME="2024-01-01T00:00:00+09:00",
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE="v1:d3Jvbmc=",
        )
    assert resp.status_code == 401


@pytest.mark.django_db
def test_real_transfer_failure_keeps_payout_at_seller_pending_not_confirmed(client, ready):
    """#57 코드리뷰 지적 1: Seller가 READY가 됐어도 실이체 자체가 거절되면
    Payout은 CONFIRMED로 전이하면 안 된다 -- transfer_status가 그 사실을
    별도로 기록하고, status는 재시도가 가능한 CONFIRMED_SELLER_PENDING에
    남는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        confirm_resp = _confirm_payout(
            client, dev, requested["idempotency_key"], seller_simulate="review_required"
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == "confirmed_seller_pending"

        # Seller가 READY가 되도록 재시도한다(기본 시나리오 -- 즉시 부분 승인).
        retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])

    assert retry_resp.status_code == 200
    body = retry_resp.json()
    assert body["status"] == "confirmed_seller_pending"
    assert body["transfer_status"] == "failed"
    assert "다시 시도" in body["next_action_message"] or "실이체" in body["next_action_message"]

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_SELLER_PENDING
    assert payout.transfer_status == Payout.TransferStatus.FAILED

    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status in Seller.READY_STATUSES  # Seller 자체는 준비됐다


@pytest.mark.django_db
def test_real_transfer_recovers_to_confirmed_after_retry_succeeds(client, ready):
    """실이체가 처음엔 실패해도, 이후 재시도가 성공하면 정상적으로
    CONFIRMED까지 도달한다 -- 실패가 영구적 종결이 아님을 증명한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")
        _retry_seller_registration(client, dev, requested["idempotency_key"])

    # 이번엔 정상(Fake 기본) 어댑터로 다시 시도한다 -- 실제 이체가 성공한다.
    retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert retry_resp.status_code == 200
    body = retry_resp.json()
    assert body["status"] == "confirmed_identity_pending"
    assert body["transfer_status"] == "completed"


@pytest.mark.django_db
def test_seller_adapter_error_does_not_roll_back_the_ledger_entry(client, ready):
    """#57 코드리뷰 지적 6: Seller 등록 어댑터가 예외(SellerError)를 던져도
    mark_confirmed의 원장 분개는 그대로 남아야 한다 -- ADR-0020의 "Seller
    등록 결과와 무관하게 분개는 항상 남는다"가 실물 어댑터의 일시 오류에도
    지켜져야 한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        SELLER_ADAPTER_MODE="payouts.tests.test_payouts._AlwaysFailingSellerAdapter"
    ):
        resp = _confirm_payout(client, dev, requested["idempotency_key"])

    assert resp.status_code == 200
    body = resp.json()
    # 크래시(500)하지 않는다 -- SellerError가 mark_confirmed의 atomic 블록
    # 밖으로 새면 500이 나고 원장 분개까지 롤백된다.
    assert body["status"] == "confirmed_seller_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.journal_entry_id is not None

    from ledger.services import contest_balance

    ledger_id = Contest.objects.get(id=contest["id"]).ledger_id
    balance = contest_balance(ledger_id)
    assert balance["is_balanced"] is True


@pytest.mark.django_db
def test_toss_payout_webhook_failed_after_confirmed_updates_transfer_status(client, ready):
    """#57 코드리뷰 지적 4: Payout이 이미 REQUESTED를 지나 확정된 뒤에
    도착한 payout.changed FAILED 웹훅이 조용히 버려지지 않는다 -- 원장
    분개(Payout.status)는 그대로 두되(ADR-0004), transfer_status와
    next_action_message에 그 사실이 드러나야 한다.

    이체가 아직 COMPLETED로 확정되지 않은(REQUESTED) 상태에서 웹훅이
    와야 한다 -- 코드리뷰 지적 5(3차)로 "이미 COMPLETED면 FAILED 웹훅이
    되돌리지 않는다"가 추가됐으므로, 이 테스트는 그 가드에 걸리지 않는
    시나리오(실이체가 여전히 미확정인 채로 있다가 웹훅으로 처음
    FAILED가 확정되는 경우)를 정확히 재현해야 한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.tests.test_payouts._TransferStaysPendingPayoutAdapter"
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.transfer_status == Payout.TransferStatus.REQUESTED

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            # attempt 선점은 caller(payouts.progress)가 하므로(#135) 어댑터가 무엇이든
            # 실이체를 시도한 순간 transfer_attempt 는 1 이다 — 실제 형식 그대로 그 값을 쓴다
            # (코드리뷰 지적 1, 5차). 낡은 attempt 의 배달은 조용히 버려진다.
            "entityBody": {
                "refPayoutId": f"{requested['idempotency_key']}-{payout.transfer_attempt}",
                "status": "FAILED",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200
    # Payout.status(원장 확정 사실)는 되돌리지 않는다.
    assert resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING  # 되돌리지 않았다
    assert payout.transfer_status == Payout.TransferStatus.FAILED  # 하지만 기록은 남는다
    assert payout.journal_entry_id is not None  # 원장 분개도 그대로다

    get_resp = client.get(f"{CONTESTS_URL}/{contest['id']}/payout", **_auth_header(dev["access"]))
    assert get_resp.status_code == 200
    assert "실패" in get_resp.json()["next_action_message"]


@pytest.mark.django_db
def test_seller_changed_webhook_ignores_out_of_order_regression(client, ready):
    """#57 코드리뷰 지적 9: 역순으로 도착한(또는 재전송된) seller.changed
    이벤트가 이미 더 진행된 상태(APPROVED)를 뒤처진 값(APPROVAL_REQUIRED)으로
    되돌리지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approved")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status == Seller.Status.APPROVED
    ref_seller_id = f"codemit-developer-{developer_id}"

    transmission_time = "2024-01-01T00:00:00+09:00"
    stale_payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": ref_seller_id,
                "id": seller.seller_id,
                "status": "APPROVAL_REQUIRED",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=stale_payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=stale_payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200
    # 되돌려진 값이 아니라 현재 상태를 그대로 돌려준다.
    assert resp.json()["status"] == "approved"

    seller.refresh_from_db()
    assert seller.status == Seller.Status.APPROVED  # 되돌아가지 않았다


@pytest.mark.django_db
def test_seller_changed_webhook_unknown_status_422s_and_does_not_touch_seller(client, ready):
    """벤더 문서(docs.tosspayments.com/reference/additional, 웹 확인 —
    #174)가 실제로 규정하는 Seller.status 는 APPROVAL_REQUIRED·
    PARTIALLY_APPROVED·KYC_REQUIRED·APPROVED 넷뿐이다 — REJECTED 는 이
    문서에 없다. 예전 맵은 "토스에 재확인한 실제 상태 흐름(ADR-0020)"이라며
    UNDER_REVIEW·REJECTED·DENIED 도 함께 실었지만 그 재확인 기록에도 근거가
    없었다(#174). 벤더 거절은 이 비동기 웹훅이 아니라 등록 응답의 4xx로
    온다(#172, `TossSellerAdapter._parse_seller_response`) — 그러니 이
    웹훅이 알지 못하는 status 를 받으면 422 로 크게 남기고 Seller 는
    건드리지 않는다(#174 AC: 모르는 값은 조용히 진행시키지 않는다)."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approved")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    ref_seller_id = f"codemit-developer-{developer_id}"

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {"refSellerId": ref_seller_id, "id": seller.seller_id, "status": "REJECTED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 422

    seller.refresh_from_db()
    assert seller.status == Seller.Status.APPROVED  # 건드려지지 않았다


@pytest.mark.django_db
def test_completed_transfer_is_not_reconfirmed_on_identity_submission(client, ready):
    """#57 코드리뷰 지적 2(3차): 실이체가 이미 COMPLETED면 submit_identity가
    다시 confirm()을 부르지 않는다 -- 이중 지급 방지를 벤더의 Idempotency-Key
    보존 기간에만 맡기지 않는다."""

    _CountingPayoutAdapter.call_count = 0
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.tests.test_payouts._CountingPayoutAdapter"
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["transfer_status"] == "completed"
        calls_after_confirm = _CountingPayoutAdapter.call_count
        assert calls_after_confirm >= 1

        identity_resp = client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": "9001011234567"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )
    assert identity_resp.status_code == 200
    assert identity_resp.json()["status"] == "confirmed"
    # confirm()이 다시 불리지 않았다 -- 이미 COMPLETED였기 때문이다.
    assert _CountingPayoutAdapter.call_count == calls_after_confirm


@pytest.mark.django_db
def test_submit_identity_does_not_regress_status_when_transfer_still_failing(client, ready):
    """#57 코드리뷰 지적 6(3차): Seller가 READY인데 실이체가 여전히 실패
    중이면, submit_identity가 CONFIRMED_IDENTITY_PENDING을
    CONFIRMED_SELLER_PENDING으로 역행시키지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        # 기본 시나리오(성공)로 confirm하면 Seller가 곧바로 READY가 되고,
        # 이 어댑터는 그 시점에 실이체를 항상 거절한다 -- 그래도 첫 확정은
        # CONFIRMED_IDENTITY_PENDING에 머문다(신원이 아직 없다).
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["status"] == "confirmed_identity_pending"
        assert confirm_resp.json()["transfer_status"] == "failed"

        identity_resp = client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": "9001011234567"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    assert identity_resp.status_code == 200
    body = identity_resp.json()
    # CONFIRMED_SELLER_PENDING으로 역행하지 않는다 -- 신원은 이미 제출됐다.
    assert body["status"] == "confirmed_identity_pending"
    assert body["has_identity"] is True
    assert body["transfer_status"] == "failed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING


@pytest.mark.django_db
def test_retry_endpoint_accepts_identity_pending_with_failed_transfer(client, ready):
    """위 상태(CONFIRMED_IDENTITY_PENDING + transfer_status=failed)에서도
    재시도 엔드포인트가 409를 돌려주지 않는다(#57 코드리뷰 지적 6/7/8, 3차) --
    프런트가 transfer_status만 보고 재시도 버튼을 띄우므로, 엔드포인트가 이
    상태를 받지 않으면 그 버튼은 항상 실패한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        _confirm_payout(client, dev, requested["idempotency_key"])
        client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": "9001011234567"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    # 재시도는 정상(Fake 기본, 즉시 성공) 어댑터로 -- 이 테스트가 증명하려는
    # 것은 "이 상태 조합에서 엔드포인트가 409를 내지 않는다"이지, 실이체가
    # 영원히 실패한다는 것이 아니다.
    retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])

    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "confirmed"


@pytest.mark.django_db
def test_seller_changed_webhook_stale_event_cannot_resurrect_rejected(client, ready):
    """#57 코드리뷰 지적 3(3차): REJECTED가 *source*일 때는 어떤 incoming
    상태로도 이 웹훅 경로에서 되돌리지 않는다 -- rank가 0이라는 이유로 "무엇
    으로든 넘어갈 수 있다"고 허용하면, 거절 이전에 발송됐다가 뒤늦게 도착한
    오래된 이벤트가 거절을 지우고 곧바로 실이체를 재발사할 길을 연다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="rejected")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.status == Seller.Status.REJECTED
    ref_seller_id = f"codemit-developer-{developer_id}"

    transmission_time = "2024-01-01T00:00:00+09:00"
    stale_payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": ref_seller_id,
                "id": seller.seller_id,
                "status": "APPROVAL_REQUIRED",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=stale_payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=stale_payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"

    seller.refresh_from_db()
    assert seller.status == Seller.Status.REJECTED


@pytest.mark.django_db
def test_seller_changed_webhook_exact_duplicate_does_not_reprocess(client, ready):
    """#57 코드리뷰 지적 4(3차): 완전히 같은 상태의 중복 배달은
    advance_seller_pending_payouts를 다시 부르지 않는다 -- 그렇지 않으면
    "동급 rank가 서로 덮어쓴다"는 조건이 중복 배달마다 실이체 재시도 표면을
    다시 두드린다."""

    _CountingPayoutAdapter.call_count = 0
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.tests.test_payouts._CountingPayoutAdapter"
    ):
        _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

        payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
        developer_id = payout.handover.award.submission.contestsubmission.developer_id
        seller = Seller.objects.get(developer_id=developer_id)
        ref_seller_id = f"codemit-developer-{developer_id}"

        transmission_time = "2024-01-01T00:00:00+09:00"
        payload = json.dumps(
            {
                "eventType": "seller.changed",
                "entityBody": {
                    "refSellerId": ref_seller_id,
                    "id": seller.seller_id or "seller-dup-test",
                    "status": "PARTIALLY_APPROVED",
                    "weeklyLimit": {"amount": 10_000_000},
                },
            }
        ).encode("utf-8")

        with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
            signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
            headers = dict(
                content_type="application/json",
                HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
                HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            )
            first = client.post(f"{PAYOUTS_URL}/webhook/toss-seller", data=payload, **headers)
            assert first.status_code == 200
            calls_after_first = _CountingPayoutAdapter.call_count
            assert calls_after_first >= 1  # advance_seller_pending_payouts가 실제로 불렸다

            second = client.post(f"{PAYOUTS_URL}/webhook/toss-seller", data=payload, **headers)
            assert second.status_code == 200

    # 완전히 같은 상태의 재전송이므로 confirm()이 다시 불리지 않았다.
    assert _CountingPayoutAdapter.call_count == calls_after_first


@pytest.mark.django_db
def test_participation_next_action_reflects_failed_transfer_not_payout_complete(client, ready):
    """#57 코드리뷰 지적 7(3차): 「내 참가 현황」이 transfer_status를 본다 --
    Seller가 READY인데 실이체만 실패했으면 PAYOUT_COMPLETE라고 말하지 않는다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        _confirm_payout(client, dev, requested["idempotency_key"])

        # 「내 참가 현황」의 next_action_for()는 hasattr(submission, "score")부터
        # 확인한다 -- _ready_for_payout는 채점을 돌리지 않고 곧바로 Award로
        # 가므로(#57 범위 밖인 채점 플로우), Score가 없으면 AWAITING_SCORING에서
        # 끝나 payout 단계까지 내려가지 않는다. Score 생성은 이 테스트가 보려는
        # 동작(transfer_status를 읽는가)이 아니라 사전 조건 설정이다 --
        # `_freeze`가 ClockOverride를 직접 다루는 것과 같은 관용구.
        from scoring.models import Score

        Score.objects.create(
            submission_id=submission["id"],
            percentage=100,
            model_version="test",
            prompt="",
            reasoning=[],
        )

        # 신원은 이미 제출된 상태여야 한다 -- 신원이 없으면(코드리뷰
        # 지적 3, 4차) SUBMIT_TAX_IDENTITY가 우선하는 것이 올바른 동작이다 --
        # 이 테스트가 보려는 것은 그 다음 단계(신원은 낸 다음 실이체가 실패한
        # 경우)다.
        client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": "9001011234567"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    resp = client.get("/api/submissions/mine", **_auth_header(dev["access"]))
    assert resp.status_code == 200
    rows = resp.json()["items"]
    row = next(r for r in rows if r["contest_id"] == contest["id"])
    assert row["next_action"] == "retry_transfer"
    assert row["next_action"] != "payout_complete"


@pytest.mark.django_db
def test_participation_next_action_prioritizes_missing_identity_over_retry_transfer(client, ready):
    """#57 코드리뷰 지적 3(4차): 신원을 아직 한 번도 못 낸(has_identity=False)
    Payout은 transfer_status가 FAILED여도 retry_transfer가 아니라
    submit_tax_identity를 돌려준다 -- 둘을 동시에 기다리는 상태인데
    하나가 다른 하나를 가리면 안 된다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.json()["status"] == "confirmed_identity_pending"
    assert confirm_resp.json()["transfer_status"] == "failed"
    assert confirm_resp.json()["has_identity"] is False

    from scoring.models import Score

    Score.objects.create(
        submission_id=submission["id"],
        percentage=100,
        model_version="test",
        prompt="",
        reasoning=[],
    )

    resp = client.get("/api/submissions/mine", **_auth_header(dev["access"]))
    assert resp.status_code == 200
    rows = resp.json()["items"]
    row = next(r for r in rows if r["contest_id"] == contest["id"])
    assert row["next_action"] == "submit_tax_identity"


@pytest.mark.django_db
def test_operator_blocked_on_transfer_for_identity_pending_with_failed_transfer(client, ready):
    """#57 코드리뷰 지적 9(3차): CONFIRMED_IDENTITY_PENDING + transfer_status
    FAILED는 blocked_on="identity"가 아니라 "transfer"다 -- "identity"로
    분류되면 이미 제출된 신원을 또 기다리는 것처럼 보이고, transfer 큐에서는
    아예 빠진다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
        assert confirm_resp.json()["status"] == "confirmed_identity_pending"
        assert confirm_resp.json()["transfer_status"] == "failed"

        # 신원을 먼저 낸다 -- 미제출 신원이 있으면(코드리뷰 지적 3, 4차)
        # identity가 우선해야 한다 -- 이 테스트가 보려는 것은 그 다음 단계다.
        # override_settings 블록 밖으로 나가면 PAYOUT_ADAPTER_MODE가
        # 기본값(fake)으로 되돌아가 submit_identity의 실이체 재확인이 항상
        # 즉시 성공해 버린다 -- 반드시 이 블록 안에서 제출해야 한다.
        client.post(
            f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
            data={"resident_registration_number": "9001011234567"},
            content_type="application/json",
            **_auth_header(dev["access"]),
        )

    operator = _operator_client()
    resp = operator.get(f"{PAYOUTS_URL.replace('/payouts', '/operator/payouts')}?blocked_on=transfer")
    assert resp.status_code == 200
    idempotency_keys = [row["idempotency_key"] for row in _queue_rows(resp)]
    assert requested["idempotency_key"] in idempotency_keys

    identity_resp = operator.get(
        f"{PAYOUTS_URL.replace('/payouts', '/operator/payouts')}?blocked_on=identity"
    )
    assert requested["idempotency_key"] not in [row["idempotency_key"] for row in _queue_rows(identity_resp)]


@pytest.mark.django_db
def test_operator_blocked_on_identity_takes_priority_when_identity_missing(client, ready):
    """#57 코드리뷰 지적 3(4차): 신원을 아직 내지 않았으면 transfer_status가
    FAILED여도 blocked_on은 "identity"다 -- "transfer"로 분류되면 운영자가
    identity 큐에서 이 행을 영영히 못 본다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.json()["has_identity"] is False
    assert confirm_resp.json()["transfer_status"] == "failed"

    operator = _operator_client()
    identity_resp = operator.get(
        f"{PAYOUTS_URL.replace('/payouts', '/operator/payouts')}?blocked_on=identity"
    )
    assert requested["idempotency_key"] in [row["idempotency_key"] for row in _queue_rows(identity_resp)]

    transfer_resp = operator.get(
        f"{PAYOUTS_URL.replace('/payouts', '/operator/payouts')}?blocked_on=transfer"
    )
    assert requested["idempotency_key"] not in [row["idempotency_key"] for row in _queue_rows(transfer_resp)]


@pytest.mark.django_db
def test_toss_payout_adapter_never_posts_twice_for_the_same_confirm_request(client, ready):
    """#57 코드리뷰 지적 1(4차, 실행 재현 확인됨): Seller가 이미 READY인
    Payout은 confirm 요청 한 번에 payouts.api.confirm_payout의 직접 호출과
    payouts.services.mark_confirmed 안의 _request_real_transfer_if_ready 호출
    둘 다가 TossPayoutAdapter.confirm()에 도달한다 -- 벤더에는
    정확히 한 번만 POST가 나가야 한다(claim_transition 관용구로 이
    시도를 벤더 호출 전에 선점한다)."""

    from unittest.mock import Mock, patch

    from payouts.adapters_toss import jwe_encrypt

    def _encrypted_response(status_code, body):
        token = jwe_encrypt(body, secure_key_hex=_R4_SECURE_KEY_HEX)
        response = Mock()
        response.status_code = status_code
        response.text = token
        response.json.side_effect = ValueError("jwe body")
        return response

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    # 이 Developer는 이미 이전에 Seller가 등록되어 READY 상태다 --
    # payouts.api.confirm_payout의 첫 번째 adapter.confirm() 호출이 곳바로
    # 실이체를 시도하는 시나리오를 재현한다.
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    Seller.objects.create(
        developer_id=developer_id,
        seller_id="already-ready-seller",
        status=Seller.Status.PARTIALLY_APPROVED,
        weekly_limit_amount=10_000_000,
    )

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.adapters_toss.TossPayoutAdapter",
        TOSS_API_SECRET_KEY="test-secret-key",
        TOSS_API_SECURE_KEY=_R4_SECURE_KEY_HEX,
    ):
        with patch("payouts.adapters_toss.requests.post") as mock_post:
            mock_post.return_value = _encrypted_response(
                200, {"id": "toss-vendor-payout-id", "status": "COMPLETED"}
            )
            resp = _confirm_payout(client, dev, requested["idempotency_key"])

    assert resp.status_code == 200
    assert resp.json()["status"] == "confirmed_identity_pending"
    assert resp.json()["transfer_status"] == "completed"
    # 핵심 단언 -- 두 경로가 같은 Payout에 대해 경쳐 불려도 실제 POST는
    # 단 한 번만 나가야 한다.
    assert mock_post.call_count == 1


@pytest.mark.django_db
def test_toss_payout_adapter_retry_uses_a_fresh_vendor_reference(client, ready):
    """#57 코드리뷰 지적 4(4차): 재시도마다 벤더에 보내는 refPayoutId/
    Idempotency-Key가 달라야 한다 -- 같은 값을 재사용하면 벤더가 예전
    FAILED 응답을 그대로 재생해 실운영에서 영구히 복구 불가능해진다.

    Seller는 미리 만들어두지 않는다 -- confirm() 시점에 이미 READY인
    Seller가 있으면 그 첫 벤더 응답이 "failed"일 때 mark_failed가 Payout
    자체를 종결시킨다(원래 #15/#50 설계 그대로: 아직 원장에 아무것도
    안 남았을 때의 실패는 그 Payout 행을 끝내고 재시도는 새 Payout으로
    한다). 이 테스트가 보려는 "같은 Payout을 재시도할 때 refPayoutId가
    바뀌는가"를 보려면, 첫 실이체 시도가 mark_confirmed 안에서(원장 분개가
    이미 남은 뒤) 실패해 CONFIRMED_IDENTITY_PENDING + transfer_status=
    failed로 남는 경로를 타야 한다 -- Seller가 confirm() 첫 호출 시점에는
    아직 없다가(내부 확정만 진행), 그 안에서 등록되며 READY가 되는 순간
    처음으로 실이체가 시도되는 정상 순서를 그대로 따른다.
    """

    from unittest.mock import Mock, patch

    from payouts.adapters_toss import jwe_decrypt, jwe_encrypt

    def _encrypted_response(status_code, body):
        token = jwe_encrypt(body, secure_key_hex=_R4_SECURE_KEY_HEX)
        response = Mock()
        response.status_code = status_code
        response.text = token
        response.json.side_effect = ValueError("jwe body")
        return response

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.adapters_toss.TossPayoutAdapter",
        TOSS_API_SECRET_KEY="test-secret-key",
        TOSS_API_SECURE_KEY=_R4_SECURE_KEY_HEX,
    ):
        with patch("payouts.adapters_toss.requests.post") as mock_post:
            mock_post.return_value = _encrypted_response(400, {"code": "INVALID_ACCOUNT"})
            # 기본(성공) Seller 등록 시나리오 -- ensure_seller_registered가
            # mark_confirmed 안에서 Seller를 즉시 READY로 만들고, 그 직후
            # _request_real_transfer_if_ready가 처음으로 실이체를 시도한다.
            first_resp = _confirm_payout(client, dev, requested["idempotency_key"])
        assert first_resp.json()["status"] == "confirmed_identity_pending"
        assert first_resp.json()["transfer_status"] == "failed"
        first_ref = jwe_decrypt(
            mock_post.call_args.kwargs["data"], secure_key_hex=_R4_SECURE_KEY_HEX
        )["refPayoutId"]

        with patch("payouts.adapters_toss.requests.post") as mock_post_retry:
            mock_post_retry.return_value = _encrypted_response(
                400, {"code": "INVALID_ACCOUNT"}
            )
            retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
        assert retry_resp.status_code == 200
        assert retry_resp.json()["transfer_status"] == "failed"
        second_ref = jwe_decrypt(
            mock_post_retry.call_args.kwargs["data"], secure_key_hex=_R4_SECURE_KEY_HEX
        )["refPayoutId"]

    assert first_ref != second_ref
    assert first_ref == f"{payout.idempotency_key}-1"
    assert second_ref == f"{payout.idempotency_key}-2"


@pytest.mark.django_db
def test_retry_seller_registration_preserves_tax_identity_requirement(client, ready):
    """#57 코드리뷰 지적 2(4차, 실행 재현 확인됨): CONFIRMED_IDENTITY_PENDING +
    transfer_status=FAILED에서 재시도가 성공해도, 신원을 제출한 적이 없으면
    CONFIRMED로 바로 올라가면 안 된다 -- 주민등록번호를 영구히 못 받게
    된다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    with override_settings(
        PAYOUT_ADAPTER_MODE=(
            "payouts.tests.test_payouts._TransferFailsOnceSellerReadyPayoutAdapter"
        )
    ):
        confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.json()["status"] == "confirmed_identity_pending"
    assert confirm_resp.json()["transfer_status"] == "failed"
    assert confirm_resp.json()["has_identity"] is False

    # 이제 실이체가 성공하는 정상(Fake 기본) 어댑터로 재시도한다 --
    # 신원을 한 번도 내지 않았으므로 CONFIRMED가 아니라
    # CONFIRMED_IDENTITY_PENDING에 그대로 남아야 한다.
    retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert retry_resp.status_code == 200
    body = retry_resp.json()
    assert body["status"] == "confirmed_identity_pending"
    assert body["has_identity"] is False
    assert body["transfer_status"] == "completed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING

    # 이제 신원을 내면 정상적으로 CONFIRMED로 올라간다.
    identity_resp = client.post(
        f"{PAYOUTS_URL}/{requested['idempotency_key']}/identity",
        data={"resident_registration_number": "9001011234567"},
        content_type="application/json",
        **_auth_header(dev["access"]),
    )
    assert identity_resp.status_code == 200
    assert identity_resp.json()["status"] == "confirmed"


@pytest.mark.django_db
def test_seller_register_stale_id_does_not_loop_forever_on_404(client, ready):
    """#57 코드리뷰 지적 6(4차): 벤더가 우리 seller_id를 404로 거부하면
    그 값을 보존하지 않는다 -- 보존하면 다음 register() 호출이 같은 죽은
    seller_id로 또 조회를 시도해 영원히 404를 반복하고 새 POST로 넘어갈
    길이 없어진다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    # 먼저 정상 경로로 seller_id를 확보한다(기본 Fake 성공 시나리오가 아니라
    # 심사 대기로 남겨 등록은 접수됐지만 아직 READY는 아닌 상태를 만든다).
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="review_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller_before = Seller.objects.get(developer_id=developer_id)
    assert seller_before.seller_id  # 등록 접수 시 받은 식별자가 있다.

    # 이제 벤더가 그 seller_id를 더는 인식하지 못하는 상황(GET 404)을
    # 재현한다 -- 재시도가 "pending"과 빈 seller_id를 돌려준다.
    with override_settings(
        SELLER_ADAPTER_MODE="payouts.tests.test_payouts._VendorNoLongerRecognizesSellerAdapter"
    ):
        resp = _retry_seller_registration(client, dev, requested["idempotency_key"])
    assert resp.status_code == 200

    seller_after = Seller.objects.get(developer_id=developer_id)
    assert seller_after.status == Seller.Status.PENDING
    # 핵심 단언 -- 죽은 seller_id가 보존되지 않았다. 보존되었다면 다음
    # register() 호출이 다시 같은 죽은 ID로 조회를 시도해 영원히 풀리지
    # 않는다(실물 TossSellerAdapter.register()는 seller_id가 있으면 GET으로
    # 재조회하는 경로를 타므로, 이 값이 안 지워지면 실운영에서 영구
    # 404 루프가 된다).
    assert seller_after.seller_id == ""


@pytest.mark.django_db
def test_toss_payout_attempt_retry_after_failure_resolves_exactly_once(client, ready):
    """attempt 1이 실패한 뒤 재시도(attempt 2)가 성공하면, 각 attempt마다
    정확히 한 번씩만 벤더 POST가 나가고 최종 transfer_status는 그 성공한
    attempt의 결과로만 확정된다."""

    from unittest.mock import Mock, patch

    from payouts.adapters_toss import jwe_encrypt

    def _encrypted_response(status_code, body):
        token = jwe_encrypt(body, secure_key_hex=_R4_SECURE_KEY_HEX)
        response = Mock()
        response.status_code = status_code
        response.text = token
        response.json.side_effect = ValueError("jwe body")
        return response

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.adapters_toss.TossPayoutAdapter",
        TOSS_API_SECRET_KEY="test-secret-key",
        TOSS_API_SECURE_KEY=_R4_SECURE_KEY_HEX,
    ):
        with patch("payouts.adapters_toss.requests.post") as mock_post_1:
            mock_post_1.return_value = _encrypted_response(400, {"code": "INVALID_ACCOUNT"})
            first_resp = _confirm_payout(client, dev, requested["idempotency_key"])
        assert first_resp.json()["transfer_status"] == "failed"
        assert mock_post_1.call_count == 1

        payout.refresh_from_db()
        assert payout.transfer_attempt == 1
        assert payout.vendor_payout_id == ""

        with patch("payouts.adapters_toss.requests.post") as mock_post_2:
            mock_post_2.return_value = _encrypted_response(
                200, {"id": "toss-vendor-id-attempt-2", "status": "COMPLETED"}
            )
            retry_resp = _retry_seller_registration(client, dev, requested["idempotency_key"])

    assert retry_resp.status_code == 200
    assert retry_resp.json()["transfer_status"] == "completed"
    # attempt 2에서도 벤더 POST는 정확히 한 번만 나갔다 -- attempt 1의 실패
    # 뒤에도 이중 POST가 없다.
    assert mock_post_2.call_count == 1

    payout.refresh_from_db()
    assert payout.transfer_attempt == 2
    # 새 attempt를 선점하며 vendor_payout_id가 그 attempt의 실제 응답으로
    # 갱신됐다 -- attempt 1의 빈 값이 남아 있지 않다(코드리뷰 지적 2, 5차).
    assert payout.vendor_payout_id == "toss-vendor-id-attempt-2"
    assert payout.transfer_status == Payout.TransferStatus.COMPLETED


@pytest.mark.django_db
def test_toss_payout_webhook_stale_attempt_delivery_is_discarded(client, ready):
    """설계 결정(5차 코드리뷰): 웹훅의 refPayoutId가 가리키는 attempt가
    Payout의 현재 transfer_attempt보다 낮으면(낡은/지연 배달) 조용히
    버려야 한다 -- 이미 확정된 최신 attempt를 되돌리면 안 된다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    confirm_resp = _confirm_payout(client, dev, requested["idempotency_key"])
    assert confirm_resp.json()["transfer_status"] == "completed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    # 지금 진행 중인(그리고 이미 확정된) attempt가 2라고 흉내낸다 -- 실물
    # TossPayoutAdapter가 재시도마다 이 값을 올리는 것과 같은 모양이다.
    Payout.objects.filter(pk=payout.pk).update(transfer_attempt=2)

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            # attempt=1(낡은 시도)의 지연 배달을 흉내낸다 -- 이미 attempt 2로
            # 넘어간 뒤라 이 결과는 버려야 한다.
            "entityBody": {"refPayoutId": f"{requested['idempotency_key']}-1", "status": "FAILED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200

    payout.refresh_from_db()
    # 되돌리지 않았다 -- COMPLETED도, attempt 자체도.
    assert payout.transfer_status == Payout.TransferStatus.COMPLETED
    assert payout.transfer_attempt == 2


@pytest.mark.django_db
def test_toss_payout_interrupted_claim_is_recoverable_after_staleness_threshold(client, ready):
    """#57 코드리뷰 지적 6(5차): 벤더에 닿기도 전에 끊긴 요청(ConnectionError)은
    transfer_status=REQUESTED로 영구히 멈춘다 -- query_status도 vendor_payout_id가
    없어 우리 ref로 조회하는데, 그 조회조차 pending만 돌려주면 회복 경로가
    없다. transfer_claimed_at 기반 재선점(staleness threshold)이 그 회복
    경로다: 문턱을 넘기 전에는 재선점하지 않고(진행 중일 수 있으니), 넘긴
    뒤에는 새 attempt로 다시 시도할 수 있다."""

    from unittest.mock import Mock, patch

    import requests

    from payouts.adapters_toss import jwe_encrypt

    def _encrypted_response(status_code, body):
        token = jwe_encrypt(body, secure_key_hex=_R4_SECURE_KEY_HEX)
        response = Mock()
        response.status_code = status_code
        response.text = token
        response.json.side_effect = ValueError("jwe body")
        return response

    def _not_found_response():
        response = Mock()
        response.status_code = 404
        response.text = ""
        response.json.side_effect = ValueError("no body")
        return response

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    # 이 Developer는 이미 Seller가 READY다 -- confirm_payout의 첫 직접 호출이
    # 곧바로 실이체(POST)를 시도하는 시나리오를 재현한다.
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    Seller.objects.create(
        developer_id=developer_id,
        seller_id="already-ready-seller-interrupt",
        status=Seller.Status.PARTIALLY_APPROVED,
        weekly_limit_amount=10_000_000,
    )

    t0 = clock.now()
    _freeze(t0)

    with override_settings(
        PAYOUT_ADAPTER_MODE="payouts.adapters_toss.TossPayoutAdapter",
        TOSS_API_SECRET_KEY="test-secret-key",
        TOSS_API_SECURE_KEY=_R4_SECURE_KEY_HEX,
    ):
        # 1) 벤더에 닿기도 전에 끊긴다 -- POST는 ConnectionError, 이어서
        #    confirm_payout이 PayoutTimeoutError를 잡고 query_status로
        #    재확인하지만 vendor_payout_id가 없어 ref 조회로 폴백하고,
        #    벤더는 이 시도 자체를 모르므로 404("pending")를 준다.
        with patch(
            "payouts.adapters_toss.requests.post",
            side_effect=requests.ConnectionError("connection reset"),
        ):
            with patch("payouts.adapters_toss.requests.get") as mock_get_1:
                mock_get_1.return_value = _not_found_response()
                first_resp = _confirm_payout(client, dev, requested["idempotency_key"])

        assert first_resp.status_code == 200
        payout.refresh_from_db()
        assert payout.status == Payout.Status.REQUESTED  # 아직 확정 안 됨(pending)
        assert payout.transfer_status == Payout.TransferStatus.REQUESTED
        assert payout.transfer_attempt == 1
        claimed_at_after_interrupt = payout.transfer_claimed_at
        assert claimed_at_after_interrupt is not None

        # 2) 문턱(60초)을 넘기 전에 곧바로 재시도하면 아직 재선점하지 않는다
        #    -- 실제로 진행 중일 수도 있으므로 성급하게 뺏지 않는다. 벤더
        #    POST는 이번에도 나가지 않아야 한다.
        with patch("payouts.adapters_toss.requests.post") as mock_post_too_soon:
            with patch("payouts.adapters_toss.requests.get") as mock_get_2:
                mock_get_2.return_value = _not_found_response()
                too_soon_resp = _confirm_payout(client, dev, requested["idempotency_key"])

        assert too_soon_resp.status_code == 200
        mock_post_too_soon.assert_not_called()
        payout.refresh_from_db()
        assert payout.transfer_attempt == 1  # 재선점되지 않았다
        assert payout.transfer_status == Payout.TransferStatus.REQUESTED

        # 3) 문턱을 넘긴 뒤에는 재선점해 새 attempt로 다시 시도할 수 있고,
        #    이번엔 벤더가 실제로 성공을 돌려준다 -- 중단된 상태가 영구히
        #    멈추지 않고 회복됐다.
        _freeze(t0 + timedelta(seconds=61))
        with patch("payouts.adapters_toss.requests.post") as mock_post_recovered:
            mock_post_recovered.return_value = _encrypted_response(
                200, {"id": "toss-vendor-id-recovered", "status": "COMPLETED"}
            )
            recovered_resp = _confirm_payout(client, dev, requested["idempotency_key"])

    assert recovered_resp.status_code == 200
    assert recovered_resp.json()["transfer_status"] == "completed"
    assert mock_post_recovered.call_count == 1

    payout.refresh_from_db()
    assert payout.transfer_attempt == 2  # 재선점으로 새 attempt를 받았다
    assert payout.transfer_status == Payout.TransferStatus.COMPLETED
    assert payout.vendor_payout_id == "toss-vendor-id-recovered"


@pytest.mark.django_db
def test_participation_says_request_payout_when_the_last_payout_attempt_failed(client, ready):
    """벤더가 거절해 Payout 이 FAILED 로 끝나면 「내 참가 현황」은 「지급대행 등록 대기」가
    아니라 「지급을 다시 요청하세요」다 (#130) — 실제로 가능한 행동이 그것이고
    (get_or_create_payout 이 FAILED 뒤 새 REQUESTED 행을 만든다), 지급 화면의 문구도 이미
    그렇게 말한다. 전에는 status 별 분기의 fallthrough 가 FAILED 를 잘못 말했다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    failed = _confirm_payout(client, dev, requested["idempotency_key"], simulate="failed")
    assert failed.json()["status"] == "failed"

    from scoring.models import Score

    Score.objects.create(
        submission_id=submission["id"], percentage=100, model_version="test", prompt="", reasoning=[]
    )

    resp = client.get("/api/submissions/mine", **_auth_header(dev["access"]))
    assert resp.status_code == 200
    row = next(r for r in resp.json()["items"] if r["contest_id"] == contest["id"])
    assert row["next_action"] == "request_payout"


@pytest.mark.django_db
def test_operator_queue_flags_an_unclassifiable_payout_as_operator_hold_and_logs(client, caplog, ready):
    """Hold 표에 없는 조합은 조용히 지나가지 않는다 (#130) — 돈은 움직이지 않고 사람의
    차례로 표시되며 ERROR 로그가 남는다. 도달 불가여야 하는 곳에 도달했다면 불변식이
    깨진 것이고, 무엇이 참인지 모르는 상태에서 통과시킬 이유가 없다(ADR-0025 와 같은
    규율). 표 밖의 status 값을 DB 에 직접 심어 재현한다."""

    import logging

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    Payout.objects.filter(idempotency_key=requested["idempotency_key"]).update(status="bogus")

    operator = _operator_client()
    with caplog.at_level(logging.ERROR):
        resp = operator.get("/api/operator/payouts")
    assert resp.status_code == 200
    row = next(r for r in _queue_rows(resp) if r["idempotency_key"] == requested["idempotency_key"])
    assert row["blocked_on"] == "operator"
    assert any("bogus" in record.getMessage() for record in caplog.records)


@pytest.mark.django_db
def test_toss_payout_webhook_falls_back_to_vendor_payout_id_when_ref_is_absent(client, ready):
    """`refPayoutId` 없이 `data.id` 만 온 웹훅도 받는다 (#91).

    폴백 경로는 `data.id` 를 우리 `refPayoutId`(`{idempotency_key}-{attempt}`)인 양
    파싱했는데, `data.id` 는 **벤더가 만든 자기 식별자**다(`TossPayoutAdapter` 가 POST
    응답의 `id` 를 그대로 `Payout.vendor_payout_id` 에 저장한다). UUID 도 아니고 attempt
    접미어도 없으니 `parse_vendor_ref` 가 언제나 None 을 돌려주고, 이 폴백은 **항상 422**
    였다 — 있으나 마나가 아니라, 있는데 반드시 실패하는 경로였다. 벤더 식별자로 조회하는
    길이 이미 있으므로(`vendor_payout_id`) 그것을 쓴다.
    """

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    # 실이체 시도가 벤더 식별자를 받아 둔 상태를 재현한다 — adapter 가 POST 응답의
    # `id` 를 저장하는 그 자리다.
    Payout.objects.filter(idempotency_key=requested["idempotency_key"]).update(
        vendor_payout_id="toss-vendor-payout-99"
    )

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            # refPayoutId 가 없다 — 벤더가 자기 식별자만 실어 보낸 경우다.
            "entityBody": {"id": "toss-vendor-payout-99", "status": "COMPLETED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID="whid-fallback-1",
        )

    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "confirmed_identity_pending"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING


@pytest.mark.django_db
def test_toss_payout_webhook_does_not_apply_an_unknown_vendor_payout_id(client, ready):
    """폴백이 열렸다고 아무 식별자나 통과시키지 않는다 (#91).

    #170 이 응답을 404 에서 200 으로 바꿨지만(모르는 참조는 「내 것이 아니다」이지
    「전달 실패」가 아니다) 이 티켓이 지키려던 것은 상태 코드가 아니라 **아무
    Payout 도 건드리지 않는다**는 쪽이다 — 그것을 직접 단언한다."""

    sponsor, dev, contest, submission = ready
    _request_payout(client, dev, contest["id"])

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {"eventType": "payout.changed", "entityBody": {"id": "nobody-knows-this", "status": "COMPLETED"}}
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID="whid-fallback-2",
        )

    assert resp.status_code == 200, resp.content
    # 아무 Payout 도 이 웹훅으로 전진하지 않았다 — 이것이 #91 의 실제 요구다.
    assert not Payout.objects.exclude(status=Payout.Status.REQUESTED).exists()
    assert not PayoutWebhookDelivery.objects.exists()


@pytest.mark.django_db
def test_toss_payout_webhook_falls_back_when_the_reference_is_present_but_unparseable(client, ready):
    """참조가 **있는데 못 읽는** 경우에도 폴백이 산다 (#91, 코드리뷰).

    폴백을 「refPayoutId 가 아예 없을 때」로만 열어 두면, 벤더가 접미어 없는 옛
    참조를 돌려주거나 값이 잘려 오는 순간 그 웹훅은 재전송을 몇 번 받든 영구히
    422 다 — 폴백이 막으려던 바로 그 상황이다. 읽을 수 없는 참조는 「없는 것」과
    같이 취급하고 벤더 식별자로 넘어간다.
    """

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    Payout.objects.filter(idempotency_key=requested["idempotency_key"]).update(
        vendor_payout_id="toss-vendor-payout-legacy"
    )

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {
                # 접미어가 없다 — `parse_vendor_ref` 가 읽지 못하는 형식이다.
                "refPayoutId": str(requested["idempotency_key"]),
                "id": "toss-vendor-payout-legacy",
                "status": "COMPLETED",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID="whid-fallback-3",
        )

    assert resp.status_code == 200, resp.content
    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.CONFIRMED_IDENTITY_PENDING


@pytest.mark.django_db
def test_toss_payout_webhook_422s_when_neither_identifier_can_be_resolved(client, ready):
    """폴백까지 실패하면 그때는 422 다 (#91) — 읽을 수 없는 참조에 짚이는
    벤더 식별자도 없으면 이 웹훅으로는 어느 Payout 인지 알 길이 없다."""

    sponsor, dev, contest, submission = ready
    _request_payout(client, dev, contest["id"])

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {"eventType": "payout.changed", "entityBody": {"refPayoutId": "not-a-reference", "status": "COMPLETED"}}
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID="whid-fallback-4",
        )

    assert resp.status_code == 422, resp.content


@pytest.mark.django_db
def test_toss_payout_webhook_422s_when_entity_body_is_missing(client, ready):
    """entityBody 자체가 없으면 「우리 추정이 또 틀렸다」는 신호다(#173) —
    #170 이 200 으로 덮은 것은 모르는 *참조*이지 못 읽는 *본문*이 아니다.
    (예전 봉투 키 `data` 로 온 웹훅이 바로 이 모양이다.)"""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "data": {"refPayoutId": f"{requested['idempotency_key']}-0", "status": "COMPLETED"},
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 422, resp.content

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.REQUESTED  # 건드리지 않았다


@pytest.mark.django_db
def test_toss_seller_webhook_422s_when_entity_body_is_missing(client, ready):
    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approval_required")

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {"eventType": "seller.changed", "data": {"refSellerId": "x", "status": "APPROVED"}}
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 422, resp.content


@pytest.mark.django_db
def test_toss_seller_webhook_falls_back_to_id_field_when_ref_seller_id_is_unrecognized(client, ready):
    """벤더 문서의 Seller 객체 필드는 `id` 다(#173, 웹 확인) — `sellerId` 는
    없다. `refSellerId`(우리가 보낸 `codemit-developer-{id}`)로 찾는 기존
    경로가 안 먹히면 `entityBody.id`(우리가 등록 시점에 저장해 둔
    `seller.seller_id`)로 폴백한다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approval_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    assert seller.seller_id  # Fake 등록이 이미 벤더 식별자를 줬다

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": "not-our-convention",
                "id": seller.seller_id,
                "status": "PARTIALLY_APPROVED",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "partially_approved"

    seller.refresh_from_db()
    assert seller.status == Seller.Status.PARTIALLY_APPROVED


@pytest.mark.django_db
def test_toss_seller_webhook_partially_approved_uses_policy_weekly_limit_not_entity_body(client, ready):
    """벤더 문서의 Seller 객체에 weeklyLimit 필드가 없다(#173, 웹 확인) —
    entityBody 에 그 필드를 실어 보내도(실제로는 절대 안 온다) 무시하고
    정책의 기본 한도(ADR-0020)를 쓴다는 판단을 남긴다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])
    _confirm_payout(client, dev, requested["idempotency_key"], seller_simulate="approval_required")

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    developer_id = payout.handover.award.submission.contestsubmission.developer_id
    seller = Seller.objects.get(developer_id=developer_id)
    ref_seller_id = f"codemit-developer-{developer_id}"

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "seller.changed",
            "entityBody": {
                "refSellerId": ref_seller_id,
                "id": seller.seller_id,
                "status": "PARTIALLY_APPROVED",
                # 문서에 없는 필드다 — 코드가 이 값을 읽지 않는다는 것을 함께 증명한다.
                "weeklyLimit": {"amount": 1},
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss-seller",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
        )
    assert resp.status_code == 200, resp.content

    seller.refresh_from_db()
    assert seller.weekly_limit_amount == 10_000_000  # 정책 기본값 -- entityBody 의 1 이 아니다


@pytest.mark.django_db
@pytest.mark.parametrize("vendor_status", ["CANCELED", "DELETED", "REJECTED"])
def test_toss_payout_webhook_maps_undocumented_terminal_statuses_to_failed(client, vendor_status, ready):
    """벤더 문서(웹 확인 — #174)의 Payout.status 일곱 값 중 CANCELED·
    DELETED·REJECTED 를 예전엔 어댑터가 예외로, 이 웹훅은 "진행 중"으로
    서로 다르게 다뤘다. 셋 다 "돈이 나가지 못했다"는 사실이므로 FAILED 와
    같은 도메인 값으로 옮긴다 — 어댑터·웹훅이 같은 표(`adapters_toss` 의
    분류 집합)를 본다."""

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {
                "refPayoutId": f"{requested['idempotency_key']}-0",
                "status": vendor_status,
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        resp = client.post(
            f"{PAYOUTS_URL}/webhook/toss",
            data=payload,
            content_type="application/json",
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
            HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_ID=f"whid-{vendor_status.lower()}",
        )
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "failed"

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.FAILED
    assert payout.journal_entry_id is None  # 원장 분개가 아예 없다 -- 첫 확정 전 거절이다.


@pytest.mark.django_db
def test_toss_payout_webhook_unknown_status_logs_loudly_and_stays_pending(client, caplog, ready):
    """#174 AC: 벤더 문서의 일곱 값 밖의 새 문자열이 와도 이 Payout 하나
    때문에 요청이 죽지 않고(500이 아니라 200), 조용히 삼켜지지도 않는다
    (ERROR 로그로 크게 남는다) — 상태는 건드리지 않는다."""

    import logging

    sponsor, dev, contest, submission = ready
    requested = _request_payout(client, dev, contest["id"])

    transmission_time = "2024-01-01T00:00:00+09:00"
    payload = json.dumps(
        {
            "eventType": "payout.changed",
            "entityBody": {
                "refPayoutId": f"{requested['idempotency_key']}-0",
                "status": "SOMETHING_NEW_FROM_THE_VENDOR",
            },
        }
    ).encode("utf-8")

    with override_settings(TOSS_API_SECURE_KEY=_TEST_TOSS_SECURE_KEY):
        signature = _sign_toss_webhook(payload=payload, transmission_time=transmission_time)
        with caplog.at_level(logging.ERROR):
            resp = client.post(
                f"{PAYOUTS_URL}/webhook/toss",
                data=payload,
                content_type="application/json",
                HTTP_TOSSPAYMENTS_WEBHOOK_TRANSMISSION_TIME=transmission_time,
                HTTP_TOSSPAYMENTS_WEBHOOK_SIGNATURE=signature,
            )
    assert resp.status_code == 200, resp.content
    assert resp.json()["status"] == "requested"  # 건드리지 않았다

    payout = Payout.objects.get(idempotency_key=requested["idempotency_key"])
    assert payout.status == Payout.Status.REQUESTED
    assert any("알 수 없는 status" in record.getMessage() for record in caplog.records)

