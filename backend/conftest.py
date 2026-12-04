"""프로젝트 전역 pytest 픽스처.

`FakeStorageAdapter._store`(#12)와 `FakePGAdapter._final_refund_status`(#17
리뷰 지적)는 둘 다 인스턴스가 아니라 클래스 레벨 딕셔너리다 —
`storage.adapters.get_storage_adapter()`/`payments.adapters.get_adapter()`가
호출마다 새 인스턴스를 만들기 때문에, 한 요청에서 남긴 상태가 다른 요청(채점
스캔, 환불 재확인 스캔 등)에서도 보이려면 인스턴스를 넘어 프로세스 수명 동안
유지되는 저장소가 필요해서 그렇게 설계했다. 하지만 DB는
`@pytest.mark.django_db`가 트랜잭션 롤백으로 테스트마다 초기화해주는 반면, 이
딕셔너리들은 아무도 비우지 않으면 프로세스(테스트 세션) 수명 내내 쌓인다 —
테스트 간 격리가 깨지고(다른 테스트가 쓴 object_key/환불 상태가 남의 세션에도
보임) 메모리도 계속 자란다(#12 리뷰 지적, #17 리뷰 지적). autouse로 매 테스트
전후 비운다.
"""

import ipaddress
import os
import resource
import socket
import sys
import time

from datetime import date
from pathlib import Path

import pytest
from django.conf import settings
from django.core.cache import caches
from django.db import connections
from django.test import override_settings
from django.urls import get_resolver

from contests.search import FakeContestSearchAdapter
from contests.view_flush_store import InMemoryChangedContestsStore
from core.events import FakeEventBus
from core.request_id import _current as _request_id_var
from payments.adapters import FakePGAdapter
from storage.adapters.fake import FakeStorageAdapter
from tests.fast_flush import install as _install_fast_flush

# `transaction=True` 시험의 뒷정리를 쓴 표만 비우는 길로(#1575, `tests/fast_flush.py`) — 시험 하나 뒤 0.28초 → 0.05초.
_install_fast_flush()

# --- 시험 하나의 CPU 한도 ----------------------------------------------------
#
# 시험 하나의 본문(call 단계)이 쓴 CPU 시간이 한도를 넘으면 실패로 바꾼다
# (2026-10-02). 벽시계가 아니라 CPU 로 재는 이유: 벽시계는 CI 가 붐빌 때
# 한도 근처의 시험이 빌드마다 번갈아 떨어진다. 자식 프로세스 몫
# (`RUSAGE_CHILDREN` — 문법 검사가 파일마다 서브프로세스를 띄운다)도 더한다.
# 준비(픽스처)는 재지 않는다 — 그쪽은 따로 줄인다.
#
# 한도는 `CODEMIT_TEST_CPU_LIMIT`(초, 기본 1.0)이고 CI 는 1.5 를 준다. 0 이면
# 끈다. Postgres 가 질의를 처리하는 시간은 다른 프로세스라 여기 잡히지 않는다.
# 넘은 시험이 나오면 실행기 속도만큼 한도에 1.0~1.5 배를 곱한다(#1163) — 같은 일에 드는
# CPU 초가 호스티드 실행기마다 2배 넘게 갈린다. 속도는 이 프로세스가 앞서 돈 시험들이
# 기준(최근 대기열 junit 의 시험별 중앙값)보다 얼마나 느렸나로 잰다(#1211, `tests/cpu_speed.py`).

_CPU_LIMIT_SECONDS = float(os.environ.get("CODEMIT_TEST_CPU_LIMIT", "1.0"))
# macOS 는 프로세스 하나를 띄우는 데 CPU 가 Linux 의 2~3배 든다(/usr/bin/git 껍데기 8ms·진짜 git 3ms, 새로 쓴 스크립트의
# 첫 실행 검사 — 2026-11-25 mac 에서 git·sh 를 수십 번 부르는 배포 계획 시험이 일의 양은 같은데 1.0→1.05초를 썼다, #1419).
# 서브프로세스를 세는 이 한도는 그만큼 넉넉히 둔다. Linux·CI 는 1.0 그대로다.
_SPAWN_COST_FACTOR = 1.25 if sys.platform == "darwin" else 1.0
_runner_pace = None


