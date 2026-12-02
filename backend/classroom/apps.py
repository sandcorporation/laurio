from __future__ import annotations

from django.apps import AppConfig

from core.adapters import BOOT_CHECK_TAG


class ClassroomConfig(AppConfig):
    name = "classroom"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # 클래스 강사 판정의 키트 `@rule` 등록(#1562) — import 때 등록되고, 등록 안 된 규칙은 키트 `check` 가 통과시킨다.
        from . import kit_rules  # noqa: F401

        # 강의실 채점 스캔(#287) — 등록부에 올라 beat가 주기적으로 돌린다.
        # `scoring.apps.ScoringConfig.ready()`와 같은 패턴이다.
        from django.core.checks import register

        from core.scans import register_scan

        from . import checks
        from .scoring import CLASSROOM_SUBMISSION_SCORING_SCAN

        register_scan(CLASSROOM_SUBMISSION_SCORING_SCAN)
        # 「채점 연결 없음」 알림(#1389) — 실패 재시도·배포 시점에 이미 멈춘 클래스·이전 뒤 남은 대기 시도를 맡는다.
        from .scoring_key_missing import CLASSROOM_SCORING_KEY_MISSING_SCAN

        register_scan(CLASSROOM_SCORING_KEY_MISSING_SCAN)
        # 공모전 문제(#548, ADR-0054) — 공개 중인 무료 공모전의 원본이 바뀌면 그 공모전을
        # 들여온 문제가 따라간다. 신호는 공유층에 있어 공모전 앱을 임포트하지 않는다.
        from core.contest_catalog import contest_source_changed

        from .contest_problems import on_contest_source_changed

        contest_source_changed.connect(
            on_contest_source_changed, dispatch_uid="classroom.contest_problems.source_changed"
        )
        # 「공모전에도 내기」(#549) — 공모전 쪽의 결과를 그 시도에 남긴다.
        from core.contest_catalog import contest_entry_resolved

        from .contest_entries import on_contest_entry_resolved

        contest_entry_resolved.connect(
            on_contest_entry_resolved, dispatch_uid="classroom.contest_entries.resolved"
        )
        # 연결된 앱의 만료 스캔·탈퇴/휴면 끊기는 허락과 함께 `core` 로 올라갔다(#870, `core.apps`).
        from accounts.signals import user_withdrawn

        # 공동 강사(#563) — 탈퇴하면 공동 강사인 클래스에서 떠나기와 같은 정리로 빠진다.
        from .co_instructors import leave_all_on_withdrawal

        user_withdrawn.connect(leave_all_on_withdrawal, dispatch_uid="classroom-co-instructor-withdrawal")
        # 어댑터 모드 부팅 가드(#340, ADR-0043) — `core.apps.CoreConfig.ready()`와
        # 같은 이유로 여기서 등록한다(django.setup() 이후에만 평가돼야 한다).
        register(checks.check_classroom_scoring_adapter_mode, BOOT_CHECK_TAG)
        # 공유층이 강의실에 기대던 두 자리(#1085) — `core.llm_proxy` 의 클래스 키, `core.agent_run_tokens` 의 모델 단가.
        from core.agent_ports import CLASS_VENDOR_KEY, PRICE_FOR

        from .scoring_connection import agent_vendor_key
        from .scoring_cost import price_for

        CLASS_VENDOR_KEY.register(agent_vendor_key)
        PRICE_FOR.register(price_for)
        # 운영자 실행 기록 목록(#1167) — 강의실 실행도 `core.api` 의 목록에 `classroom` 출처로 보인다.
        from core.agent_ports import AGENT_RUN_LISTERS

        from .agent_runs import classroom_agent_runs

        AGENT_RUN_LISTERS.register("classroom", classroom_agent_runs)
        # 강의실 모양 target_ref 의 가시성 판정(#1085) — 공유층 `submissions.resolvers` 가 강의실을 import 하지 않게.
        from submissions.resolvers import TARGET_SHAPES

        from .submission_target_state import resolve_classroom_submission

        TARGET_SHAPES.register("classroom-submission", resolve_classroom_submission)

        # 탈퇴 판정 중 강의실 몫(#1086) — 공유층 `accounts.withdrawal` 이 강의실을 import 하지 않게.
        from accounts.ports import INSTRUCTOR_CLASS_IN_PROGRESS

        from .withdrawal import instructor_has_class_in_progress

        INSTRUCTOR_CLASS_IN_PROGRESS.register(instructor_has_class_in_progress)
        # 알림 목록이 싣는 「그 문제의 지금 상태」(#1405) — 공유층 `notifications` 가 강의실을 import 하지 않게.
        from notifications.ports import CLASSROOM_PROBLEM_STATUSES

        from .notification_problem_status import problem_statuses_for

        CLASSROOM_PROBLEM_STATUSES.register(problem_statuses_for)
        from notifications.ports import CLASSROOM_TRANSFER_STATES

        from .notification_problem_status import transfer_states_for

        CLASSROOM_TRANSFER_STATES.register(transfer_states_for)
        from notifications.ports import CLASSROOM_PENDING_TRANSFER_CLASSES

        from .notification_problem_status import classes_with_pending_transfer_for

        CLASSROOM_PENDING_TRANSFER_CLASSES.register(classes_with_pending_transfer_for)

        # 채점 방식 실험의 `classroom_call` 줄(#1262) — `scoring` 이 강의실을 import 하지 않고 강의실 프롬프트로 채점한다.
        from core.experiment_material import CLASSROOM_EXPERIMENT_CALL, CLASSROOM_EXPERIMENT_STAGED_CALL

        from .experiment_material import experiment_call, experiment_staged_call

        CLASSROOM_EXPERIMENT_CALL.register(experiment_call)
        CLASSROOM_EXPERIMENT_STAGED_CALL.register(experiment_staged_call)
