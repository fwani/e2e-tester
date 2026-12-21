---
description: "Task list for 029 실패한 자리에서 AI 로 요소 다시 찾기"
---

# Tasks: 실패한 자리에서 AI 로 요소 다시 찾기

**Input**: `specs/029-ai-element-refind/` — plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: 헌법 Gate 3(테스트 경제성)에 따라 **수용 시나리오당 대표 1건, 한 층에서만** 둔다. 목록은 quickstart.md
「대표 테스트 목록」이 정본이다. 각 테스트 docstring 첫 줄에 「잡는 결함」을 한 줄로 적는다. 테스트는 그 동작을
구현하는 작업 바로 앞에 두고, 먼저 실패하는 것을 확인한다.

**검증 실행(Gate 6)**: 작업마다 바꾼 영역만 — `backend/scripts/test-backend.sh <파일>`, `npx vitest run <파일>`.
전량은 Polish 단계에서 한 번.

경로 기준: 백엔드 `backend/src/itb/`, 백엔드 테스트 `backend/tests/`, 프론트 `frontend/src/`, 프론트 테스트 `frontend/tests/`.

## Phase 1: Setup

- [X] T001 026 결함 수정 — `summary_source`(step_edit 경로)가 `mark=STEP_EDIT_MARK` 를 넘기도록 backend/src/itb/api/routes/sessions.py 를 고치고, backend/tests/unit/test_definition_summary.py 에 「step_edit 요약의 대상 줄 표시가 STEP_EDIT_MARK 다」 사례 1건을 더한다. 별도 `fix(step-edit)` 커밋 (research R9)

## Phase 2: Foundational (모든 스토리의 전제)

**Purpose**: 정의 형식의 부가 필드 두 개. US3 의 기록과 US1 의 맥락이 모두 이것을 쓴다.

