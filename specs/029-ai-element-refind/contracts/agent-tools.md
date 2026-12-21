# 에이전트 도구 계약 — 029

도구 설명은 세 자리가 함께 바뀌어야 모델이 따른다: `TOOL_SCHEMAS`(개발 드라이버) · `build_tools` 래퍼(Messages
API) · `SYSTEM_PROMPT`. 검증은 `BrowserToolbox` 메서드 첫머리 한 자리에서 한다 (research R8).

## §1 `intent` 필수 인자

| 도구 | `intent` |
|---|---|
| `click` · `fill` · `select` · `hover` · `drag` · `upload` | 필수 |
| `press` | `element_ref` 가 있으면 필수, 없으면 선택 |
| `assert_condition` | 대상 요소가 있으면 필수, 없으면(주소·제목 검증) 선택 |
| `navigate` | 선택 |
| `close_tab` | 받지 않음 — 화면 요소를 쓰지 않고 다시 찾기 대상도 아니다 |

스키마 설명(모델이 읽는 말):

> `intent`: 이 조작이 하려는 일을 사람이 읽을 한 문장으로. 화면 문구를 그대로 옮기지 말고 목적을 쓴다.
> 예: 「검색 조건을 초기화한다」. 200자 이하, 줄바꿈 없음. 입력값·비밀번호를 쓰지 않는다.

누락·형식 위반:

```json
{"error": "intent 가 필요합니다 — 이 조작이 하려는 일을 한 문장으로 적어 다시 호출하세요."}
```

**실패 계수에 넣지 않는다**(형식 오류). 만들어진 Step 의 `intent` 에 그대로 저장된다.

## §2 `refind_target`

```jsonc
{
  "name": "refind_target",
  "description": "다시 찾기 대상 Step 의 요소를 지금 화면에서 지목한다. 정의는 바뀌지 않고 사람에게 제안으로 보인다. 같은 일을 하는 요소가 없거나 흐름이 바뀐 것 같으면 report_blocked 로 이유를 말한다.",
  "input_schema": {
    "type": "object",
    "properties": {
      "element_ref": { "type": "string", "description": "observe_page 가 준 요소 참조" },
      "reason": { "type": "string", "maxLength": 300, "description": "이 요소를 고른 근거 — 의도·맥락과 어떻게 맞는지" }
    },
    "required": ["element_ref", "reason"]
  }
}
```

동작:
1. `element_ref` 를 살아 있는 페이지 요소로 해석 → 녹화와 같은 경로로 후보 수집·검증(`build_unverified` + 검증).
2. 지목한 요소가 대상 Step 의 탭(`tab`)이 아니면 거절:
   `{"error": "이 Step 은 탭 N 에서 기록됐습니다. 같은 탭의 요소를 고르세요 — 다른 탭으로 옮기는 것은 다시 찾기가 아닙니다."}`
3. `usable_candidate_count() == 0` 이면 거절(FR-017):
   `{"error": "그 요소는 확실히 다시 찾을 수 있는 후보가 없습니다(모두 여러 요소에 걸리거나 검증 실패). 다른 요소를 고르거나 report_blocked 로 알리세요."}`
4. 통과하면 제안을 만들고(data-model §3) `refind_changed` 이벤트를 보낸다. 반환: `{"proposed": true, "description": "..."}`.
   `reason` 은 대화에 보이고 이력에는 저장하지 않는다.

대상 Step 은 세션이 정한다 — 인자로 받지 않는다. 그래서 다른 Step 을 바꿀 길이 없다 (FR-014).

## §3 `refind` 모드의 도구 집합

허용: `observe_page` · `list_tabs` · `find_by_text` · `report_blocked` · `refind_target`.

그 밖의 도구는 모두 거절:

```json
{"error": "다시 찾기에서는 대상 Step 의 요소를 지목하는 것만 할 수 있습니다. 쓸 수 있는 도구: observe_page, list_tabs, find_by_text, refind_target, report_blocked. 흐름이 바뀌었다면 report_blocked 로 알리세요 — 사람이 구간 다시 녹화를 고를 수 있습니다."}
```

거절은 실패 계수에 넣지 않는다. 다른 모드에서 `refind_target` 은 「다시 찾기 중이 아닙니다」로 거절한다.

## §4 다시 찾기 맥락 (`[지금 테스트]` 통로)

`build_definition_summary(..., range_ids=[target], mark=REFIND_MARK)` — `REFIND_MARK = "◀ 다시 찾을 Step"`.
대상 줄 아래에 다음을 싣는다:

```
  의도: 검색 조건을 초기화한다            (없으면 「의도 기록 없음 — 표시 이름과 옛 대상으로 판단하세요」)
  요소 맥락: 검색 조건 › 지우기
  옛 대상: 버튼 「지우기」 (role=button name=지우기 · css=…)
  실패: ELEMENT_AMBIGUOUS — 그 이름의 요소가 3개 있습니다
```

`실패` 줄의 문장은 `Scrubber` 를 지난 `error_message` 다. 값은 기존 `_value_note` 한 자리로만 나간다 (FR-028).

## §5 `SYSTEM_PROMPT` 추가 지침 (요지)

- 녹화 중: 요소를 다루는 모든 조작에 `intent` 를 쓴다. 목적을 쓰고 화면 문구를 복사하지 않는다.
- 다시 찾기 중: 의도와 요소 맥락을 기준으로 지금 화면에서 **같은 일을 하는** 요소를 고른다. 이름만 같은 다른
  영역의 요소를 고르지 않는다. 확신이 없으면 고르지 말고 `report_blocked`. 확인 대화상자가 새로 생기는 등
  Step 을 더하거나 빼야 하는 변화는 다시 찾기 대상이 아니다 — `report_blocked` 로 알린다.

## §6 026 결함 수정

`sessions.py` 의 `summary_source`(step_edit 경로)가 `mark=STEP_EDIT_MARK` 를 넘기도록 고친다. 별도 `fix` 커밋.