def _pace():
    global _runner_pace
    if _runner_pace is None:
        from tests.cpu_speed import RunnerPace, load_reference

        _runner_pace = RunnerPace(load_reference())
    return _runner_pace


def _cpu_seconds() -> float:
    from tests.boot_process import charged_cpu_seconds

    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    # forkserver 자식은 이 프로세스의 자식이 아니라 RUSAGE_CHILDREN 에 안 잡힌다
    # — 자식이 돌려준 몫을 더한다(`tests/boot_process.py`).
    return time.process_time() + children.ru_utime + children.ru_stime + charged_cpu_seconds()


# --- 로컬에서 한 번에 돌리는 시험 수 --------------------------------------------
#
# 로컬(개발 머신)에서는 한 번에 400개를 넘게 돌리지 않는다(2026-10-02). 전체는 브랜치
# PR 의 CI 가 돌린다 — 이 머신은 여러 에이전트와 다른 프로젝트가 나눠 쓰고, 전체를
# 로컬에서 돌리면 남의 시험까지 흔든다. 입구는 `scripts/test.sh backend` 다(코어 고정·
# 동시 실행 둘까지). CI(`CI` 환경변수)와 `CODEMIT_FULL_TESTS=1` 은 이 제한을 받지 않는다.

_LOCAL_TEST_LIMIT = 400

# **로컬 실행은 `scripts/test.sh` 를 거쳐야만 한다**(2026-10-02). 동시 둘·코어 1/3 은 그 스크립트가
# 지키는데, 호스트에서 `uv run pytest` 를 바로 치면 `-n auto` 로 코어를 전부 쓰며 그 둘을 건너뛰었다.
# 스크립트는 칸을 잡은 뒤 `CODEMIT_TEST_ENTRY` 를 내보낸다. CI(`CI` 환경변수)는 자기 노드를 통째로
# 쓰므로 예외다.


def pytest_configure(config):
    if os.environ.get("CI") or os.environ.get("CODEMIT_TEST_ENTRY"):
        return
    pytest.exit(
        "로컬 백엔드 시험은 scripts/test.sh 로만 돌린다 — 예) scripts/test.sh backend tests/test_x.py "
        "(기계 전체 동시 둘·코어 1/3 을 그 스크립트가 지킨다). 전체는 브랜치 PR 의 CI 로 본다.",
        returncode=4,
    )


def _local_limit_message(count: int) -> str:
    return (
        f"시험 {count}개를 한 번에 돌리려 했다 — 로컬은 {_LOCAL_TEST_LIMIT}개까지다. 파일·키워드로 "
        "좁히고(예: scripts/test.sh backend tests/test_x.py), 전체는 브랜치 PR 의 CI 로 본다. "
        "정말 필요하면 CODEMIT_FULL_TESTS=1."
    )


def _local_limit_applies() -> bool:
    return not (os.environ.get("CI") or os.environ.get("CODEMIT_FULL_TESTS"))


def _django_order_rank(item) -> int:
    """pytest-django 의 순서 묶음 — 롤백 시험(0) → transactional 시험(1) → DB 를 안 쓰는 시험(2)."""
    from django.test import TestCase, TransactionTestCase

    cls = getattr(item, "cls", None)
    if cls is not None and issubclass(cls, TransactionTestCase):
        return 0 if issubclass(cls, TestCase) else 1
    marker = item.get_closest_marker("django_db")
    names = getattr(item, "fixturenames", ())
    if "transactional_db" in names or "live_server" in names:
        return 1
    if marker is not None:
        transactional = marker.kwargs.get("transaction") or (marker.args and marker.args[0])
        return 1 if transactional or marker.kwargs.get("serialized_rollback") else 0
    return 0 if "db" in names else 2


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(session, config, items):
    if _local_limit_applies() and len(items) > _LOCAL_TEST_LIMIT:
        raise pytest.UsageError(_local_limit_message(len(items)))
    # 무작위 순서(`--random-order`, CI 첫 조각)는 pytest-django 의 묶음 안에서만 섞는다 — transactional 시험의
    # flush 뒤에 롤백 시험이 돌면 안 된다. 안정 정렬이라 섞지 않은 실행에서는 아무것도 바꾸지 않는다.
    if config.getoption("random_order_enabled", False):
        items.sort(key=_django_order_rank)


