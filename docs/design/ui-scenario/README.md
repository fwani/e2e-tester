# UI 페이지 시나리오

`ui-scenario.drawio` — 제품의 화면 전환을 코드에서 읽어 그린 것. 디자인 개선 논의의 공통 바탕이다.

## 여는 법

무료다. 셋 중 아무거나.

- **VS Code** — 확장 `hediet.vscode-drawio` 를 깔면 파일을 클릭하는 것만으로 편집기가 열린다.
- **웹** — <https://app.diagrams.net> 에서 `Open Existing Diagram` 으로 이 파일을 연다. 계정이 필요 없다.
- **데스크톱** — <https://github.com/jgraph/drawio-desktop/releases>

## 페이지

| 페이지 | 무엇 |
|---|---|
| A. 진입 · 설정 | 앱을 열어 테스트 목록에 닿기까지. 목록이 모든 국면의 출발점 |
| B. 만들기 | 만들기 → 녹화 / AI 작성 ⇄ 직접 조작 → 검토 |
| C. 실행 · 결과 | 실행 중 ⇄ 일시정지 → 결과(자동) 또는 실행 종료 |
| D. 편집 | 진입 셋, 바깥으로 나가는 길 넷과 서로 다른 복귀지 |
| E. 공통 껍데기 | Workbench 3층 구조 1:1 해부도와 폭·세로 규칙 |
| F. 같은 말, 다른 곳 | 같은 문구인데 결과가 다른 자리들 — 개선의 첫 표적 |
| G. 개선 논의 | 카드 13장. 빈 자리는 팀이 채운다 |
| H. 뷰 구조 | 무엇이 무엇을 그리나 — App → 어댑터 넷 → Workbench → 자식 일곱, 판정 표 넷 |
| I. 데이터 흐름 | 사실은 아래로, 명령은 위로. 소유와 표시의 경계 |
| J. 화면 구성 지도 | 국면 열이 실제로는 배치 셋 — ③-a/③-b 에 무엇이 오고 높이를 어떻게 나누나 |
| K. 효율 점검 | UI/UX 관점 점검 (2026-09-14) — 국면별 죽은 자리, 가로 배분, 작은 화면, 권하는 순서 |

## 화면 낱장은 여기 없다

한 화면의 **생김새**는 [`docs/design/008-visual-language/`](../008-visual-language/) 의 1440×900 아트보드 18장이 갖는다.
기계 대조(L1 값 · L2 소비)와 사람 대조(L3 구조) 절차가 `conformance/` 에 붙어 있고, 그것이 제품과 디자인을 맞추는 정본이다.

**여기서 화면을 다시 그리지 않는다.** 진실이 둘이 되면 어느 쪽이 맞는지 아무도 모른다.
이 파일이 맡는 것은 아트보드 18장이 보여 주지 못하는 것 — 화면 **사이**의 흐름(A~D), 껍데기의 규칙(E),
갈라짐(F), 뷰 구조와 데이터 흐름(H·I), 그리고 국면끼리의 **비교**(J) 다.

## 코드 근거

그림의 주장은 전부 아래에서 읽었다. 고칠 때 함께 확인할 것.

| 주장 | 어디 |
|---|---|
| 화면 전환의 전부는 `setScreen` 호출이다 | `frontend/src/App.tsx` |
| 주소는 국면 · 테스트 · Step 셋만 나른다 | `frontend/src/hooks/useScreenUrl.ts` |
| 국면은 **열**이고 판정 지점은 하나다 (주석은 아직 「여덟」이라 적혀 있다) | `frontend/src/lib/phase.ts` |
| Workbench 를 쓰는 화면은 넷뿐이다 (Compose · Session · Result · Edit) | 각 `pages/*.tsx` 의 `<Workbench` |
| 어댑터가 WorkbenchModel 을 만들고 Workbench 는 그것만 받는다 | `components/workbench/model.ts` · `Workbench.tsx` |
| 세션 이벤트는 32종이고 SessionScreen 만 구독한다 | `frontend/src/api/ws.ts` |
| 헤더 60px · 국면 띠 74px · Step 패널 460px · 최소 폭 1440px | `frontend/src/components/workbench/Workbench.tsx` |
| ③-a 와 ③-b 의 세로 배분 규칙 (UC-100) | `frontend/src/lib/layout.ts` |
| 국면별 배분표 · 주 작업 자리 · 88px / 424px 상수 | `lib/layout.ts` 의 `VERTICAL_SPLIT` · `PRIMARY_SLOT` · `TARGET_SLOT_MIN_PX` · `RESULT_WORK_PX` |
| 국면별 ③-a / ③-b 에 오는 것 | 각 어댑터의 `model` 리터럴 — `ComposeView:132` · `SessionScreen:748,1422` · `ResultView:239,264` · `EditView:943,956` |
| 통과·실패로 끝나면 스스로 결과로 넘어간다 | `App.tsx` 의 `autoShowResult`, `SessionScreen.tsx` 의 `jumpedToResult` 효과 |
| 저장은 화면을 옮기지 않는다 | `SessionScreen.tsx` 의 `save()` → `resync()`, `EditView.tsx` 의 `save()` |
| 목록으로 가는 것은 「닫기」뿐이다 | `SessionScreen.tsx` 의 `leave()` / `closeConfirmed()` → `discard()` → `onFinished` |
| 「Step nn 고치기」가 두 곳으로 간다 | `App.tsx` — `ResultView.onEditStep` → `definition` / runner `onEditStep` → `openBrowserAt` |
| 편집의 「실행」만 `returnToEdit` 을 싣지 않는다 | `App.tsx` 의 `startRun` vs `openBrowserAt` · `openRerecord` |
| 검토 국면 조작 24자리 중 14개가 비활성이었다 (hide/keep 분리 **이전**) | `lib/phase.ts` 의 `review` 주석, `docs/ux/ux-walkthrough-007.md` |
| 국면별 「화면에 남되 못 누르는 조작」 비율 (K 페이지의 막대) | `lib/capabilities.ts` 의 `PHASE_TABLE` × `REASON_VISIBILITY` 를 세어 얻는다 |
| 아트보드는 minWidth 1440 · minHeight 900 이고 재배치하지 않는다 | `components/design/Chrome.tsx` 의 `Artboard` |
| 헤더는 sticky 가 아니라 흐름 안에 있다 | `Chrome.tsx` 의 `HeaderBar` — `grow-0 shrink-0 basis-header` |

「확인 필요」로 적은 것(G 페이지)은 코드만 보고 단정할 수 없어 실제로 조작해 봐야 하는 것들이다.

## 고치는 법

**`ui-scenario.drawio` 를 직접 고친다.** 이 파일이 진실이다.

`_seed/gen_drawio.py` 는 최초 한 벌을 찍어낸 스크립트다. **다시 돌리면 손으로 고친 것이 전부 날아간다.**
페이지를 통째로 새로 짤 때만 쓰고, 그때도 먼저 기존 파일을 따로 떠 둘 것.

## 고친 뒤 검사

```
python3 docs/design/ui-scenario/_seed/check.py docs/design/ui-scenario/ui-scenario.drawio
```

id 중복 · 끊긴 화살표 · 도형 겹침 · 페이지 밖으로 나간 것을 본다. 문제가 있으면 종료 코드가 1 이다.

**이 검사가 못 보는 것**: 글자가 칸을 넘치는지. draw.io 로 열어 눈으로 봐야 한다.
