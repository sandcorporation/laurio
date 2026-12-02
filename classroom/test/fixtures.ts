// 백엔드 OpenAPI 스키마의 응답 꼴로 만든 시험 자료 — 필드가 사라지거나 이름이 바뀌면 `tsc` 가 잡는다.
import type { components } from "@codemit/bff-client/schema";

type S = components["schemas"];

export function me(over: Partial<S["MeOut"]> = {}): S["MeOut"] {
  return {
    id: 1,
    username: "kim",
    email: "kim@example.test",
    has_developer_profile: false,
    has_sponsor_profile: false,
    ...over,
  };
}

export function joinPreview(over: Partial<S["JoinPreviewOut"]> = {}): S["JoinPreviewOut"] {
  return {
    class_id: 7,
    class_name: "가입 시험 클래스",
    instructor_display_name: "김소유",
    instructor_display_names: ["김소유"],
    open_problem_count: 1,
    member_count: 0,
    archived: false,
    already_joined: false,
    suggested_name: null,
    ...over,
  };
}

export function classOut(over: Partial<S["ClassOut"]> = {}): S["ClassOut"] {
  return {
    agent_models: [],
    anthropic_key: null,
    anthropic_key_selectable: false,
    archived: false,
    average_pass_rate: null,
    last_submitted_at: null,
    openai_key: null,
    openai_key_masked: null,
    openai_key_status: null,
    pending_ownership_transfer: null,
    published_template: null,
    scoring_auth_masked: null,
    scoring_connection_verified_at: null,
    scoring_server_host: null,
    scoring_server_url: null,
    created_at: "2026-12-01T09:00:00Z",
    default_model: "gpt-4.1-mini",
    default_model_is_reasoning: false,
    default_reasoning_effort: "",
    grading_method_options: [
      { value: "single", selectable: true },
      { value: "agent", selectable: false },
    ],
    has_openai_key: false,
    has_submissions: false,
    id: 7,
    instructor_display_name: "김소유",
    join_code: "abc123",
    member_count: 0,
    my_instructor_display_name: "김소유",
    name: "시험 클래스",
    oversize_agent_model: "gpt-5-mini",
    oversize_policy: "reject",
    problem_count: 0,
    quality_method: "single",
    role: "owner",
    scored_attempt_count: 0,
    scoring_connection_kind: "none",
    scoring_method: "single",
    scoring_quota_exhausted: false,
    scoring_server_unreachable: false,
    signal_rev: 0,
    token_usage_estimated: 0,
    token_usage_total: 0,
    ...over,
  };
}

export function checklistItem(over: Partial<S["ChecklistItemOut"]> = {}): S["ChecklistItemOut"] {
  return { grade: "required", hidden: false, id: 11, label: "통과 조건", order: 0, points: 1, required: true, ...over };
}

export function problemOut(over: Partial<S["ProblemOut"]> = {}): S["ProblemOut"] {
  return {
    available_transitions: [],
    checklist_items: [],
    classroom_id: 7,
    contest: null,
    due_at: null,
    last_submitted_at: null,
    pass_rate: null,
    perfect_count: null,
    published_template: null,
    recommended_due_at: null,
    zip_git_history_warning: null,
    deletable: true,
    description: "",
    effective_model: "gpt-4.1-mini",
    effective_model_is_reasoning: false,
    effective_reasoning_effort: "",
    gradability_warnings: [],
    grading_guideline_text: "",
    grading_strictness: "standard",
    id: 21,
    instructor_note: "",
    member_count: 0,
    model: "",
    model_is_reasoning: false,
    order: 0,
    participant_attempt_count: 0,
    passed_count: 0,
    quality_public: false,
    reasoning_effort: "",
    scoring_model_rejected: false,
    status: "draft",
    submission_formats: ["repository"],
    syntax_check_enabled: true,
    title: "시험 문제",
    ...over,
  };
}

export function memberOut(over: Partial<S["MemberOut"]> = {}): S["MemberOut"] {
  return { display_name: "참여자", expelled: false, id: 31, is_instructor: false, joined_at: "2026-12-01T09:00:00Z", left: false, ...over };
}

export function scoringModels(over: Partial<S["ScoringModelCatalogOut"]> = {}): S["ScoringModelCatalogOut"] {
  return {
    models: [
      { id: "gpt-4.1-mini", is_reasoning_model: false, label: "gpt-4.1-mini" },
      { id: "gpt-5-mini", is_reasoning_model: true, label: "gpt-5-mini" },
    ],
    source: "static",
    ...over,
  };
}

