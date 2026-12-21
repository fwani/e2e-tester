# Implementation Plan: 실패한 자리에서 AI 로 요소 다시 찾기

**Branch**: `029-ai-element-refind` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/029-ai-element-refind/spec.md`

## Summary

화면 코드가 바뀌어 저장된 테스트의 재실행이 **요소를 찾지 못해** 실패하면, 사람이 그 자리에서
「AI 로 다시 찾기」를 누른다. 제품이 그 Step 직전까지 언어모델 없이 실행해 도착점을 만들고, AI 가
녹화 때 남긴 **의도**와 **요소 맥락**을 근거로 지금 화면에서 같은 요소를 지목한다. 결과는 제안으로만
보이고 사람이 수락해야 정의에 들어간다.

기술적으로 이 기능은 **026 의 좁은 형제**다. 도착점 실행, 원본 보관 트랜잭션, 확정·버리기, 대화 통로가
이미 있다. 새로 만드는 것은 셋이다.

1. **기록** — AI 조작 도구의 `intent` 필수 인자, Step 부가 필드 `intent`, 대상의 `context`(research R4·R6·R8).
2. **제안** — 세션 모드 `refind`, 대상 하나만 바꾸는 권한(R2), 사람 다시 집기와 같은 함수를 지나는
   `refind_target` 도구(R3), 마지막 통과 화면 보관(R5).
3. **이력** — `.runs/<ID>/refind-history.json`(R10).

재실행 경로는 바뀌지 않는다. 실패는 지금처럼 종료 상태로 끝나고(R1), 다시 찾기는 **작성 경로**에서만 돈다.

## Technical Context

**Language/Version**: Python 3.12 (backend) · TypeScript 5 / React 19 (frontend)

**Primary Dependencies**: FastAPI · Playwright for Python · `claude_agent_sdk`(선택 의존성) · Vite · Vitest ·
Tailwind · shadcn

**Storage**: 프로젝트 저장소의 YAML 정의(부가 필드 2개 추가) · `.runs/<ID>/last-pass/<step_id>.png` ·
`.runs/<ID>/refind-history.json`

**Testing**: pytest(`-m "not browser and not timing"` 빠른 계층, `browser` 계층) · vitest · import-linter

**Target Platform**: 로컬 단독 도구(macOS·Linux 개발자 PC)

**Project Type**: web application (backend + frontend)

**Performance Goals**: 별도 목표 없음. 비용은 도착점까지의 재실행 시간(026 과 같음)과 AI 호출이다.
통과 Step 마다 화면 파일 복사 1회가 추가된다.

**Constraints**:
- 재실행 경로에서 언어모델·다시 찾기 기능 도달 불가 (원칙 II, `execution-no-llm` 계약)
- 자동 적용 금지 — 제안 + 사람 수락 (원칙 IV, PRD §15)
- 검증 Step 의 기댓값·동작 Step 의 값·표시 이름은 바꾸지 않음 (FR-014)
- `DSL_VERSION` 유지, 부가 필드는 선택값 (R4)

**Scale/Scope**: 백엔드 신설 모듈 2(`authoring/refind.py`, `storage/refind_history.py`) · 세션 모드 1 ·
도구 1 · API 2(이력 조회, 시작은 기존 세션 생성) · 부가 필드 2 · 프론트 조작 3(다시 찾기, 수락, 거절) + 의도 편집 칸

## Constitution Check

*GATE: Phase 0 전에 통과해야 한다. Phase 1 설계 후 재확인.*

| 원칙 | 판정 | 근거 |
|---|---|---|
| **I. Unified Step Model** (NON-NEGOTIABLE) | 통과 | 수락된 대상 교체는 사람의 다시 집기와 **같은 순수 함수**를 지난다(R3, FR-023). `intent`·`context` 는 사람 Step·AI Step 공통 부가 필드이고, 작성 주체를 형식에 새로 남기지 않는다. |
| **II. Deterministic Replay** (NON-NEGOTIABLE) | 통과 | 실패 처리·재개 가드·상태 기계를 바꾸지 않는다(R1). 도착점 실행은 러너만 돌고 그 뒤에 에이전트가 생긴다 — `test_principle_ii_timeline.py` 에 refind 사례 추가. 새 모듈 `itb.authoring.refind` 는 계약 forbidden 안이라 실행 계층에서 가져올 수 없다(R11). 실행기는 `intent`·`context` 를 읽지 않는다 — 이름 격리 검사(R4). |
| **III. Stateful Interactive Runner** | 통과 | 거절은 세션을 끝내지 않고 도착점(멈춤)으로 돌린다(FR-021). AI 가 막혀도 브라우저를 닫지 않는다. |
| **IV. Locator Resilience** | 통과 | AI 는 `element_ref` 로 요소를 지목할 뿐이고, 후보는 살아 있는 페이지에서 녹화와 같은 경로로 수집·검증된다(FR-016). 자동 적용 없음 — 수락 전에는 정의가 바뀌지 않는다. |
| **V. Asset Portability** | 통과 (주의) | 내보낸 Playwright 코드는 의도를 `//` 주석으로만 싣는다(FR-007). 공유 묶음은 새 필드를 그대로 싣고, **옛 ITB 는 새 필드가 있는 정의를 거절한다**(R4 상위 호환 한계) — README 변경 사항에 적는다. |

**Quality Gates**:

