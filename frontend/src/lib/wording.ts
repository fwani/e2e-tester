/**
 * 화면 어휘의 유일한 출처 (005 T011 · FR-138·FR-141).
 *
 * 리포트 22건 중 12건 이상이 표시·문구 문제였고, 그것들은 개별 화면의 취향이 아니라
 * **한 계약이 없어서** 생긴 것이었다 (contracts/ui-contract.md).
 *
 * - 결말을 화면마다 다른 말로 불렀다 — 배지는 「완료」/「실패」, 요약 바는 `PASS`/`FAIL`,
 *   목록 칩은 `PASS`/`FAIL`, 목록 배너는 「완료」/「실패」/「실행 중」/「검토 중」 (U-20)
 * - Step 표기가 "Step"·"step"·"단계"로 섞였다 (U-20)
 * - 8곳이 `index + 1` 을 각자 하고 **한 곳만 빠뜨려** 목록의 실패 Step 번호가 1 작았다
 *   (U-07). 한 줄 고치면 증상은 사라지지만 같은 실수가 다시 난다
 *
 * 그래서 화면은 문구를 직접 만들지 않고 여기서 받는다.
 */

import type { AssertionKind, InsertableKind, ManualStepSpec, MatchMode } from "../api/client";
import type {
  AssertionClass,
  Outcome,
  RunScope,
  StepOutcome,
} from "../types/generated/run-result";
import type { ActionId } from "./actions";
import type { Phase } from "./phase";
import type { StepOutcome as WorkbenchStepOutcome } from "../components/workbench/model";

/** 사용자에게 보이는 결말 문장 (ui-contract §1). */
export function outcomeLabel(outcome: Outcome | null | undefined): string {
  switch (outcome) {
    case "pass":
      return "통과";
    case "fail":
      return "실패";
    case "stopped":
      return "중지";
    case "partial_pass":
      return "부분 성공";
    default:
      // 알 수 없는 값은 **실패로 취급한다** (data-model.md §1 보수적 기본값).
      // 통과로 표시하면 결말이 늘 때마다 화면이 조용히 성공을 말한다.
      return outcome == null ? "—" : "실패";
  }
}

/** 목록·결과의 배지는 같은 한국어 상태를 사용한다 (2026-09 가시성 개선). */
export function outcomeChip(outcome: Outcome | null | undefined): string {
  switch (outcome) {
    case "pass":
      return "통과";
    case "fail":
      return "실패";
    case "stopped":
      return "중지";
    case "partial_pass":
      return "부분 성공";
    default:
      return outcome == null ? "—" : "실패";
  }
}

/** 칩·배지의 색 역할. 색만으로 구분하지 않으므로 라벨과 **함께** 쓴다 (ui-contract §1-4). */
export type OutcomeTone = "success" | "danger" | "neutral" | "warn" | "unknown";

export function outcomeTone(outcome: Outcome | null | undefined): OutcomeTone {
  switch (outcome) {
    case "pass":
      return "success";
    case "fail":
      return "danger";
    case "stopped":
      return "neutral";
    case "partial_pass":
      return "warn";
    default:
      return outcome == null ? "unknown" : "danger";
  }
}

/**
 * 실패로 집계하는 결말인가 (FR-131). 중지와 부분 성공은 실패가 **아니다.**
 *
 * 아는 세 값(`pass`·`stopped`·`partial_pass`)만 실패가 아니라고 말한다. 그 밖의 값은
 * 실패로 센다 — `outcomeLabel`·`outcomeChip`·`outcomeTone` 과 같은 보수적 기본값이다
 * (data-model.md §1). 여기만 `=== "fail"` 로 두면 화면이 「실패」라고 쓰고 그 옆에서
 * 실패 집계는 0 이 되는, 자기와 어긋나는 화면이 만들어진다.
 */
export function countsAsFailure(outcome: Outcome | null | undefined): boolean {
  if (outcome == null) return false;
  switch (outcome) {
    case "pass":
    case "stopped":
    case "partial_pass":
      return false;
    default:
      return true;
  }
}

/**
 * 0-기반 인덱스 → 사용자에게 보이는 Step 이름 (FR-138).
 *
 * **이 함수가 변환의 유일한 지점이다.** 저장·API·이벤트의 인덱스는 0-기반이고 그것을
 * 바꾸지 않는다(contracts/rest-api.md §6). 화면이 각자 `+ 1` 을 하면 한 곳이 빠뜨린다 —
 * 그것이 U-07 이었고, 사용자는 목록에서 05 를 보고 결과에서 06 을 봤다.
 */
export function stepLabel(index0: number | null | undefined): string {
  if (index0 == null || index0 < 0) return "Step —";
  return `Step ${String(index0 + 1).padStart(2, "0")}`;
}

/** 번호만 필요한 자리 (예: "01~05"). 같은 변환 규칙을 쓴다. */
export function stepNumber(index0: number | null | undefined): string {
  if (index0 == null || index0 < 0) return "—";
  return String(index0 + 1).padStart(2, "0");
}

/** 건너뛴 구간을 사람 말로 (FR-150). `0..start-1` 을 "01~05" 로 적는다. */
export function skippedRange(startIndex: number): string | null {
  if (startIndex <= 0) return null;
  if (startIndex === 1) return stepNumber(0);
  return `${stepNumber(0)}~${stepNumber(startIndex - 1)}`;
}

/** Step 실행 상태 표시 (ui-contract §3). */
export function stepOutcomeLabel(outcome: StepOutcome | null | undefined): string {
  switch (outcome) {
    case "pass":
      return "통과";
    case "fail":
      return "실패";
    case "skipped":
      return "건너뜀";
    case "not_run":
      return "미실행";
    default:
      return "—";
  }
}

/**
 * 결말 요약 한 문장 (ui-contract §1).
 *
 * **분모는 `attempted`(전체 − 건너뜀)다.** `total` 을 분모로 쓰면 5개를 건너뛴 부분
 * 실행이 `0 / 7` 로 보여, 사용자는 직전 전체 실행(5/7)보다 나빠진 줄 안다 (U-02).
 *
 * 결말이 **앞에 온다** — spec 의 예시는 어순이 다르지만 ui-contract 표를 권위로 삼는다.
 */
export interface RunSummaryInput {
  outcome: Outcome | null | undefined;
  passedCount: number;
  attemptedCount: number;
  totalCount: number;
  totalMs?: number | null;
  scope?: RunScope | null;
  startIndex?: number | null;
  failedStepIndex?: number | null;
  stoppedStepIndex?: number | null;
}

export function runSummary(input: RunSummaryInput): string {
  const parts: string[] = [outcomeLabel(input.outcome)];

  const partial = input.scope === "partial" && (input.startIndex ?? 0) > 0;
  if (partial) {
    const start = input.startIndex ?? 0;
    const end = Math.max(start, input.totalCount - 1);
    parts.push(`부분 실행 ${stepLabel(start)}~${stepNumber(end)}`);
  }

  if (input.outcome === "stopped" && input.stoppedStepIndex != null) {
    parts.push(`${stepLabel(input.stoppedStepIndex)} 에서 중지`);
  } else if (countsAsFailure(input.outcome) && input.failedStepIndex != null) {
    parts.push(`${stepLabel(input.failedStepIndex)} 에서 실패`);
  } else if (input.outcome === "partial_pass" && input.failedStepIndex != null) {
    parts.push(`${stepLabel(input.failedStepIndex)} 건너뜀`);
  }

  // 분모는 실행 대상 수다. 0 이면 아무것도 돌지 않은 것이므로 비율을 적지 않는다 —
  // `0 / 0` 은 정보가 아니라 잡음이다.
  const denominator = input.attemptedCount > 0 ? input.attemptedCount : input.totalCount;
  if (denominator > 0) {
    parts.push(`${input.passedCount} / ${denominator} 통과`);
  }

  if (partial) {
    const skipped = skippedRange(input.startIndex ?? 0);
    if (skipped) parts.push(`(${skipped} 건너뜀)`);
  }

  if (input.totalMs != null) {
    parts.push(`${(input.totalMs / 1000).toFixed(2)} s`);
  }

  return parts.join(" · ");
}

/**
 * 실행 중 진행 표시 (ui-contract §4).
 *
 * **끝난 실행에서는 쓰지 않는다.** `Step 07 / 07` 은 전부 처리한 것으로 읽히지만 실제로는
 * 실패로 07 이 돌지 않은 경우가 있다 (U-14). 끝난 실행은 `runSummary()` 를 쓴다.
 */
export function progressLabel(currentIndex: number, total: number): string {
  const shown = Math.min(Math.max(currentIndex, 0) + 1, total);
  return `${stepLabel(shown - 1)} / ${String(total).padStart(2, "0")}`;
}

/**
 * 목표 앞에서 멈추는 재생의 진행 표시 (009 FR-293).
 *
 * **목표와 현재를 함께 말한다.** 보통 재실행의 「Step 03 / 12」는 끝까지 간다는 뜻이지만,
 * 이 재생은 지정한 자리에서 멈춘다 — 어디서 멈출 예정인지를 말하지 않으면 사용자는
 * 실행이 끝나기를 기다린다.
 *
 * 「앞에서」인 것이 중요하다: 그 Step 은 **실행되지 않는다**(`pause_before_index`). 그것이
 * 곧 「그 자리에 넣을 수 있다」는 뜻이다.
 */
export function pauseTargetProgress(currentIndex: number, targetIndex: number): string {
  return `${stepLabel(targetIndex)} 앞에서 멈춥니다 · 지금 ${stepLabel(currentIndex)}`;
}

/**
 * 목표에 닿기 전에 실패했다 (009 FR-294).
 *
 * **「일시정지됨」만 말하면 위반이다.** 사용자는 도달한 것으로 읽고 없는 자리에 Step 을
 * 넣으려 한다. 도달과 실패는 화면에서 구별되어야 한다.
 */
export function pauseTargetUnreached(failedIndex: number, targetIndex: number): string {
  return (
    `${stepLabel(targetIndex)} 에 도달하기 전에 ${stepLabel(failedIndex)} 에서 ` +
    "실패했습니다. 그 자리를 고친 뒤 이어서 실행하세요."
  );
}

/** 목표 자리에 도착해 기록이 켜졌다 (009 FR-295·FR-296 · research R5 의 완화 장치). */
export const ARRIVED_RECORDING_STARTED =
  "지금부터 브라우저 조작이 기록됩니다. 넣으려는 동작을 브라우저에서 해 보세요.";

/** 부분 실행을 걸기 전 보조 안내 (FR-150). */
export function partialRunNotice(startIndex: number): string | null {
  const skipped = skippedRange(startIndex);
  if (!skipped) return null;
  return `${skipped} 는 건너뜁니다. 로그인 같은 앞선 상태가 필요하면 「처음부터 실행」을 쓰세요.`;
}

/**
 * `run.from` 의 라벨 (005 FR-149 · 007 FR-235·FR-236). 시작점이 라벨에 드러난다.
 *
 * **0번도 번호로 부른다.** 005 의 `runFromLabel()` 은 0번을 「처음부터 실행」이라고
 * 불렀는데, 통합 화면에는 `run.all`(「처음부터 실행」)이 **같은 자리에 함께** 있다.
 * 0번에서 같은 라벨이 되면 한 라벨이 두 조작을 갖고, 그것이 FR-235 가 금지하는 것이며
 * 005 U-08 이 같은 형태였다. `LabelUniqueness` 검사가 이 성질을 센다.
 */
export function runFromStepLabel(index0: number): string {
  return `${stepLabel(index0)}부터 실행`;
}

/**
 * 부분 실행에서 요소를 찾지 못한 실패의 진단 첫 줄 (FR-153).
 *
 * **규칙 기반 순수 함수다. 언어모델을 부르지 않는다** (헌법 원칙 II).
 *
 * 리포트가 잡은 것은 안내가 **틀린 방향**을 지시한 것이었다 — 로그인 Step 을 건너뛰어
 * 대시보드 버튼이 있을 수 없는 상황인데 "대상 화면이 느릴 수 있습니다 — 실행 속도를
 * '느림'으로 낮추거나 대기 시간을 늘리세요" 라고 말했다. 사용자는 대기 시간을 늘리며
 * 몇 바퀴를 헛돈다 (U-02 관찰 4).
 */
