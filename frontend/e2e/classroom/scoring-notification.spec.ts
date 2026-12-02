import { expect, test } from "@playwright/test";

import { classroomApi, establishClassroomSession } from "./lib/cross-app-session";

// 강의실 — 채점이 끝나면 알림이 오고, 그 알림을 누르면 그 시도로 간다
// (#303, #329, #340, ADR-0043).
//
// 이 스펙 전까지는 이 흐름 전체를 CI e2e로도, 에이전트의 브라우저 걷기로도
// 확인할 수 없었다(#340) — 강의실 채점이 항상 실물 OpenAI 어댑터를 강사 키로
// 직접 불렀기 때문이다. `CLASSROOM_SCORING_ADAPTER_MODE` 기본값(fake)이
// `FakeClassroomScoringAdapter`로 네트워크 없이 결정적으로 채점을 끝내면서
// (ADR-0043) 이 스펙이 비로소 가능해졌다.
//
// 결정성의 근거: `FakeClassroomScoringAdapter`는 체크리스트 문구가 제출된
// 소스에 그대로 등장하는지를 본다. 저장소 형식 제출은 dev/CI에서
// `core.repository_adapters.FakeGitHubAdapter.clone`이 항상
// `"# fake clone of {url}\n"`을 소스로 돌려주므로, 체크리스트 문구를 그 URL의
// 일부로 심으면 통과가 결정적으로 보장된다 — 스토리지에 파일을 직접 써야 하는
// source 형식보다 준비가 가볍다.
//
// 준비 단계는 시임 규약(ADR-0017/0021)대로 `classroomApi`로 백엔드 API를
// 직접 친다 — 화면으로 클래스·문제·체크리스트를 만드는 것은 각자의 전용
// 스펙(problem-templates.spec.ts 등)이 이미 덮는다. 채점은 제출 요청 밖에서 끝난다 —
// dev·CI 도 운영처럼 상주 `grader` 가 큐를 읽어 채점한다(#584). 그래서 알림 화면을 열기
// 전에 「내 시도」가 채점 완료가 될 때까지 API 로 기다린다.

test("채점이 끝나면 알림이 오고, 그 알림을 누르면 그 시도로 간다", async ({ page }) => {
  const seed = `scoring-notification-${test.info().workerIndex}-${Date.now()}`;
  const marker = `codemit-e2e-marker-${test.info().workerIndex}-${Date.now()}`;
  const repositoryUrl = `https://github.com/octocat/${marker}`;

  await establishClassroomSession(page, seed);
  const api = classroomApi(page);

  const classResponse = await api.post("/api/backend/classroom/classes", {
    data: { name: `채점 알림 테스트 클래스 ${Date.now()}`, instructor_display_name: "강사" },
  });
  expect(classResponse.ok()).toBeTruthy();
  const classId = (await classResponse.json()).id as number;

  // fake 경로도 "키가 있어야 채점 후보에 든다"는 규칙은 그대로 지킨다(ADR-0043)
  // — 값 자체은 네트워크로 나가지 않으므로 아무 문자열이나 된다.
  const keyResponse = await api.put(`/api/backend/classroom/classes/${classId}/openai-key`, {
    data: { api_key: "sk-e2e-test-key" },
  });
  expect(keyResponse.ok()).toBeTruthy();

  const problemResponse = await api.post(`/api/backend/classroom/classes/${classId}/problems`, {
    data: { title: "1주차", submission_formats: ["repository"] },
  });
  expect(problemResponse.ok()).toBeTruthy();
  const problemId = (await problemResponse.json()).id as number;

  const checklistResponse = await api.post(
    `/api/backend/classroom/classes/${classId}/problems/${problemId}/checklist-items`,
    { data: { label: marker, required: true } },
  );
  expect(checklistResponse.ok()).toBeTruthy();

  const openResponse = await api.post(
    `/api/backend/classroom/classes/${classId}/problems/${problemId}/open`,
  );
  expect(openResponse.ok()).toBeTruthy();

  const classDetailResponse = await api.get(`/api/backend/classroom/classes/${classId}`);
  const joinCode = (await classDetailResponse.json()).join_code as string;

  // 참여자로 갈아탄다 — 알림은 언제나 낸 사람에게 가고 강사에게는 가지 않는다
  // (classroom/scoring.py `_notify_submitter_of_score`).
  await page.context().clearCookies();
  await establishClassroomSession(page, `${seed}-participant`);
  const joinResponse = await api.post(`/api/backend/classroom/join/${joinCode}`, {
    data: { display_name: "참여자" },
  });
  expect(joinResponse.ok()).toBeTruthy();

  const submitResponse = await api.post(
    `/api/backend/classroom/classes/${classId}/problems/${problemId}/submissions`,
    { data: { value: repositoryUrl, submission_format: "repository" } },
  );
  expect(submitResponse.ok()).toBeTruthy();
  const submissionId = (await submitResponse.json()).id as number;

  // 폴링 간격은 100ms 로 고정한다 — 기본(100→250→500→1000ms)은 채점이 끝난 뒤 다음 간격까지 최대 1초를 더 기다려
  // 시험 3초 한도를 넘나들었다(#1593). 요청은 수십 ms 다.
  await expect
    .poll(
      async () => {
        const mine = await api.get(
          `/api/backend/classroom/classes/${classId}/problems/${problemId}/mine`,
        );
        return (await mine.json()).submissions[0]?.status;
      },
      { timeout: 2_500, intervals: [100] },
    )
    .toBe("scored");

  await page.goto("/notifications");
  await expect(page.getByTestId("notifications-heading")).toBeVisible();

  const notificationLink = page.locator(`a[href*="#submission-${submissionId}"]`);
  await expect(notificationLink).toBeVisible();
  await expect(notificationLink).toContainText("통과");

  await notificationLink.click();

  await expect(page).toHaveURL(
    new RegExp(`/classes/${classId}/problems/${problemId}/submit#submission-${submissionId}$`),
  );
  await expect(page.getByTestId(`submission-row-${submissionId}-status`)).toHaveText("통과");
  // 가장 최근 채점의 판정은 체크리스트 카드가 품는다(#640).
  await expect(page.getByTestId("my-problem-checklist-badge")).toContainText("통과");
  await expect(page.getByTestId("my-problem-checklist-summary")).toContainText("통과 · 필수");
  await expect(page.getByTestId("my-problem-checklist")).toContainText("통과");
  // 알림이 가리킨 시도의 줄은 「판정 보기」가 펼쳐진 채로 열린다 — 채점된 줄마다 있는 같은
  // 토글이라(#660) 접었다 다시 펼칠 수 있다.
  const toggle = page.getByTestId(`submission-row-${submissionId}-verdict-toggle`);
  const verdicts = page.getByTestId(`submission-row-${submissionId}-verdicts`);
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(verdicts).toContainText(marker);
  await toggle.click();
  await expect(verdicts).toHaveCount(0);
  await toggle.click();
  await expect(verdicts).toContainText("충족");
});

