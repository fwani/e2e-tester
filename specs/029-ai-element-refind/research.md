# Research: 029 실패한 자리에서 AI 로 요소 다시 찾기

조사 기준일 2026-12-21. 코드 위치는 조사 시점의 행 번호다.

## R1. 다시 찾기는 실패한 세션을 되살리지 않고 새 세션에서 도착점을 만든다

- **Decision**: 다시 찾기는 `POST /api/sessions` 의 새 모드 `refind` 로 시작한다. 026 `step_edit` 와 같이
  `BEGIN_REPLAY` → 그 Step 직전까지 실행(`pause_before_index`) → `PAUSED` 에서 에이전트를 처음 만든다.
  실행 화면의 실패 안내와 결과 화면 두 입구가 모두 이 경로 하나로 간다.
- **Rationale**: 동작 Step 실패는 `FINISH_FAIL` 로 **종료 상태 `FAILED`** 가 된다(`state_machine.py`
  `FAILED: {}`, `runner.py` 338-346). 여기에 전이를 뚫으면 「종료 상태는 아무 명령도 받지 않는다」는 불변식과
  005·020 의 재개 가드(`blocking_failure_index`)를 함께 바꿔야 한다. 새 세션은 026 이 이미 검증한 경로이고,
  도착점 실행에 언어모델이 없다는 것을 `test_principle_ii_timeline.py` 가 이미 지킨다.
- **Alternatives**:
  - `FAILED + BEGIN_REFIND → PAUSED` 전이 추가 — 브라우저는 `stop()` 전까지 열려 있어 「지금 화면」을 쓸 수
    있지만, 종료 상태의 의미가 바뀌고 재개 가드·결과 기록이 모두 영향을 받는다. 기각.
  - 실패 대신 `PAUSED` 로 멈추게 재실행 의미를 바꿈 — 무인 실행의 결말이 바뀐다. 기각.
- **대가**: 도착점까지 다시 실행하는 시간(그 Step 앞 구간). SC-001 의 조작 횟수에는 영향 없다(제품이 한다).

## R2. 트랜잭션은 026 을 재사용하되 권한은 「대상 하나」로 좁힌다

- **Decision**: `StepEditTransaction` 에 `scope` 를 둔다 — `STEP_EDIT`(026: 대상 ∪ 이번에 만든 것)와
  `REFIND`(대상 하나). `owns()` 가 `REFIND` 에서는 `step_id == target_id` 만 참이다. 확정·버리기·원본 보관은
  그대로 쓴다(026 불변식 B).
- **Rationale**: 되돌리기(원본 보관 → 복원)가 026 에서 이미 증명됐다. 새 트랜잭션 클래스를 만들면 같은
  증명을 두 번 해야 한다. 016 → 026 이 「형제」를 택한 이유(다른 Step 을 바꾸느냐)는 여기 해당하지 않는다 —
  029 는 026 보다 **좁은** 권한이다.
- **Alternatives**: 별도 `RefindTransaction` — 중복. 기각.

## R3. 다시 찾기 전용 도구 `refind_target` — 사람의 다시 집기와 같은 함수를 지난다

- **Decision**: 새 도구 `refind_target(element_ref)` 를 둔다. 대상 Step 은 세션이 정하므로 인자로 받지 않는다.
  후보 수집은 `collect_by_selector`(녹화와 같은 경로), Step 에 대상을 넣는 것은 사람의 다시 집기와 **같은
  순수 함수**(`recording/repick.py` 의 `apply_repick`)를 쓴다. 검증 Step 은 `assertion.target` 을 바꾼다.
  표시 이름·값·기댓값은 건드리지 않는다. 확보된(usable) 후보가 0 이면 제안을 만들지 않는다
  (`TargetLocator.usable_candidate_count()`).
- **Rationale**: 016 `repick_target` 은 ① 검증 Step 을 거절하고(`hasattr(step, slot)`), ② 표시 이름을
  「지목」으로 바꾸고, ③ `frame_url` 을 갱신하지 않으며, ④ 「값이 있는 후보 수」를 센다. 029 FR-014·FR-017·
  FR-023 과 모두 어긋난다. `repick_target` 을 고치면 016·026 의 동작이 바뀐다.