export function partialRunDiagnosis(startIndex: number): string | null {
  const skipped = skippedRange(startIndex);
  if (!skipped) return null;
  return (
    `앞선 Step(${skipped})을 건너뛰었기 때문에 로그인 같은 선행 상태가 없을 수 있습니다. ` +
    `먼저 「처음부터 실행」으로 확인하세요.`
  );
}

// ─── 편집 어휘 (006 T034 · contracts/ui-contract.md §9) ─────────────────────
//
// 화면 파일에 문장을 직접 쓰지 않는다. 005 가 결말 어휘를 여기 모은 것과 같은 이유다 —
// 문구가 화면마다 흩어지면 같은 것을 다른 말로 부르게 되고, 그것을 고칠 때 한 곳을
// 빠뜨린다.
//
// Step 번호는 반드시 위의 `stepLabel()`·`stepNumber()` 를 쓴다. 여기서 다시
// `index + 1` 을 쓰면 U-07(목록의 실패 Step 번호가 1 작았다)이 되살아난다.

/** 편집 진입점 라벨 (FR-175). 「정의 보기」를 대체한다. */
export const EDIT_ENTRY_LABEL = "편집";

/**
 * 저장 버튼 라벨 (FR-195 · 005 FR-156).
 *
 * 저장할 것이 없으면 버튼은 비활성이고, 라벨은 그대로 「변경 저장」이다 — 라벨을 바꾸면
 * 사용자가 무엇을 누를 수 있는지 배운 것이 흔들린다.
 */
export function saveEditsLabel(pendingCount: number, saving: boolean): string {
  if (saving) return "저장 중…";
  return pendingCount > 0 ? `변경 저장 (${pendingCount}건)` : "변경 저장";
}

/**
 * 세션(일시정지·검토) 화면의 저장 라벨 (005 FR-155·FR-156).
 *
 * 편집 화면의 `saveEditsLabel()` 과 **규칙이 다르다** — 세션에는 변경 건수 개념이 없고
 * 처음 저장은 이름을 정하는 일이다. 그래서 함수를 합치지 않고 **같은 자리에 둔다**:
 * 문구가 두 파일에 흩어져 있으면 한쪽을 고칠 때 다른 쪽을 빠뜨린다.
 */
export function sessionSaveLabel(alreadySaved: boolean): string {
  return alreadySaved ? "변경 저장" : "저장";
}

/** 저장 성공 확인줄 (FR-194 · 005 FR-158). 화면을 옮기지 않고 알린다. */
export function editSavedNotice(testName: string): string {
  return `저장했습니다 · ${testName}`;
}

/** 실행 중이어서 편집할 수 없다 (FR-206). 세션 식별자를 넣지 않는다 (005 FR-135). */
export const EDIT_BLOCKED_BY_RUN = "실행 중이어서 편집할 수 없습니다";

/** 그 실행으로 가는 버튼. 005 와 **같은 문구를 재사용한다** (FR-126). */
export const OPEN_RUNNING_SESSION = "실행 중인 세션 보기";

/** 브라우저를 열어 지정한 Step 직전에서 멈춘다 (FR-200). 시작점을 라벨에 박는다. */
export function openBrowserAtStepLabel(index: number): string {
  return `브라우저 열어 ${stepLabel(index)} 에서 멈추기`;
}

/**
 * 고른 Step 이 없을 때의 같은 조작 (2026-09-11 사용자 보고).
 *
 * **「맨 끝」이 하나의 정당한 자리다.** 그 전까지 이 조작은 Step 을 고르지 않으면
 * 잠겼고, 그래서 「목록 맨 끝에 하나 더」를 할 길이 제품에 없었다 — 마지막 Step 을
 * 고르면 그 **앞**에서 멈추고, 끝까지 실행하면 대화할 수 없는 국면이 된다.
 *
 * 실측에서 「이름 검색 Step 을 마지막에 추가해 달라」는 목표가 이것 때문에 막혔다.
 */
export const OPEN_BROWSER_AT_END = "브라우저 열어 맨 끝에서 멈추기";

/** 저장하지 않은 변경이 있는 상태에서 브라우저를 열려 할 때 (FR-203). */
export const SAVE_THEN_OPEN_BROWSER = "저장하고 열기";
export const SAVE_BEFORE_OPEN_BROWSER =
  "먼저 저장해야 합니다. 저장한 내용으로 브라우저를 엽니다.";

/** 이탈 확인 (FR-208). 건수를 밝힌다 — 무엇을 잃는지 알아야 고를 수 있다. */
export function unsavedLeaveWarning(pendingCount: number): string {
  return `저장하지 않은 변경 ${pendingCount}건이 있습니다`;
}

/** 편집 불가 항목의 문구 (FR-191 · ui-contract §4). 이유 키를 문장으로 바꾼다. */
export function lockedFieldNotice(
  reason: "live_browser_required" | "delete_and_insert_instead" | "record_only",
): string {
  switch (reason) {
    case "live_browser_required":
      return "이 대상은 살아 있는 화면에서만 다시 집을 수 있습니다.";
    case "delete_and_insert_instead":
      return "Step 종류는 바꿀 수 없습니다. 지우고 새로 넣으세요.";
    case "record_only":
      return "기록입니다. 편집 대상이 아닙니다.";
  }
}

/** 민감 참조 값 칸의 안내 (FR-212·FR-213). 평문이 이 화면에 들어올 자리를 만들지 않는다. */
export const SENSITIVE_VALUE_NOTICE =
  "민감 값은 참조로만 다룹니다. 실제 값은 「비밀 값」 화면에서 바꾸세요.";

/** 외부 변경 충돌의 두 선택 (FR-209 · ui-contract §7). 무엇을 버리는지 라벨에 적는다. */
export function staleReloadLabel(pendingCount: number): string {
  return `바뀐 내용으로 다시 읽기 (내 편집 ${pendingCount}건을 버립니다)`;
}

export const STALE_OVERWRITE_LABEL = "내 편집으로 덮어쓰기 (파일의 변경을 버립니다)";

// ─── 세션 화면 어휘 (005 Phase 12 · ui-contract §7·§8·§10) ──────────────────
//
// 재점검(docs/ux/ux-recheck-005.md)이 남긴 U-03·U-04 의 곁가지는 전부 **문구가 화면
// 파일에 박혀 있어서** 생겼다. 배지는 고쳐졌는데 같은 화면의 부제·오버레이가 낡은 말을
// 그대로 했다 — 한 곳을 고치고 다른 곳을 빠뜨리는, 이 사전이 없애려는 그 실수다.

/**
 * 세션 화면의 제목 (FR-134·FR-155 · ui-contract §8 금지 1).
 *
 * **「초안」은 아직 파일이 없는 것에만 붙인다.** 재점검 U-03-a: 저장 경로(T079)는
 * 고쳐졌지만 재실행 세션은 여전히 「TC-001 초안」이었다 — 이 세션에서 저장한 적이 없다는
 * 것(`savedAt === null`)을 "저장된 적 없다" 로 읽었기 때문이다. 둘은 다르다. 저장된
 * 테스트를 재실행하는 세션은 처음부터 파일이 있다.
 */
export function sessionTitle(input: {
  title: string;
  /** 이 세션의 대상이 이미 정의 파일로 존재하는가. 재실행이면 참이다. */
  persisted: boolean;
  /** 이 세션에서 저장한 시각. 없으면 이 세션은 저장을 하지 않았다. */
  savedAt: string | null;
  /** 저장하지 않은 편집이 남아 있는가. */
  hasUnsavedChanges: boolean;
}): string {
  const state = sessionSaveState(input);
  return state === "초안" ? `${input.title} 초안` : `${input.title} · ${state}`;
}

/**
 * 세션의 **저장 상태만** (011 · UC-011-2 에서 갈라졌다).
 *
 * `sessionTitle` 은 이름과 상태를 한 문장으로 붙였다 — 「TC-001 · 저장됨」. 011 이
 * 국면 띠의 이름 자리를 **입력칸**으로 만들면서 그 문장을 넣을 수 없게 됐다: 사용자가
 * 이름을 고치는 칸에 「· 저장됨」이 들어 있으면 그것까지 저장 이름이 된다.
 *
 * 그래서 상태를 갈라 낸다. **판정은 한 곳에 남는다** — `sessionTitle` 이 이 함수를
 * 부르므로 두 벌이 되지 않는다. 문구를 고치면 둘이 함께 바뀐다.
 */
export function sessionSaveState(input: {
  persisted: boolean;
  savedAt: string | null;
  hasUnsavedChanges: boolean;
}): "초안" | "저장됨" | "저장하지 않은 변경 있음" {
  const saved = input.persisted || input.savedAt !== null;
  if (!saved) return "초안";
  return input.hasUnsavedChanges ? "저장하지 않은 변경 있음" : "저장됨";
}

/**
 * 일시정지에서 멈춘 지점 (FR-138 · 재점검 N-06).
 *
 * `current_step_index` 는 **다음에 실행할 Step** 이다 (`execution/session.py`). 그것을
 * 그대로 `stepLabel()` 에 넘기면 5개를 녹화하고 멈춘 화면이 「Step 06 이후 정지」라고
 * 말한다 — 존재하지 않는 Step 번호다. 멈춘 지점은 **직전** Step 이다.
 *
 * `stepLabel` 은 옳고 인자가 틀렸던 것이므로, 변환을 다시 쓰지 않고 여기서 인덱스를
 * 옮긴 뒤 같은 함수를 지난다.
 */
export function pausedAfterLabel(nextIndex: number | null | undefined): string {
  const at = (nextIndex ?? 0) - 1;
  if (at < 0) return "첫 Step 실행 전 정지";
  return `${stepLabel(at)} 이후 정지`;
}

/**
 * 미리보기(미러) 상단 안내 (ui-contract §10 · FR-142·FR-146).
 *
 * 재점검 U-04-b: 전이 중과 실행 종료 후에도 「일시정지 · 브라우저 세션과 화면 상태를
 * 그대로 유지하고 있습니다」로 **단정했다.** 전이 중에는 아직 멈추지 않았고, 실행이
 * 끝난 뒤에는 일시정지가 아니다. 같은 화면의 배지는 이미 그 사실을 말하고 있었으므로
 * 한 화면이 두 가지를 주장했다.
 */
/**
 * **010 T004 — 창 존재를 전제한 문구 목록.**
 *
 * 010 이후 대상 브라우저는 창 없이 뜨는 것이 기본이고 (FR-352), 조작은 제품 화면 안
 * 미러에서 한다 (FR-314). 아래 넷은 001 이 「창이 항상 있다」를 전제하고 쓴 문구다.
 * 지우지 않고 **`window` 조작 위치의 문구로 옮긴다** — 사용자가 실제 창으로 전환했을
 * 때 그 문구는 여전히 참이고, 그때가 유일하게 참인 때다 (FR-350 · M-05).
 *
 * | 자리 | 문구 | 010 에서 |
 * |---|---|---|
 * | `mirrorNotice("manipulation")` | 「실제 브라우저 창에서 조작 중 · 이 영역은 관찰용이며 조작 대상이 아닙니다」 | `window` 위치의 문구로 (T037·T077) |
 * | `mirrorNotice("finished")` | 「브라우저 창은 아직 열려 있습니다」 | 창 없이 뜬 세션에서 거짓 → 「브라우저 세션은 아직 살아 있습니다」 (T037) |
 * | `mirrorEmptyMessage("observation")` | 「대상 브라우저 창은 이미 열려 있습니다」 | 같은 이유로 창을 언급하지 않게 (T037) |
 * | `mirrorEmptyMessage("manipulation")` | 「실제 브라우저 창에서 조작하세요」 | `window` 위치의 문구로 (T037·T077) |
 *
 * 조작 위치(`ControlSurface`)를 문구가 알아야 하므로, 위 함수들은 T037 에서 위치를
 * 인자로 받는다. 그전까지 이 표가 무엇을 옮길지의 목록이다.
 */