test("같은 문제의 묶음 줄은 서버가 말하는 지금 상태와 시도 수를 적는다", async ({ page }) => {
  const seed = `notification-group-${test.info().workerIndex}-${Date.now()}`;
  const marker = `codemit-e2e-group-${test.info().workerIndex}-${Date.now()}`;

  await establishClassroomSession(page, seed);
  const api = classroomApi(page);
  const classes = "/api/backend/classroom/classes";

  const created = await api.post(classes, {
    data: { name: `알림 묶음 클래스 ${Date.now()}`, instructor_display_name: "강사" },
  });
  const classId = (await created.json()).id as number;
  await api.put(`${classes}/${classId}/openai-key`, { data: { api_key: "sk-e2e-test-key" } });
  const problem = await api.post(`${classes}/${classId}/problems`, {
    data: { title: "묶음 문제", submission_formats: ["repository"] },
  });
  const problemId = (await problem.json()).id as number;
  const problemUrl = `${classes}/${classId}/problems/${problemId}`;
  await api.post(`${problemUrl}/checklist-items`, { data: { label: marker, required: true } });
  expect((await api.post(`${problemUrl}/open`)).ok()).toBeTruthy();
  const joinCode = (await (await api.get(`${classes}/${classId}`)).json()).join_code as string;

  await page.context().clearCookies();
  await establishClassroomSession(page, `${seed}-participant`);
  await api.post(`/api/backend/classroom/join/${joinCode}`, { data: { display_name: "참여자" } });

  // 첫 시도는 통과(주소에 체크리스트 문구가 있다), 뒤 시도는 미통과 — 지금 상태는 통과다.
  for (const [index, repository] of [marker, "hello-world"].entries()) {
    const submitted = await api.post(`${problemUrl}/submissions`, {
      data: { value: `https://github.com/octocat/${repository}`, submission_format: "repository" },
    });
    expect(submitted.ok()).toBeTruthy();
    // 간격 100ms 고정 — 위 같은 까닭(#1593).
    await expect
      .poll(
        async () => {
          const mine = await (await api.get(`${problemUrl}/mine`)).json();
          return mine.submissions.filter((s: { status: string }) => s.status === "scored").length;
        },
        { timeout: 2_500, intervals: [100] },
      )
      .toBe(index + 1);
  }

  await page.goto("/notifications");

  await expect(page.getByTestId(`notification-group-${problemId}`)).toContainText(
    "'묶음 문제' 문제 — 지금 상태 통과 (시도 2건)",
  );
});
