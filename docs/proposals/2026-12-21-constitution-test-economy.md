# 헌법 개정안: 테스트 경제성 (Quality Gates 3·4)

- 작성일: 2026-12-21
- 상태: **개정안 (승인 전)** — Governance 개정 절차 1단계
- 대상: `.specify/memory/constitution.md` Development Workflow & Quality Gates의 3(Tests), 4(No disabled tests)
- 버전: 1.1.0 → **1.2.0 (MINOR)**
  - 원칙 I~V는 바꾸지 않는다.
  - 게이트의 문구를 다시 정의하고 규칙을 추가한다.
  - NON-NEGOTIABLE 원칙(I, II)은 대상이 아니다.

## 1. 동기

### 1.1 이 저장소의 실측 (2026-12-21)

| 항목 | 값 |
|---|---|
| 백엔드 테스트 | 3,651건, 병렬 실행 약 8분 (프로세스 누적 3,181초) |
| 프론트엔드 테스트 | 151개 파일, 373건, 약 80초 |
| 층별 분포 (백엔드) | unit은 개수의 57%를 차지하지만 시간은 5%다. integration·abnormal·contract·사용자 스토리 계층이 시간의 95%다 |
| 시간 집중 | 상위 10개 파일이 백엔드 누적 시간의 약 40%를 차지한다 |
| 구현 텍스트를 검사하는 테스트 | 백엔드 14개 파일(`inspect.getsource`), 프론트엔드 27개 파일(소스 파일을 텍스트로 읽음) |

작은 기능 하나를 고쳐도 커밋 전에 전량을 도는 관행(`docs/DEVELOPMENT.md` 「커밋 전 — 전량」) 때문에 매번 10분 가까이 든다. 변경과 무관한 계층까지 돌리므로, 그 시간 대부분이 이번 변경에 대해 아무 정보도 주지 않는다.

### 1.2 외부 근거 (원문 확인)

**Pasternak et al., "Can Coding Agents Write and Transpile Unit Tests?", arXiv 2611.21797 (2026-11)**

- 실험 설계: 오픈소스 240개 프로젝트의 사람 작성 테스트를 지우고 에이전트 3종에게 다시 쓰게 했다.
- 커버리지와 변이 점수는 에이전트가 사람보다 높았다. Table 3 기준 변이 점수는 Claude 0.818, 사람 0.625다.
- **테스트 1건당 효율은 크게 낮았다.**
  - 테스트 1건이 덮는 코드: 사람 8.5줄, Claude Code 2.2줄 (§5.1)
  - 테스트 1건이 잡는 변이: 사람 8.40, Claude 0.33 (Table 3)
- 원문 인용: "Claude Code in particular reaches its coverage primarily through volume, typically writing roughly over seven times as many tests as the human baseline. This volume carries some waste." (§5.1)
- 결론: "Much of the agents' advantage emanates from writing more tests as opposed to making them stronger individually." (§7)
- 유의점 1: 테스트 수 배율은 논문 안에서도 맞지 않는다. 본문은 약 7배, Figure 3 설명은 약 5배라고 쓴다. Table 3의 평균 건수는 Claude 299, 사람 263이다.
- 유의점 2: 함수 본문을 빈 stub으로 바꿔도 통과하는 테스트 비율(vacuous)은 Claude 13.5%, 사람 10.7%다. 차이의 신뢰구간이 0을 포함한다. 즉 "AI 테스트가 특히 공허하다"까지는 말하지 못한다. 확실한 것은 **양이 많고 1건당 가치가 낮다**는 점이다.

**Liu, "WeaveLayer: A General-Purpose Inference Framework Designed to Be Built by Coding Agents", arXiv 2612.03253 (2026-12), §4.8 "Testing as the new bottleneck"**

- **Fewer runs**: "A change pays only for the checks its risk calls for. A test selector runs only the test files the change can affect"
  - 좁은 변경은 약 1분, 널리 import되는 코드를 바꾸면 전체 스위트를 돈다. 전체는 약 9,150건에 20분이다.
- **병합 후 실패 일부 허용**: 리베이스 뒤에 이미 통과한 테스트를 다시 돌리지 않는 것처럼, 병합된 변경이 테스트를 깰 작은 가능성을 받아들인다. 원인은 에이전트가 분석이나 bisect로 빠르게 찾아 되돌리거나 고친다.
- **Fewer tests**: "a test checks what a module does, not its internals; one composite test covers several features; and a test that a broader one already covers is removed."
- 한계: 엔지니어 1명이 진행한 단일 프로젝트의 관찰 기록이다. 통제된 비교가 아니다.

### 1.3 현행 게이트가 맞지 않는 지점