export type MirrorNoticePhase =
  | "manipulation"
  | "observation"
  | "pausing"
  | "paused"
  | "finished"
  | "terminated";

export interface MirrorNotice {
  /** 굵은 상태 이름. 배지와 같은 말을 쓴다. */
  title: string;
  /** 그 상태에서 참인 사실. 단정할 수 없으면 단정하지 않는다. */
  detail: string;
}

/**
 * 지금 조작이 어디서 이루어지는가 (010 · data-model §6).
 *
 * `mirror` 가 기본이고 `window` 는 사용자가 명시적으로 전환했을 때다 (FR-353).
 */
export type ControlSurface = "mirror" | "window";

/**
 * 미러 영역이 조작을 받는 동안의 보조 문구 (FR-320).
 *
 * 초점이 어디 있는지가 항상 분명해야 한다 — 사용자가 자기 키가 어디로 갔는지 모른 채
 * 두 번 누르게 만들어서는 안 된다.
 */
/**
 * 미러가 지금 키 입력을 받고 있다 (FR-320).
 *
 * **어느 쪽이 받는 상태인지 화면에서 구분되어야 한다.** 초점이 있을 때와 없을 때의 문구가
 * 갈리는 것이 그 구분이다 — 하나로 뭉개면 사용자는 자기 키가 어디로 갔는지 모른 채
 * 두 번 누른다.
 */
/**
 * 브라우저 요구의 종류 (010 data-model §4).
 *
 * 대상 브라우저가 사용자에게 요구하는 것 중 **페이지 화면이 아닌 것**이다.
 */
/**
 * 강등 상태의 경고 (010 FR-345·FR-353a).
 *
 * **`DISABLED_REASON` 에 두지 않는다.** 그 사전은 「이 조작을 지금 쓸 수 없는 이유」를
 * 담고, 강등은 조작을 **막지 않는다** — 1 FPS 로도 조작은 전달되고 다만 보고 있는 화면이
 * 낡았을 수 있다. 막아 버리면 막힌 사용자에게 남는 수단이 없어진다.
 *
 * 사실을 말하고 전환 수단을 같은 자리에 두는 것이 FR-353a 다. 그래서 이 문장은 비활성
 * 사유가 아니라 **활성 상태에 붙는 경고**이고, 자리도 그렇게 갈라 둔다.
 */
export const MIRROR_DEGRADED_WARNING =
  "1초에 한 장만 표시되고 있어 지금 조작은 의도한 곳에 닿지 않을 수 있습니다";

export type BrowserPromptKind =
  | "dialog.alert"
  | "dialog.confirm"
  | "dialog.prompt"
  | "file.choose"
  /** 제품이 대신 받을 수 없는 요구. 인증 요구 팝업 등 (FR-339) */
  | "unsupported";

export function promptTitle(kind: BrowserPromptKind): string {
  switch (kind) {
    case "dialog.alert":
      return "대상 페이지가 알립니다";
    case "dialog.confirm":
      return "대상 페이지가 확인을 요청합니다";
    case "dialog.prompt":
      return "대상 페이지가 입력을 요청합니다";
    case "file.choose":
      return "대상 페이지가 파일을 요청합니다";
    case "unsupported":
      return "제품 화면이 대신 받을 수 없는 요구입니다";
  }
}

/**
 * 요구에 딸린 설명. **문구가 비어 있을 때만 쓴다.**
 *
 * 대화상자의 문구는 대상 페이지가 정하고, 그것이 비어 있을 수 있다. 그때 아무것도
 * 그리지 않으면 사용자는 무엇을 고르는지 모른 채 버튼 둘을 만난다.
 */
export function promptDetail(kind: BrowserPromptKind): string {
  switch (kind) {
    case "dialog.alert":
      return "확인을 누르면 대상 페이지가 계속 진행합니다.";
    case "dialog.confirm":
      return "고른 결과가 대상 페이지에 전달됩니다.";
    case "dialog.prompt":
      return "입력한 값이 대상 페이지에 전달됩니다.";
    case "file.choose":
      return "이 기계에서 파일을 고르면 대상 브라우저에 전달됩니다.";
    case "unsupported":
      return "실제 브라우저 창으로 전환하면 처리할 수 있습니다.";
  }
}

/** 요구 화면의 조작 라벨. 컴포넌트에 문자열 리터럴을 두지 않는다 (007 T013). */
export const PROMPT_ACTIONS = {
  accept: "확인",
  /** **취소도 응답이다.** 보내지 않으면 대상 페이지가 계속 기다린다 (FR-339) */
  dismiss: "취소",
  /** 파일을 고르는 단추 (정본 `.btn.file`). 고른 이름은 옆 글자가 보여 준다 */
  choose: "파일 고르기",
  attach: "이 파일 보내기",
  useWindow: "실제 창에서 조작하기",
  textLabel: "대상 페이지에 보낼 값",
  fileLabel: "대상 페이지에 보낼 파일",
} as const;

export const MIRROR_KEYS_GO_TO_TARGET =
  "키 입력이 대상 브라우저로 가고 있습니다. 제품 화면 단축키를 쓰려면 미러 밖을 클릭하세요.";

export const MIRROR_FOCUS_HINT =
  "이 영역을 클릭하면 키 입력이 대상 브라우저로 갑니다. 다른 곳을 클릭하면 제품 화면이 받습니다.";

export function mirrorNotice(
  phase: MirrorNoticePhase,
  surface: ControlSurface = "mirror",
): MirrorNotice | null {
  switch (phase) {
    case "manipulation":
    case "paused":
      /*
        010 T037·T077 — **001 의 문구를 지우지 않고, 그것이 참인 상태를 좁혔다** (FR-350).

        「실제 브라우저 창에서 조작 중 · 이 영역은 관찰용이며 조작 대상이 아닙니다」는
        `window` 로 전환한 동안 여전히 정확하다. 001 이 틀렸던 것이 아니라, 그때는 그
        상태가 유일한 조작 상태였다 (M-05). 010 이 미러 조작을 열면서 상태가 둘이 됐고,
        문구도 둘이 된다.
      */
      if (surface === "window") {
        return {
          title: "실제 브라우저 창에서 조작 중",
          detail: "이 영역은 관찰용이며 조작 대상이 아닙니다.",
        };
      }
      return phase === "manipulation"
        ? {
            title: "이 화면에서 조작합니다",
            detail: "미러 영역을 클릭·스크롤·입력하면 대상 브라우저에 전달됩니다.",
          }
        : {
            title: "일시정지",
            detail:
              "브라우저 세션과 화면 상태를 그대로 유지하고 있습니다. 미러에서 직접 조작할 수 있습니다.",
          };
    case "pausing":
      return {
        title: "일시정지 중…",
        detail: "현재 Step 이 끝나면 멈춥니다. 아직 실행 중입니다.",
      };
    case "finished":
      return {
        title: "실행 종료",
        detail:
          // 010 FR-352 — 창이 기본이 아니게 되었으므로 「브라우저 창은 아직 열려
          // 있습니다」가 거짓일 수 있다. 참인 사실만 말한다 (T004 의 목록).
          "브라우저 세션은 아직 살아 있습니다. 마지막 화면을 표시합니다.",
      };
    case "observation":
      return { title: "읽기 전용", detail: "실행 중인 화면을 관찰합니다" };
    case "terminated":
      return null;
  }
}

/** 프레임을 한 장도 못 받은 미리보기의 안내 (FR-163 · 010 T037). */
export function mirrorEmptyMessage(
  phase: MirrorNoticePhase,
  surface: ControlSurface = "mirror",
): string {
  switch (phase) {
    case "observation":
      // 010 — 창을 언급하지 않는다. 창 없이 뜬 세션에서 거짓이 된다 (FR-352 · T004).
      return "대상 화면이 표시되기를 기다리고 있습니다. 대상 브라우저 세션은 이미 열려 있습니다.";
    case "manipulation":
      return surface === "window"
        ? "실제 브라우저 창에서 조작하세요. 이 영역은 관찰용입니다."
        : "대상 화면이 표시되기를 기다리고 있습니다. 화면이 오면 이 영역에서 바로 조작할 수 있습니다.";
    case "pausing":
      return "현재 Step 이 끝나기를 기다리고 있습니다. 멈추면 마지막 화면을 표시합니다.";
    case "paused":
      return "일시정지 중입니다. 마지막 화면을 표시합니다.";
    case "finished":
      return "실행이 끝났습니다. 마지막 화면을 받지 못했습니다.";
    case "terminated":
      return "세션이 종료되어 미러가 중단됐습니다.";
  }
}

/** 멈추기 전에 실행이 끝난 화면의 제목 (FR-146). */
export const FINISHED_WHILE_PAUSING_TITLE = "멈추기 전에 실행이 끝났습니다";

/** 결과 화면으로 가는 버튼. ui-contract §8 의 첫 번째 다음 행동이다. */
export const SHOW_RESULT_DETAIL = "결과 자세히 보기";

/**
 * 실패한 Step 을 건너뛰고 이어가는 별도 조작 (FR-137 · ui-contract §6-5).
 *
 * 「계속하기」와 **다른 버튼이어야 한다.** 같은 버튼이 실패를 조용히 지나가던 것이
 * U-05 였다. 라벨에 "건너뛰고" 를 박아 무엇을 포기하는지 누르기 전에 알게 한다.
 */
export const RESUME_SKIPPING_FAILURE = "실패한 Step 건너뛰고 계속";

/** 그 버튼 옆 보조 문구 (quickstart §3 S3-7). 결말이 달라진다는 사실을 미리 말한다. */
export function skipFailureNotice(failedIndex: number): string {
  return (
    `${stepLabel(failedIndex)} 을 건너뛰고 다음 Step 부터 이어갑니다. ` +
    `그 Step 에 걸려 있던 화면 상태가 없으므로 뒤따르는 Step 도 실패할 수 있고, ` +
    `이 실행의 결말은 「${outcomeLabel("partial_pass")}」이 됩니다.`
  );
}

/* ─── 007 통합 작업 화면 (T013 · contracts/ui-contract.md §5) ────────────────
 *
 * 국면 이름 · 조작 라벨 · 비활성 이유 · 해소 방법을 여기 둔다. 컴포넌트에 문자열
 * 리터럴을 두지 않는다.
 *
 * **왜 문구까지 한 곳인가.** 007 이 고치는 것 중 하나가 "같은 조작이 국면마다 다른
 * 라벨을 갖는" 것이다 — 실행 진입이 목록에서는 「실행」, 편집에서는 「▶ 실행」,
 * 결과에서는 「처음부터 실행」이었다 (S-07). 문구가 화면에 흩어져 있으면 그 어긋남을
 * 검사로 잡을 수 없다.
 */


/** 국면 이름. 화면 상단의 국면 표시에 그대로 쓴다 (FR-219). */
export const PHASE_LABEL: Record<Phase, string> = {
  composing: "만들기",
  recording: "녹화 중",
  ai_authoring: "AI 작성 중",
  takeover: "사람이 직접 조작",
  running: "실행 중",
  paused: "일시정지",
  /**
   * 검토 — 기록을 확인하고 고치고 저장한다 (2026-09-09).
   *
   * 이전에는 `paused` 국면의 라벨 예외로 `sessionPhaseLabel` 안에 문자열이 박혀 있었다.
   * 국면이 생겼으므로 사전이 갖는다 — 예외가 함수 안에 있으면 다음 사람이 사전에서
   * 찾지 못한다.
   */
  review: "검토",
  /** 실행 종료 — 결말을 보고, 다시 실행하거나 저장한다 */
  finished: "실행 종료",
  result: "결과",
  editing: "편집",
};