- **세션 모드의 도구 집합**: `refind` 모드에서 허용하는 도구는 `observe_page`·`list_tabs`·`find_by_text`·
  `report_blocked`·`refind_target` 뿐이다. 나머지(Step 을 만드는 도구, 편집 도구)는 `{"error": ...}` 로
  거절하고 사유에 허용 도구를 적는다(026 FR-016 과 같은 방식).
- **Alternatives**: `repick_target` 에 플래그 — 도구 하나의 의미가 모드에 따라 갈린다. 기각.

## R4. 의도·요소 맥락은 하위 호환 부가 필드

- **Decision**:
  - `_StepBase.intent: str | None = None` (1~200자, 줄바꿈 없음). `author`·`mismatch` 와 같은 부가 정보.
  - `TargetLocator.context: str | None = None` (1~120자). 대상 요소가 속한 영역 이름과 가까운 글자.
  - `DSL_VERSION` 은 올리지 않는다(선례: `description`, `imported_from`).
- **Rationale**: 옛 파일은 필드가 없으므로 기본값으로 그대로 읽힌다.
- **알려진 한계 (상위 호환)**: 모든 모델이 `extra="forbid"` 라 **이 기능 이전 ITB 는 새 필드가 있는 정의를
  거절한다.** 공유 묶음을 옛 버전 ITB 로 받으면 실패한다. `imported_from` 추가 때와 같은 조건이며, 단독 로컬
  도구라 버전 혼재를 기본 시나리오로 보지 않는다. README 의 변경 사항에 적는다.
- **실행기 격리**: `test_mismatch_isolation.py` 방식으로 `execution/step_executor.py` 에 `intent`·`context`
  이름이 나타나지 않음을 고정한다(원칙 II 의 「실행은 읽지 않는다」). 생성기는 주석으로 싣기 때문에 대상에서 뺀다.

## R5. 「마지막 통과 화면」을 Step id 로 보관한다

- **Decision**: 실행이 끝날 때 **통과한 Step** 의 화면을 `.runs/<ID>/last-pass/<step_id>.png` 로 복사(덮어씀)
  한다. 실행 시작 때 지우는 `steps/` 와 분리돼 있어 다음 실패 실행에서도 남는다. 다시 찾기 제안 화면이 이것을
  「옛 화면」으로 쓴다.
- **Rationale**: 지금 Step 화면은 실행이 시작될 때 지워지고(`clear_step_screenshots`) 파일 이름이 순번이라,
  실패한 실행에서 앞선 성공 화면을 찾을 수 없다. 순번은 편집으로 바뀌므로 id 가 키여야 한다.
- **비용**: 통과 Step 마다 파일 복사 1회. `.runs/` 아래라 삭제·휴지통·식별자 변경을 자동으로 따라간다
  (`trash.py`, `test_moves.py`). 공유 묶음·엑셀에는 실리지 않는다.
- **Alternatives**: 결과 기록을 여러 건 보관 — 저장 정책 전체가 바뀐다. 기각.

## R6. 요소 맥락은 녹화 스크립트의 기존 함수에서 얻는다

- **Decision**: `recorder.js` `describe()` 결과에 `context` 를 더한다. 값은 이미 있는 `containerLabel(el)`
  (가까운 영역 이름)과 `nearbyLabel(el)`(앞 형제 글자)을 「영역 › 가까운 글자」로 합친 것. Python
  `build_unverified` 가 `TargetLocator.context` 로 옮긴다. 사람 녹화·AI 녹화·다시 집기 모두 같은 경로라
  자동으로 채워진다.
- **Rationale**: `observe_page` 는 이미 `containerLabel` 을 `context` 로 모델에 주고 있다(recorder.js 879).
  같은 정의를 쓰면 녹화 때 기록한 맥락과 다시 찾기 때 관찰한 맥락이 같은 말로 비교된다.