# --- 시험 마감 --------------------------------------------------------------
#
# `CODEMIT_TEST_DEADLINE`(유닉스 시각, 초)을 넘으면 지금 시험을 마치고 멈춘다 — CI 잡 한도에 잘리기 전에
# pytest 가 끝나 `--durations`·junit 이 남는다. 비었거나 0 이면 끔.
_DEADLINE = float(os.environ.get("CODEMIT_TEST_DEADLINE") or 0)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    result = yield
    if _DEADLINE and nextitem is not None and time.time() > _DEADLINE:  # noqa: TID251 - 잡의 실제 마감 시각과 견준다
        item.session.shouldstop = f"시험 마감(CODEMIT_TEST_DEADLINE)을 넘어 {item.nodeid} 뒤에서 멈췄다"
    return result


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    started = _cpu_seconds()
    try:
        return (yield)
    finally:
        item._codemit_cpu_seconds = _cpu_seconds() - started


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.when == "setup":
        item._codemit_setup_seconds = call.duration
    spent = getattr(item, "_codemit_cpu_seconds", None)
    if report.when == "call" and spent is not None:
        # junitxml 은 teardown 보고서의 user_properties 만 쓰고, pytest 는 보고서마다
        # item 의 목록을 복사한다 — item 에도 넣어야 junit 에 남는다(#701).
        item.user_properties.append(("cpu_seconds", round(spent, 3)))
        report.user_properties.append(("cpu_seconds", round(spent, 3)))
        # 준비의 벽시계(#1575) — junit `time` 은 setup·call·teardown 의 합이라 고정 비용이 어디서 드는지 가를 수 없었다.
        setup_seconds = getattr(item, "_codemit_setup_seconds", None)
        if setup_seconds is not None:
            item.user_properties.append(("setup_seconds", round(setup_seconds, 3)))
            report.user_properties.append(("setup_seconds", round(setup_seconds, 3)))
        pace = _pace()
        if _CPU_LIMIT_SECONDS > 0 and spent > _CPU_LIMIT_SECONDS and report.passed:
            # 앞서 돈 시험들로 잰 실행기 속도만큼 한도를 늘려 준다(#1163·#1211) — 이 시험
            # 자신은 넣지 않는다(무거운 시험이 제 한도를 끌어올리지 않게).
            scale = pace.scale()
            for prop in (("cpu_scale", round(scale, 3)), ("cpu_scale_samples", pace.samples)):
                item.user_properties.append(prop)
                report.user_properties.append(prop)
            limit = _CPU_LIMIT_SECONDS * scale * _SPAWN_COST_FACTOR
            if spent > limit:
                report.outcome = "failed"
                report.longrepr = (
                    f"시험 본문이 CPU {spent:.2f}초를 썼다 — 한도 {limit:.2f}초"
                    f" (CODEMIT_TEST_CPU_LIMIT {_CPU_LIMIT_SECONDS:.2f} × 실행기 배율 {scale:.2f} × 프로세스 비용 {_SPAWN_COST_FACTOR:.2f})."
                    " 원인을 찾아 줄인다; 한도를 늘리지 않는다."
                )
        pace.record(_cpu_key(item.nodeid), spent)
    elif report.when == "teardown":
        # junitxml 은 teardown 보고서의 속성만 쓴다 — 정리의 벽시계도 여기 남긴다.
        report.user_properties.append(("teardown_seconds", round(call.duration, 3)))
    return report


def _cpu_key(nodeid: str) -> str:
    from tests.cpu_speed import junit_key

    return junit_key(nodeid)


