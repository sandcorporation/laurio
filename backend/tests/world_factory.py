"""시험 세계를 HTTP 없이 짓는 공장(#1575).

공모전 흐름(가입 → 본인확인 → 개최 → 결제 → 제출 → 마감 → 선정 → 인수 확인)을 시험마다 HTTP 로 짓으면 요청이 서른 개 가까이
돈다(요청당 7~13ms). 시험이 **검사하는 행동**은 HTTP 로 그대로 두고, 그 앞의 **준비**만 서비스 함수·ORM 으로 짓는다 —
이 모듈이 그 준비의 유일한 자리다. 옮겨 짓는 것이 HTTP 와 같은 행을 남기는지는 `tests/integration/test_world_factory.py`
가 같은 흐름을 두 길로 지어 행마다 대조한다(공장이 뷰를 흉내 내다 어긋나면 거기서 빨갛다).

HTTP 로 남기는 것(서비스 함수가 없고 로직이 뷰 안에만 있어 흉내 내면 어긋날 자리):
- 요구사항이 붙은 공모전 개최(`POST /contests` 의 요구사항·금칙어 검사) — 공장은 요구사항 없는 개최만 짓는다.
- 제출의 자료 검증·자가 응답(`_clean_assets_in`·`_replace_requirement_responses`) — 공장은 소스 자료 하나짜리 제출만 짓는다.
- 채점·이의·배분처럼 시험이 직접 검사하는 흐름은 각 시험이 HTTP 로 부른다.

돌려주는 값의 모양은 시험이 HTTP 응답에서 읽던 것과 같다 — 사용자는 `{"access", "user_id"}`, 공모전·제출은 `{"id", ...}`.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from tests import clock

from accounts.identity import attach_social_account, decide_email
from accounts.models import DeveloperProfile, SocialAccount, SponsorProfile
from accounts.sanitize import sanitize_free_text
from accounts.social import get_adapter as social_adapter
from accounts.tokens import issue_token_pair
from awards.api import award_contest_submission
from contests.models import Contest, ContestSubmission
from core.clock import Clock
from core.models import ClockOverride
from core.scans import run_scan
from handovers.models import Handover
from handovers.services import release_escrow
from ledger.charges import Outcome, apply_vendor_outcome
from ledger.pg import get_adapter as pg_adapter
from payments.models import Payment
from policies.scope import current_policy
from submissions.models import SubmissionAsset
from verification.models import Verification

KAKAO = "kakao"


def user(uid: str, *, email: str | None = None) -> dict:
    """소셜 로그인(`POST /auth/social/kakao/login`)과 같은 결과 — 없으면 가입시키고 토큰을 낸다."""

    email = email or f"{uid}@example.com"
    profile = social_adapter(KAKAO).fetch_profile(f"{uid}:{email}")
    account = SocialAccount.objects.select_related("user").filter(
        provider=profile.provider, provider_uid=profile.provider_uid
    ).first()
    if account is None:
        model = get_user_model()
        created = model(
            username=f"{profile.provider}:{profile.provider_uid}"[:150],
            email=decide_email(profile, for_user_id=None).email,
        )
        created.set_unusable_password()
        created.save()
        attach_social_account(created, profile, linked=False)
        found = created
    else:
        found = account.user
    pair = issue_token_pair(found.id)
    return {"access": pair.access, "refresh": pair.refresh, "user_id": found.id}


def verify(account: dict, *, ci: str, name: str = "사람", birth: str = "1995-01-01") -> None:
    """`POST /verification/verify` 가 성인에게 남기는 행 — 휴대폰 번호는 없다."""

    verification, _created = Verification.objects.get_or_create(user_id=account["user_id"])
    verification.real_name = name
    verification.birth_date = date.fromisoformat(birth)
    verification.status = Verification.Status.VERIFIED
    verification.reason = ""
    verification.set_ci(ci)
    verification.di = f"{ci}-di"
    verification.verified_at = clock.now()
    verification.save()


def verified_user(uid: str, ci: str) -> dict:
    account = user(uid)
    verify(account, ci=ci)
    return {"access": account["access"], "user_id": account["user_id"]}


def sponsor_profile(account: dict, *, display_name: str) -> None:
    profile, _created = SponsorProfile.objects.get_or_create(user_id=account["user_id"])
    profile.display_name = sanitize_free_text(display_name)
    profile.save()


def published_contest(
    category,
    deliverable_type,
    *,
    sponsor_uid: str = "sponsor-1",
    sponsor_ci: str | None = None,
    deadline_at,
    prize: int = 1_000_000,
) -> tuple[dict, dict]:
    """본인확인한 개최자가 공모전을 열고 결제까지 마쳐 공개된 상태 — (sponsor, contest)."""

    sponsor = verified_user(sponsor_uid, sponsor_ci or f"{sponsor_uid}-ci")
    sponsor_profile(sponsor, display_name=f"{sponsor_uid} 개최자")
    sponsor_row = SponsorProfile.objects.get(user_id=sponsor["user_id"])
    minimum = deliverable_type.minimum_prize
    contest = Contest.objects.create(
        sponsor=sponsor_row,
        title=sanitize_free_text(f"{sponsor_uid}의 공모전"),
        category=category,
        description=sanitize_free_text(""),
        prize=prize,
        deadline_at=deadline_at,
        status=Contest.Status.DRAFT,
        required_minimum_prize=minimum,
        is_underfunded=prize < minimum,
        require_demo_video=False,
        require_screenshot=False,
    )
    contest.deliverable_types.set([deliverable_type])

    payment = Payment.objects.create(
        contest=contest,
        prize_amount=contest.prize,
        listing_fee_amount=current_policy().contest_listing_fee,
        status=Payment.Status.REQUESTED,
    )
    pg_adapter().request_payment(order_id=str(payment.order_id), amount=payment.total_amount)
    apply_vendor_outcome(
        Payment.objects.select_related("contest"), order_id=payment.order_id, outcome=Outcome.PAID
    )
    contest.refresh_from_db()
    assert contest.status == Contest.Status.PUBLISHED, contest.status
    return sponsor, {"id": contest.id, "status": contest.status, "prize": contest.prize, "title": contest.title}


def source_object_key(contest_id: int, developer_user_id: int) -> str:
    return f"submission:{contest_id}:{developer_user_id}:source/{uuid.uuid4().hex}"


def submit(dev: dict, contest_id: int) -> dict:
    """`POST /contests/{id}/submissions` 가 소스 자료 하나로 남기는 제출."""

    contest = Contest.objects.get(id=contest_id)
    developer, _created = DeveloperProfile.objects.get_or_create(user_id=dev["user_id"])
    submission = ContestSubmission.objects.create(
        user_id=dev["user_id"],
        product=ContestSubmission.Product.CONTEST,
        contest=contest,
        developer=developer,
        source_access_consent_at=None,
    )
    source = source_object_key(contest_id, dev["user_id"])
    asset = SubmissionAsset.objects.create(
        submission=submission,
        kind=SubmissionAsset.Kind.SOURCE,
        value=source,
        label="",
        test_account="",
        order=0,
        content_type="",
        repository_ref="",
        repository_commit_sha="",
    )
    return {
        "id": submission.id,
        "assets": [
            {"id": asset.id, "kind": "source", "value": source, "label": "", "test_account": "", "order": 0}
        ],
    }


def freeze(at) -> None:
    ClockOverride.objects.update_or_create(pk=1, defaults={"overridden_at": at})


def close_contest(contest: dict, *, deadline) -> None:
    """마감을 지나게 하고 마감 스캔(`contest-close`)만 돈다 — 시계는 마감 1분 뒤에 멈춘 채 남는다."""

    freeze(deadline + timedelta(minutes=1))
    run_scan("contest-close", as_of=Clock.now())
    assert Contest.objects.get(id=contest["id"]).status == Contest.Status.CLOSED


def award(contest_id: int, submission_id: int) -> None:
    """`POST /contests/{id}/award` 의 몸 — 개최자 본인 확인(뷰)만 빠진다."""

    award_contest_submission(Contest.objects.select_related("sponsor").get(id=contest_id), submission_id)


def accept_handover(contest_id: int) -> None:
    handover = Handover.objects.select_related("award__contest__sponsor").get(award__contest_id=contest_id)
    if handover.acceptable():
        release_escrow(handover, released_via=Handover.ReleasedVia.SPONSOR_ACCEPTED)


def ready_for_payout(
    category, deliverable_type, *, sponsor_uid="sponsor-1", dev_uid="dev-1", prize=1_000_000
):
    """에스크로까지 풀린 공모전 하나 — (sponsor, dev, contest, submission)."""

    deadline = clock.now() + timedelta(hours=1)
    sponsor, contest = published_contest(
        category, deliverable_type, sponsor_uid=sponsor_uid, deadline_at=deadline, prize=prize
    )
    dev = verified_user(dev_uid, f"{dev_uid}-ci")
    submission = submit(dev, contest["id"])
    close_contest(contest, deadline=deadline)
    award(contest["id"], submission["id"])
    accept_handover(contest["id"])
    return sponsor, dev, contest, submission