| 현행 | 문제 |
|---|---|
| Gate 3 「자동 테스트가 변경에 동반된다」 | 양의 기준만 있고 상한이나 가치 기준이 없다. 에이전트가 작성하면 위 연구처럼 양으로 커버리지를 채운다 |
| Gate 4 「쓸모가 없어진(genuinely obsolete) 테스트만 사유를 기록해 제거한다」 | 「중복」, 「구현 결합」, 「공허함」은 obsolete에 들지 않는다고 읽혀서, 한번 들어온 테스트는 빠지지 않는다 |
| (헌법 밖) 커밋 전 전량 실행 | 변경 범위와 무관하게 모든 계층을 돈다 |

**유지할 것**: Gate 4의 첫 문장 「빌드를 통과시키려고 테스트를 지우거나, 건너뛰거나, 약하게 만들지 않는다」는 그대로 둔다. 두 논문 모두 이것에 반대하지 않는다. 실패를 숨기는 행위와 가치 없는 테스트를 줄이는 행위는 다른 것이다.

## 2. 개정 문구 (안)

**Gate 3 — Tests** (교체)

> Automated tests accompany the change, sized to the behavior it adds — not to the code it touches.
> Recorder, Runner state machine, and Generator each require unit-level tests, plus at least one
> end-to-end scenario per user-facing flow.
>
> **Test economy.** A test earns its place by the defect it would catch:
> - It verifies observable behavior (API, DSL, screen, stored asset), not internal structure. A test
>   that inspects source text is allowed only to enforce a principle (e.g. no LLM on the replay path,
>   no `execute_javascript` tool), and states which.
> - One acceptance scenario gets one representative test; add cases only for distinct boundaries.
> - A rule is verified at one layer — the outermost one where it is observable — unless two copies
>   of the rule exist (e.g. server and screen), in which case each copy is verified.
> - Each new test can name the defect it catches. If removing the implementation would leave it
>   passing, it is not added.

**Gate 4 — No hidden failures** (교체)

> A test MUST NOT be deleted, skipped, or weakened to make a failing build pass.
> A test MAY be removed or merged when it is redundant (a broader test covers the same behavior),
> coupled to implementation rather than behavior, or vacuous. The commit records which of the three
> applies. Removal MUST NOT reduce the minimums in Gate 3.

**Gate 6 — Proportional test runs** (신설)

> During development, run the tests the change can affect. The full suite runs before merge to
> `main` (CI). Timing-sensitive and capacity tests run in their own job and need not run locally on
> every change. A post-merge failure is fixed or reverted first, before new work proceeds.

## 3. 영향 (Migration impact)

| 대상 | 영향 |
|---|---|
| 제품 코드 | 없음 |
| 저장된 테스트 자산 (`tests/*.yaml`) | 없음 |
| 기존 테스트 코드 | 즉시 바뀌는 것은 없다. 아래 정리 작업을 할 수 있는 근거가 생긴다 |
| `docs/DEVELOPMENT.md` | 「커밋 전 — 전량」을 「개발 중 — 영향 범위, 병합 전 — 전량(CI)」으로 바꾼다 |
| CI | 지금도 계층별 잡이 따로 돈다. 변경 없음 |
| `.claude/skills/speckit-implement` 등 | 테스트 경제성 규칙을 에이전트 작성 규칙으로 넣는다 |

## 4. 후속 작업 (승인 후)

1. **선택 실행 수단**: 변경 파일에서 영향받는 테스트를 고르는 방법을 정한다.
   - 후보: 디렉터리·모듈 매핑 스크립트, `pytest-testmon`, `vitest --changed`. 비교는 plan에서 한다.
2. **기존 테스트 정리**: 아래 유형별로 후보를 뽑고 판정표(유지 / 통합 / 제거 / 계층 이동, 사유)를 만든 뒤 정리한다.
   - 구현 텍스트를 검사하는 테스트 41개 파일 → 원칙 가드인지 판정한다
   - 끝난 이관을 확인하는 테스트 (015·017 계열)
   - 층간 중복 → 테스트별 커버리지 포함 관계로 후보를 뽑는다
   - stub으로 바꿔도 통과하는 테스트 → 표본에만 변이 검사를 돌린다
3. **느린 가드의 속도 개선**: 지우지 않을 가드는 빠르게 만든다. 예: `ClassConflict`(35초)의 CSS 빌드를 한 번만 하기.

## 5. 확인 필요

- [ ] 개정 승인자 (Governance 2단계)
- [ ] 병합 후 실패 허용 범위. 이 도구는 1인 로컬 도구이고 CI가 있으므로, Gate 6은 「병합 전 CI 전량」으로 두고 병합 후 실패 허용은 넣지 않았다. 더 완화할지 결정이 필요하다
- [ ] 오류 메시지가 가리키는 `scripts/test-backend.sh`가 저장소에 없다. `tests/conftest.py`의 timing 안내 문구를 고쳐야 한다