# --- 시험 DB 는 템플릿에서 복제한다 (#755) ------------------------------------------
#
# pytest-django 의 `django_db_setup` 을 덮는다. 템플릿 DB 를 한 번 마이그레이션하고 시험 DB 는 거기서 복제한다 —
# 왜·어떻게는 `tests/db_template.py` 의 docstring. 시험을 프로세스로 가르지 않으니(xdist 없음) 템플릿은 이 프로세스
# 하나가 만들고, 픽스처가 처음 쓰일 때 선다.
# `--reuse-db`·`--no-migrations` 는 이 길에 없다 — CI 는 매번 새 DB 컨테이너이고, 마이그레이션
# 자체를 시험하는 것(#453, 배포 가드)과 syncdb 는 어긋난다. 템플릿은 스키마 파일의 내용 해시를 표로 삼아 세션 사이에
# 재사용한다(#1575) — 마이그레이션·모델이 바뀌면 해시가 달라 새로 만든다.


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    # 모듈이 함께 보는 세계(`tests/shared_world.py`)의 바깥 트랜잭션은 `transaction=True` 시험 앞에서 닫는다.
    from tests.shared_world import release_before_transactional_test

    release_before_transactional_test(item)


@pytest.fixture(scope="session")
def django_db_setup(  # noqa: PLR0917 - pytest-django 의 서명 그대로(의존 순서가 설정 접미사를 먼저 붙인다)
    request,
    django_test_environment,
    django_db_blocker,
    django_db_use_migrations,
    django_db_keepdb,
    django_db_createdb,
    django_db_modify_db_settings,
):
    from django.test.utils import teardown_databases

    from tests.db_template import session_token, setup_test_databases

    if django_db_keepdb or not django_db_use_migrations:
        raise pytest.UsageError(
            "--reuse-db·--no-migrations 는 쓰지 않는다 — 시험 DB 는 템플릿 복제로 선다(tests/db_template.py)."
        )
    verbosity = request.config.option.verbose
    with django_db_blocker.unblock():
        old_config = setup_test_databases(
            connections,
            token=session_token(request.config),
            worker_id=None,
            verbosity=verbosity,
        )
    yield
    with django_db_blocker.unblock():
        try:
            teardown_databases(old_config, verbosity=verbosity)
        except Exception as exc:  # noqa: BLE001 - pytest-django 와 같다: 정리 실패는 경고다
            request.node.warn(pytest.PytestWarning(f"시험 DB 를 지우지 못했다: {exc!r}"))


_BACKEND = Path(__file__).resolve().parent


def _urlconf_of(path: Path) -> str:
    """시험 파일 → 주소 모듈. `<앱>/tests/` 의 시험은 그 앱과 아래 앱의 주소만(`tests/app_urls.py`, #1087),
    `tests/`(통합·구조)는 전체 주소다."""

    parts = path.resolve().relative_to(_BACKEND).parts
    if len(parts) > 2 and parts[1] == "tests" and parts[0] != "tests":
        return f"{parts[0]}.tests.urls"
    return settings.ROOT_URLCONF


@pytest.fixture(scope="session", autouse=True)
def _guarded_locmem_mail(django_test_environment):
    """Django 시험 환경은 `EMAIL_BACKEND` 를 locmem 으로 바꾼다(#1555) — 그러면 시험 안 `call_command("check")` 가
    키트 시스템 검사 `kit_core.E141`(메일은 `GuardedBackend` 를 거쳐야 한다)을 낸다. 키트 시험 도우미와 같은 모양으로
    가드를 다시 씌우고 안쪽 백엔드 자리에 locmem 을 둔다 — 배포 설정과 같은 길로 시험하고 `mail.outbox` 는 그대로
    쓰인다. 배포 값(SMTP)은 `config.settings` 에 그대로 남는다(`override_settings` 라 모듈 값을 건드리지 않는다)."""

    from sandcorp_kit.core.mail import GUARDED_BACKEND

    override = override_settings(
        EMAIL_BACKEND=GUARDED_BACKEND,
        SANDCORP_KIT={**settings.SANDCORP_KIT, "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend"},
    )
    override.enable()
    yield
    override.disable()


_security_writes_seen = 0


