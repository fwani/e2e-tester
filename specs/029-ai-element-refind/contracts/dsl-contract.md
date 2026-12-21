# DSL 계약 — 029

## §1 정의 파일(YAML)

```yaml
- id: step-03
  type: click
  label: 지우기 클릭
  intent: 검색 조건을 초기화한다       # 새 선택 필드
  author: ai
  target:
    role: button
    accessible_name: 지우기
    context: 검색 조건 › 지우기         # 새 선택 필드 (후보 아님)
    css: { value: "...", status: verified }
```

- 두 필드 모두 없을 수 있다. 이 기능 이전 정의는 그대로 읽힌다 (FR-006).
- `DSL_VERSION` 은 1 그대로.
- **상위 호환 한계**: 이 기능 이전 ITB 는 새 필드가 있는 정의를 거절한다(`extra="forbid"`). README 변경 사항에 적는다.
- 직렬화 순서: `intent` 는 `label` 뒤, `context` 는 `accessible_name`/`role_status` 뒤. 값이 `None` 이면 쓰지 않는다 —
  기존 정의를 다시 저장해도 파일이 바뀌지 않아야 한다(diff 잡음 방지). 확인 필요: 현재 직렬화기가 `None` 을
  생략하는지 — 생략하지 않으면 새 두 필드만 `exclude_none` 처리.

## §2 스키마·타입

- `backend/schema/*.schema.json` 재생성, `itb.schema.export --check` 통과.
- 프론트 `src/types/generated/*.d.ts` 재생성(`npm run gen:types`).

## §3 Playwright 내보내기

`generator/playwright_gen.py` `generate_body` 에서 Step 코드 앞에 한 줄 주석:

```ts
// 의도: 검색 조건을 초기화한다
await page.getByRole('button', { name: '지우기' }).click();
```

- 줄바꿈·`*/` 는 들어올 수 없지만(검증으로 막음) 생성기에서도 줄바꿈을 공백으로 바꾼다 — 주석 탈출 방지.
- `intent` 가 없으면 주석 없음. 의도 유무가 생성 코드의 실행 줄을 바꾸지 않는다 (FR-007, SC-007).
- `context` 는 내보내지 않는다.

## §4 실행기 격리

`execution/step_executor.py` 와 `locator/strategy.py` 에 `intent`·`context` 라는 이름이 나타나지 않음을
`test_mismatch_isolation.py` 와 같은 방식의 검사로 고정한다 — 헌법 Gate 3 이 허용하는 「원칙을 지키는 구조 검사」다.

## §5 공유·엑셀

- 공유 묶음: 정의를 그대로 싣으므로 두 필드도 실린다. 이력·마지막 통과 화면(`.runs/`)은 실리지 않는다.
- 엑셀 내보내기: 의도 열을 추가하지 않는다(범위 밖). 가져오기는 영향 없음.
