# Data Model: 029 실패한 자리에서 AI 로 요소 다시 찾기

## 1. Step 부가 필드 `intent` (정의 파일)

`domain/step.py` `_StepBase` 에 추가. 모든 Step 종류가 갖는다.

| 필드 | 타입 | 기본값 | 검증 | 의미 |
|---|---|---|---|---|
| `intent` | `str \| None` | `None` | 1~200자, 줄바꿈 없음(앞뒤 공백 제거 후 빈 문자열이면 `None`) | 그 조작이 하려는 일. 사람이 읽는 말 |

- **실행기는 읽지 않는다** (FR-002, SC-007). `execution/step_executor.py` 에 이름이 나타나지 않음을 고정한다.
- 사람이 녹화한 Step 은 비어 있을 수 있다 (FR-003). 편집 화면에서 쓰고·고치고·지울 수 있다 (FR-004).
- AI 가 쓴 의도인지 사람이 고친 의도인지는 저장하지 않는다 — Step 의 `author` 로 충분하다 (원칙 I).
- `DSL_VERSION` 유지 (research R4).

## 2. 대상 부가 필드 `context` (정의 파일)

`domain/locator.py` `TargetLocator` 에 추가.

| 필드 | 타입 | 기본값 | 검증 | 의미 |
|---|---|---|---|---|
| `context` | `str \| None` | `None` | 1~120자, 줄바꿈 없음 | 「영역 이름 › 가까운 글자」. 녹화 때 제품이 정적 문구에서 만든다 |

- 후보가 아니다 — `any_candidate_present()`·`usable_candidate_count()`·우선순위 해석에 들어가지 않는다.
- 사람 녹화·AI 녹화·다시 집기 모두 `build_unverified` 를 지나므로 같은 방식으로 채워진다 (research R6).
- 검증 Step 의 대상(`assertion.target`)과 끌어다 놓기의 놓는 위치(`drop_target`)도 같은 모델이라 함께 갖는다.

## 3. 다시 찾기 세션 (메모리, 저장 안 함)

세션 생성 요청 `mode="refind"`. 기존 세션 상태에 다음을 둔다.

| 항목 | 의미 |
|---|---|
| `refind_step_id` | 대상 Step id. 시작 때 존재·실패 코드를 서버가 확인 (research R7) |
| `transaction` | `StepEditTransaction(scope=REFIND)` — 원본 보관, `owns(id)` 는 `id == refind_step_id` 만 참 |
| `proposal` | `RefindProposal \| None` — AI 가 `refind_target` 을 성공시키면 생김 |

### 상태 흐름

```
(세션 생성 mode=refind)
  → 도착점 실행 [러너만, 언어모델 없음]
  → PAUSED (그 Step 직전) → 에이전트 생성 [BEGIN_AI]
  → AI 관찰 → refind_target 성공 → 제안 있음 (정의 미변경, 편집·저장 잠김 FR-022)
       ├ 수락 → 대상 교체 커밋 → 이력 1건 → 그 Step 부터 이어서 실행 가능 (FR-020)
       └ 거절 → 원본 복원(정의는 시작 전과 동일, SC-003) → PAUSED 도착점 (FR-021)
  → AI 가 못 찾음(report_blocked) → 제안 없음, 사유 표시, 세션 유지
```

`refind_target` 을 여러 번 부르면 마지막 제안이 앞 제안을 대체한다(정의는 수락 전까지 바뀌지 않으므로 대체에
되돌릴 것이 없다).

### `RefindProposal`

| 필드 | 의미 |
|---|---|
| `step_id` | 대상 Step |
| `slot` | `target` · `drop_target` · `assertion.target` 중 하나. 대상 Step 의 실패한 자리 |
| `old_target` / `new_target` | `TargetLocator`. 새 것은 `usable_candidate_count() >= 1` (FR-017) |
| `new_frame_url` | 주 대상일 때 함께 옮길 문서 주소 (`apply_repick` 규칙) |
| `old_description` / `new_description` | 사람이 읽는 묘사 (기존 묘사 함수) |
| `old_screenshot` | 마지막 통과 화면 경로 또는 없음 |
| `new_screenshot` | 지목 시점 화면 |

### 적용 규칙 (수락)

- 동작 Step: `apply_repick(step, slot, new_target, new_frame_url)` — 사람의 다시 집기와 같은 함수.
- 검증 Step: `step.model_copy(update={"assertion": assertion.model_copy(update={"target": new_target})})`.
  `assertion` 의 다른 필드(조건·기댓값)는 그대로다 (SC-005). 이 분기도 `recording/repick.py` 에 두어 사람의
  다시 집기와 공유한다.
- `label`·`intent`·값·`author` 는 바꾸지 않는다 (FR-014, FR-023).

## 4. 마지막 통과 화면 (파일)

`.runs/<ID>/last-pass/<step_id>.png`

- 실행이 끝날 때 결과가 통과인 Step 마다 그 실행의 Step 화면을 복사(덮어쓰기).
- 실행 시작 때 지우지 않는다. Step 이 정의에서 사라져도 파일은 남는다 — 정리는 테스트 삭제·휴지통을 따른다.
- 화면이 없던 Step(화면을 찍지 않는 종류, 찍기 실패)은 파일이 없고, 비교 화면은 「옛 화면 없음」으로 보인다.

## 5. 다시 찾기 이력 (파일)

`.runs/<ID>/refind-history.json`

```json
{
  "version": 1,
  "entries": [
    {
      "at": "2026-12-21T10:00:00+09:00",
      "step_id": "s_ab12",
      "slot": "target",
      "origin": "run",
      "old_description": "버튼 「지우기」 (검색 조건)",
      "new_description": "버튼 「초기화」 (검색 조건)"
    }
  ]
}
```

- `origin`: 시작 위치 — `run`(실행 화면 실패 안내) · `result`(결과 화면). 세션 생성 요청의 `refind_origin` 에서 온다.
- 수락할 때만 덧붙인다 (FR-024). 최근 50건 유지, 오래된 것부터 버린다.
- 묘사 문자열만 저장한다. 값·스크린샷·대화는 저장하지 않는다 (FR-028).
- 테스트 식별자는 파일 위치가 대신한다. 식별자 변경·삭제·휴지통을 `.runs/<ID>` 와 함께 따라간다 (FR-026).
- 읽기 실패(손상)는 「이력 없음」으로 보이고 덮어쓰지 않는다 — 다음 수락 때 손상 파일을 `.bak` 으로 옮기고 새로 쓴다.
- Step 별 횟수(FR-025)는 `entries` 를 `step_id` 로 센 값이다.