@pytest.fixture(autouse=True)
def _forget_kit_security_log(django_db_blocker):
    """키트 보안 기록(#1557)은 업무 트랜잭션 밖의 별도 연결로 커밋돼 시험 트랜잭션을 롤백해도 남는다 — 앞 시험이
    남긴 것을 이 시험 전에 지운다. 별도 연결 쓰기가 없었으면 아무것도 하지 않는다(키트 시험 도우미와 같은 모양)."""

    global _security_writes_seen

    from sandcorp_kit.audit.security import separate_writes
    from sandcorp_kit.audit.testing import forget_committed_security_log

    if separate_writes() == _security_writes_seen:
        return
    with django_db_blocker.unblock():
        forget_committed_security_log()
    _security_writes_seen = separate_writes()


@pytest.fixture(scope="session", autouse=True)
def _load_urlconf_before_any_test(request):
    """이 워커가 돌 시험의 URLconf 를 시험 전에 한 번씩 적재한다(2026-10-02).

    Django 는 URLconf 를 첫 요청에서야 읽는데, 그 한 번이 라우터의 pydantic 스키마를 만드느라 CPU 0.5초
    넘게 든다. 그대로 두면 워커마다 **처음 요청을 보낸 시험** 하나가 그 비용을 혼자 내서 시험 하나 CPU
    한도를 넘는다 — 어느 시험이 처음일지는 실행마다 달라 빌드마다 다른 시험이 떨어진다. 세션 픽스처는 준비
    단계라 한도가 재지 않는다. 앱 시험만 도는 워커는 제 앱 주소만 읽는다 — 다른 앱을 import 하지 않는다."""

    for name in sorted({_urlconf_of(item.path) for item in request.session.items}):
        assert get_resolver(name).url_patterns  # 읽는 것 자체가 목적이다 — 적재를 일으킨다


@pytest.fixture(scope="module", autouse=True)
def _app_urlconf(request):
    """앱 폴더의 시험은 그 앱의 주소로 돈다(#1087) — 다른 앱의 주소를 부르면 404 다."""

    name = _urlconf_of(request.path)
    if name == settings.ROOT_URLCONF:
        yield
        return
    with override_settings(ROOT_URLCONF=name):
        yield


@pytest.fixture(scope="session")
def backend_sources():
    """백엔드 소스 전부의 원문과 구문 트리(`tests/ast_scan_support.py`) — 구조 시험들이
    워커마다 한 번만 읽고 파싱한다. 세션 픽스처라 시험 하나의 CPU 한도 밖이다."""

    from tests.ast_scan_support import parse_python_sources

    return parse_python_sources()


@pytest.fixture
def clock(monkeypatch):
    """시험 시계(#1550, `tests/clock.py`) — 시작 시각(실제 지금, 초 단위)에 멈춘다.

    `django.utils.timezone.now` 를 이 시계로 바꾼다 — 앱의 `Clock.now()`(ClockOverride 가 없을 때)·
    `timezone.now()`·`auto_now`, 시험의 `tests.clock.now()` 가 모두 같은 시각을 보고 `set`·`advance`
    로 함께 움직인다."""

    from django.utils import timezone

    from tests.clock import FrozenClock
    from tests.clock import now as real_now

    frozen = FrozenClock(real_now().replace(microsecond=0))
    monkeypatch.setattr(timezone, "now", frozen.now)
    return frozen


class _StubKeyCheckResponse:
    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code

    def json(self):  # pragma: no cover - check_key()는 본문을 읽지 않는다
        return {}


@pytest.fixture(autouse=True)
def _default_openai_key_check_never_hits_the_network(monkeypatch):
    """`PUT .../classes/{id}/openai-key`(#354)는 저장할 때마다 `core.llm_scoring.
    requests.get`으로 벤더에게 실제로 묻는다. `CLASSROOM_SCORING_ADAPTER_MODE`를
    실물 어댑터로 강제하는 테스트 파일이 여럿(#340, ADR-0043) 있고, 그 파일들은
    채점(`requests.post`) 경로가 관심사라 키 확인까지 매번 monkeypatch하지
    않는다 — 그 상태로 두면 가짜 키로 `_set_key()`를 부르는 순간 실제
    api.openai.com에 네트워크 요청이 나간다(브라우저 걷기·CI에서 절대 있어선
    안 되는 일이다).

    기본값을 여기서 한 번 "확인함"으로 깔아 둔다 — 키 확인 자체를 검증하는
    테스트(`test_classroom_scoring_key_status.py`)는 자기 테스트 안에서 같은
    자리를 다시 monkeypatch해 이 기본값을 덮어쓴다(monkeypatch는 테스트당 같은
    인스턴스라 나중 호출이 그대로 이긴다)."""

    monkeypatch.setattr("core.llm_scoring.requests.get", lambda *a, **k: _StubKeyCheckResponse(200))


