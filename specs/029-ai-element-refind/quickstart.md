# Quickstart: 029 실패한 자리에서 AI 로 요소 다시 찾기

## 준비

- `backend`: `uv sync`, AI 키 설정(기존 방식). `frontend`: `npm ci`.
- 녹화 대상: `fixtures/sample-app`. 화면 구조를 바꿀 수 있는 페이지 하나를 고른다.

## 손으로 확인

1. **의도 기록 (US3)** — AI 작성으로 「검색 조건을 지우고 다시 검색」을 녹화한다.
   - 기대: 요소를 다루는 Step 마다 편집 칸에 의도가 보인다. 정의 YAML 에 `intent`·`target.context` 가 있다.
   - Playwright 로 내보내면 해당 줄 위에 `// 의도: …` 주석만 추가된다.
2. **다시 찾기·수락 (US1)** — sample-app 에서 그 버튼을 감싸는 `div` 를 하나 추가하고 버튼 문구를 바꾼다(「지우기」→「초기화」).
   재실행 → 요소 찾기 실패.
   - 실패 안내에 「AI 로 다시 찾기」가 기존 선택지 옆에 있다.
   - 누르면 그 Step 직전까지 실행되고 AI 가 지목 → 옛/새 비교가 보인다. 정의는 아직 그대로다.
   - 수락 → 그 Step 부터 이어서 실행 → 통과. 이력에 1건, 편집 칸에 「다시 찾기 1회」.
3. **거절 (US2)** — 같은 상황에서 거절. 정의 파일이 시작 전과 바이트 단위로 같다. 세션은 도착점에서 멈춰 있다.
4. **잠김 (FR-011)** — 기댓값이 틀려 실패한 검증 Step 에서 결과 화면의 「AI 로 다시 찾기」가 잠겨 있고 사유가 보인다.
5. **흐름 변경** — 버튼을 누르기 전에 확인 대화상자가 뜨도록 바꾼다. AI 가 `report_blocked` 로 끝나고 016 구간
   다시 녹화 안내가 보인다.

## 자동 검증 (Gate 6 — 개발 중엔 바꾼 영역만)

```bash
cd backend
scripts/test-backend.sh tests/unit/test_refind*.py tests/integration/test_refind*.py tests/test_principle_ii_timeline.py
uv run lint-imports                      # execution-no-llm 포함 계약 유지
uv run python -m itb.schema.export --check
cd ../frontend
npx vitest run tests/<바꾼 화면 관련 파일>
npx tsc --noEmit
```

병합 전에는 전체(`scripts/test-backend.sh`, `npx vitest run`)를 CI 와 같이 돌린다.

## 대표 테스트 목록 (Gate 3 — 시나리오당 1건, 잡는 결함 명시)

| 시나리오 | 층 | 잡는 결함 |
|---|---|---|
| US3 의도 필수 | unit (toolbox) | 요소 도구가 `intent` 없이 Step 을 만든다 |
| 하위 호환 | unit (domain) | 옛 정의가 새 모델에서 읽히지 않는다 / 다시 저장하면 파일이 바뀐다 |
| 생성기 주석 | unit (generator) | 의도가 실행 줄을 바꾸거나 주석을 탈출한다 |
| 실행기 격리 | 구조 검사 | 실행기가 `intent`·`context` 를 읽는다 |
| refind_target 범위 | unit (toolbox) | 다른 Step 을 바꾸거나 후보 0개로 제안을 만든다 |
| 검증 Step 기댓값 | unit (repick) | 수락이 검증 조건·기댓값을 바꾼다 (SC-005) |
| 모드 도구 집합 | unit (toolbox) | refind 모드에서 Step 생성 도구가 통한다 |
| 수락 → 이어서 실행 (US1) | browser integration | 수락한 대상으로 재실행이 통과하지 않는다 |
| 거절 원상 (US2) | browser integration | 거절 후 정의가 시작 전과 다르다 (SC-003) |
| 시작 거절 | contract | 요소 찾기 실패가 아닌 Step 으로 세션이 열린다 |
| 원칙 II 시간선 | 기존 파일에 사례 1 | 도착점 실행 중 에이전트가 존재한다 |
| 민감 값 | unit (summary) | 맥락·이력에 민감 값이 실린다 (SC-008) |
| 마지막 통과 화면 | unit (artifacts) | 다음 실패 실행에서 옛 화면이 사라진다 |
| 이력 | unit (storage) | 손상 파일에서 수락이 실패한다 / 50건을 넘는다 |
| 화면 입구·잠김 | vitest | 기존 선택지가 바뀌거나, 잠김 사유가 없다 |
| 수락 버튼 배선 | vitest | 제안 이벤트가 패널까지 닿지 않는다 |

## 측정 기록

### SC-002 — 첫 제안 정확도 (T045a)

**미측정 (2026-12-21).** 실제 AI 키로 표본 10건을 돌리는 수동 측정이며, 구현 세션에서는 실행하지
않았다. 자동 검증은 가짜 모델(`tests/us4_support.scripted_driver`)로 경로만 확인한다 — 모델이
**옳은 요소를 고르는가**는 그 검사로 알 수 없다.

측정 방법(다음 사람이 그대로 따른다):

1. `fixtures/sample-app` 에서 사람이 보는 문구는 그대로 두고 구조만 바꾼 변경 10건을 만든다
   (감싸는 `div` 추가, 형제 순서 변경, `id`·클래스 변경, 버튼 → 링크 등).
2. 바꾸기 전에 녹화한 테스트를 바꾼 뒤 재실행해 요소 찾기 실패를 만든다.
3. 실패 지점에서 「AI 로 다시 찾기」 → 첫 제안이 같은 일을 하는 요소인지 사람이 판정한다.
4. 결과를 이 표에 남긴다. 기준: 10건 중 7건 이상.

| # | 바꾼 구조 | 의도 있음 | 첫 제안 맞음 | 메모 |
|---|---|---|---|---|