- [X] T002 [P] 하위 호환 대표 테스트 — backend/tests/unit/test_intent_fields.py: ① 이 기능 이전 형식의 정의(필드 없음)를 읽고 다시 저장하면 바이트가 같다 ② `intent`·`context` 가 있는 정의가 왕복된다 ③ 줄바꿈·201자 `intent` 는 거절 (잡는 결함: 옛 정의가 읽히지 않거나 다시 저장하면 파일이 바뀐다)
- [X] T003 `_StepBase.intent: str | None` (1~200자, 줄바꿈 금지, 공백만이면 None) 를 backend/src/itb/domain/step.py 에 추가. docstring 에 「실행기는 읽지 않는다」 명시
- [X] T004 `TargetLocator.context: str | None` (1~120자, 줄바꿈 금지) 를 backend/src/itb/domain/locator.py 에 추가. `any_candidate_present`·`usable_candidate_count` 에 넣지 않는다
- [X] T005 정의 직렬화가 `None` 인 새 두 필드를 쓰지 않는지 확인하고, 쓴다면 두 필드만 생략하도록 저장 경로(backend/src/itb/storage/ 의 정의 직렬화)를 고친다 (dsl-contract §1 확인 필요 항목). T002 ① 통과
- [X] T006 실행기 격리 구조 검사 — backend/tests/unit/test_mismatch_isolation.py 와 같은 방식으로 backend/tests/unit/test_intent_isolation.py: backend/src/itb/execution/step_executor.py·backend/src/itb/locator/strategy.py 에 `intent`·`context` 이름이 없다 (잡는 결함: 실행기가 부가 정보를 읽어 재실행 결과가 달라진다, SC-007)
- [X] T007 스키마·타입 재생성 — `uv run python -m itb.schema.export` 로 backend/schema/*.schema.json, `npm run gen:types` 로 frontend/src/types/generated/*.d.ts. `--check` 통과

**Checkpoint**: 정의가 두 필드를 담을 수 있고, 실행은 영향받지 않는다.

## Phase 3: User Story 3 — AI 가 녹화한 Step 은 의도를 남긴다 (P1) 🎯 기록이 US1 의 전제

**Goal**: AI 작성의 요소 조작·검증 Step 100% 에 의도, 모든 녹화 대상에 요소 맥락. 편집 화면에서 의도를 보고 고친다.

**Independent Test**: AI 작성으로 녹화 → 정의 YAML 의 요소 Step 마다 `intent`·`target.context` 가 있고, 편집 칸에서 고칠 수 있으며, Playwright 내보내기에 주석만 추가된다.

- [X] T008 [P] [US3] 요소 맥락 기록 — backend/src/itb/recording/injected/recorder.js `describe()` 결과에 `context`(=`containerLabel(el)` › `nearbyLabel(el)`, 120자 자름, 둘 다 없으면 생략)를 더하고, backend/src/itb/locator/collector.py `build_unverified` 가 `TargetLocator.context` 로 옮긴다 (research R6)
- [X] T009 [US3] 의도 필수 대표 테스트 — backend/tests/unit/test_agent_tools.py 에 1건: 요소 도구(`click`)를 `intent` 없이 부르면 `{"error"}` 이고 Step 이 생기지 않으며 실패 계수가 늘지 않는다; `intent` 를 주면 만들어진 Step 에 저장된다 (잡는 결함: 요소 Step 이 의도 없이 저장된다, SC-006)
- [X] T010 [US3] backend/src/itb/authoring/tools.py — `BrowserToolbox` 의 click·fill·select·hover·drag·upload 와 요소 지정 시 press·assert_condition 메서드 첫머리에서 `intent` 검증(agent-tools §1 거절문), Step 생성 시 `intent` 저장. 거절은 실패 계수 밖
- [X] T011 [US3] 같은 파일 `TOOL_SCHEMAS` 와 `build_tools` 래퍼에 `intent` 인자·설명 추가(필수 여부는 agent-tools §1 표). backend/tests/unit/test_tool_surface.py 의 스키마 대조가 통과하도록 맞춘다
- [X] T012 [US3] backend/src/itb/authoring/agent.py `SYSTEM_PROMPT` 에 녹화 중 의도 작성 지침(agent-tools §5 첫 항목)
- [X] T013 [P] [US3] 생성기 주석 대표 테스트 + 구현 — backend/tests/unit/test_generator.py 에 1건(의도 있음/없음의 실행 줄이 같고, 줄바꿈이 주석을 탈출하지 않는다), backend/src/itb/generator/playwright_gen.py `generate_body` 에서 Step 코드 앞에 `// 의도: …` (dsl-contract §3)
- [X] T014 [US3] 의도 편집 API — backend/src/itb/execution/step_edits.py `update_step` 에 `intent`·`clear_intent` 인자, backend/src/itb/api/routes/steps.py `PatchStepRequest.intent` (명시적 null = 지움). 기존 `update_step` 테스트 파일에 사례 1건
- [X] T015 [US3] 프론트 의도 칸 — frontend/src/components/StepEditFields.tsx 에 「의도」 한 줄 입력(200자, 비우면 지움), frontend/src/components/workbench/StepDetail.tsx 에 표시, frontend/src/api/client.ts PATCH 에 `intent`. 정의 편집(EditView) 경로도 같은 컴포넌트를 쓰는지 확인
- [X] T016 [US3] vitest 1건 frontend/tests/StepIntentField.test.tsx — 의도를 지우면 PATCH 에 `intent: null` 이 간다 (잡는 결함: 지운 의도가 저장되지 않는다)

**Checkpoint**: US3 단독 시연 가능.

## Phase 4: User Story 1 — 실패한 자리에서 AI 가 요소를 다시 찾아 제안한다 (P1) 🎯 MVP

**Goal**: 요소 찾기 실패 → 「AI 로 다시 찾기」 → 도착점 → AI 지목 → 비교 → 수락 → 그 Step 부터 이어서 실행.

**Independent Test**: quickstart 「손으로 확인」 2번.

### 백엔드 기반

- [X] T017 [P] [US1] 마지막 통과 화면 — backend/tests/unit/test_artifacts.py(없으면 신설)에 1건(실행 시작 정리 뒤에도 `last-pass/<step_id>.png` 가 남는다), backend/src/itb/execution/artifacts.py 에 `keep_last_pass(run_dir, step_id, src)` 추가, backend/src/itb/execution/runner.py 실행 종료 시 통과 Step 마다 호출 (research R5)
- [X] T018 [P] [US1] 검증 Step 다시 집기 — backend/tests/unit/test_repick.py(기존 파일 확인 후 추가)에 1건(검증 Step 대상 교체 후 조건·기댓값·label·intent 불변, SC-005), backend/src/itb/recording/repick.py 에 `RepickSlot.ASSERTION_TARGET`(값 `assertion.target`) 분기 추가 — `apply_repick` 한 함수가 처리
- [X] T019 [US1] 트랜잭션 범위 — backend/src/itb/authoring/step_edit.py `StepEditTransaction` 에 `scope: EditScope = STEP_EDIT`, `REFIND` 면 `owns(id)` 는 대상만 참. backend/tests/unit/test_step_edit_scope.py 에 REFIND 사례 1건
- [X] T020 [US1] backend/src/itb/authoring/summary.py 에 `REFIND_MARK = "◀ 다시 찾을 Step"` 과 대상 줄 아래 의도·요소 맥락·옛 대상 묘사·실패(스크러버 거친 문장) 추가 (agent-tools §4). backend/tests/unit/test_definition_summary.py 에 민감 값 사례 1건(값이 맥락에 나타나지 않는다, SC-008)
- [X] T021 [US1] backend/src/itb/authoring/refind.py 신설 — `RefindProposal`(data-model §3), 대상 Step 에서 실패 slot 결정, 제안 만들기(`usable_candidate_count() >= 1` 검사), 수락 시 적용(`apply_repick`)·이력 항목 생성. 언어모델을 가져오지 않는다
- [X] T022 [US1] `refind_target` 대표 테스트 — backend/tests/unit/test_agent_tools.py 에 2건: ① 후보 0개면 거절하고 제안 없음 ② refind 모드에서 `click` 이 거절되고 정의가 바뀌지 않는다 (잡는 결함: 다른 Step·Step 생성으로 범위를 벗어난다, FR-014·FR-017)
- [X] T023 [US1] backend/src/itb/authoring/tools.py — `refind_target(element_ref, reason)` 메서드·`TOOL_SCHEMAS`·`build_tools` 래퍼, refind 모드의 도구 집합 제한과 거절문(agent-tools §2·§3, 탭 불일치 거절 포함), 다른 모드의 `refind_target` 거절. backend/tests/unit/test_tool_surface.py 의 도구 분류에 새 도구 반영
- [X] T024 [US1] backend/src/itb/authoring/agent.py `SYSTEM_PROMPT` 다시 찾기 지침(agent-tools §5 둘째 항목)

### 세션·API

- [X] T025 [US1] 시작 거절 대표 테스트 — backend/tests/contract/test_refind_api.py: 마지막 결과의 실패 코드가 `STEP_FAILED` 인 Step 으로 `mode=refind` 를 요청하면 `DEFINITION_INVALID` (잡는 결함: 요소 찾기 실패가 아닌 Step 으로 세션이 열린다, FR-011)
- [X] T026 [US1] backend/src/itb/api/routes/sessions.py — `mode="refind"`·`refind_step_id` 수용, 서버측 검증(api-contract §1 표), 026 도착점 경로 재사용, `StepEditTransaction(scope=REFIND)`, 첫 턴 지시문, `summary_source` 에 `REFIND_MARK`. 지연 임포트(026 과 같은 방식)
- [X] T027 [US1] 같은 파일 — `POST /{id}/refind/accept`(적용 → 저장 → 트랜잭션 확정 → 이력, `history_saved`), 제안 있는 동안 다른 편집 요청 거절(FR-022), `refind_changed` 이벤트, `GET /{id}/refind/screenshot`
- [X] T028 [US1] backend/src/itb/api/routes/tests.py — `GET /{test_id}/last-pass/{step_id}.png`(step_id 패턴 검사, 없으면 404)
- [X] T029 [US1] 원칙 II 시간선 — backend/tests/test_principle_ii_timeline.py 에 refind 사례 1건(도착점 실행 동안 에이전트 태스크가 없다)
- [X] T030 [US1] 수락 → 이어서 실행 대표 테스트 — backend/tests/us_refind/test_accept.py (browser): sample-app 버튼 구조 변경으로 실패 → refind 세션(에이전트는 backend/tests/us_step_edit 의 에이전트 대역 방식을 먼저 확인해 그대로 따라 `refind_target` 호출) → 수락 → 그 Step 부터 실행 통과, 정의의 대상만 바뀜 (잡는 결함: 수락한 대상으로 재실행이 통과하지 않는다)

### 화면

- [X] T031 [US1] frontend/src/lib/actions.ts·frontend/src/lib/capabilities.ts — `ai.refind`·`ai.refindAccept`·`ai.refindReject` 등록, 모든 국면 셀과 잠김 사유(ui-contract §1)
- [X] T032 [US1] frontend/src/api/client.ts·frontend/src/api/ws.ts — 세션 생성 `mode:"refind"`·`refind_origin`, accept/reject, `refind_changed`
- [X] T033 [US1] frontend/src/pages/SessionScreen.tsx — 실패 안내에 입구(기존 선택지 옆, 실패 코드로 잠김), 다시 찾기 상태 소유, frontend/src/components/workbench/Workbench.tsx props 통과
- [X] T034 [US1] frontend/src/components/workbench/RefindBar.tsx 신설(StepEditBar 와 같은 자리·모양) + 제안 비교 패널(옛/새 묘사·후보·화면, 수락·거절). 의도 없는 Step 의 안내 문구(ui-contract §3) 포함. 클래스는 frontend/src/theme/workspace.css 정본에 선언
- [X] T035 [US1] frontend/src/pages/ResultView.tsx 실패 Step 조언 자리에 입구(검증 Step 포함, FR-010)
- [X] T036 [US1] vitest 1건 frontend/tests/RefindFlow.test.tsx — ① 요소 찾기 실패면 입구가 기존 선택지 옆에 열리고, 다른 실패면 잠김 사유가 보인다 ② `refind_changed` 제안 이벤트가 패널의 수락 버튼까지 닿는다 (잡는 결함: 기존 선택지 변경·배선 누락, SC-009)

**Checkpoint**: MVP — 다시 찾기·수락이 끝까지 동작.

## Phase 5: User Story 2 — 거절하면 원래대로 둔다 (P1)

**Goal**: 거절 후 정의가 시작 전과 완전히 같고 세션은 도착점에서 멈춰 있다.

**Independent Test**: quickstart 「손으로 확인」 3번.

- [X] T037 [US2] 거절 원상 대표 테스트 — backend/tests/us_refind/test_reject.py (browser): 제안 후 거절 → 정의 파일 바이트 동일, 세션 PAUSED 도착점 (잡는 결함: 거절 후 정의가 달라진다, SC-003)
- [X] T038 [US2] backend/src/itb/api/routes/sessions.py — `POST /{id}/refind/reject`(제안 폐기 → 트랜잭션 버리기 → 도착점 유지, 제안 없어도 허용), 이벤트
- [X] T039 [US2] AI 가 `report_blocked` 로 끝난 경우 화면 — frontend/src/components/workbench/RefindBar.tsx 에 사유와 「구간 다시 녹화」(016) 안내

- [X] T039a [US2] 세션 종료·AI 오류(호출 상한·키 없음·모델 오류)로 다시 찾기가 끝나면 거절과 같은 경로(제안 폐기 → 트랜잭션 버리기)로 처리하고 기존 오류 분류로 알린다 — backend/src/itb/api/routes/sessions.py. T037 파일에 세션 종료 사례 1건 추가 (FR-027)

## Phase 6: User Story 4 — 같은 Step 이 자꾸 다시 찾기 대상이 되는지 안다 (P3)

**Goal**: 수락마다 이력 1건, 편집 화면에서 Step 별 횟수·최근 기록.

**Independent Test**: 수락 2회 후 편집 화면에 「다시 찾기 2회」와 기록 2건.

- [X] T040 [P] [US4] 이력 대표 테스트 — backend/tests/unit/test_refind_history.py: 손상 파일이 있어도 덧붙이기가 성공하고(`.bak` 이동) 50건을 넘지 않는다 (잡는 결함: 손상 이력이 수락을 막거나 무한히 커진다)
- [X] T041 [US4] backend/src/itb/storage/refind_history.py 신설 — `append(run_dir, entry)`·`read(run_dir)`(data-model §5). `itb.authoring` 을 가져오지 않는다. T027 의 수락이 호출
- [X] T042 [US4] backend/src/itb/api/routes/tests.py `GET /{test_id}/refind-history` (최신순, 없거나 손상이면 빈 목록)
- [X] T043 [US4] frontend/src/api/client.ts 조회 + frontend/src/components/workbench/StepDetail.tsx 에 「다시 찾기 N회」와 최근 5건(기록 없으면 숨김)
- [X] T044 [US4] 식별자 변경·휴지통이 `.runs/<ID>/` 아래 새 파일을 함께 옮기는지 확인 — 기존 backend/tests 의 이동 검사에 `refind-history.json`·`last-pass/` 를 대상 파일로 추가(새 테스트 파일 만들지 않음, FR-026)

## Phase 7: Polish & Cross-Cutting

- [X] T045 [P] README 변경 사항 — 의도·다시 찾기 소개, 상위 호환 한계(옛 ITB 가 새 필드가 있는 정의를 거절) (Gate 5)
- [X] T045a SC-002 수동 측정 — fixtures/sample-app 에서 문구는 그대로 두고 구조만 바꾼 표본 10건을 만들어 실제 AI 키로 다시 찾기를 돌리고, 첫 제안 정확도를 specs/029-ai-element-refind/quickstart.md 「측정 기록」 절에 남긴다(키가 없으면 미측정으로 기록)
- [X] T046 [P] docs/DEVELOPMENT.md 도구 표면 목록에 `refind_target`·`intent` 반영
- [X] T047 `uv run lint-imports`(execution-no-llm 포함 계약 유지), `uv run ruff check`·`ruff format --check`(바꾼 파일), `npx tsc --noEmit`, `uv run python -m itb.schema.export --check`
- [X] T048 전량 실행 — `backend/scripts/test-backend.sh`, `cd frontend && npx vitest run`. 기존 실패(AS-009/025/037/046, ScreenSweep 2건, ruff E501 2건) 외 새 실패 없음을 확인하고 결과를 커밋 메시지에 기록 (Gate 4·6)

## Dependencies & Execution Order

- Phase 1 → 독립. 먼저 끝내고 커밋 분리.
- Phase 2 (T002~T007) → 모든 스토리를 막는다.
- US3 (Phase 3) → US1 의 맥락 품질을 위해 먼저. 단, US1 은 의도가 없는 옛 정의도 다뤄야 하므로 기능적으로는 Phase 2 만 있으면 시작할 수 있다.
- US1 (Phase 4): T017·T018 [P] → T019 → T020 → T021 → T022·T023 → T024 → T025~T029 → T030; 화면 T031 → T032 → T033 → T034 → T035 → T036.
- US2 (Phase 5) → US1 의 세션·트랜잭션 필요.
- US4 (Phase 6) → T041 은 독립 작성 가능, 수락 연결은 T027 뒤.
- Polish → 마지막.

## Parallel Examples

- Phase 2: T002 와 T006 은 서로 다른 새 파일.
- US3: T008(recorder·collector) · T013(generator) 은 T010 과 파일이 겹치지 않는다.
- US1: T017(artifacts·runner) · T018(repick) 동시. 백엔드 API(T026~T028)와 프론트 T031·T032 는 계약(contracts/api-contract.md)만 맞추면 동시 진행 가능.
- US4: T040·T041 은 US1 진행 중에도 가능.

## Implementation Strategy

1. **MVP** = Phase 1 + 2 + US1 + US2. 실패 지점 다시 찾기·수락·거절이 동작. 의도가 없는 옛 테스트도 표시 이름·옛 대상으로 다시 찾는다.
2. **+ US3** — 새로 녹화하는 테스트의 다시 찾기 정확도 향상(SC-002 측정 전제).
3. **+ US4** — 운영 단서.
4. 각 단계 끝에 Gate 6 범위 실행, Polish 에서 전량 1회.

## Phase 8: Convergence

- [X] T049 frontend/src/lib/wording.ts 의 잠김 사유 `DISABLED_REASON.C20` 에 대안(직접 편집, 구간 다시 녹화)을 함께 말하도록 문구를 보강하고, frontend/tests/RefindFlow.test.tsx 의 「다른 실패면 잠김 사유가 보인다」 단언이 대안 안내까지 보게 한다 per FR-011 (partial)

## Phase 9: Convergence

- [X] T050 backend/src/itb/api/routes/sessions.py 의 `stop` 이 열린 다시 찾기를 거절과 같은 경로(`_end_refind` → `refind_changed`)로 끝내게 하고, backend/tests/us_refind/test_reject.py 에 1건(다시 찾기 중 세션 종료 → 세션 보기의 `refind` 가 비고 정의가 시작 전과 같으며 저장이 잠기지 않는다; 잡는 결함: 종료 후 잠김·종료 뒤 수락) per FR-027 / T039a (partial)