@pytest.fixture(autouse=True)
def _reset_fake_storage_adapter():
    FakeStorageAdapter._store.clear()
    yield
    FakeStorageAdapter._store.clear()


@pytest.fixture(autouse=True)
def _contest_ai_scoring_on(monkeypatch):
    """공모전 AI 채점 스위치(#991)는 값이 없으면 꺼짐이다 — 시험은 지금까지처럼 켠 채로 돈다.
    꺼진 동작을 보는 시험은 `monkeypatch.delenv("CONTEST_AI_SCORING")` 로 끈다."""

    monkeypatch.setenv("CONTEST_AI_SCORING", "on")
    monkeypatch.setenv("CONTEST_AI_QUALITY_REVIEW", "on")  # #1033: 완성도 리뷰 스위치도 따로다.


@pytest.fixture(autouse=True)
def _reset_runtime_settings():
    """운영 설정(#922)의 프로세스 캐시와 흉내 버전 저장소는 모듈 전역이다 — DB 는 시험마다
    되감기는데 캐시가 남으면 앞 시험이 저장한 값이 다음 시험의 어댑터에 보인다."""

    from policies.runtime_settings import reset_for_tests

    reset_for_tests()
    yield
    reset_for_tests()


@pytest.fixture(autouse=True)
def _reset_fake_pg_adapter():
    FakePGAdapter._final_refund_status.clear()
    yield
    FakePGAdapter._final_refund_status.clear()


@pytest.fixture(autouse=True)
def _reset_fake_event_bus():
    """`core.events.FakeEventBus._queues`도 클래스 레벨이라 위 둘과 같은 이유로
    비운다 — 안 그러면 한 테스트가 발행한 신호가 같은 recipient_id를 재사용하는
    (오토인크리먼트 PK라 흔하다) 다음 테스트의 큐에 남는다."""

    FakeEventBus._queues.clear()
    yield
    FakeEventBus._queues.clear()


@pytest.fixture(autouse=True)
def _reset_request_id():
    """요청 id(`core.request_id`)를 시험마다 비운다(#610).

    운영에서는 지울 필요가 없다 — 요청이 끝나면 `request_finished` 가 같은 컨텍스트에서
    지우고(WSGI), ASGI 는 요청마다 태스크 컨텍스트가 따로라 다음 요청으로 넘어가지 않는다.
    시험에서만 새는 길이 하나 있다: 테스트 클라이언트로 받은 **비동기 스트리밍 응답**을
    `asyncio.run` 으로 읽으면, 응답을 닫으며 쏘는 `request_finished` 가 그 이벤트 루프의
    **복사된** 컨텍스트에서 돈다. 지우기는 복사본에만 닿고 시험 스레드에는 그 요청의 id 가
    남아, 같은 워커에서 다음에 도는 시험의 요청 밖 로그에 붙는다.
    """

    _request_id_var.set(None)
    yield
    _request_id_var.set(None)


@pytest.fixture(autouse=True)
def _reset_changed_contests_store():
    """`InMemoryChangedContestsStore._ids`도 클래스 레벨이다(#446) — 조회를
    기록하는 요청과 옮기기 스캔을 부르는 요청이 서로 다른 인스턴스라도 같은
    「바뀐 공모전」 집합을 봐야 해서 `FakeEventBus._queues`와 같은 이유로
    그렇게 설계했다. 비우지 않으면 한 테스트가 남긴 id가 다음 테스트의
    "바뀐 것이 없다" 단언을 깬다."""

    InMemoryChangedContestsStore._ids.clear()
    yield
    InMemoryChangedContestsStore._ids.clear()