/**
 * 세션 국면의 국면 표시 (007 T091 걷기가 잡은 것 · FR-219 · 005 FR-141·U-20).
 *
 * **끝난 실행은 「실행 중」이 아니다.** `phaseOfSession()` 은 종료 상태(`completed`·
 * `failed`·`stopped`)를 `running` 으로 판정한다 — 그것은 옳다. 세션이 아직 열려 있고
 * 화면이 마지막 미러와 Step 목록을 그대로 보여 주므로, 사용자가 있는 위치는 여전히
 * 실행 국면이다.
 *
 * 그러나 **표시**는 다르다. 걷기(W-1)가 본 것은 국면 알약이 「실행 중」이라고 말하는
 * 옆에서 결말 요약이 「실패 · Step 06 에서 실패」라고 말하는 화면이었다. 한 화면이 두
 * 가지를 주장하는 것이 005 U-20 이고, 그것을 없애려고 어휘를 한 곳에 모았다.
 *
 * 판정을 고치지 않고 **표시만** 고치는 이유: 국면이 바뀌면 권한표가 통째로 갈린다.
 * 끝난 실행에서 무엇을 할 수 있는지는 지금 표가 정확히 말하고 있다(덮어쓰기 O5).
 */
export function sessionPhaseLabel(
  phase: Phase,
  state: { finished: boolean; review: boolean; pausing: boolean },
): string {
  /*
    **2026-09-09 — 예외 셋 중 둘이 국면이 됐다.**

    위 주석이 「판정을 고치지 않고 표시만 고친다」고 적은 판단은 오래 버티지 못했다.
    표시만 고친 상태에서 `running` 국면의 권한표가 끝난 세션에도 적용됐고, 그 표는
    「실행 중이어서 편집할 수 없습니다」를 11개 조작에 붙였다 — 라벨은 「실행 종료」인데
    사유는 「실행 중」이라 같은 화면이 다시 두 가지를 주장했다. 국면을 갈라야 풀린다.

    남는 예외는 **하나뿐이다** — 일시정지 전이 중(`pausing`). 그것은 국면이 아니라
    한 국면 안에서 몇 초 지나가는 사정이므로 라벨에서 처리하는 것이 맞다 (005 FR-143).
  */
  if (phase === "running" && state.pausing) return "일시정지 중…";
  return PHASE_LABEL[phase];
}

/**
 * 조작의 기본 라벨.
 *
 * 상황에 따라 바뀌는 것(`run.stop` 의 「중지」/「닫기」/「나가기」, `run.from` 의 시작
 * 지점)은 여기 기본형을 두고 전용 함수가 상황형을 만든다. **라벨이 바뀌는 것이 규칙을
 * 지키는 방법이다** — 같은 자리의 같은 라벨이 두 동작을 갖지 않게 한다 (FR-235 ·
 * 005 FR-147).
 */
export const ACTION_LABEL: Record<ActionId, string> = {
  /* ─── 016 구간 재녹화 (contracts/ui-contract.md §1-1) ─── */
  /**
   * **「브라우저가 열립니다」를 이름에 넣는다** (009 가 `browser.openAt` 에서 세운 규칙).
   *
   * R6 이 「채팅은 세션 안에서만 산다」를 정하면서 이 표시가 필수가 됐다 — 사용자가
   * 요약 하나 물으려다 브라우저가 뜨는 것을 예상할 수 있어야 한다.
   */
  "ai.rerecord": "AI 로 다시 만들기 (고른 Step 을 버림 · 브라우저 열림)",
  "ai.chat": "AI 에게 말하기",
  "ai.rerecordCommit": "확정",
  "ai.rerecordDiscard": "버리기",
  /* ─── 026 Step 수정 (contracts/ui-contract.md §2) ─── */
  /**
   * **「고른 Step 이 남는가」가 두 조작을 가르는 축이다** (026 FR-031).
   *
   * 둘 다 「AI 로 무언가 한다」이므로 이름만으로는 갈리지 않는다. 011 FR-235 가
   * 금지하는 것은 같은 일을 하는 자리가 둘인 것이고, 이 둘은 **결과가 정반대**다 —
   * 충돌하는 것은 규칙이 아니라 닮은 겉모습이며, 그래서 이름이 결과를 말한다.
   *
   * 그래서 `ai.rerecord` 의 이름도 함께 고쳤다. 한쪽만 말하면 대비가 서지 않는다.
   */
  "ai.stepEdit": "AI 에게 고쳐 달라기 (고른 Step 을 남김 · 브라우저 열림)",
  /**
   * **라벨이 「확정」·「버리기」가 아니다.**
   *
   * 016 의 재녹화 확정·버리기가 이미 그 낱말을 갖고 있고, 011 FR-235 는 한 라벨이 두
   * 조작을 갖지 않게 한다 (`LabelUniqueness.test.ts` 가 고정한다). 두 띠가 동시에
   * 뜨지 않더라도 **같은 말이 다른 일을 하면** 사용자는 자기가 무엇을 눌렀는지
   * 나중에 되짚을 수 없다.
   *
   * 「수정」을 앞에 붙이는 것이 자리와도 맞는다 — 이 버튼이 서는 곳이 「고치는 중」
   * 띠 안이다.
   */
  "ai.stepEditCommit": "수정 확정",
  "ai.stepEditDiscard": "수정 버리기",
  /* 029 — 다시 찾기. 「확정·버리기」와 말을 갈라 둔다: 이쪽은 AI 의 **제안**을 다룬다 */
  "ai.refind": "AI 로 다시 찾기",
  "ai.refindAccept": "제안 수락",
  "ai.refindReject": "다시 찾기 그만두기",
  "run.all": "처음부터 실행",
  "run.from": "이 Step 부터 실행",
  "run.fromHere": "이 Step 부터 이어 실행",
  "run.pause": "일시정지",
  "run.resume": "계속하기",
  "run.resumeSkipFailure": RESUME_SKIPPING_FAILURE,
  "run.stop": "중지",
  "run.pacing": "실행 속도",
  /**
   * 009 — 「에서」를 「앞에서」로 고쳤다.
   *
   * 이 조작은 그 Step 을 **실행하지 않고 그 앞에서** 멈춘다(`pause_before_index`). 「이
   * Step 에서 멈추기」는 그 Step 이 이미 수행된 뒤로 읽히고, 무엇을 끼워 넣을 수 있는
   * 자리인지가 뒤집힌다.
   */
  "browser.openAt": "브라우저 열어 이 Step 앞에서 멈추기",
  "session.open": OPEN_RUNNING_SESSION,
  /** 2회차 — 세션을 녹화 모드로 만든다. `step.recordStart` 와 다른 조작이다 */
  "record.start": "녹화 시작",
  "step.recordStart": "직접 조작으로 Step 추가",
  "step.recordStop": "기록 멈추기",
  "step.addNaturalLanguage": "자연어로 Step 추가",
  "step.addAssertion": "검증 추가",
  /** 009 FR-285 — 브라우저 없이 넣는다. 위 셋과 갈리는 유일한 추가 경로다 */
  "step.insertManual": "직접 입력으로 Step 추가",
  "step.select": "Step 상세 보기",
  "step.update": "Step 고치기",
  "step.markSensitive": "민감 값으로 지정",
  "step.repick": "요소 다시 집기",
  "step.delete": "Step 삭제",
  /*
    011 복수 삭제 (계약 §5). **`step.delete` 와 라벨이 갈린다** — 「Step 삭제」는 이 행
    하나이고, 아래 둘은 여러 개다. 라벨이 비슷하면 사용자는 어느 것이 무엇을 지우는지
    누르기 전에 알 수 없다.
  */
  "step.toggleSelection": "지울 대상으로 고르기",
  "step.selectAll": "전부 고르기",
  "step.deleteSelected": "고른 것 지우기",
  "step.deleteAfter": "이 뒤 전부 지우기",
  /**
   * 009 — `step.reorder`「순서 변경」을 개칭했다.
   *
   * 이전 이름은 별도 패널을 가리켰고 그 패널은 없어진다(FR-301). 이름이 두 방향을 뜻하는
   * 것처럼 읽히면서 실제로는 위로만 옮긴 것이 관찰 M-05 였다.
   */
  "step.moveUp": "위로 옮기기",
  "step.moveDown": "아래로 옮기기",
  "test.rename": "테스트 이름",
  "test.setStartUrl": "시작 주소",
  save: "저장",
  "save.overwriteStale": STALE_OVERWRITE_LABEL,
  "edits.revert": "변경 전부 되돌리기",
  "ai.compose": "지시문 쓰기",
  "ai.start": "AI 시작",
  "ai.chooseBlocked": "어떻게 할지 고르기",
  "artifact.select": "산출물 보기",
  "result.show": SHOW_RESULT_DETAIL,
  "nav.editStep": "이 Step 고치기",
  "nav.back": "목록으로",
  /* 010 미러 조작 (contracts/mirror-control.md §1) */
  "mirror.control": "미러에서 조작하기",
  "mirror.useWindow": "실제 창에서 조작하기",
  "tab.select": "탭 고르기",
};

/**
 * 비활성 이유 (ui-contract §3-5 의 조건 C1~C13 · §3-6 의 덮어쓰기 O1~O4).
 *
 * 키가 조건 번호인 이유는 계약과 코드가 같은 이름을 쓰게 하는 것이다. 문구를 고치면
 * 계약의 어느 줄인지 즉시 찾을 수 있다.
 */
/**
 * 손으로 넣는 Step 의 표시 이름 (009 FR-286 · research R6).
 *
 * **이 문구가 요청에 실려 나간다.** 화면이 미리보기에 쓰는 이름과 서버가 정의 파일에
 * 저장하는 이름이 같아야 하므로, 화면이 만들어 `spec.label` 로 보낸다 — 두 곳에서 각각
 * 만들면 저장 순간 이름이 바뀌는 것으로 보인다.
 *
 * 서버(`itb/domain/manual_step.derive_label`)에도 같은 규칙이 있지만 그것은 **`label` 이
 * 없이 온 요청**을 위한 것이다(다른 호출자·CLI). 이 저장소의 규칙은 「사용자에게 보이는
 * 문구는 화면이 정한다」이고(`LockedField.reason` 이 문구가 아니라 키인 것과 같은 근거),
 * 저장되는 값은 서버가 정한다 — 그 둘을 같게 만드는 방법이 **화면이 보내는 것**이다.
 */
export function manualStepLabel(spec: ManualStepSpec): string {
  const clip = (text: string, room: number) =>
    text.length <= room ? text : text.slice(0, Math.max(room - 1, 0)) + "…";
  switch (spec.kind) {
    case "navigate":
      return "주소로 이동 — " + clip(spec.url, 200 - "주소로 이동 — ".length);
    case "close_tab":
      return `탭 ${spec.tab ?? 0} 닫기`;
    case "assert_url":
      return "주소 검증 — " + clip(spec.url, 200 - "주소 검증 — ".length);
    case "assert_text":
      return "화면 텍스트 검증 — " + clip(spec.value, 200 - "화면 텍스트 검증 — ".length);
  }
}

/** 종류를 고르는 자리의 이름. 「무엇을 넣을 수 있는가」를 사용자 말로 적는다. */
export const INSERTABLE_KIND_LABEL: Record<InsertableKind, string> = {
  navigate: "주소로 이동",
  close_tab: "탭 닫기",
  assert_url: "주소 검증",
  assert_text: "화면 텍스트 검증",
};

/**
 * 요소를 지목해야 하므로 손으로 만들 수 없는 종류 (FR-287).
 *
 * **감추지 않는다.** 같은 자리에 비활성으로 두고 이유와 갈 길을 붙인다 — 그것이 이
 * 저장소가 「쓸 수 없는 조작」을 다루는 방식이다 (FR-234).
 */
export const BROWSER_ONLY_KIND_LABEL: Record<string, string> = {
  click: "클릭",
  fill: "입력",
  select: "선택",
  hover: "마우스 올리기",
  drag: "끌어놓기",
  /*
    2026-09-09 — `upload` 도 여기다. 파일 입력 요소를 지목해야 하므로 브라우저 없이는
    만들 수 없다 (헌법 원칙 IV). 손으로 넣는 목록(`ManualStepSpec`)에 넣지 않은 것도
    같은 근거다 — 그 유니온에는 `target` 을 받는 종류가 하나도 없다.
  */
  upload: "파일 올리기",
  /*
    023 — `press` 도 여기다. 키를 보낼 요소를 지목해야 하므로 브라우저 없이는 만들 수
    없다 (FR-051 — 포커스된 곳이 아니라 대상 요소에 보낸다). 손으로 넣는 목록에 넣지
    않은 것도 같은 근거다.
  */
  press: "키 입력",
};

