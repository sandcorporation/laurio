# e2e 시험 층 — classroom 분류표

`CLAUDE.md` 의 부록이다(#1584, ADR-0086). 쪼개지 않은 classroom e2e 잡이 한도(3분, 임시 4분)에 닿지 않아, **화면에 데이터가 맞게 나오는지만 보는 단언**을 e2e 에서 컴포넌트 시험으로 내린 기록이다. 어느 층이 무엇을 보는지의 기준과, 단언 하나하나의 원래 자리와 새 자리가 이 표에 있다.

## 분류 기준

한 시험 안에 섞여 있으면 단언 단위로 가른다(표에 「〃」 줄로 나눠 적는다).

| 분류 | 뜻 | 자리 |
| --- | --- | --- |
| 흐름 | 여러 화면·요청을 잇는 사용자 흐름: 로그인 왕복, 가입→목록, 저장→새로고침 뒤 유지, 이동 뒤 주소·초점 | e2e 에 남긴다 |
| 권한 | 다른 역할·남의 학급·미들웨어 가드·프록시 허용목록·Origin | e2e 에 남긴다 |
| 실시간 | SSE·realtime 신호로 열어 둔 화면이 바뀜, 신호당 재조회 횟수 | e2e 에 남긴다 |
| 화면 | 주어진 데이터·응답으로 화면이 맞게 그려지는지: 문구·배지·표·aria·초점·키보드·검증 메시지·클라이언트 상태 | 컴포넌트 시험(`classroom/test/**/*.test.tsx`) — 값 계산이 서버 몫이면 백엔드 시험이 이미 고정한 값이고 화면은 그 값을 그리는지만 본다 |

**옮기지 않는 화면 단언**(「남김(브라우저)」): jsdom 이 재현하지 못하는 것이다 — 레이아웃 측정(boundingBox·scrollWidth·`toBeInViewport`·뷰포트), CSS 가시성·`toHaveCSS`, `document.title`·SSR·HTML 메타, 실제 편집기 위젯·화면 캡처, 서버가 내는 HTML·텍스트 응답, 접근성 설명이 CSS 표시 방식에 기대는 것. 옮겨 봤다가 되돌린 것도 여기 둔다.

**서버가 셈한 값을 화면이 받아 그리는 왕복**(채점 비용 예상표 두 시험)은 가짜 서버로 옮기면 계산을 베끼는 동어반복이 되어 흐름으로 e2e 에 둔다.

「파일」 칸은 `frontend/e2e/classroom/<파일>.spec.ts` 다. 「단언」 칸은 `expect` 호출 수의 어림이다(준비 단계의 `.ok()` 확인은 뺐다). 「(×n)」은 `for` 로 되풀이되는 시험이다. 「새 자리」의 `classroom/test/…` 는 컴포넌트 시험, 「백엔드 기존 시험」은 값을 이미 고정하고 있는 pytest 다(이 PR 은 백엔드를 바꾸지 않는다).

## 요약

| 분류 | 줄 | 단언 |
| --- | ---: | ---: |
| 흐름 | 47 | 257 |
| 권한 | 20 | 74 |
| 실시간 | 51 | 342 |
| 화면 | 131 | 784 |
| 합 | 249 | 1457 |

- e2e 시험 275회 → 180회(Playwright `--list`, 걷은 파일 12개). 새 컴포넌트 시험은 `classroom/test/**` 에 있다.
- 옮긴 단언 **654**개(표의 「옮김」 106줄). 분류표를 처음 만들 때 잡은 옮길 단언 796개 가운데 남은 것은 서버 왕복으로 재분류한 비용 예상표(30)·화면 캡처를 거치는 제보 창(18)·신호로 바뀌는 화면(약 80)·jsdom 이 못 보는 것(약 40)이다.

## 표

| 파일 | 시험 | 단언 | 분류 | 상태 | 새 자리 |
| --- | --- | ---: | --- | --- | --- |
| account-menu-cross-app | 공개 앱 계정 메뉴의 「클래스로 가기」로 강의실로 건너간다 | 4 | 흐름 | 남김(e2e) |  |
| account-menu-cross-app | 강의실 계정 메뉴의 「공모전으로 가기」로 공개 앱으로 건너간다 | 4 | 흐름 | 남김(e2e) |  |
| auth | 아직 화면이 없는 경로도 가드된다 | 2 | 권한 | 남김(e2e) |  |
| auth | /login·/api/**·/healthz 는 세션 없이도 가드에 걸리지 않는다 | 4 | 권한 | 남김(e2e) |  |
| auth | 307 이고 Location 은 공개 앱 /login 이며 next_origin·next 를 싣는다 | 6 | 권한 | 남김(e2e) |  |
| auth | 바깥 주소를 가리키는 next 는 / 로 바꿔 싣는다 | 2 | 권한 | 남김(e2e) |  |
| auth | 허용목록 밖의 경로는 백엔드에 닿지 못한다 | 1 | 권한 | 남김(e2e) |  |
| auth | 허용목록 안의 경로는 백엔드까지 가고, 거절은 백엔드가 한다 | 1 | 권한 | 남김(e2e) |  |
| auth | 죽은 세션으로 열면 /login 을 거쳐 공개 앱 로그인으로 보낸다 | 6 | 권한 | 남김(e2e) |  |
| busy-button-focus | 이름 저장 Enter → 저장 중에도 초점이 단추에 있고 aria-disabled·이름이 읽힌다 (×2 단추) | 7 | 화면 | 옮김 | classroom/test/my-problems/my-problems.test.tsx |
| class-access-notice | 참여자는 강사 전용 화면에서 안내를 읽는다 (×n) | 3 | 권한 | 남김(e2e) |  |
| class-access-notice | 강사 전용 안내의 링크를 누르면 내 문제 목록이다 | 2 | 권한 | 남김(e2e) |  |
| class-access-notice | 무관한 사람에게는 모든 화면이 같은 안내다 (×n) | 2 | 권한 | 남김(e2e) |  |
| class-access-notice | 강사와 참여자는 없는 문제·내 문제 화면에서 제 갈 곳을 받는다 | 12 | 화면 | 옮김 | classroom/test/access/access-notice.test.tsx |
| class-access-notice | 목록이 늦으면 불러오는 중만 보이고, 404 뒤 새로 묻는다 | 6 | 흐름 | 남김(e2e) |  |
| class-access-notice | 강사의 낡은 404 는 한 번만 다시 부른다 | 5 | 흐름 | 남김(e2e) |  |
| class-access-notice | 강사의 학생 화면은 결과 경고와 갈 곳을 말하고 빈 저장소 제출에는 안내가 뜬다 | 11 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 참여자의 빈 저장소 제출에도 안내가 뜬다 | 8 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 잘못된 주소로 blur·제출한 뒤 다시 적으면 오류가 걷힌다 | 11 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 제출 중에 거듭 내도 누른 시점의 주소로 한 번만 간다 | 5 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 보관한 클래스의 학생 화면에는 띠에 보관 한 줄이 있다 | 7 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 제출 중 내보내짐(403)을 받으면 폼이 사라진다 | 4 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-access-notice | 폼을 연 채 문제가 숨겨지면 적던 주소를 남긴다 | 2 | 화면 | 옮김 | classroom/test/access/access-notice.test.tsx |
| class-archive-read-only | 보관된 클래스는 강사 화면에서 새 문제 만들기가 막힌다 | 7 | 화면 | 옮김 | classroom/test/class-detail/class-detail.test.tsx |
| class-archive-read-only | 보관된 클래스는 참여자의 제출이 이유와 함께 막힌다 | 2 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| class-archived-announce | 소유자가 보관하면 「클래스가 보관됐습니다」가 읽힌다 (×2 폭) | 8 | 실시간 | 남김(e2e) |  |
| class-attempts-regrade | 「최근 제출」의 「전체」가 「제출」 화면을 열고 「채점 실패」 줄에 「다시 채점」이 있다 | 4 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 확인 창은 초점이 안으로 들어가 갇히고 Escape 로 닫힌다 | 7 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 확인 창은 예상 금액을 받은 뒤에 열린다 | 4 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 금액 조회 중 그만두면 확인 창이 열리지 않는다 (×2) | 5 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 초점 없이 연 금액 조회를 그만두면 초점이 연 단추에 있다 (×2) | 4 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 연 단추가 사라진 뒤 그만두면 초점이 제목으로 간다 (×2) (다른 탭의 다시 채점이 신호로 화면을 바꾼다) | 5 | 실시간 | 남김(e2e) |  |
| class-attempts-regrade | 서버가 거절하면 창 안 상태 영역이 실패를 읽는다 | 4 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 창을 연 동안 단추가 사라져도 취소하면 초점이 제목으로 간다 (다른 탭의 다시 채점이 신호로 화면을 바꾼다) | 6 | 실시간 | 남김(e2e) |  |
| class-attempts-regrade | 「다시 채점」은 확인 창을 거쳐 걸리고 새로고침 뒤 정정된 판정이다 (흐름: 걸기→새로고침 뒤 유지) | 5 | 흐름 | 남김(e2e) |  |
| class-attempts-regrade | 〃 (화면: 창 안 금액·시작 알림·초점) | 7 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-attempts-regrade | 줄을 누르면 정정된 판정이 펼쳐지고 다시 누르면 접힌다 | 7 | 화면 | 옮김 | classroom/test/submissions/regrade.test.tsx |
| class-deletion | 제출이 없는 클래스는 이름을 다시 쳐야 지워지고 목록에서 사라진다 (흐름) | 3 | 흐름 | 남김(e2e) |  |
| class-deletion | 〃 (화면: 경고 문구·설명·버튼 활성) | 7 | 화면 | 옮김 | classroom/test/settings/delete-class.test.tsx |
| class-deletion | 제출이 있는 클래스는 삭제 버튼 대신 보관 안내가 뜬다 | 2 | 화면 | 옮김 | classroom/test/settings/delete-class.test.tsx |
| class-deletion | 삭제 확인을 열면 이름 입력칸으로, 취소하면 단추로 초점이 간다 | 5 | 화면 | 옮김 | classroom/test/settings/delete-class.test.tsx |
| class-deletion | 삭제가 끝나 목록으로 가면 초점이 body 에 남지 않는다 | 2 | 흐름 | 남김(e2e) |  |
| class-deletion | 지우는 중에도 「정말 삭제」가 초점을 지키고 aria-disabled 로 알린다 (흐름: 지운 뒤 이동·초점) | 2 | 흐름 | 남김(e2e) |  |
| class-deletion | 〃 (화면: 진행 중 aria-disabled·초점) | 2 | 화면 | 옮김 | classroom/test/settings/delete-class.test.tsx |
| class-detail | 방금 연 클래스는 시작하기 카드와 빈 목록의 입구를 보인다 (화면) | 9 | 화면 | 옮김 | classroom/test/class-detail/class-detail.test.tsx |
| class-detail | 〃 (흐름: 탭이 주소를 바꾼다) | 3 | 흐름 | 남김(e2e) |  |
| class-detail | 문제와 참여자가 생기면 표와 채점 카드가 들어온다 (값: 클래스 통계 필드) | 9 | 화면 | 옮김 | classroom/test/class-detail/class-detail.test.tsx |
| class-detail | 긴 제목의 문제 표는 390px 에서 가로로 넘치지 않는다 | 4 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| class-settings | 채점 연결: 키를 넣으면 연결됨이 되고 새로고침해도 남는다 (흐름: 저장→새로고침 유지) | 4 | 흐름 | 남김(e2e) |  |
| class-settings | 〃 (화면: 상태 줄·기술 설명·초점·status) | 17 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | OpenAI·Claude 키를 둘 다 넣고 스위치로 벤더를 바꾼다 (흐름: 유지) | 4 | 흐름 | 남김(e2e) |  |
| class-settings | 〃 (화면: 상태 줄·모델 표·마스킹) | 11 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx (모델 표 비용 칸 4단언은 e2e 에 남김) |
| class-settings | 기본 모델은 라디오 표에서 골라 저장하고 새로고침해도 남는다 (흐름) | 2 | 흐름 | 남김(e2e) |  |
| class-settings | 〃 (화면: status·초점·선택) | 4 | 화면 | 옮김 | classroom/test/settings/scoring-model-and-method.test.tsx (확인 문구·초점·선택. 저장→새로고침은 e2e) |
| class-settings | 템플릿으로 공개하면 공유 주소가 나오고 새로고침해도 공개다 | 4 | 흐름 | 남김(e2e) |  |
| class-settings | 보관하면 설정이 보관됨이 되고 새로고침해도 남는다 | 3 | 흐름 | 남김(e2e) |  |
| class-settings | 보관을 되돌리면 진행중으로 돌아오고 새로고침해도 남는다 | 3 | 흐름 | 남김(e2e) |  |
| class-settings | 보관된 클래스 상세에서 설정 링크 한 번이면 복사에 닿고 복사하면 새 클래스의 상세로 간다 | 7 | 흐름 | 남김(e2e) |  |
| class-settings | 검사 방식 — 기본 모델로는 「에이전트」가 꺼진 채 까닭이 툴팁이다 | 10 | 화면 | 옮김 | classroom/test/settings/scoring-model-and-method.test.tsx |
| class-settings | 한 번 호출로 못 담는 제출물 — 고른 값이 새로고침 뒤에도 남는다 (흐름: 유지) | 3 | 흐름 | 남김(e2e) |  |
| class-settings | 〃 (화면: 정책 선택·에이전트 모델 목록) | 2 | 화면 | 옮김 | classroom/test/settings/scoring-model-and-method.test.tsx (nano 없음·선택 직후 aria-checked) |
| class-settings | 채점 비용 예상표 — 가정을 바꾸면 값이 바뀌고 감당 크기를 넘기면 반려 (서버가 셈한 금액을 화면이 받아 그리는 왕복 — 가짜 서버로 옮기면 계산을 베끼게 되어 동어반복) | 24 | 흐름 | 남김(e2e) |  |
| class-settings | 채점 비용 예상표 — 문제가 있으면 그 문제의 항목 수가 기본값을 대신한다 (같은 까닭) | 6 | 흐름 | 남김(e2e) |  |
| class-settings | 채점 키 지우기는 줄 안에서 한 번 더 묻는다 | 11 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | 채점 키 입력칸 — 확인 결과·저장 오류가 칸에 연결된다 | 4 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | 기한 순서 — 권장 기한이 마감보다 늦으면 문구가 보인다 | 3 | 화면 | 옮김 | classroom/test/problems/due-dates.test.tsx |
| class-settings | 호환 서버 저장 — 초점·상태 영역·옛 결과 비움 | 4 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | 기한 순서를 서버가 거절해도 alert 하나뿐이다 | 6 | 화면 | 옮김 | classroom/test/problems/due-dates.test.tsx |
| class-settings | 호환 서버 주소 — 앱 문장으로 거절하고 https:// 를 채운다 | 6 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | 호환 서버 저장 뒤 재조회로 종류가 바뀌어도 초점이 남는다 | 3 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | 열어 둔 호환 서버 폼은 재조회로 새 주소로 맞춰진다 | 1 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| class-settings | OpenAI 키 저장 뒤 종류가 바뀐 재조회에도 초점이 남는다 | 3 | 화면 | 옮김 | classroom/test/settings/scoring-connection.test.tsx |
| co-instructor-invite | 로그아웃 상태로 초대 링크를 열고 로그인해 수락하고 강사 화면에 이른다 | 11 | 흐름 | 남김(e2e) |  |
| connected-app-consent | 동의 화면에서 허락하면 앱으로 코드가 돌아간다 | 5 | 흐름 | 남김(e2e) |  |
| connected-app-consent | 루프백 127.0.0.1 redirect_uri 도 허락하면 코드가 돌아간다 | 4 | 흐름 | 남김(e2e) |  |
| feedback | 켠 계정은 제보 버튼 → 가리기 → 보내기 → 접수된다 | 5 | 흐름 | 남김(e2e) |  |
| feedback | 제보 창은 초점이 갇히고 Escape 로 닫히며 단추로 돌아온다 | 5 | 화면 | 남김(브라우저) | 제보 창이 실제 화면 캡처(canvas·이미지 해독)를 거친다 — jsdom 불가 |
| feedback | 초점 없이 연 제보 창을 Escape 로 닫으면 초점이 「제보」 단추에 있다 | 5 | 화면 | 남김(브라우저) | 제보 창이 실제 화면 캡처(canvas·이미지 해독)를 거친다 — jsdom 불가 |
| feedback | 제보 캡처 중 Escape 로 그만두면 창이 다시 열리지 않는다 | 8 | 화면 | 남김(브라우저) | 제보 창이 실제 화면 캡처(canvas·이미지 해독)를 거친다 — jsdom 불가 |
| feedback | 내 제보 목록에 접수로 보이고 상세가 열린다 | 4 | 흐름 | 남김(e2e) |  |
| feedback | 끈 계정에는 제보 버튼이 없다 | 2 | 권한 | 남김(e2e) |  |
| focus-after-action | 참여자 이름을 저장하거나 취소하면 「바꾸기」로 초점이 돌아온다 | 5 | 화면 | 옮김 | classroom/test/my-problems/my-problems.test.tsx |
| focus-after-action | 참여자를 내보내거나 취소하면 초점이 메뉴 단추로 간다 | 6 | 화면 | 옮김 | classroom/test/participants/participants-tab.test.tsx |
| focus-after-action | 내보내기가 실패하면 알림 영역에 까닭이 보이고 초점은 메뉴 단추로 돌아온다 | 4 | 화면 | 옮김 | classroom/test/participants/participants-tab.test.tsx |
| focus-after-action | 연결 주소 복사는 상태 영역이 알린다 | 3 | 화면 | 옮김 | classroom/test/connected-apps/connected-apps.test.tsx |
| focus-after-action | 가입 링크 복사는 상태 영역이 알리고 앱을 끊으면 다음 앱 단추로 초점이 간다 | 13 | 화면 | 옮김 | classroom/test/connected-apps/connected-apps.test.tsx |
| gradability-hint | 문제 만들기 — 입력칸 아래 한 줄이 서고 만든 직후 상세에서 경고가 선다 | 1 | 화면 | 옮김 | classroom/test/problems/new-problem.test.tsx (입력칸 아래 한 줄. 나머지 2단언은 만든 직후 상세로 가는 흐름이라 e2e 에 남김) |
| gradability-hint | 문제 상세 — 항목을 더하면 걸린 것만 경고가 서고 저장은 막히지 않는다 | 6 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| input-limits | 새 클래스 칸은 상한에서 멈추고 글자 수는 90% 부터 보인다 | 4 | 화면 | 옮김 | classroom/test/classes/input-limits.test.tsx |
| input-limits | 가입 이름 칸은 100자에서 멈춘다 | 2 | 화면 | 옮김 | classroom/test/join/input-limits.test.tsx |
| input-limits | 새 문제의 제목·체크리스트·직접 입력 지침은 상한에서 멈춘다 | 6 | 화면 | 옮김 | classroom/test/problems/new-problem.test.tsx |
| input-limits | 문제 편집의 제목·새 항목·기존 항목은 200자에서 멈춘다 | 6 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| input-limits | 저장이 422 면 라벨을 붙인 한국어가 보이고 영어 원문은 없다 | 2 | 화면 | 옮김 | classroom/test/problems/new-problem.test.tsx |
| instructor-departure-announce | 공동 강사가 떠나면/내보내지면 소유자 탭이 읽어 주고 초점이 간다 (×4) | 8 | 실시간 | 남김(e2e) |  |
| instructor-departure-announce | 묵은 안내 — 초대 수락 문구는 새 이전 요청이 걸리면 걷힌다 | 4 | 실시간 | 남김(e2e) |  |
| instructor-departure-announce | 묵은 안내 — 「넘겨받았습니다」 안내는 새 이전 요청이 오면 사라진다 | 6 | 실시간 | 남김(e2e) |  |
| instructor-departure-announce | 한 명단 응답에 떠남과 초대 수락이 같이 오면 한 안내로 읽힌다 | 7 | 실시간 | 남김(e2e) |  |
| instructors-tab | 소유자가 초대 링크를 만들고 소유권 이전을 요청했다가 취소한다 (흐름) | 8 | 흐름 | 남김(e2e) |  |
| instructors-tab | 〃 (화면: 확인 창 role·설명·초점·행 이름) | 10 | 화면 | 옮김 | classroom/test/instructors/owner-actions.test.tsx |
| instructors-tab | 공동 강사는 소유자 전용 행동 없이 떠나기만 보고 떠나면 목록으로 간다 | 5 | 권한 | 남김(e2e) |  |
| instructors-tab | 공동 강사 초대는 「정말 취소」를 눌러야 취소된다 | 11 | 화면 | 옮김 | classroom/test/instructors/invite-cancel.test.tsx |
| instructors-tab | 받는 공동 강사가 넘겨받으면 결과 문구·초점, 알림은 끝난 요청이라고 말한다 | 6 | 흐름 | 남김(e2e) |  |
| instructors-tab | 받는 공동 강사가 거절해도 결과 문구가 읽히고 초점을 받는다 | 2 | 화면 | 옮김 | classroom/test/instructors/transfer-offer.test.tsx |
| instructors-tab | 받는 사람이 넘겨받으면 열린 소유자 화면이 저절로 맞춰진다 (#1441) | 5 | 실시간 | 남김(e2e) |  |
| instructors-tab | 넘어간 뒤 소유자가 「요청 취소」를 누르면 「이미 넘겨받았습니다」 | 4 | 화면 | 옮김 | classroom/test/instructors/owner-actions.test.tsx |
| instructors-tab | 서버 신호와 재조회가 응답보다 먼저 와도 초점이 대기 줄에 있다 (#1496) | 4 | 실시간 | 남김(e2e) |  |
| join-link | 로그아웃 상태로 가입 링크를 열고 로그인해 가입하고 문제 목록에 이른다 | 20 | 흐름 | 남김(e2e) |  |
| join-link | 가입 링크의 공유 카드는 클래스 이름과 설명을 싣고 죽은 코드는 일반 카드다 | 13 | 화면 | 남김(브라우저) | 서버가 내는 HTML 메타·robots·sitemap 응답 — 앱을 쳐야 한다 |
| landing | 루트에 랜딩이 SSR 되고 로그인으로 튕기지 않는다 | 5 | 권한 | 남김(e2e) |  |
| landing | 루트가 랜딩이 아니라 내 클래스다 | 3 | 권한 | 남김(e2e) |  |
| landing | robots.txt 가 루트만 허용한다 | 4 | 화면 | 남김(브라우저) | 서버가 내는 HTML 메타·robots·sitemap 응답 — 앱을 쳐야 한다 |
| landing | sitemap.xml 에 루트 하나만 있다 | 3 | 화면 | 남김(브라우저) | 서버가 내는 HTML 메타·robots·sitemap 응답 — 앱을 쳐야 한다 |
| landing | 아이콘 응답이 200이다 | 2 | 화면 | 남김(브라우저) | 이미지 응답 |
| menu-keyboard | 문제 순서 행 메뉴는 키보드만으로 열고 오가고 닫는다 | 11 | 화면 | 옮김 | classroom/test/menus/menus.test.tsx |
| menu-keyboard | 테마 메뉴는 열면 첫 항목에 초점이 서고 키로 다룬다 | 14 | 화면 | 옮김 | classroom/test/menus/menus.test.tsx |
| model-rejection-a11y | 문제 편집: 거부된 모델의 select 는 배지만 설명으로 읽는다 | 3 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| model-rejection-a11y | 클래스 설정: 저장된 기본 모델이 목록에 없으면 설명으로 읽는다 | 1 | 화면 | 남김(브라우저) | jsdom 은 CSS 표시 방식을 몰라 접근성 설명의 공백이 달라진다 — 옮겨 봤으나 실패 |
| my-classes | 내 클래스가 가르치는·참여 중·보관 순으로 수치와 함께 보인다 (값: 참여자·문제·진행 수치) | 18 | 화면 | 옮김 | classroom/test/home/classroom-home.test.tsx |
| named-links | 문제 표·내 클래스의 링크가 대상을 이름에 담는다 | 8 | 화면 | 옮김 | classroom/test/class-detail/class-detail.test.tsx, classroom/test/home/classroom-home.test.tsx |
| named-links | 템플릿 목록의 「미리보기」 링크가 템플릿 이름을 이름에 담는다 | 2 | 화면 | 옮김 | classroom/test/templates/templates-list.test.tsx |
| notifications-empty | 강사인 클래스가 없는 계정의 빈 알림 목록은 한 줄이다 | 5 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx |
| notifications-empty | 강사인 클래스가 있어도 빈 알림 목록은 같은 한 줄이다 | 6 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx |
| notifications-empty | 다른 탭에서 로그아웃하고 돌아오면 이전 목록이 남지 않는다 | 6 | 흐름 | 남김(e2e) |  |
| notifications-empty | 다른 탭에서 계정을 바꾸고 돌아오면 화면을 새로 읽는다 | 5 | 흐름 | 남김(e2e) |  |
| notifications-mark-all-read | 「모두 읽음」을 Enter 로 누르면 초점이 제목으로 가고 status 가 결과를 읽는다 | 7 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx |
| notifications-mark-read-name | 안 읽은 알림 줄의 「읽음」 단추는 알림 이름을 담는다 | 3 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx |
| oauth-authorize-login-next | 비로그인 authorize 의 127.0.0.1 redirect_uri 가 로그인 next 에 남는다 | 7 | 권한 | 남김(e2e) |  |
| open-blocked-reason | 필수 항목이 없으면 꺼진 단추 옆에 이유가 보인다(390px) | 5 | 화면 | 옮김 | classroom/test/problems/new-problem.test.tsx |
| ownership-transfer-notification | 지워진 요청의 알림은 끝난 요청이라고 말한다 — 초점·이름 | 3 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx |
| ownership-transfer-notification | 어느 요청인지 모르는 옛 알림은 요청 카드로 보낸다 (알림 줄을 눌러 요청 카드로 가는 이동이 시험의 끝이라 e2e 에 둠) | 4 | 흐름 | 남김(e2e) |  |
| ownership-transfer-notification | (390px) 지워진 요청의 알림은 좁은 화면에서도 눌린다 | 3 | 화면 | 남김(브라우저) | 터치·뷰포트 |
| ownership-transfer-notification | (390px) 옛 알림은 좁은 화면에서도 눌려 요청 카드로 간다 | 2 | 화면 | 남김(브라우저) | 터치·뷰포트 |
| ownership-transfer-offer-announce | 처음 열 때 이미 와 있는 제안이 초점으로 낭독된다 | 1 | 화면 | 옮김 | classroom/test/instructors/transfer-offer.test.tsx |
| ownership-transfer-offer-announce | 열어 둔 채 신호로 도착한 제안이 상태 영역으로 읽힌다 | 6 | 실시간 | 남김(e2e) |  |
| ownership-transfer-offer-announce | 열어 둔 채 초점이 없으면 신호로 도착한 제안이 초점을 받는다 | 1 | 실시간 | 남김(e2e) |  |
| ownership-transfer-offer-announce | (390px) 처음 열면 제안 카드가 화면 안에 있고 수락 단추가 눌린다 | 2 | 화면 | 남김(브라우저) | 터치·뷰포트 |
| participant-archived-list | 보관된 클래스의 학생 목록은 보관을 알리고 마감을 재촉하지 않는다 | 12 | 화면 | 옮김 | classroom/test/my-problems/my-problems.test.tsx, classroom/test/home/classroom-home.test.tsx |
| participant-archived-list | 채점 대기·마감 기한 뒤 배지가 행 안에 머문다 (×2 폭) | 8 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| participant-archived-list | 보관된 클래스의 제출 화면은 마감 지남 배지 없이 흐린 마감만 보인다 | 8 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| participant-problem-list | 참여자 문제 목록이 진행 한 줄과 한 줄 행으로 보인다 (값: 시도·상태 필드) | 16 | 화면 | 옮김 | classroom/test/my-problems/my-problems.test.tsx |
| participant-problem-list | 〃 (흐름: 행 링크가 제출 화면으로) | 1 | 흐름 | 남김(e2e) |  |
| participant-problem-list | 390px 문제 목록은 제목 아래 줄에 기한을 보인다 | 12 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| participant-submit | 형식을 고르고 저장소를 내면 내 시도에 줄이 생긴다 (흐름: 내기→시도 줄) | 5 | 흐름 | 남김(e2e) |  |
| participant-submit | 〃 (화면: 제목·상태·체크리스트·초점·최대 크기) | 15 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| participant-submit | 좁은 폭에서 대기 사유가 다 보이고 링크로 제출 칸에 닿는다 | 9 | 화면 | 남김(브라우저) | 뷰포트·스크롤 |
| participant-submit | 390px 마감 지난 문제는 경고가 입력칸·제출 단추의 설명에 있다 | 11 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
| participants-tab | 한 표에서 가입일·통과 n/N 을 보고 내보내면 새로고침해도 내보냄이다 (흐름: 내보내기 유지) | 4 | 흐름 | 남김(e2e) |  |
| participants-tab | 〃 (값: 가입일·n/N·초안·달성률) | 6 | 화면 | 옮김 | 백엔드 기존 시험(test_classroom_aggregates.py·test_classroom_perfect.py) — 값은 거기서 고정, 화면 문구는 participants-tab.test.tsx |
| participants-tab | 〃 (화면: 범례·표식 이름·확인 창 설명) | 12 | 화면 | 옮김 | classroom/test/participants/participants-tab.test.tsx |
| participants-tab | 스스로 나간 공동 강사는 「나감」이고 본인 화면도 내보내졌다고 하지 않는다 | 15 | 화면 | 남김(브라우저) | CSS(text-decoration) 판정 — jsdom 은 Tailwind 를 싣지 않는다 |
| participants-tab | 행 메뉴와 내보내기 확인창은 키보드만으로 다룬다 | 13 | 화면 | 옮김 | classroom/test/participants/participants-tab.test.tsx |
| past-transfer-note-focus | 거절 안내는 20초 뒤 걷히고 초점은 제목이 받는다 (×2 폭) | 3 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 채점 키 안내는 20초가 지나도 걷히지 않는다 (×2 폭) | 5 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 초점이 안내 밖이면 걷어도 초점을 빼앗지 않는다 (×2 폭) | 3 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 거절 안내에 초점이 있을 때 새 요청이 오면 카드가 초점을 받는다 (×2 폭) | 4 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 넘겨받은 안내에 초점이 있을 때 새 요청을 보내면 제목이 받는다 (×2 폭) | 4 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 다른 탭에서 키를 넣고 다시 불러오면 키 안내가 걷힌다 (×2 폭) | 6 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 다시 불러오기가 한 번 실패한 뒤 회복해도 키 안내가 걷힌다 (×2 폭) | 7 | 실시간 | 남김(e2e) |  |
| past-transfer-note-focus | 다른 탭에서 키를 지우면 지난 완료 status 가 비워진다 (×2 폭) | 5 | 실시간 | 남김(e2e) |  |
| problem-deletion | 시도가 없는 문제는 제목을 다시 쳐야 지워지고 목록에서 사라진다 (흐름) | 3 | 흐름 | 남김(e2e) |  |
| problem-deletion | 〃 (화면: 경고·설명·버튼 활성) | 5 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-deletion | 시도가 있는 문제는 삭제 버튼 대신 숨기기 안내가 뜬다 | 2 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-deletion | 삭제 확인을 열면 제목 입력칸으로, 취소하면 「문제 삭제」 단추로 초점이 간다 (#1517) (화면: 초점·설명) | 3 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-deletion | 〃 (브라우저: 입력칸이 실제로 화면 안에 들어온다 — toBeInViewport) | 1 | 화면 | 남김(브라우저) | 뷰포트 |
| problem-deletion | 삭제가 끝나 목록으로 가면 초점이 body 에 남지 않는다 | 2 | 흐름 | 남김(e2e) |  |
| problem-deletion | 지우는 중에도 「정말 삭제」가 초점을 지키고 aria-disabled 로 알린다 | 2 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-edit | 머리의 저장이 제목을 저장하고 클래스 상세로 돌아간다 | 2 | 흐름 | 남김(e2e) |  |
| problem-edit | 체크리스트 순서를 손잡이의 화살표로 바꾸면 새로고침 뒤에도 남는다 | 3 | 흐름 | 남김(e2e) |  |
| problem-edit | 상태 카드로 초안을 연다 | 2 | 흐름 | 남김(e2e) |  |
| problem-edit | 상태 카드로 열린 문제를 숨기고 다시 연다 | 3 | 흐름 | 남김(e2e) |  |
| problem-edit | 1200px 이상에서는 두 열, 그보다 좁으면 한 열이다 | 4 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| problem-edit | 미리보기 탭은 지금 입력한 제목을 참여자 화면으로 비춘다 | 2 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-edit | 390px 폭에서 설명 편집기가 가로 스크롤을 만들지 않는다 | 2 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| problem-edit | 주소의 #scoring-model 로 열면 채점 모델 칸이 화면 안으로 스크롤된다 | 2 | 화면 | 남김(브라우저) | 스크롤·뷰포트 |
| problem-edit | 설명 편집기 툴바의 모든 버튼에 이름이 있다 | 6 | 화면 | 남김(브라우저) | 실제 편집기 위젯 |
| problem-edit | 숨기기 확인을 열면 「취소」가 초점을 받아 안내를 읽는다 | 4 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-edit | 열기·숨기기·다시 열기가 끝나면 초점이 새 단추가 받는다 | 7 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| problem-import | 「문제 가져오기」에서 공모전 탭으로 공모전을 들여온다 | 5 | 흐름 | 남김(e2e) |  |
| problem-import | 시트는 초점이 안으로 들어가 갇히고 Escape 로 닫히며 단추로 돌아온다 | 6 | 화면 | 옮김 | classroom/test/problems/import-sheet.test.tsx |
| problem-import | 초점 없이 연 시트를 닫으면 초점이 연 단추에 있다 (×n) | 6 | 화면 | 옮김 | classroom/test/problems/import-sheet.test.tsx |
| problem-templates | 강사가 다른 강사의 템플릿을 찾아 자기 클래스로 가져온다 | 10 | 흐름 | 남김(e2e) |  |
| profile-return | 프로필에서 「강의실로 돌아가기」는 떠난 클래스 화면으로 간다 | 3 | 흐름 | 남김(e2e) |  |
| profile-return | 경로가 허용 오리진 밖을 가리키면 오리진 첫 화면으로만 돌아간다 | 1 | 권한 | 남김(e2e) |  |
| quality | 완성도 채점: 버튼 → 비용 확인 → 순위 표·근거 (흐름: 걸기→순위) | 4 | 흐름 | 남김(e2e) |  |
| quality | 〃 (화면: 확인 줄·순위 줄·근거) | 8 | 화면 | 옮김 | classroom/test/submissions/quality-ranking.test.tsx |
| quality | 완성도 공개: 켜면 참여자는 자기 등수만 본다 | 3 | 권한 | 남김(e2e) |  |
| realtime-attempt-scored | 제출 화면을 연 채로 채점이 끝나면 새로고침 없이 바뀐다 | 9 | 실시간 | 남김(e2e) |  |
| realtime-class-change-rev | 클래스 변경 신호의 rev 가 겹쳐 와도 화면이 맞춰진다 (×2 모드) | 10 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 강사 탭을 연 채 상대가 초대를 수락하면 명단이 바뀐다 | 5 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 탭을 숨긴 사이 초대가 수락되면 돌아올 때 다시 읽는다 | 4 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 받는 사람이 소유권 이전을 수락/거절하면 강사 탭이 바뀐다 (×2) | 10 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 제출 화면을 연 채 강사가 문제를 막으면 낼 수 없는 화면이 된다 (×n) | 11 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 소유자가 「요청 취소」로 이전 요청을 거두면 취소가 읽히고 초점이 간다 | 5 | 화면 | 옮김 | classroom/test/instructors/owner-actions.test.tsx |
| realtime-class-changes | 공동 강사 화면을 연 채 이전을 요청하면 수락·거절이 나타나고 취소하면 사라진다 | 9 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 390px 터치 — 「요청 취소」를 누르면 취소가 보이고 초점이 간다 | 3 | 화면 | 남김(브라우저) | 터치·뷰포트 |
| realtime-class-changes | 초대 행의 「링크 복사」에 초점이 있을 때 상대가 수락하면 초점이 옮겨 간다 (×2 폭) | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 이전 요청에 답이 오면 재조회가 세 번 이하다 | 6 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 내가 이전을 요청하고 취소하면 각각 재조회가 한 번씩이다 | 9 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 공동 강사 내보내기·초대 만들기·취소는 각각 재조회가 한 번씩이다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 이전 요청 거절 문구는 다음 동작 뒤에 강사 탭에서 사라진다 (×n) | 9 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 「초대 링크 만들기」를 누르면 안내가 읽히고 초점이 새 링크로 간다 (×2 폭) | 5 | 화면 | 옮김 | classroom/test/instructors/owner-actions.test.tsx |
| realtime-class-changes | 공동 강사가 내보내지면 열린 화면과 새 주소가 이유를 말한다 | 9 | 권한 | 남김(e2e) |  |
| realtime-class-changes | 강사의 학생 화면을 연 채 보관되면 띠의 보관 안내가 낭독된다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 학생 화면을 보던 공동 강사가 내보내지면 강사 권한 상실을 읽는다 | 4 | 권한 | 남김(e2e) |  |
| realtime-class-changes | 제출 화면을 연 채 보관이 풀리면 풀렸다는 상태가 읽힌다 (×n) | 12 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 주소를 입력하던 중 문제가 숨겨졌다 다시 열리면 값이 돌아온다 (×n) | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 입력하던 것이 없이 숨겨졌다 다시 열리면 초점이 제목으로 간다 (신호로 바뀐 화면을 본다) | 16 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 다시 연 뒤 소유자가 보관하면 보관 사유 하나만 남는다 (×n) (신호로 바뀐 화면을 본다) | 9 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 숨김 안내에 있던 초점은 다시 열고 곧바로 보관해도 보관 안내가 받는다 (×n) (신호로 바뀐 화면을 본다) | 8 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 다시 연 뒤 제출하면 다시 엶 안내가 걷히고 다시 숨겨도 되살지 않는다 | 10 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 보관이 풀릴 때 초점이 안내 밖에 있으면 초점을 빼앗지 않는다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 보관 중 내보내지고 보관이 풀리면 초점이 새 안내로 간다 (×n) | 10 | 실시간 | 남김(e2e) |  |
| realtime-class-changes | 다른 칸에 초점이 있을 때 보관되면 초점은 그 칸에 남고 안내는 낭독된다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-signal-recovery | ③ 상대 변경 하나에 클래스를 한 번만 다시 읽는다 (×2 모드) | 3 | 실시간 | 남김(e2e) |  |
| realtime-class-signal-recovery | ④ 재조회가 두 번 잇달아 실패해도 다음 신호가 다시 읽는다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-class-signal-recovery | ③ 같은 변경의 두 신호와 문제 목록 조회 실패 (×n) | 6 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 참여자 탭을 연 채 참여자가 공동 강사가 되면 그 행이 강사 행이 된다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 참여자이기도 한 강사가 탭을 연 채 문제가 열리면 n/N 이 바뀐다 | 8 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 공동 강사가 탭을 연 채 학생이 참여하면 줄과 수가 늘어난다 | 7 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 공동 강사가 탭을 연 채 소유자가 내보내면 「내보냄」이 붙는다 | 6 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 공동 강사가 탭을 연 채 소유자가 초안 문제를 만들면 열이 생긴다 | 4 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 참여자가 문제 목록을 연 채 강사가 문제를 열면 줄이 생긴다 | 5 | 실시간 | 남김(e2e) |  |
| realtime-roster-aggregates | 제출 화면을 연 채 클래스가 보관되면 내 시도를 한 번만 다시 읽는다 | 3 | 실시간 | 남김(e2e) |  |
| scoring-key-missing-alert | 연결 없는 클래스에 참여자가 두 번 내도 강사 알림은 한 줄이고 누르면 설정으로 간다 | 14 | 흐름 | 남김(e2e) |  |
| scoring-notification | 채점이 끝나면 알림이 오고 알림을 누르면 그 시도로 간다 | 19 | 흐름 | 남김(e2e) |  |
| scoring-notification | 같은 문제의 묶음 줄은 서버가 말하는 지금 상태와 시도 수를 적는다 | 3 | 화면 | 옮김 | classroom/test/notifications/notifications.test.tsx (값은 백엔드 test_classroom_notification_problem_status.py) |
| submission-list-names | 제출 목록의 「판정」 단추·「저장소」 링크는 이름에 시도 주인을 담는다 | 7 | 화면 | 옮김 | classroom/test/submissions/problem-submissions.test.tsx |
| submissions-status | 제출 현황: 통계 바·참여자별 최신 시도·판정 펼치기·안 낸 사람 수 (값: 통계 필드) | 6 | 화면 | 옮김 | 백엔드 기존 시험(test_classroom_aggregates.py·test_classroom_perfect.py) — 값은 거기서 고정, 화면 문구는 problem-submissions.test.tsx |
| submissions-status | 〃 (화면: 통계 바·목록·펼침·정렬) | 9 | 화면 | 옮김 | classroom/test/submissions/problem-submissions.test.tsx |
| submissions-status | 제출 현황: 채점 연결이 없으면 배너가 원인을 말하고 「넣기」로 이어진다 | 4 | 화면 | 옮김 | classroom/test/submissions/problem-submissions.test.tsx |
| submissions-status | 제출 현황: 완벽 시도는 완벽 도장 하나만, 통계 바에 완벽 칸 | 6 | 화면 | 옮김 | classroom/test/submissions/problem-submissions.test.tsx |
| tab-title | 클래스 상세는 탭을 바꿔도 제목이 클래스 이름이다 | 4 | 화면 | 남김(브라우저) | document.title |
| tab-title | 알림·초대·가입 화면의 제목도 같은 꼴이다 | 3 | 화면 | 남김(브라우저) | document.title |
| tabs-and-order | 클래스 상세 탭: 고른 탭만 Tab 이 닿고 ←/→·Home/End 로 옮겨 간다 | 16 | 화면 | 옮김 | classroom/test/tabs/tabs.test.tsx |
| tabs-and-order | 템플릿 종류 탭과 새 문제의 작성·미리보기 탭도 화살표 키로 옮겨 간다 | 9 | 화면 | 옮김 | classroom/test/tabs/tabs.test.tsx |
| tabs-and-order | 문제 가져오기 시트의 탭이 화살표 키로 옮겨 간다 | 4 | 화면 | 옮김 | classroom/test/problems/import-sheet.test.tsx |
| tabs-and-order | 390px 에서 가져오기 시트의 탭이 잘리지 않는다 | 9 | 화면 | 남김(브라우저) | 레이아웃 측정 |
| tabs-and-order | 문제 순서를 옮기면 상태 영역이 「N번째로 옮겼습니다」를 읽는다 | 3 | 화면 | 옮김 | classroom/test/menus/menus.test.tsx |
| tabs-and-order | 순서 변경을 서버가 거절하면 상태 영역은 원래 자리로 돌아갔다고 읽는다 | 4 | 화면 | 옮김 | classroom/test/menus/menus.test.tsx |
| template-a11y | 클래스 템플릿을 공개하면 공유 링크로, 내리면 이름 칸으로 초점이 간다 | 5 | 화면 | 옮김 | classroom/test/settings/templates-and-names.test.tsx |
| template-a11y | 공개자가 아닌 강사에게는 내리기 단추가 없다 | 6 | 권한 | 남김(e2e) |  |
| template-a11y | 템플릿 신고를 접수하면 접수 안내로 초점이 가고 상태로 읽힌다 | 2 | 화면 | 옮김 | classroom/test/settings/templates-and-names.test.tsx |
| template-a11y | 이름 저장이 접근 상실로 실패하면 안내 곁에 저장되지 않은 값이 남는다 | 4 | 화면 | 옮김 | classroom/test/settings/templates-and-names.test.tsx |
| template-a11y | 신고 칸을 열면 사유 칸으로, 취소하면 신고 단추로 초점이 돌아온다 | 2 | 화면 | 옮김 | classroom/test/settings/templates-and-names.test.tsx |
| template-a11y | 클래스·강사 이름을 저장하면 「저장했습니다」가 상태로 읽힌다 | 2 | 화면 | 옮김 | classroom/test/settings/templates-and-names.test.tsx |
| zip-git-history | 커밋을 묻는 항목이 있으면 편집 화면에 경고가 서고 형식이 저장된다 (흐름: 저장→유지) | 2 | 흐름 | 남김(e2e) |  |
| zip-git-history | 〃 (화면: 경고 문구·항목) | 7 | 화면 | 옮김 | classroom/test/problems/edit-problem.test.tsx |
| zip-git-history | 「이 항목을 선택으로」가 그 항목을 선택으로 저장하고 경고가 걷힌다 | 3 | 흐름 | 남김(e2e) |  |
| zip-git-history | 참여자가 zip 을 고르면 Git 기록 안내가 보이고 커밋 문제면 경고 띠로 선다 | 5 | 화면 | 옮김 | classroom/test/submit/submit-screen.test.tsx |
