"""시험 세계 공장(`tests/world_factory.py`)이 HTTP 흐름과 같은 행을 남기는가 (#1575).

공장은 가입·본인확인·개최·결제·제출·마감·선정·인수 확인을 서비스 함수·ORM 으로 짓는다. 이 시험은 같은 흐름을
HTTP 로 한 번, 공장으로 한 번 지어(같은 입력·같은 멈춘 시계) 모든 테이블의 행을 대조한다. 뷰가 새 행을 더하거나 값을
바꿨는데 공장이 따라가지 않으면 여기서 빨갛다 — 공장을 쓰는 시험 수십 건이 말없이 다른 세계 위에서 돌지 않게 하는 장치다.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.apps import apps
from django.db import transaction
from django.db.models import DateTimeField, ForeignKey, UUIDField

from contests.models import Category, DeliverableType
from payouts.tests import test_payouts as http
from tests import world_factory as factory

_BACKEND = Path(__file__).resolve().parents[2]

# HTTP 길에만 있는 기록이다. 앞은 웹훅을, 뒤 셋은 마감에 쏘는 틱(모든 스캔 한 바퀴)을 거쳐야 남는다 — 공장은 마감 스캔
# 하나만 돌려 그 스캔들의 부산물(채점 시도·경보 상태·색인 진행 표시)을 짓지 않는다. 그 부산물에 기대는 시험은 공장을 쓰지 않는다.
_SKIPPED_MODELS = {
    "payments.WebhookDelivery",
    "contests.ContestSearchReindexState",
    "scoring.ScoringAttempt",
    "ops_metrics.AlertState",
}


# 호출마다 무작위로 정해지는 열 — 토큰 식별자, 그리고 `*_encrypted` 암호문(같은 평문도 매번 다른 암호문이다. 평문은 `*_sealed` 로 대조된다).
_RANDOM_COLUMNS = {"jti", "password", "date_joined"}  # 쓸 수 없는 비밀번호의 무작위 꼬리·장고 기본값이 부르는 실제 시각


def _is_ours(model) -> bool:
    """이 저장소의 앱 모델인가 — 사용자(`auth.User`)는 가입 행이라 같이 대조하고, 나머지 장고·서드파티 테이블(세션·콘텐츠타입)은 대조하지 않는다."""

    label = model._meta.app_label
    return label == "auth" or (
        Path(apps.get_app_config(label).path).is_relative_to(_BACKEND) and ".venv" not in Path(apps.get_app_config(label).path).parts
    )


def _scrub(value):
    """JSON 열 안의 행 번호(`contest_id`)를 뺀다."""

    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items() if not k.endswith("_id")}
    if isinstance(value, list):
        return [_scrub(v) for v in value]
    return value


def _normalised_rows() -> dict[str, list[dict]]:
    """모든 테이블의 행 — 기본키·외래키·UUID·자동 시각을 뺀 값. 행 순서는 기본키 순이다."""

    out: dict[str, list[dict]] = {}
    for model in apps.get_models():
        if not _is_ours(model) or model._meta.label in _SKIPPED_MODELS:
            continue
        fields = [
            f
            for f in model._meta.concrete_fields
            if not f.primary_key
            and f.attname not in _RANDOM_COLUMNS
            and not f.attname.endswith(("_encrypted", "_id"))  # 행 번호를 담은 열(외래키가 아닌 정수 참조 포함)
            and not isinstance(f, (ForeignKey, UUIDField))
            and not (isinstance(f, DateTimeField) and (f.auto_now or f.auto_now_add))
        ]
        rows = []
        for row in model.objects.order_by("pk"):
            values = {f.attname: getattr(row, f.attname) for f in fields}
            for key, value in list(values.items()):
                # 제출 자료의 object_key 에는 무작위 꼬리가 붙는다.
                if isinstance(value, str) and "/" in value and value.startswith("submission:"):
                    values[key] = value.rsplit("/", 1)[0]
                values[key] = _scrub(values[key])
                # 메모에 들어간 행 번호(`Contest #2`)는 시퀀스가 되감기지 않아 두 번째 길에서 달라진다.
                if isinstance(value, str):
                    values[key] = re.sub(r"#\d+", "#N", re.sub(r"submission:\d+:\d+:", "submission:N:N:", values[key]))
            rows.append(values)
        if rows:
            out[model._meta.label] = rows
    return out


def _by_http(client, category, landing_type):
    return http._ready_for_payout(client, category, landing_type)


def _by_factory(client, category, landing_type):
    return factory.ready_for_payout(category, landing_type)


@pytest.mark.django_db
def test_factory_builds_the_same_rows_as_the_http_flow(client, clock):
    category = Category.objects.create(name="라이프스타일")
    landing_type = DeliverableType.objects.create(name="랜딩·원페이지", minimum_prize=500_000)

    snapshots = {}
    for label, build in (("http", _by_http), ("factory", _by_factory)):
        # 같은 입력으로 두 번 짓는다 — 각 길은 savepoint 안에서 짓고 되감는다(멈춘 시계·같은 계정 이름).
        # 시계 고정 행(ClockOverride)도 같이 되감겨 두 번째 길이 첫 길의 고정을 물려받지 않는다.
        with transaction.atomic():
            sponsor, dev, contest, submission = build(client, category, landing_type)
            assert contest["id"] and submission["id"] and sponsor["access"] and dev["access"]
            snapshots[label] = _normalised_rows()
            transaction.set_rollback(True)

    http_rows, factory_rows = snapshots["http"], snapshots["factory"]
    assert factory_rows.keys() == http_rows.keys(), {
        "HTTP 에만": sorted(http_rows.keys() - factory_rows.keys()),
        "공장에만": sorted(factory_rows.keys() - http_rows.keys()),
    }
    for label in http_rows:
        assert factory_rows[label] == http_rows[label], label



@pytest.mark.django_db
def test_factory_publishes_a_contest_with_requirements_like_the_http_flow(client, clock):
    """요구사항이 붙는 개최(필수·선택·가산, 배점, 숨김)도 뷰가 남기는 행과 같다."""

    from tests.integration.test_source_readings import _publish_contest_over_http

    category = Category.objects.create(name="라이프스타일")
    landing_type = DeliverableType.objects.create(name="랜딩·원페이지", minimum_prize=500_000)
    requirements = [
        {"text": "로그인 기능이 있다", "grade": "required"},
        {"text": "테스트가 있다", "grade": "optional", "points": 4},
        {"text": "다크 모드가 있다", "grade": "bonus", "hidden": True},
    ]
    deadline = clock.now() + timedelta(hours=3)

    snapshots = {}
    for label in ("http", "factory"):
        with transaction.atomic():
            if label == "http":
                sponsor, contest = _publish_contest_over_http(
                    client, category=category, deliverable_type=landing_type, deadline_at=deadline, requirements=requirements
                )
            else:
                sponsor, contest = factory.published_contest(
                    category, landing_type, sponsor_uid="sponsor-1", sponsor_ci="sponsor-ci-1", deadline_at=deadline,
                    prize=900_000, requirements=requirements,
                )
            assert contest["id"] and sponsor["access"]
            snapshots[label] = _normalised_rows()
            transaction.set_rollback(True)

    http_rows, factory_rows = snapshots["http"], snapshots["factory"]
    assert factory_rows.keys() == http_rows.keys(), {
        "HTTP 에만": sorted(http_rows.keys() - factory_rows.keys()),
        "공장에만": sorted(factory_rows.keys() - http_rows.keys()),
    }
    for label in http_rows:
        assert factory_rows[label] == http_rows[label], label
    assert [r["grade"] for r in http_rows["contests.Requirement"]] == ["required", "optional", "bonus"]