export const BROWSER_ONLY_KIND_REASON =
  "요소는 살아 있는 화면에서만 지목할 수 있습니다";

/* ─── 011 복수 삭제 (계약 §5 · FR-381·FR-384·FR-385) ─────────────────────── */

/**
 * 고른 개수 (FR-381 · UC-011-17). 0개일 때도 문장을 낸다 — 자리를 비우면 「고를 수 있는
 * 것인지」가 화면에서 사라진다.
 */
export function deleteSelectionCount(count: number): string {
  return count === 0 ? "고른 것 없음" : `${count}개 고름`;
}

/**
 * 복수 삭제 확인 (FR-384 · UC-011-18). **개수와 범위를 둘 다 담는다.**
 *
 * 개수만 있으면 "11개" 가 어느 11개인지 알 수 없고, 범위만 있으면 그 사이에서 고르지
 * 않은 것이 몇 개인지 알 수 없다. 「이 뒤 전부」는 연속 구간이므로 둘이 일치하지만,
 * 체크로 고른 것은 띄어져 있을 수 있어 **둘이 다른 사실**이다.
 *
 * 겹침 대화상자를 쓰지 않는다 — 자리는 행 조작의 확인과 같은 규율을 따른다 (009 FR-302).
 */
export function deleteManyConfirm(indices: number[]): string {
  if (indices.length === 0) return "지울 것이 없습니다";
  const sorted = [...indices].sort((a, b) => a - b);
  const first = sorted[0]!;
  const last = sorted[sorted.length - 1]!;
  if (sorted.length === 1) return `${stepLabel(first)} 를 지웁니다`;
  const span = `${stepLabel(first)} ~ ${stepLabel(last)}`;
  // 연속 구간이면 범위가 곧 개수다 — 같은 사실을 두 번 적지 않는다.
  const contiguous = last - first + 1 === sorted.length;
  return contiguous
    ? `${span} · ${sorted.length}개를 지웁니다`
    : `${span} 사이에서 고른 ${sorted.length}개를 지웁니다`;
}

/**
 * 되돌릴 수 없는 복수 삭제 (011 FR-386).
 *
 * **세션에서만 붙는다.** 편집은 연산을 쌓았다가 저장할 때 보내므로 「변경 전부
 * 되돌리기」로 되돌아가고, 세션은 요청이 즉시 서버에 적용된다. 같은 확인 문구를 쓰면서
 * 이 사실을 말하지 않으면 사용자는 되돌릴 수 있다고 믿고 누른다.
 */
export const BULK_DELETE_IRREVERSIBLE = "되돌릴 수 없습니다";

/** 「이 뒤 전부」의 대상이 없다 (FR-385 · UC-011-19). **해소 방법을 달지 않는다** */
export const NO_STEPS_AFTER = "마지막 Step 입니다";

/** 고른 것이 없다 (FR-385). 체크를 해야 한다는 사실을 그 자리에서 말한다 */
export const NO_DELETE_SELECTION = "지울 Step 을 먼저 고르세요";

/* ─── 026 — 두 AI 입구의 잠금 사유 (FR-032 · contracts/ui-contract.md §2) ───
 *
 * **넷이 서로 다르다.** 선택 조건이 다르기 때문이다 — 재녹화는 연속 구간이면 되고
 * 수정은 하나여야 한다. 같은 문장을 쓰면 사용자는 어느 쪽을 만족시켜야 하는지 알 수
 * 없고, 그러면 두 조작을 나란히 둔 뜻이 없어진다.
 */

/** 재녹화 — 고른 것이 없다 */
export const NO_RERECORD_SELECTION = "다시 만들 Step 을 고르세요";
/** 재녹화 — 고른 것이 이어져 있지 않다 (016 FR-016) */
export const RANGE_NOT_CONTIGUOUS = "이어진 Step 을 고르세요";
/**
 * 수정 — 지목한 Step 이 없다.
 *
 * **「고르세요」가 아니라 「목록에서 누르세요」다** (2026-09-30 사용자 보고). 화면에는
 * 고르기가 둘이고(행 클릭 · 체크 칸) 이 조작이 보는 것은 앞의 것이다. 「고르세요」만
 * 말하면 사용자는 체크 칸을 켜 놓고도 왜 안 풀리는지 모른다.
 */
export const NO_STEP_EDIT_TARGET = "고칠 Step 을 목록에서 누르세요";
/** 수정 — 둘 이상 골랐다. `DISABLED_REASON.ONE_STEP_ONLY` 의 짧은 형태다 */
export const ONE_STEP_ONLY_TITLE = "한 번에 한 Step 만 고칠 수 있습니다";

/**
 * 026 FR-034 — Step 의 항목을 사람이 읽는 이름으로.
 *
 * 수정 띠가 「무엇이 바뀌었는가」를 말할 때 쓴다. 값을 통째로 보이면 띠가 목록이 되고,
 * 필드 이름 그대로 보이면 사용자가 `timeout_ms` 를 읽어야 한다.
 *
 * **목록에 없는 키는 그대로 보인다.** 새 필드가 생겼을 때 조용히 빠지는 것보다
 * 낯선 이름이 보이는 쪽이 낫다 — 빠지면 사용자는 바뀐 것이 없다고 읽는다.
 */
export const STEP_FIELD_LABEL: Record<string, string> = {
  label: "표시 이름",
  target: "대상 요소",
  drop_target: "놓을 위치",
  value: "입력값",
  assertion: "검증",
  timeout_ms: "제한 시간",
  url: "주소",
  keys: "누를 키",
  tab: "탭",
  file_name: "파일 이름",
  sensitive: "민감 표시",
};

/* ─── 013 테스트 복수 삭제 (contracts/ui-contract.md UC-013-04) ──────────── */

/**
 * 무엇을 몇 개 지우는가 (013 FR-430).
 *
 * **`deleteManyConfirm(indices)` 를 쓰지 않는다.** 그쪽은 Step **번호의 범위**를 말하는데
 * (「Step 3 ~ Step 7 · 5개」), 테스트는 **순서 없는 집합**이라 「범위」가 성립하지 않는다.
 * 억지로 한 부품에 넣으려면 가짜 인덱스를 만들어야 하고, 그러면 한쪽을 고칠 때 다른 쪽이
 * 깨진다 (013 research R7).
 *
 * 테스트를 가리키는 것은 번호가 아니라 **이름**이다. 그래서 이름을 쓴다. 다만 30개를 고른
 * 확인 문구에 이름 30개를 늘어놓으면 읽히지 않으므로 앞의 둘만 보이고 나머지는 센다 —
 * **개수와 무엇인지를 둘 다 말한다**는 요구는 그대로 지킨다.
 */
export function deleteTestsConfirm(names: string[]): string {
  if (names.length === 0) return "지울 테스트가 없습니다";
  if (names.length === 1) return `「${names[0]}」을(를) 지웁니다`;
  if (names.length === 2) return `「${names[0]}」 · 「${names[1]}」 2개를 지웁니다`;
  return `「${names[0]}」 · 「${names[1]}」 외 ${names.length - 2}개, 모두 ${names.length}개를 지웁니다`;
}

/** 되돌릴 수 있다는 사실 (013 FR-437b). **`BULK_DELETE_IRREVERSIBLE` 의 반대다.** */
export const TESTS_DELETE_REVERTIBLE = "휴지통으로 옮깁니다 · 되돌릴 수 있습니다";

/** 되돌리는 방법 (013 FR-437b · UC-013-05) */
export const TESTS_RESTORE_HINT =
  "되돌리려면 각 폴더의 .yaml 을 프로젝트의 tests/ 로 옮기세요.";

/* ─── 011 Step 별 스크린샷 (계약 §6 · FR-391·FR-393·FR-396b) ─────────────── */

/**
 * 스크린샷이 없는 사유 (UC-011-21).
 *
 * 「없습니다」 하나로 뭉개면 사용자는 제품이 못 찍은 것인지 자기가 못 볼 이유가 있는
 * 것인지 알 수 없다. 특히 민감 값 보호는 **실패가 아니므로**, 실패로 읽히면 사용자가
 * 없는 결함을 찾는다.
 *
 * ## 왜 둘뿐인가
 *
 * UC-011-21 은 상황을 넷으로 적었지만 **화면이 고르는 것은 둘뿐이다.** 나머지 둘은 다른
 * 방식으로 답한다 — 그 편이 문구보다 정확하다.
 *
 * | 상황 | 누가 답하는가 |
 * |---|---|
 * | 민감 값이 있어 남기지 않음 | **서버**가 `screenshot_note` 로 구체적인 문장을 준다 |
 * | 실행 대상이 아니었음 | **판 자체를 그리지 않는다** — 「없다」가 아니라 「해당 없다」다 |
 * | 촬영 실패 | `capture_failed` — 서버가 사유를 남기지 않았을 때의 바닥 |
 * | 이후 실행으로 대체 | `superseded` — 결과에는 경로가 있는데 파일이 사라졌다 |
 *
 * 화면이 고르지 않는 것을 사전에 남겨 두면, 다음 사람이 「이 분기는 언제 도는가」를
 * 코드에서 찾다가 못 찾는다.
 */
export type MissingShotReason = "capture_failed" | "superseded";

export const MISSING_SHOT_REASON: Record<MissingShotReason, string> = {
  capture_failed: "이 Step 의 화면을 남기지 못했습니다",
  superseded: "이후 실행으로 대체되어 이 실행의 화면은 남아 있지 않습니다",
};

/**
 * 서버가 준 사유가 있으면 그것을, 없으면 분류 문구를 쓴다.
 *
 * 서버 사유(`screenshot_note`)가 더 구체적이다 — 어떤 오류였는지를 담는다. 분류 문구는
 * 서버가 아무 말도 남기지 않은 경우의 바닥이다.
 */
export function missingShotText(
  note: string | null,
  reason: MissingShotReason,
): string {
  return note !== null && note.trim() !== "" ? note : MISSING_SHOT_REASON[reason];
}

/**
 * 저장의 전제 — 이름이 비었다 (005 FR-156).
 *
 * **`DISABLED_REASON` 에 두지 않는다.** 그 사전의 키는 국면 표와 덮어쓰기가 쓰는
 * 이름공간이고 `REASON_VISIBILITY` 가 키마다 보임/숨김을 정한다. 이것은 표가 아니라
 * **화면이 아는 사실**이며(이름칸에 무엇이 있는지는 표가 모른다) 언제나 `keep` 이다.
 */
export const SAVE_NEEDS_NAME = "테스트 이름을 입력하세요";

/**
 * 실행의 전제 — 아직 저장되지 않았다 (2026-09-09 · 사용자 보고).
 *
 * 「처음부터 실행」은 **저장된 정의로 새 세션을 연다.** 저장되지 않은 녹화 세션에는 그
 * 정의가 없어 눌러도 아무 일이 일어나지 않았고, 그 침묵이 사용자가 말한 「애매함」의
 * 한 조각이었다. 이 문장이 그 자리에서 순서를 말한다 — 녹화 → 저장 → 실행.
 */
export const RUN_NEEDS_SAVE = "저장한 뒤 실행할 수 있습니다";

/**
 * 편집으로 가는 전제 — 아직 저장되지 않았다 (2026-09-09 사용자 보고).
 *
 * 편집 화면은 **저장된 정의**를 읽는다. 저장하지 않은 기록을 두고 넘어가면 방금 만든
 * 것이 화면에서 사라지므로, 순서를 그 자리에서 말한다 — 저장 → 편집.
 */
export const EDIT_NEEDS_SAVE = "저장한 뒤 고칠 수 있습니다";

/**
 * 민감 값 지정의 전제 — 그 Step 이 입력값을 갖지 않는다 (FR-234).
 *
 * 언제나 `keep` 이다: 값을 갖는 Step 을 고르면 곧바로 풀린다. 문구를 사전으로 옮긴 것은
 * 2026-09-09 이며, 이유는 검사가 「화면에 나타나도 되는 사유」를 셀 수 있어야 하기
 * 때문이다 — 컴포넌트 안의 리터럴은 셀 수 없다.
 */