export function scoringCost(over: Partial<S["ScoringCostEstimateOut"]> = {}): S["ScoringCostEstimateOut"] {
  return {
    attempts_per_participant: 1,
    attempts_per_participant_measured: false,
    baseline_model_id: "gpt-4.1-mini",
    basis: "default",
    krw_per_usd: 1400,
    min_sample_count: 5,
    participant_count: 0,
    rows: [],
    sample_count: 0,
    source_size_bands: [],
    unit: "KRW",
    ...over,
  };
}

const spread = { median: null, p90: null, sample_count: 0 };

export function scoringCalculator(over: Partial<S["ScoringCalculatorOut"]> = {}): S["ScoringCalculatorOut"] {
  const single = {
    capacity_chars: 120_000,
    capacity_chars_hangul: 120_000,
    capacity_files: 90,
    capacity_files_hangul: 90,
    fits: true,
    input_tokens: 9_000,
    krw: 30,
    open_ended: false,
    output_tokens: 600,
    partial_krw: 30,
    route: "single",
    seconds: 4,
    usd: 0.02,
  };
  const agent = { available: false, krw: null, measured_krw: spread, measured_seconds: spread, seconds: null, usd: null };
  return {
    agent_limits: { attempt_seconds: 300, attempts: 4, budget_usd: 1, max_extracted_bytes: 5_000_000, max_zip_bytes: 50_000_000, max_zip_entries: 500 },
    agent_vendors: ["openai"],
    assumptions: {
      instruction_chars: 300,
      requirements: 6,
      requirements_from: "default",
      source_chars: 32_000,
      source_chars_per_file: 1_600,
      source_files: 20,
      source_from: "default",
    },
    defaults: { requirements: 6, source_chars_median: 32_000, source_chars_p90: 60_000 },
    krw_per_usd: 1400,
    min_sample_count: 5,
    oversize: { agent_krw: null, agent_model: "gpt-5-mini", policy: "reject" },
    problems: [],
    providers: [
      {
        has_key: true,
        vendor: "openai",
        models: [{ context_tokens: 128_000, id: "gpt-4.1-mini", input_usd_per_million: 0.4, output_usd_per_million: 1.6 }],
      },
    ],
    rows: [{ agent, model_id: "gpt-4.1-mini", single, vendor: "openai" }],
    selection: { method: "single", model_id: "gpt-4.1-mini", source: "default", source_chars: 32_000, vendor: "openai" },
    staged: { budget_chars: 0, enabled: false, threshold_chars: 0 },
    ...over,
  };
}

export function myProblem(over: Partial<S["ClassroomProblemMineOut"]> = {}): S["ClassroomProblemMineOut"] {
  return {
    checklist_items: [checklistItem({ id: 11, label: "목록을 그린다" })],
    classroom_id: 7,
    contest: null,
    description: "",
    due_at: null,
    grading_guideline_text: "",
    grading_strictness: "standard",
    hidden_checklist_item_count: 0,
    id: 21,
    instructor_note: "",
    passed: false,
    perfect: null,
    recommended_due_at: null,
    submission_formats: ["repository"],
    syntax_check_enabled: true,
    title: "열린 문제",
    zip_git_history_warning: null,
    ...over,
  };
}

export function submissionOut(over: Partial<S["ClassroomSubmissionOut"]> = {}): S["ClassroomSubmissionOut"] {
  return {
    attempt_number: 1,
    commit_sha: null,
    contest_entry: null,
    created_at: "2026-12-03T09:00:00Z",
    download_url: null,
    id: 301,
    late: null,
    passed: false,
    pending_reason: null,
    problem_id: 21,
    rejection: null,
    score: null,
    status: "pending",
    submission_format: "repository",
    value: "https://github.com/octocat/Hello-World",
    ...over,
  };
}

/** 참여자(또는 강사)가 보는 문제와 시도 목록 — `GET .../problems/{id}/mine` 의 응답이다. */
export function problemSubmissions(over: Partial<S["ClassroomProblemSubmissionsOut"]> = {}): S["ClassroomProblemSubmissionsOut"] {
  return {
    class_name: "시험 클래스",
    instructor_problem_status: null,
    max_source_asset_bytes: 50 * 1024 * 1024,
    problem: myProblem(),
    submissions: [],
    submit_blocked_reason: null,
    viewer_role: null,
    viewing_as_instructor: false,
    ...over,
  };
}

export function joinedClass(over: Partial<S["JoinedClassOut"]> = {}): S["JoinedClassOut"] {
  return {
    archived: false,
    expelled: false,
    id: 7,
    instructor_display_name: "김소유",
    joined_at: "2026-12-01T09:00:00Z",
    left: false,
    name: "시험 클래스",
    open_problem_count: 1,
    passed_count: 0,
    ...over,
  };
}

