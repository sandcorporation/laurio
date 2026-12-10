"""저장소 공개 여부를 마감 전에 반복해서 확인하는 스캔 (#193, ADR-0003/0027).

**제출/수정 API는 GitHub을 치지 않는다** — 마감 직전에 몰리는 제출이 남의
서비스 상태에 인질로 잡히는 것은 돈이 걸린 공모전에서 무거운 사고다(ADR-0027).
대신 이 스캔이 `kind=repository` 자산의 `is_public`이 null이거나 오래된 것을
반복해서 보고 결과를 쓴다. 실패해도 다음 턴이 낫는다(ADR-0003) — 행 처리
예외는 `core.scans.run_scan`이 그 행만 `failed`에 남기고 계속한다.

**Contest 상태로 후보를 좁히지 않는다(#193 코드리뷰 지적).** 처음에는
`PUBLISHED`인 동안만 봤는데(그 값이 제출 화면의 배지이므로, #192), `SCAN_REGISTRY`가
`INSTALLED_APPS` 등록 순서를 따르는 평범한 dict라 `core.scans.run_all`이 한 틱
안에서 `contest-close` 스캔을 이 스캔보다 먼저 돌린다 — 마감 직전에 제출된
저장소는 이 스캔이 한 번도 보기 전에 Contest가 `PUBLISHED`를 벗어나 후보에서
영원히 빠지고, 채점(`scoring.services`)의 `is_public=True` 필터에도 걸려
영영 clone되지 못한다. 대신 "아직 채점되지 않은(Score 없음) Submission"으로
후보를 좁힌다 — 값이 실제로 쓰일 수 있는 창(제출 화면의 배지 + 채점 시점의
clone 여부 판정) 전체를 놓치지 않는다. Score가 있으면 그 채점이 이미 그
시점의 공개 여부를 확정했으므로 더 볼 이유가 없고, 영구 실패
(`ScoringAttempt.permanent=True`, 예: 소스 자체가 없는 Submission)로 확정된
것도 다시 채점될 일이 없으므로 뺀다.
"""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.core.cache import caches
from django.db.models import Q

from core.scans import ScanSpec
from submissions.models import Submission, SubmissionAsset
from submissions.repository_pins import is_pinned, requested_ref, resolve_pinned_commit

from .adapters import GitHubAdapterError, GitHubRefNotFoundError, GitHubRepositoryNotFoundError, get_github_adapter
from .ports import STILL_TO_SCORE  # scoring.apps 가 올린다(#1102)

# 마감 전 화면 배지가 참고할 값이라 아주 자주 다시 볼 필요는 없다 — 참가자가
# 저장소를 공개로 바꾼 뒤 배지가 반영되기까지 이 값만큼 늦을 수 있다는 뜻이고,
# ADR-0003이 이미 "스캔 주기만큼 늦어지는 건 무해하다"고 정한 것과 같은 허용
# 범위다. 아직 모르는 것(null)·비공개로 확인된 것·마감이 임박한 것에 쓴다.
_STALE_AFTER = timedelta(hours=1)
# 한 번 공개로 확인된 저장소는 이만큼 지나야 다시 본다(#490). 공개 여부는 거의 안
# 바뀌고, 채점은 어차피 채점 시점에 직접 재확인한다(#219) — 늦게 반영되는 것은
# 화면 배지뿐이다. 다만 마감까지 이 값보다 적게 남았으면 그 사이 비공개로 바뀐 것을
# 마감 전에 한 번도 못 보므로, 그때부터는 `_STALE_AFTER` 로 돌아간다.
_STALE_AFTER_PUBLIC = timedelta(hours=12)

logger = logging.getLogger(__name__)

# GitHub 일시 실패(5xx·순단·rate limit, #1662)는 행이 스스로 회복되니 경고로만 남긴다. 같은 행이
# 처음 실패한 때부터 이만큼 지나도 낫지 않으면(GitHub 장기 장애·우리 쪽 고장) 그때부터 오류로 올린다.
# 스캔은 분 단위로 도니 30분이면 서른 번가량 연달아 실패한 뒤다.
_TRANSIENT_ESCALATE_AFTER_SECONDS = 30 * 60
# 첫 실패 시각을 들고 있는 시간 — 행이 후보에서 빠지면(채점·삭제) 알아서 사라진다.
_TRANSIENT_STATE_TTL_SECONDS = 6 * 60 * 60


def _transient_key(asset_id: int) -> str:
    return f"repository-visibility:transient-since:{asset_id}"


def _pending_repository_assets(as_of, ctx):
    deadline_near = Q(
        submission__contestsubmission__contest__deadline_at__lte=as_of + _STALE_AFTER_PUBLIC
    )
    assets = SubmissionAsset.objects.filter(
        kind=SubmissionAsset.Kind.REPOSITORY,
        # 강의실 제출물은 공모전 Score 가 영영 생기지 않아, 제품으로 가르지 않으면
        # 한 시간마다 영원히 후보가 된다 — 쓰는 곳도 없는 값을 위해 GitHub 호출이
        # 제출 수만큼 끝없이 쌓여 prod 의 API 한도를 막았다(GlitchTip 오류 80).
        # 강의실 채점은 채점 시점에 `check_public` 을 직접 부른다.
        submission__product=Submission.Product.CONTEST,
    )
    # Score 없음·영구 실패 아님은 채점 앱이 올린다(#1102) — 이 앱이 채점 행을 직접 걷지 않게.
    return (
        STILL_TO_SCORE.get()(assets)
        .filter(
            Q(is_public__isnull=True)
            | Q(is_public_checked_at__lt=as_of - _STALE_AFTER_PUBLIC)
            | (
                Q(is_public_checked_at__lt=as_of - _STALE_AFTER)
                & (Q(is_public=False) | deadline_near)
            )
        )
    )