| Gate | 계획 |
|---|---|
| 1 Lint/format | ruff · eslint · tsc. 기존 E501 2건은 손대지 않음 |
| 2 Types | 스키마 내보내기 `itb.schema.export --check`, `npm run gen:types` 결과 커밋 |
| 3 Tests (경제성) | 수용 시나리오당 대표 1건, 한 층에서만. 각 테스트 docstring 에 잡는 결함 한 줄. 원칙 II 는 import 계약 + 타임라인 검사 1건으로 증명 — 별도 테스트를 늘리지 않는다 |
| 4 No hidden failures | 기존 실패(AS-009/025/037/046, ScreenSweep 2건)는 범위 밖, 결과 보고에 그대로 적는다 |
| 5 Docs | README 변경 사항, `docs/DEVELOPMENT.md` 의 도구 표면 목록 |
| 6 Proportional runs | 개발 중 `scripts/test-backend.sh <바꾼 영역>` + 관련 vitest 파일. 전량은 병합 전 |

**보안 제약**:
- 민감 값: `intent`·`context` 는 녹화 때 제품이 정적 문구에서 만든다(입력 값 미사용, R6). 다시 찾기 맥락은
  `Scrubber` 를 지난 `error_message` 와 기존 `_value_note` 한 자리만 쓴다(R9). 이력에는 묘사 문자열만 저장.
- 경계 검증: 세션 생성의 `refind_step_id` 는 존재·실패 코드(R7)를 서버에서 다시 확인한다. 화면 잠금만 믿지 않는다.
- 이력 파일 크기: 최근 50건만 유지(R10).

**결론**: **위반 없음.** Complexity Tracking 은 비운다.

## Project Structure

### Documentation (this feature)

```text
specs/029-ai-element-refind/
├── plan.md              # 이 파일
├── spec.md              # 요구사항 29 · 성공 기준 9
├── research.md          # R1~R11
├── data-model.md        # Step 부가 필드 · TargetLocator.context · 세션 모드 · 이력 · 마지막 통과 화면
├── quickstart.md        # 손으로 확인하는 법 + 검증 명령
├── contracts/
│   ├── api-contract.md  # 세션 시작(mode=refind) · 확정/버리기 재사용 · 이력 조회 · 이벤트
│   ├── agent-tools.md   # intent 필수 인자 · refind_target · refind 모드 도구 집합 · 거절문
│   ├── dsl-contract.md  # intent · context 필드, 생성기 주석
│   └── ui-contract.md   # 두 입구 · 제안 비교 · 잠금 · 의도 편집 · 이력 보기
└── checklists/requirements.md
```

### Source Code (repository root)

```text
backend/
├── src/itb/
│   ├── domain/step.py              # [수정] _StepBase.intent
│   ├── domain/locator.py           # [수정] TargetLocator.context
│   ├── recording/injected/recorder.js # [수정] describe() 에 context
│   ├── recording/repick.py         # [재사용] apply_repick — refind_target 이 지난다
│   ├── locator/collector.py        # [수정] build_unverified 가 context 를 옮김
│   ├── authoring/
│   │   ├── refind.py               # [신설] 맥락 구성·제안 검증 (트랜잭션은 step_edit 재사용)
│   │   ├── step_edit.py            # [수정] scope=STEP_EDIT|REFIND
│   │   ├── tools.py                # [수정] intent 필수·refind_target·모드별 도구 집합
│   │   ├── agent.py                # [수정] SYSTEM_PROMPT 의 의도·다시 찾기 지침
│   │   └── summary.py              # [수정] REFIND_MARK
│   ├── execution/
│   │   ├── artifacts.py            # [수정] 마지막 통과 화면 보관
│   │   └── runner.py               # [수정] 실행 끝에 통과 Step 화면 보관 호출
│   ├── storage/refind_history.py   # [신설] 이력 읽기·덧붙이기
│   ├── generator/playwright_gen.py # [수정] generate_body 가 intent 를 // 주석으로
│   └── api/routes/sessions.py      # [수정] mode="refind" · summary mark 수정(026 결함) · 이력 조회
├── schema/*.schema.json            # [재생성]
└── tests/                          # 대표 테스트만 (quickstart 의 검증 목록)

frontend/src/
├── types/generated/*.d.ts          # [재생성]
├── lib/actions.ts · capabilities.ts# [수정] ai.refind · ai.refindAccept · ai.refindReject
├── pages/SessionScreen.tsx         # [수정] 실패 안내의 입구 · 제안 상태
├── components/result/ResultView.tsx# [수정] 결과 화면 입구
├── components/(refind 비교 패널)    # [신설]
├── components/(Step 편집 의도 칸·이력) # [수정]
└── api/client.ts · ws.ts           # [수정]
```

**Structure Decision**: 기존 웹 앱 구조를 그대로 쓴다. 새 디렉터리는 없다.

## 단계 (tasks 로 넘길 묶음)

1. **기록 (US3)** — 부가 필드·스키마·생성기 주석 → recorder 맥락 → 도구 `intent` 필수 → 편집 화면 의도 칸.
   다른 단계의 전제다.
2. **마지막 통과 화면** — 실행기 보관. US1 의 비교 화면 전제.
3. **다시 찾기 (US1·US2)** — 트랜잭션 scope → `refind_target`·모드 도구 집합 → 세션 모드 `refind` →
   두 입구·제안 비교·수락/거절 화면. 026 mark 결함 수정은 별도 커밋.
4. **이력 (US4)** — 저장·조회·화면.

## Complexity Tracking

없음.