- **민감 값**: 글자는 화면의 정적 문구에서만 온다. 입력 칸의 값은 읽지 않는다(`nearbyLabel` 은 형제의
  텍스트 노드만 본다). 120자 상한.

## R7. 「대상을 찾지 못함」 = `ELEMENT_NOT_READY` ∪ `ELEMENT_AMBIGUOUS`

- **Decision**: 다시 찾기 조작은 실패 Step 의 `error_code` 가 둘 중 하나일 때만 열린다. 그 밖(`STEP_FAILED`
  등)은 보이되 잠기고 사유를 말한다.
- **Rationale**: `_classify_lookup`(step_executor.py 985)이 이미 이렇게 나눈다. `STEP_FAILED` 는 「후보가 애초에
  없음」·검증 불일치 등이 섞여 있어 코드만으로 대상 문제인지 알 수 없다.
- **한계**: 「후보가 애초에 없음」(정의 손상에 가까움)은 열리지 않는다. 이 경우는 직접 다시 집기로 간다.

## R8. 의도 필수는 요소를 다루는 도구에만

- **Decision**: `click`·`fill`·`select`·`hover`·`drag`·`upload`·`press`(요소 지정 시)·`assert_condition`(요소
  지정 시)에 `intent` 를 필수로 둔다. `navigate`·`close_tab` 은 요소가 없어 선택이다. 누락은
  `{"error": ...}` 로 거절하고 **실패 계수에 넣지 않는다**(형식 오류이지 화면 조작 실패가 아니다).
- **배선 세 자리**(026 research R8 과 같다): `TOOL_SCHEMAS`(개발 드라이버), `build_tools` 래퍼(Messages API),
  `SYSTEM_PROMPT`. 검증은 `BrowserToolbox` 메서드 첫머리 — 두 드라이버가 같은 메서드를 지난다.

## R9. 다시 찾기 맥락은 `[지금 테스트]` 통로를 쓰고, 026 표시 문구 누락을 함께 고친다

- **Decision**: `build_definition_summary(..., range_ids=[target], mark=REFIND_MARK)` 로 대상 줄에 의도·요소 맥락·
  옛 대상 묘사·실패 사유(`StepResult.error_code`, 스크러버를 거친 `error_message`)를 싣는다. 값 읽기는 기존
  `_value_note` 한 자리를 그대로 쓴다.
- **026 결함**: `sessions.py` 1798-1813 이 `mark=STEP_EDIT_MARK` 를 넘기지 않아 고칠 Step 이 「◀ 교체 구간」으로
  표시된다. 시스템 프롬프트의 지침(「◀ 고쳐 달라고 요구받은 Step」)과 어긋난다. 같은 자리를 고치므로 함께
  고친다(별도 커밋).

## R10. 이력은 `.runs/<ID>/refind-history.json`

- **Decision**: 수락마다 한 건을 덧붙인다(최근 50건 유지). 저장·읽기는 `itb.storage` 에 두고 `itb.authoring` 을
  가져오지 않는다(execution-no-llm 계약의 source 에 storage 가 있다).
- **Rationale**: R5 와 같은 이유로 삭제·휴지통·식별자 변경을 따라가고 공유·엑셀에서 빠진다(FR-026).
- **대가**: `.runs/` 는 gitignore 대상이라 저장소에 커밋되지 않는다. 이력은 로컬 운영 단서라 충분하다.

## R11. 경계 강제

- 새 모듈 `itb.authoring.refind` 는 execution-no-llm 계약의 forbidden(`itb.authoring`)에 들어 있으므로 실행·저장
  계층에서 가져올 수 없다 — 계약이 이미 막는다. 새 계약은 필요 없다.
- `itb.api.routes.sessions` 는 계약 source 밖이라 지연 임포트(026 과 같음)하고, 도착점 실행과 에이전트가 시간상
  겹치지 않음은 `test_principle_ii_timeline.py` 에 refind 사례 하나를 더해 지킨다.