def _check_repository_visibility(asset, as_of, ctx):
    """자산 하나의 공개 여부를 다시 확인하고 조건 없이 갱신한다.

    조건부 UPDATE(ADR-0003)가 필요 없다 — 이 값은 참가자 사이의 경합이 없는
    "지금 이 순간의 사실"을 다시 쓰는 것뿐이라, 두 스캔이 겹쳐 돌아도 같은 결과로
    수렴한다(멱등). `check_visibility`가 예외를 던지면 이 함수도 그대로 던진다 —
    `core.scans.run_scan`이 그 행만 `failed`에 남기고 다음 스캔이 다시 본다.

    지난 확인의 ETag 를 보내고(#490) 304 면 `is_public` 은 그대로, 확인 시각만 올린다
    — GitHub 은 그 호출을 시간당 한도에 세지 않는다.
    """

    adapter = get_github_adapter()
    try:
        result = adapter.check_visibility(asset.value, etag=asset.is_public_etag or None)
    except GitHubRepositoryNotFoundError:
        raise
    except GitHubAdapterError as exc:
        return _on_transient_failure(asset, exc)
    _forget_transient(asset.id)
    is_public = asset.is_public if result.unchanged else result.is_public
    SubmissionAsset.objects.filter(pk=asset.pk).update(
        is_public=is_public, is_public_checked_at=as_of, is_public_etag=result.etag
    )
    row = {"asset_id": asset.id, "is_public": is_public, "unchanged": result.unchanged}
    if is_public and requested_ref(asset):
        row["ref_found"] = _check_repository_ref(asset, adapter, unchanged=result.unchanged)
    return row


def _on_transient_failure(asset, exc: GitHubAdapterError) -> dict:
    """일시 실패 — 경고만 남기고 행은 다음 스캔에 맡긴다. 오래 계속되면 예외를 그대로 올려
    실행기가 오류(`logger.exception`)로 남기게 한다. 이 스캔의 일시 실패에만 적용한다 —
    실행기 전체의 오류 수준은 낮추지 않는다. 첫 실패 시각은 공용 캐시에 둔다(마이그레이션 없이,
    캐시가 비면 시간이 다시 센다 = 오류로 올리는 것이 늦어질 뿐)."""

    now = time.time()
    try:
        cache = caches["rate_limits"]
        key = _transient_key(asset.id)
        cache.add(key, now, timeout=_TRANSIENT_STATE_TTL_SECONDS)
        since = cache.get(key, now)
    except Exception:  # noqa: BLE001 - 캐시 장애가 스캔을 막으면 안 된다; 그때는 일시 실패로만 본다.
        since = now
    if now - since >= _TRANSIENT_ESCALATE_AFTER_SECONDS:
        raise exc
    logger.warning(
        "저장소 공개 여부 확인이 일시적으로 실패했다(asset=%s, %.0f분째) — 다음 스캔이 다시 본다: %s",
        asset.id,
        (now - since) / 60,
        exc,
    )
    return {"asset_id": asset.id, "transient_failure": True}


def _forget_transient(asset_id: int) -> None:
    try:
        caches["rate_limits"].delete(_transient_key(asset_id))
    except Exception:  # noqa: BLE001
        pass


def _check_repository_ref(asset, adapter, *, unchanged: bool) -> bool:
    """브랜치·커밋으로 낸 자산의 ref 도 같이 확인한다(#777) — 공개 여부를 먼저 쓴 뒤에 한다.
    이 확인이 순단으로 죽어도 방금 쓴 공개 여부는 남고, 이 행만 `failed` 로 다음 스캔이 본다.

    아직 안 박혔으면 **처음 성공한 이 확인이 박는다**(`resolve_pinned_commit`). 박힌 뒤에는 그
    SHA 가 아직 있는지 본다(force push 로 사라질 수 있다) — 다만 저장소 표현이 지난 확인과
    같다고(304) GitHub 이 말했고 지난번에 찾았었다면 push 가 없었으니 다시 묻지 않는다.
    """

    if unchanged and is_pinned(asset) and asset.repository_ref_found is True:
        return True
    try:
        if is_pinned(asset):
            adapter.resolve_ref(asset.value, asset.repository_commit_sha)
        else:
            resolve_pinned_commit(asset, adapter)
    except GitHubRefNotFoundError:
        SubmissionAsset.objects.filter(pk=asset.pk).update(repository_ref_found=False)
        return False
    SubmissionAsset.objects.filter(pk=asset.pk).update(repository_ref_found=True)
    return True


REPOSITORY_VISIBILITY_SCAN = ScanSpec(
    name="repository-visibility",
    candidates=_pending_repository_assets,
    handle_row=_check_repository_visibility,
)