@pytest.fixture(autouse=True)
def _reset_fake_search_adapter():
    """`contests.search.FakeContestSearchAdapter._indexed`도 클래스 레벨이라
    위와 같은 이유로 비운다 — 안 그러면 한 테스트가 색인한 contest_id가(오토인크리먼트
    PK라 흔하다) 다음 테스트의 색인 기록에 남는다."""

    FakeContestSearchAdapter._indexed.clear()
    yield
    FakeContestSearchAdapter._indexed.clear()


@pytest.fixture(autouse=True)
def _reset_default_cache():
    """기본 캐시(LocMem, 이 프로세스 안)를 시험마다 비운다 — 강의실 모델 목록·모델 시험 호출
    결과가 연결 단위로 캐시돼(#601, #602) 같은 서버 주소를 쓰는 시험끼리 결과가 샜다(#603)."""

    caches["default"].clear()
    caches["scoring_models"].clear()
    yield
    caches["default"].clear()
    caches["scoring_models"].clear()


@pytest.fixture(autouse=True)
def _reset_operator_sessions():
    """Operator 세션은 실제 Redis 에 산다(#43) — DB 처럼 롤백되지 않는다.

    `@pytest.mark.django_db` 가 되돌리는 것은 Postgres 트랜잭션뿐이다. 세션은
    Redis 에 그대로 남아 다음 테스트가 남의 로그인 상태를 물려받는다 — 하필
    "로그아웃하면 그 자리에서 막힌다"를 검증하는 테스트들이 그 오염에 가장 약하다.
    매 테스트 전후로 세션 캐시를 비운다.

    **이 캐시는 테스트에서 LocMem 이다**(config/settings.py 의 `_RUNNING_TESTS`) — 즉
    이 `clear()` 는 이 프로세스 안만 비운다. 예전에는 실물 Redis 라 FLUSHDB 였고, 그래서
    워커마다 인덱스를 갈라 줘야 했으며 호스트에서 돌린 pytest 가 떠 있는 dev 환경까지
    지웠다.

    **세션 때문만은 아니다.** 세션 키는 무작위이고 어떤 테스트도 세션 수를 세지 않아
    남은 세션은 무해하다. 실제로 이 정리에 기대는 것은 **ContestView 카운터**다 —
    `contests/view_tracking.py` 가 같은 캐시 별칭에 `timeout=None` 으로 영구 저장하고,
    `tests/test_contest_metrics.py` 가 그 값을 0·1·2·3 으로 정확히 단언한다.
    """

    caches["sessions"].clear()
    yield
    caches["sessions"].clear()


@pytest.fixture(autouse=True)
def _privacy_policy_already_in_effect(settings):
    """방침 개정 시행일(#803)이 지난 상태를 기본으로 한다 — Claude 키 저장 잠금은 그것을 보는
    시험(`test_privacy_policy_lock.py`)만 시행일을 미래로 되돌린다."""

    settings.PRIVACY_POLICY_EFFECTIVE_DATE = date(2000, 1, 1)


# --- 바깥 망 해석 차단 --------------------------------------------------------
#
# 시험이 실수로 바깥을 부르면 느려지거나 흔들린다 — 점이 든 호스트 이름의 해석을 실패시킨다. 점 없는 이름
# (localhost·postgres 같은 사이드카)과 IP 주소는 그대로다. 해석 결과가 필요한 시험은 스스로 `getaddrinfo` 를 갈아 끼운다.
_real_getaddrinfo = socket.getaddrinfo


def _getaddrinfo_inside_only(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name and "." in name and not name.endswith(".localhost"):
        try:
            ipaddress.ip_address(name.split("%", 1)[0])
        except ValueError:
            raise socket.gaierror(socket.EAI_NONAME, f"시험은 바깥 주소를 풀지 않는다: {name}") from None
    return _real_getaddrinfo(host, *args, **kwargs)


socket.getaddrinfo = _getaddrinfo_inside_only