export function notificationOut(over: Partial<S["NotificationOut"]> = {}): S["NotificationOut"] {
  return {
    body: null,
    context: {},
    created_at: "2026-12-03T01:00:00Z",
    dispatches: [],
    has_image: false,
    id: 9001,
    is_promotional: false,
    is_transactional: true,
    notification_type: "classroom_member_expelled",
    problem_status: null,
    read_at: null,
    scheduled_for: null,
    status: "sent",
    title: null,
    transfer_status: null,
    ...over,
  };
}

export function problemListItem(over: Partial<S["ClassroomProblemListItemOut"]> = {}): S["ClassroomProblemListItemOut"] {
  return {
    attempt_count: 0,
    due_at: null,
    id: 21,
    last_attempted_at: null,
    late: null,
    passed: false,
    perfect: null,
    recommended_due_at: null,
    status: "not_submitted",
    submission_formats: ["repository"],
    title: "문제",
    ...over,
  };
}

/** 참여자가 보는 문제 목록 — `GET .../problems/mine` 의 응답이다. */
export function myProblems(over: Partial<S["ClassroomMyProblemsOut"]> = {}): S["ClassroomMyProblemsOut"] {
  return {
    archived: false,
    class_name: "시험 클래스",
    hidden_problems: [],
    instructor_display_names: ["강사"],
    member_display_name: "서지우",
    member_expelled: false,
    problems: [],
    ...over,
  };
}

export function attemptRow(over: Partial<S["ClassroomAttemptRowOut"]> = {}): S["ClassroomAttemptRowOut"] {
  return {
    attempt_number: 1,
    correctable: true,
    id: 301,
    late: null,
    member_display_name: "서지우",
    member_id: 31,
    pending_reason: null,
    problem_id: 21,
    problem_model: "gpt-4.1-mini",
    problem_title: "1주차",
    status: "scoring_failed",
    submitted_at: "2026-12-03T00:00:00Z",
    ...over,
  };
}

export function gridMember(over: Partial<S["ClassroomGridMemberOut"]> = {}): S["ClassroomGridMemberOut"] {
  return {
    cells: [],
    display_name: "참여자",
    expelled: false,
    id: 31,
    is_instructor: false,
    joined_at: "2026-12-01T09:00:00Z",
    last_submitted_at: null,
    left: false,
    ...over,
  };
}

export function gridProblem(over: Partial<S["ClassroomProblemStatsOut"]> = {}): S["ClassroomProblemStatsOut"] {
  return {
    due_at: null,
    id: 21,
    member_count: 0,
    pass_rate: null,
    passed_count: 0,
    perfect_count: null,
    recommended_due_at: null,
    status: "open",
    title: "문제",
    ...over,
  };
}

export function problemTemplate(over: Partial<S["ProblemTemplateOut"]> = {}): S["ProblemTemplateOut"] {
  return {
    checklist_items: [{ grade: "required", hidden: false, label: "테스트가 통과한다", order: 0, points: 1, required: true }],
    created_at: "2026-12-01T09:00:00Z",
    description: "설명",
    grading_guideline_text: "",
    grading_strictness: "standard",
    id: 1,
    is_mine: false,
    publisher_display_name: "공개자",
    share_code: "tplcode1",
    submission_formats: ["source"],
    syntax_check_enabled: true,
    taken_down: false,
    title: "신고 대상",
    ...over,
  };
}

/** 채점이 끝난 시도 — 필수 항목과 문법 검사가 모두 충족이다. */
export function scoredSubmission(over: Partial<S["ClassroomInstructorSubmissionOut"]> = {}): S["ClassroomInstructorSubmissionOut"] {
  return {
    attempt_number: 1,
    commit_sha: null,
    contest_entry: null,
    created_at: "2026-12-03T00:00:00Z",
    download_url: null,
    id: 301,
    is_current_contest_entry: false,
    late: null,
    member_display_name: "서지우",
    member_id: 31,
    passed: true,
    pending_reason: null,
    perfect: null,
    problem_id: 21,
    rejection: null,
    score: {
      corrected: false,
      created_at: "2026-12-03T00:01:00Z",
      is_platform_failure: false,
      model_version: "gpt-4.1-mini",
      reasoning: [{ checklist_item_id: 11, is_met: true, reasoning: "충족", verdict: "met" }],
      reused: false,
      syntax_check: { findings: [], is_met: true, judged_by: "static", reasoning: "문법 이상 없음" },
      unseen_files: 0,
    },
    status: "scored",
    submission_format: "repository",
    value: "https://github.com/octocat/e2e",
    ...over,
  };
}