/**
 * 파일 이름에서 확장자를 꺼낸다 — **점 없이, 소문자로** (2026-09-09).
 *
 * 백엔드의 `itb.domain.step.extension_of` 와 **같은 규칙이다**: 마지막 점 뒤만 본다
 * (`보고서.tar.gz` → `gz`). 두 곳이 다르게 자르면 화면이 「xlsx 로 올립니다」라고 적고
 * 실제로는 다른 이름이 올라가는 상태가 된다.
 *
 * 값이 아니라 **판정**이므로 사전에 둔다 — 컴포넌트가 각자 자르면 그 규칙이 흩어진다.
 */
export function uploadExtension(fileName: string): string {
  const at = fileName.lastIndexOf(".");
  if (at <= 0 || at === fileName.length - 1) return "";
  return fileName.slice(at + 1).trim().toLowerCase();
}

/**
 * 파일 이름 칸 아래의 안내 (2026-09-09 사용자 보고).
 *
 * 사용자가 요구한 것은 확장자다 — 「실제 서비스에서는 확장자를 보는경우가 있기 때문」.
 * 그래서 이 문장은 **지금 이름에서 읽히는 확장자**를 말하고, 재실행이 무엇을 올리는지도
 * 함께 말한다. 내용이 비어 있다는 사실을 숨기면, 내용을 파싱하는 서버에서 실패했을 때
 * 사용자가 이유를 찾을 곳이 없다 (`step_executor._upload` 의 한계 주석과 같은 사실).
 */
export function uploadFileNote(fileName: string): string {
  const ext = uploadExtension(fileName);
  const kind = ext === "" ? "확장자 없는 파일" : `확장자 ${ext}`;
  return (
    `재실행은 이 이름 그대로 빈 파일을 올립니다 (${kind}). ` +
    "내용을 읽는 검증이 있으면 그 검증은 통과하지 못합니다."
  );
}

export const SENSITIVE_NO_VALUE =
  "이 Step 은 입력값을 갖지 않아 민감 값으로 지정할 것이 없습니다.";

export const DISABLED_REASON = {
  C1: "실행 중인 세션이 열려 있습니다",
  C2: "브라우저가 닫혔습니다",
  C3: "건너뛸 실패가 없습니다",
  /**
   * T041 실측 — 사람이 조작하는 동안 재생 속도는 **지금 실행에 쓰이지 않는다.**
   *
   * 이것은 조작을 막을 근거가 아니라 **라벨의 근거**다 (005 FR-174). 그래서 표의 TKO
   * 열은 `●` 이고, 이 문구는 조건이 거짓일 때가 아니라 컨트롤 라벨(「다음 실행 속도」)
   * 옆에서 쓰인다. 조건 키를 지우지 않는 이유는 계약 §3-5 의 번호가 코드와 같은 이름을
   * 갖게 하려는 것이다.
   */
  C4: "사람이 조작하는 동안에는 실행 속도가 적용되지 않습니다",
  C5: "실행 중인 세션이 없습니다",
  C6: "기록 중이 아닙니다",
  C7: EDIT_BLOCKED_BY_RUN,
  C8: "Step 이 없으면 저장할 수 없습니다",
  C9: "바꾼 것이 없습니다",
  C10: "정의 파일이 밖에서 바뀌지 않았습니다",
  C11: "고를 선택지가 없습니다",
  C12: "실행이 끝나면 볼 수 있습니다",
  C13: "아직 실행한 적이 없습니다",
  /**
   * C14 — 지시문이 비어 있다 (2회차 · ui-contract §3-5).
   *
   * 지금 `AiCompose.tsx` 의 `disabled={busy || instruction.trim() === ""}` 가 하던
   * 판정을 표로 옮긴 것이다. 화면이 스스로 판단하면 다른 화면이 같은 판단을 빠뜨린다.
   */
  C14: "지시문을 쓰면 시작할 수 있습니다",
  /**
   * C15 — 만드는 방법으로 AI 를 골랐다 (2회차 · 만들기 국면).
   *
   * 지시문 자리는 **방법을 고르기 전에도 있다.** 감추면 「AI 로 만들 때 지시문을 쓴다」는
   * 사실을 고른 뒤에야 알게 되고, 그것이 S-15 와 같은 종류의 결함이다 (FR-234).
   */
  C15: "「AI로 만들기」를 고르면 쓸 수 있습니다",
  /* ─── 016 구간 재녹화 (contracts/ui-contract.md §2) ─── */
  /** C16 — 아직 만들어진 Step 이 없다 (불변식 10) */
  C16: "아직 만들어진 Step 이 없습니다. 지시를 보내 Step 을 먼저 만드세요",
  /** C17 — 진행 중인 교체가 없다 */
  C17: "진행 중인 재녹화가 없습니다",
  /* ─── 026 Step 수정 ─── */
  /**
   * C18 — 확정할 수 없다.
   *
   * **실제로는 「이미 끝났다」뿐이다.** 016 의 C16(「만들어진 Step 이 없다」)과 뜻이
   * 다르며, 이쪽은 만든 것이 없어도 확정된다 (research R5).
   */
  C18: "이 Step 수정은 이미 끝났습니다",
  /** C19 — 진행 중인 수정이 없다 */
  C19: "진행 중인 Step 수정이 없습니다",
  /* ─── 029 다시 찾기 ─── */
  /** C20 — 요소를 찾지 못해 실패한 Step 이 아니다 (FR-011) */
  C20: "요소를 찾지 못해 실패한 Step 에만 쓸 수 있습니다 — 직접 고치거나 구간을 다시 녹화하세요",
  /** C21 — 아직 제안이 없다 */
  C21: "아직 제안이 없습니다",
  /** C22 — 진행 중인 다시 찾기가 없다 */
  C22: "진행 중인 다시 찾기가 없습니다",
  /**
   * 026 FR-003·FR-032 — **두 조작의 잠금 사유는 서로 달라야 한다.**
   *
   * 선택 조건이 다르기 때문이다: 재녹화는 연속 구간이면 되고 수정은 하나여야 한다.
   * 같은 문장이면 사용자는 어느 쪽을 만족시켜야 하는지 알 수 없고, 그러면 두 조작을
   * 나란히 둔 뜻이 없어진다.
   */
  ONE_STEP_ONLY: "한 번에 한 Step 만 고칠 수 있습니다. 고칠 Step 하나만 남기고 체크를 해제하세요",
  /**
   * 016 — 이미 세션이 열려 있다.
   *
   * 재녹화는 세션을 **만드는** 조작이므로 세션 안에서는 성립하지 않는다. 대신 그
   * 세션 안에서 대화로 진행하면 된다.
   */
  ALREADY_IN_SESSION: "이미 세션이 열려 있습니다. 이 세션 안에서 대화로 진행하세요",
  /**
   * 016 R6 — 채팅은 세션 안에서만 산다.
   *
   * 편집 국면의 대화 자리는 **보이되 잠긴다** (FR-234). 감추면 이 기능의 존재를 알
   * 방법이 없고, 그것이 감춰진 조작이다.
   */
  /**
   * 대화는 세션 안에서만 산다 (016 R6). 들어가는 길은 둘이고 **위치 기준이 먼저다**
   * (2026-09-11 사용자 보고) — 끼울 Step 을 골라 그 앞에서 멈추면 AI 가 거기에 끼운다.
   */
  NEEDS_SESSION:
    "AI 와 대화하려면 브라우저가 필요합니다. 끼울 Step 을 골라 「브라우저 열어 이 Step 앞에서 멈추기」로 열거나, 구간을 골라 「AI 로 다시 만들기」로 시작하세요",
  /**
   * 016 — 막혀 있을 때는 **답변 칸**이 답을 받는다.
   *
   * 초안은 이 자리를 `cond(C11)` 로 둬서 막힘일 때 대화 패널을 활성화했다. 그것은
   * 답변 입구를 둘로 만드는 것이고, ui-contract §3-1 이 금지하는 것("막힘은 대화
   * 패널이 그리지 않는다")과 같은 문서 안에서 충돌했다 (analyze F1).
   */
  USE_BLOCKED_ANSWER: "AI 가 막혀 있습니다. 위의 답변 칸에 알려 주세요",
  /* ─── 010 미러 조작 (contracts/mirror-control.md §1 런타임 덮어쓰기) ───
   *
   * 넷 다 **국면이 아니라 런타임 사정**이다. 국면 열에 적으면 한 국면이 빠지고, 빠진
   * 국면에서 화면은 쓸 수 없는 조작을 활성으로 그린다 — 이 파일이 이미 겪고 기록해 둔
   * 실수다 (O1 을 덮어쓰기로 둔 것과 같은 이유 · research R9).
   *
   * SC-516 이 요구하는 것은 「조작할 수 없는 모든 상황에서 사유를 읽을 수 있다」이며,
   * 조용히 아무 일도 일어나지 않는 경우가 0건이어야 한다. 아래 넷이 그 사유다.
   */
  /** O10 — 프레임을 한 장도 받지 못했다 (FR-333) */
  O10: "대상 화면을 아직 받지 못했습니다. 화면이 표시되면 조작할 수 있습니다",
  /**
   * O11 — 프레임이 끊겼다 (FR-346).
   *
   * **「화면이 멈춘 것」과 「페이지가 멈춘 것」을 구분해 말한다.** 둘을 뭉개면 사용자는
   * 대상 앱이 죽은 줄 알고 세션을 버린다.
   */
  O11: "화면이 끊겼습니다. 대상 페이지가 멈춘 것이 아니라 표시가 멈춘 것입니다",
  /** O12 — 조작 통로가 아직 붙지 않았다 */
  O12: "조작 통로가 준비되지 않았습니다",
  /** O13 — 실제 창에서 조작 중이다. 미러는 그때 관찰용이다 (FR-350) */
  O13: "지금은 실제 브라우저 창에서 조작하고 있습니다",
  /*
    창을 띄울 수 없는 환경의 문구는 **여기 두지 않는다** (FR-351 · 010 T092).

    그 판정은 서버만 할 수 있고(운영체제·표시 서버의 사정이다), 서버는 거절에 사유와
    다음 행동을 실어 보낸다. 화면이 같은 뜻의 문구를 따로 가지면 둘이 갈리고, 갈린 날
    사용자는 서버가 말한 것과 다른 문장을 읽는다.

    이 주석을 남기는 이유는 「왜 여기 없는가」가 다음 사람에게 보이게 하기 위해서다 —
    빠진 것과 두지 않기로 한 것은 다르다.
  */
  O1: "실행을 준비하는 중…",
  O2: "요청을 보내는 중…",
  O3: "브라우저 세션이 유실됐습니다",
  O4: "Step 이 없습니다",
  O5: "실행이 이미 끝났습니다",
  O6: "정지되면 할 수 있습니다. 현재 Step 이 끝나기를 기다리고 있습니다",
  O7: "실패한 Step 이 있어 이어서 갈 수 없습니다",
  O8: "중지하는 중…",
  /** O9 — 건너뛸 실패가 없다. 조건 C3 과 같은 사실을 덮어쓰기로 본 것이다 (§3-6). */
  O9: "건너뛸 실패가 없습니다",
  /**
   * O14 — 확정되지 않은 교체는 저장되지 않는다 (016 FR-029 · 2026-09-11 사용자 보고).
   *
   * 서버의 거절 문장(`sessions.py` `save`)과 **같은 사실**을 말한다 — 눌러서 받는
   * 409 의 문장과 미리 보는 사유가 다르면 사용자는 둘이 다른 문제인지 확인하느라 멈춘다.
   * 양쪽 길을 다 적는다: 해소 링크는 확정 하나를 가리키지만, 버리기도 정당한 선택이다.
   */
  O14: "교체가 끝나지 않아 저장할 수 없습니다. 「확정」으로 끝내거나 「버리기」로 되돌리세요",
  /** 국면 자체가 그 조작을 허용하지 않는 경우. 조건이 아니라 국면의 성질이다. */
  RUNNING_NO_EDIT: EDIT_BLOCKED_BY_RUN,
  /**
   * 실행이 **끝난** 세션 — 편집이 닫혔다 (2026-09-09 · 국면 `finished`).
   *
   * **`RUNNING_NO_EDIT` 과 갈라야 했다.** 끝난 세션도 `running` 국면으로 판정되던 동안
   * 편집 조작 11개가 「실행 중이어서 편집할 수 없습니다 → 일시정지」를 달고 있었다.
   * 실행은 끝났고 그 「일시정지」는 화면에 없다 — 화면이 두 번 거짓을 말한 것이다.
   *
   * 해소 방법은 **저장**이다. 서버가 이 상태에서 받는 편집 명령은 없지만 저장은 받는다
   * (`sessions.py` 의 `save` 는 상태 전이를 거치지 않는다). 저장하면 목록에서 편집으로
   * 들어가 고칠 수 있고, 그것이 이 화면에 실제로 있는 다음 걸음이다.
   */
  RUN_FINISHED_NO_EDIT: "실행이 끝나 고칠 수 없습니다. 저장한 뒤 편집에서 고치세요",
  RESULT_NO_EDIT: "끝난 실행의 기록은 고칠 수 없습니다",
  NEEDS_BROWSER: "살아 있는 브라우저가 필요합니다",
  NEEDS_PAUSE: "실행을 멈춘 뒤에 할 수 있습니다",
  AI_RUNNING: "AI 가 수행하는 동안에는 할 수 없습니다",
  /**
   * 지시문은 **기록**이다 (001 FR-063·FR-064 · 006 의 결정).
   *
   * 저장되지 않고 실행 대상도 아니다. 「끝난 실행의 기록은 고칠 수 없습니다」로 뭉개면
   * 사용자는 "언젠가 고칠 수 있는 것" 으로 읽는다 — 그런 때는 없다.
   */
  AI_INSTRUCTION_RECORD:
    "이 문장은 기록일 뿐 실행 대상이 아닙니다. 다시 돌릴 때는 Step 만 실행합니다",
  NO_SESSION: "브라우저 세션이 없습니다",
  /**
   * 시작 주소처럼 **세션이 다룰 수 없는** 테스트 속성.
   *
   * 세션의 편집 경로(`/api/sessions/{id}/steps`)는 Step 만 다루고, 시작 주소는 정의
   * 파일의 속성이다. 세션이 이미 그 주소로 이동한 뒤이므로 도중에 바꾸는 것은 뜻이
   * 없다. 그래서 해소 방법은 「브라우저 열기」가 아니라 **중지**다 — 세션을 끝내야
   * 편집 국면에 갈 수 있다.
   *
   * 이 이유 키가 따로 있는 까닭은 T012 의 검사가 잡아냈기 때문이다. 처음에는
   * 「브라우저가 필요합니다 → 브라우저 열어 Step nn 에서 멈추기」로 적었는데, 일시정지
   * 국면에는 그 조작이 **이미 충족되어 존재하지 않는다.** 화면에 없는 조작을 지시하는
   * 것이 006 E-03 이었다.
   */
  EDIT_AFTER_SESSION: "세션을 끝낸 뒤 편집에서 바꿀 수 있습니다",
  /**
   * 만들기 국면 — 아직 아무것도 시작하지 않았다 (2회차 · FR-260).
   *
   * Step 조작 전부의 이유다. **자리를 감추지 않는 것이 요점이다** — 목록이 0개여도
   * 자리를 지키고(FR-260), 그 자리의 조작이 왜 지금 안 되는지와 어떻게 하면 되는지가
   * 함께 있어야 한다. 「조작이 어디에 쌓이는지 시작하기 전에 보인다」가 S-15 의 수정이다.
   */
  NOT_STARTED_YET: "아직 시작하지 않았습니다. 시작하면 Step 이 여기 쌓입니다",
  /**
   * 만들기 국면의 테스트 이름 (2회차 · FR-258a).
   *
   * **이름 입력을 만들기 국면으로 옮기지 않는다.** 지금 제품은 저장 시점(일시정지
   * 국면)에 이름을 정하고, 옮기는 것은 새 조작이므로 범위 밖이다. 자리는 남기고 이유를
   * 붙인다 — 감추면 「만들기에는 이름이 없는 것」으로 읽힌다.
   */
  NAME_ON_SAVE: "저장할 때 이름을 정합니다",
  /** 만들기 국면 — 저장할 정의가 아직 없다 (2회차). */
  NOTHING_TO_SAVE_YET: "아직 저장할 것이 없습니다. 먼저 Step 을 만드세요",
} as const;

