# API 계약 — 029

026 `contracts/api-contract.md` 와 같은 모양이다. 다른 자리만 적는다.

## §1 세션 시작 — `POST /api/sessions`

```jsonc
{
  "test_id": "t-0001",
  "mode": "refind",            // 새 모드
  "refind_step_id": "step-03", // 다시 찾을 Step 하나
  "refind_origin": "run"       // run | result — 이력의 시작 위치 (FR-024)
}
```

### 거절 조건

| 조건 | 코드 | 문장 |
|---|---|---|
| `refind_step_id` 가 없다 | `DEFINITION_INVALID` | 다시 찾을 Step 을 지정하세요. |
| 그 id 가 정의에 없다 | `DEFINITION_INVALID` | `step-03` 을 찾을 수 없습니다. |
| 대상이 없는 종류(`navigate`·`close_tab`, 요소 없는 검증) | `DEFINITION_INVALID` | 이 Step 은 화면 요소를 쓰지 않아 다시 찾을 대상이 없습니다. |
| 마지막 결과에서 그 Step 의 실패 코드가 `ELEMENT_NOT_READY`·`ELEMENT_AMBIGUOUS` 가 아니다 | `DEFINITION_INVALID` | 이 Step 은 요소를 찾지 못해 실패한 것이 아닙니다. 직접 편집하거나 다시 녹화하세요. |
| 다른 세션이 그 테스트를 잡고 있다 | 기존 규칙 | 기존 문장 |

실패 코드 확인은 **서버가 한다**. 화면의 잠금만 믿지 않는다 (research R7).

### 시작 순서 — 계약

026 §1 과 같다. 러너를 그 Step 직전까지 돌린다(이 구간에 에이전트 없음) → 멈춤 → 첫 대화 턴에서 에이전트 생성.
도착점에 닿지 못하면 세션을 열지 않고, 어느 Step 에서 왜 실패했는지 돌려준다.

### 첫 대화 턴

화면은 사용자 입력 없이 첫 턴을 보낸다(지시문 「이 Step 의 대상을 지금 화면에서 다시 찾아 주세요」). 사용자는
같은 대화 통로로 지시를 덧붙일 수 있다 (FR-018).

## §2 수락 — `POST /api/sessions/{id}/refind/accept`

| | |
|---|---|
| 조건 | 제안이 있다 |
| 하는 일 | 제안을 Step 에 적용(data-model §3 적용 규칙) → 정의 저장 → 트랜잭션 확정 → 이력 1건 |
| 응답 | `{ "session": SessionView, "history_saved": bool }` (멈춤 위치는 그 Step, 이어서 실행 가능) |
| 이벤트 | `refind_changed` (`refind: null`), `step_updated` |

| 거절 | 코드 (HTTP 409) | 문장 |
|---|---|---|
| 제안이 없다 | `DEFINITION_INVALID` | 수락할 제안이 없습니다. |
| 다시 찾기 세션이 아니다 | `DEFINITION_INVALID` | 다시 찾기 중이 아닙니다. |
| AI 턴이 도는 중 | `NOT_PAUSED` | 지금은 끝낼 수 없습니다. AI 가 멈춘 뒤 다시 누르세요. |

정의는 디스크의 정의에 같은 적용 함수를 써서 **대상만** 바꿔 저장한다. 이력 쓰기가 실패해도 수락은 성공한다
(`history_saved: false`, 화면이 한 줄로 알린다).

> 구현 기록: 기존 오류 분류에 `INVALID_STATE` 가 없어 026 결말 라우트와 같은 `DEFINITION_INVALID`(409)를 쓴다.

## §3 거절 — `POST /api/sessions/{id}/refind/reject`

| | |
|---|---|
| 조건 | 다시 찾기 세션 |
| 하는 일 | 제안 폐기, 트랜잭션 버리기(정의는 시작 전과 같음), 도착점 멈춤 유지 |
| 응답 | `SessionView` |
| 이벤트 | `refind_changed` (`refind: null`) |

제안이 없어도 거절할 수 있다(다시 찾기를 그만둠).

## §4 이벤트 `refind_changed`

```jsonc
{
  "type": "refind_changed",
  "refind": null | {
    "step_id": "step-03",
    "target_index": 2,
    "label": "지우기 클릭",
    "has_intent": true,                 // false 면 화면이 「꼼꼼히 확인하세요」 안내
    "proposal": null | {
      "slot": "target",                 // target | drop_target | assertion.target
      "reason": "...",
      "old_description": "...",
      "new_description": "...",
      "old_candidates": [ { "kind": "role", "value": "...", "status": "verified" } ],
      "new_candidates": [ ... ],
      "old_screenshot_url": "/api/tests/t-0001/last-pass/step-03.png",   // 파일 없으면 404
      "new_screenshot_url": "/api/sessions/{id}/refind/screenshot?rev=1" | null
    }
  }
}
```

같은 모양이 `SessionView.refind` 에도 실린다. 후보의 `value` 는 기존 Step 응답과 같은 규칙으로 싣는다(민감 값은 이미 정의에 없다).

## §5 마지막 통과 화면 — `GET /api/tests/{test_id}/last-pass/{step_id}.png`

없으면 404. 경로 순회 방지는 기존 결과 화면 엔드포인트(`/result/steps/{index}/screenshot`)와 같은 검증을 쓴다
(`step_id` 패턴 검사).

## §6 이력 — `GET /api/tests/{test_id}/refind-history`

```jsonc
{ "entries": [ { "at": "...", "step_id": "...", "slot": "...", "origin": "run", "old_description": "...", "new_description": "..." } ] }
```

최신순. 파일이 없거나 손상이면 빈 목록.

## §7 의도 편집 — 기존 Step 편집에 필드 추가

- 세션 편집 `PATCH /api/sessions/{id}/steps/{step_id}`: `intent: str | null` 추가. `null` 을 명시하면 지운다
  (필드를 보내지 않으면 그대로). `update_step(..., intent=..., clear_intent=...)` 한 자리로 간다.
- 정의 편집 `PUT /api/tests/{test_id}/definition`: 정의 전체를 받으므로 필드가 그대로 실린다.
- 다시 찾기가 열려 있는 동안(수락·거절 전, 제안 유무와 무관) 모든 편집 요청과 저장이 `DEFINITION_INVALID`(409)
  「다시 찾기를 끝내세요」로 거절된다 (FR-022). 거절이 「시작 전과 같음」(SC-003)을 지키려면 그 사이에 다른 Step 이
  바뀌어서는 안 된다.