export type DisabledReasonKey = keyof typeof DISABLED_REASON;

/**
 * 「해당 없음」의 근거 (ui-contract §4-2 의 닫힌 목록).
 *
 * `–` 를 쓸 수 있는 경우는 셋뿐이다. 근거 없이 조작을 그리지 않으면 그것은 **감춘
 * 조작**이며 FR-234 위반이다.
 */
export const NOT_APPLICABLE_REASON = {
  /** N1 이미 충족됨 — 그 조작의 목적이 이 국면에서 이미 이루어져 있다 */
  N1: "이미 충족되어 있습니다",
  /** N2 대상이 없음 — 그 조작이 다룰 대상이 이 국면에 존재하지 않는다 */
  N2: "이 국면에는 그 대상이 없습니다",
  /** N3 세션이 없음 — 세션 명령인데 이 국면에는 세션이 없다 */
  N3: "세션 명령이며 이 국면에는 세션이 없습니다",
} as const;

export type NotApplicableKey = keyof typeof NOT_APPLICABLE_REASON;

/**
 * 중지 계열 버튼의 라벨 (005 FR-147 · U-08).
 *
 * 같은 위치의 같은 라벨이 두 동작을 갖지 않게 하는 장치다. 끝난 실행에서 이 버튼은
 * 실행을 멈추는 것이 아니라 세션을 정리하고 화면을 떠나는 것이다.
 */
export function stopLabel(input: {
  finished: boolean;
  pending: boolean;
  review: boolean;
}): string {
  if (input.pending) return "중지 중…";
  if (input.review) return "나가기";
  if (input.finished) return "닫기";
  return ACTION_LABEL["run.stop"];
}

/**
 * 결과가 그때의 정의와 어긋났다는 알림 (007 FR-254 A5 · research R3).
 *
 * 결과 스냅샷에는 Step DSL 이 없어 통합 Step 행의 구조 정보를 **현재 정의**에서 끌어온다.
 * `step_id` 매칭이 실패하면 그 사이에 정의가 바뀐 것이고, 사용자는 지금 보고 있는 대상
 * 요약이 그때의 것이 아님을 알아야 한다. **지금은 알 방법조차 없다.**
 */
export function resultDefinitionDrift(unmatchedCount: number): string {
  return (
    `이 결과 이후 정의가 바뀌었습니다 — Step ${unmatchedCount}개가 지금 정의에 없습니다. ` +
    `결말과 소요 시간은 그때의 기록이고, 동작 종류·대상 요약은 지금 정의를 보여줍니다.`
  );
}

/**
 * 통합 Step 행의 결말 표식 라벨 (007 T015 · research R4 · FR-225·FR-226).
 *
 * `stepOutcomeLabel` 과 **다른 함수인 이유**: 그것은 생성 타입
 * (`run-result.d.ts` 의 `pass|fail|skipped|not_run`)을 받고, 이것은 화면의 표시 값
 * (`components/workbench/model.ts` 의 `StepOutcome`)을 받는다. 표시 값에는 저장되지
 * 않는 상태(`running`·`pending`·`recorded`)가 있다.
 *
 * **「기록됨」이 「통과」와 다른 값인 것이 이 라운드의 수정이다.** AI 작성 화면은 Step
 * 행의 결말 자리에 **항상 체크 표식**을 그렸다 (S-09) — 결말을 모르는 국면인데 통과처럼
 * 보였다. 005 가 `skipped`(건너뜀)와 `not_run`(미실행)을 `pending` 에서 갈라낸 것과
 * 같은 종류의 구별이다 (U-21).
 *
 * **색·형태만으로 구분하지 않는다.** 이 라벨이 표식과 항상 함께 있다 (005 FR-141·FR-151).
 */
export function displayOutcomeLabel(outcome: WorkbenchStepOutcome): string {
  switch (outcome) {
    case "pass":
      return "통과";
    case "fail":
      return "실패";
    case "running":
      return "실행 중";
    case "pending":
      return "대기";
    case "skipped":
      return "건너뜀";
    case "not_run":
      return "미실행";
    case "recorded":
      return "기록됨";
  }
}

/** 그 결말이 **재생 통과**를 뜻하는가. 「기록됨」은 아니다 (FR-225). */
export function meansPassed(outcome: WorkbenchStepOutcome): boolean {
  return outcome === "pass";
}

// ─── 어긋난 검증과 그 분류 (020 FR-013·FR-014·FR-019·FR-022) ─────────────────
//
// **화면이 이 문구를 직접 만들지 않는다.** 결말 어휘가 화면마다 갈렸던 U-20 이
// 정확히 그렇게 생겼다 — 같은 것을 배지는 「완료」로, 요약 바는 `PASS` 로 불렀다.
// 어긋남은 세 화면(Step 목록·Step 상세·실행 결과)에 나오므로 같은 위험이 있다.

/** Step 목록 행의 결함 후보 칩 (FR-014). */
export const MISMATCH_CHIP = "결함 후보";

/**
 * 결함 후보 칩의 설명. 「제품이 결함이다」라고 말하지 않는다.
 *
 * 제품은 **기대와 달랐다는 사실만** 기록한다. 그것이 제품 결함인지 지시문 오류인지는
 * 사람이 판단한다 (spec Assumptions).
 */
export const MISMATCH_HINT = "작성 시점에 이 검증이 통과하지 않았습니다";

/** Step 상세의 두 칸 이름. */
export const EXPECTED_LABEL = "기대값";
export const OBSERVED_LABEL = "작성 시점 화면";
export const OBSERVED_TRUNCATED = "(길어서 뒷부분을 잘랐습니다)";

/** 표시를 걷어내는 조작 (FR-027). */
export const CLEAR_MISMATCH_LABEL = "결함 후보 표시 걷어내기";
export const CLEAR_MISMATCH_HINT =
  "이후 이 검증이 실패하면 회귀로 분류됩니다. 기록도 함께 사라집니다.";

/**
 * 검증 종류와 비교 방식의 한국어 문구 (021 FR-023).
 *
 * ## 왜 여기 모으는가
 *
 * 021 이전 Step 목록은 종류를 **영문 원문으로 찍고 비교 방식을 아예 보이지 않았다.**
 * 그래서 「`오류` 가 있어야 한다」와 「`오류` 가 없어야 한다」가 목록에서 **똑같이
 * 보였다.** 정반대 뜻의 두 Step 을 구별할 수 없는 것은 표시 문제가 아니라 결함이다.
 *
 * 폼·목록·상세가 각자 문구를 만들면 같은 검증이 화면마다 다르게 불린다 — 이 파일이
 * 처음부터 막으려던 것이 그것이다.
 */
export const ASSERTION_KIND_LABEL: Record<AssertionKind, string> = {
  visible: "요소가 보인다",
  hidden: "요소가 없거나 보이지 않는다",
  enabled: "요소를 조작할 수 있다",
  disabled: "요소를 조작할 수 없다",
  text: "텍스트",
  value: "입력값",
  url: "주소",
};

/** 검증 종류를 고를 때 읽는 짧은 설명. */
export const ASSERTION_KIND_HINT: Record<AssertionKind, string> = {
  visible: "대기 시간 안에 나타나고 보이면 통과",
  hidden: "처음부터 없던 경우와 사라진 경우 모두 통과",
  enabled: "누르거나 입력할 수 있으면 통과. 대상이 없으면 실패한다",
  disabled: "잠겨 있으면 통과. 대상이 없으면 실패한다 — 없는 것은 비활성이 아니다",
  text: "대상을 비우면 화면 전체가 대상",
  /*
    **텍스트 검증과의 차이를 직접 말한다** (023).

    「입력값을 본다」만 쓰면, 입력 칸에 텍스트 검증을 고르려던 사람이 자기가 무엇을
    잘못 고르는지 알 수 없다. 이 기능이 고치는 실수가 정확히 그것이므로, 두 항목이
    나란히 있는 이 자리에서 차이를 말해야 한다.
  */
  value: "입력 칸·선택 목록에 담긴 값. 화면에 보이는 글자가 아니다",
  url: "요소를 찾지 않는다",
};

/** 비교 방식 (021 — 부정 둘이 늘었다). */
export const MATCH_MODE_LABEL: Record<MatchMode, string> = {
  equals: "같다",
  contains: "포함한다",
  not_equals: "같지 않다",
  not_contains: "포함하지 않는다",
};

/** 부정 비교인가. 화면 여러 곳이 같은 판단을 해야 한다. */
export function isNegatedMatch(match: MatchMode): boolean {
  return match === "not_equals" || match === "not_contains";
}

/** 값을 비교하는 종류인가 — 비교 방식을 고를 수 있는 것도 이것들뿐이다 (023: 셋). */
export function comparesValue(kind: AssertionKind): boolean {
  return kind === "text" || kind === "url" || kind === "value";
}

/**
 * 선택 목록을 대상으로 한 입력값 검증에서 읽어야 할 것 (023 FR-033).
 *
 * `<select>` 의 값은 **선택된 항목의 내부 식별자**다 — 화면에 `분석` 이 보여도 값은
 * `analysis` 다 (실측 확인, research R8a). 이것을 모르면 화면에서 읽은 글자를 적고
 * 실패한 뒤 이유를 찾지 못한다.
 *
 * **경고가 아니라 조언의 문체로 쓴다.** 잘못된 것이 아니라 알아야 할 것이다 — 021 의
 * 관찰 기간 안내와 같은 성격이다.
 */
export const SELECT_VALUE_NOTE =
  "선택 목록은 화면에 보이는 항목 이름이 아니라 그 항목의 내부 식별자를 비교합니다. " +
  "예를 들어 화면에 「분석」이 보여도 값은 analysis 일 수 있습니다.";

/**
 * 입력 칸에 텍스트 검증을 고른 사람이 읽어야 할 것 (023 FR-030).
 *
 * **막지 않는다** — 이미 저장된 정의에 그런 조합이 있고, 거절로 바꾸면 그 테스트가
 * 열리지 않는다. 알리기만 한다.
 */
export const TEXT_ON_INPUT_NOTE =
  "입력 칸은 텍스트로 관찰하면 값이 들어 있어도 언제나 빈 문자열입니다. " +
  "칸에 담긴 값을 보려면 「입력값」 검증을 쓰세요.";

/**
 * 부정 비교를 고른 사람이 읽어야 할 것 (021 FR-026).
 *
 * 제한 시간의 뜻이 긍정과 다르다 — 상한이 아니라 **관찰 기간**이다. 그 사실을 모르면
 * 두 가지를 오해한다: 왜 이 검증만 오래 걸리는지, 그리고 기간 뒤에 나타나는 것은 왜
 * 잡히지 않는지.
 */
export const NEGATED_MATCH_NOTE =
  "제한 시간 동안 이 조건이 유지되는지 지켜봅니다. 그래서 통과할 때도 제한 시간을 " +
  "모두 씁니다. 기간이 끝난 뒤에 나타나는 것은 잡지 못하므로, 화면이 준비되었는지 " +
  "확인하는 검증을 앞에 두면 좋습니다.";

/**
 * 검증 조건 한 줄 요약. 목록·상세·폼이 같은 문장을 쓴다.
 *
 * **비교 방식이 반드시 들어간다.** 그것이 빠지면 긍정과 부정이 같아 보인다.
 */
export function assertionSummary(assertion: {
  kind: AssertionKind;
  match: MatchMode;
  value?: string | null;
}): string {
  if (!comparesValue(assertion.kind)) return ASSERTION_KIND_LABEL[assertion.kind];
  const subject =
    assertion.kind === "text" ? "텍스트" : assertion.kind === "value" ? "입력값" : "주소";
  const value = assertion.value ?? "";
  return `${subject}가 ${JSON.stringify(value)}를 ${MATCH_MODE_LABEL[assertion.match]}`;
}

/** 실행 결과의 검증 분류 (FR-018). */
export function assertionClassLabel(
  klass: AssertionClass | null | undefined,
): string | null {
  switch (klass) {
    case "regression":
      return "회귀";
    case "known_defect":
      return "알려진 결함";
    case "resolved":
      return "해소됨";
    default:
      // **모르는 값은 표시하지 않는다.** 결말 어휘와 다른 판단이다 — 그쪽은 보수적
      // 기본값(실패)이 안전하지만, 여기서 아무 분류나 붙이면 사용자가 없는 회귀를
      // 찾는다.
      return null;
  }
}

/** 분류의 설명. 사용자가 무엇을 해야 하는지까지 말한다. */
export function assertionClassHint(
  klass: AssertionClass | null | undefined,
): string | null {
  switch (klass) {
    case "regression":
      return "작성 시점에는 통과했는데 지금 실패합니다";
    case "known_defect":
      return "작성 시점부터 실패하던 검증입니다";
    case "resolved":
      return "작성 시점에 어긋났는데 이번에는 통과했습니다 — 표시를 걷어낼 수 있습니다";
    default:
      return null;
  }
}

/**
 * 분류의 색 역할. **회귀가 가장 강하다** (FR-020).
 *
 * `해소됨` 을 `success` 로 두지 않는 이유: 그 실행에서 통과한 것은 맞지만, 사용자가
 * 할 일(표시 걷어내기)이 남아 있다. 초록으로 칠하면 끝난 것으로 읽힌다.
 */
export function assertionClassTone(
  klass: AssertionClass | null | undefined,
): OutcomeTone {
  switch (klass) {
    case "regression":
      return "danger";
    case "known_defect":
      return "warn";
    case "resolved":
      return "neutral";
    default:
      return "unknown";
  }
}

/**
 * 분류가 실린 실행 결과 행. 이 모듈이 필요로 하는 것은 그 한 칸뿐이다.
 *
 * **칸이 아예 없을 수 있다.** 020 이전에 저장된 결과 파일에는 이 필드가 없다 — 생성된
 * 타입이 필수로 표기하더라도(직렬화 스키마의 규칙) 옛 파일에서 오는 값은 `undefined`
 * 다. 그래서 여기서는 선택으로 받는다.
 */
export interface ClassifiedStepResult {
  readonly assertion_class?: AssertionClass | null;
}

/**
 * 분류별 건수. **0건인 분류는 열쇠 자체가 없다.**
 *
 * 백엔드의 `counts_by_class` 와 같은 규칙이다. 두 곳에 있는 이유는 화면이 결과 파일을
 * 직접 읽기 때문이고, 두 곳이 같은 규칙을 갖도록 **세는 자리를 여기 하나로** 둔다 —
 * 화면마다 세면 한 곳이 0건을 0으로 되살린다.
 */
export function countAssertionClasses(
  results: readonly ClassifiedStepResult[] | null | undefined,
): Partial<Record<AssertionClass, number>> {
  const counts: Partial<Record<AssertionClass, number>> = {};
  for (const r of results ?? []) {
    const k = r.assertion_class;
    if (k != null) counts[k] = (counts[k] ?? 0) + 1;
  }
  return counts;
}

/**
 * 실행 결과의 검증 요약줄 (FR-019).
 *
 * **0건인 분류는 싣지 않는다.** 없는 것을 0으로 표시하면 읽을 것이 늘기만 한다.
 *
 * 순서는 **회귀 먼저**다 (FR-020). 사용자가 먼저 봐야 할 것이 앞에 온다.
 */
export function assertionClassSummary(
  counts: Partial<Record<AssertionClass, number>> | null | undefined,
): string | null {
  if (counts == null) return null;
  const order: AssertionClass[] = ["regression", "known_defect", "resolved"];
  const parts = order
    .filter((k) => (counts[k] ?? 0) > 0)
    .map((k) => `${assertionClassLabel(k)} ${counts[k]}`);
  return parts.length > 0 ? parts.join(" · ") : null;
}

/**
 * 작성이 끝난 뒤의 결함 후보 안내 (FR-013).
 *
 * **0건이면 아무 말도 하지 않는다.** 「결함 후보 0건」은 사용자가 읽을 이유가 없는
 * 문장이고, 그것을 띄우면 정상 완료가 경고처럼 보인다.
 */
export function mismatchNotice(count: number | null | undefined): string | null {
  if (count == null || count <= 0) return null;
  return `검증 ${count}건이 기대와 달라 결함 후보로 기록됐습니다. 목록에서 확인하세요.`;
}

/**
 * 제품 동작 불일치로 막혔을 때의 안내 (020 FR-024).
 *
 * **사람이 알려 줄 것이 없다는 사실 자체를 말한다.** 「AI 가 무엇을 모른다」와
 * 「제품이 기대와 다르게 동작한다」는 사용자가 할 일이 정반대다 — 앞은 한 문장을
 * 쓰면 풀리고, 뒤는 제품을 고치거나 사람이 이어받아야 한다.
 */
export const PRODUCT_MISMATCH_NOTE =
  "제품이 지시문과 다르게 동작해 막혔습니다. 알려 줄 것이 있는 막힘이 아니므로 " +
  "답변 칸을 열지 않습니다 — 직접 이어받거나 결함을 고친 뒤 다시 시도하세요.";

/**
 * 예산이 떨어져 멈췄을 때의 안내 (022 FR-012·FR-013).
 *
 * **「막혔다」가 아니라 「예산이 떨어졌다」로 읽혀야 한다.** AI 가 길을 잃은 것이
 * 아니라 한 번에 할 수 있는 양을 다 쓴 것이고, 이어가면 진행된다 — 그래서
 * `PRODUCT_MISMATCH_NOTE` 와 **정반대의 말**을 한다. 그쪽은 「이어가도 소용없다」이고
 * 이쪽은 「이어가면 된다」이다.
 */
export const BUDGET_EXHAUSTED_NOTE =
  "AI 가 한 번에 할 수 있는 양을 다 썼습니다. 막힌 것이 아니므로 이어서 계속할 수 " +
  "있습니다 — 알려 줄 것이 없는 멈춤이라 답변 칸을 열지 않습니다.";

/** 예산 소진 안내의 제목. 「AI 가 막혔습니다」를 대신한다 (022 FR-012). */
export const BUDGET_EXHAUSTED_TITLE = "여기까지 했습니다";

/**
 * 얼마나 썼는지 (022 FR-017·FR-019).
 *
 * **두 수를 한 줄에 둔다.** 「87번 움직여 Step 12개」가 판단에 쓰이는 형태이고,
 * 따로 두면 사용자가 둘을 머릿속에서 붙여야 한다.
 */
export function budgetUsageLine(
  totalCalls: number | null | undefined,
  stepCount: number | null | undefined,
): string | null {
  if (totalCalls == null) return null;
  const steps = stepCount ?? 0;
  return `지금까지 ${totalCalls}번 움직여 Step ${steps}개를 만들었습니다.`;
}

/**
 * 이어갔는데 진전이 없었다 (022 FR-020·FR-021).
 *
 * **막지 않고 말만 한다.** 사실을 알리는 것이 이 문장의 전부이고, 더 할지는 사용자가
 * 정한다 — 헛도는 것과 오래 걸리는 것을 제품이 구별할 수 없기 때문이다.
 *
 * `null`(판정 불가, 첫 시도)과 `true` 에는 아무 말도 하지 않는다. 「진전 있음」을
 * 굳이 말하면 정상 진행에 잡음이 된다.
 */
export function stalledNotice(madeProgress: boolean | null | undefined): string | null {
  if (madeProgress !== false) return null;
  return "직전에 이어간 뒤로 새 Step 이 생기지 않았습니다. 같은 자리를 맴돌고 있을 수 있습니다.";
}
