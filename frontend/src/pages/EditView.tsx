import { ToolPanel } from "../ui/ToolPanel";
/**
 * 편집 국면의 **어댑터** (007 T052~T054 · FR-217·FR-230·FR-237).
 *
 * 007 이전에는 `TestDefinition.tsx` 였고, **일곱 국면 중 껍데기 자체가 다른 유일한
 * 화면**이었다 — 다른 화면은 기준 폭 1440 아트보드 + 60px 헤더인데 이것만 최대 폭
 * 1080 의 가운데 정렬 본문이고 헤더·경로·상태 표시가 없었다 (S-06). Step 상세도
 * 혼자만 목록 아래 인라인으로 펼쳤다 (S-05).
 *
 * 이제 껍데기와 Step 상세를 나머지 국면과 공유한다. **행동은 그대로다.**
 *
 * ## 초안은 편집 연산 목록이다 (006 research R3)
 *
 * 화면이 편집 **결과**를 서버에 보내면 "어느 Step 종류가 값을 갖는가" 같은 판정이 여기로
 * 넘어오고, 그것이 편집 규칙의 두 번째 구현이 된다. 연산을 보내면 서버의 `step_edits` 가
 * 유일한 구현으로 남는다. 연산 개수가 곧 변경 건수이고(FR-189), 되돌리기는 목록에서
 * 빼는 것이다(FR-190).
 *
 * **초안을 브라우저 저장소에 넣지 않는다** (006 research R8). 정의 파일이 유일한 진실
 * 이므로, 낡은 초안이 남으면 어느 쪽이 맞는지 화면이 말할 수 없는 상태가 된다.
 */
import { useCallback, useEffect, useMemo, useState } from "react";

import {
  definition,
  tests,
  type DefinitionView,
  type RefindHistoryEntry,
  type EditOp,
  type ManualStepSpec,
} from "../api/client";
import { makeRunAction, wiredAttribute, type ScreenCapabilities } from "../lib/actionWiring";
import { ErrorNotice, describeError, localError } from "../components/ErrorNotice";
import { ChatPanel } from "../components/workbench/ChatPanel";
import type { ErrorInfo } from "../components/ErrorNotice";
import { ActionButton } from "../components/workbench/ActionButton";
import { ActionPalette } from "../components/workbench/ActionPalette";
import { BulkDeleteConfirm } from "../components/workbench/BulkDeleteConfirm";
import { InsertStepForm } from "../components/workbench/InsertStepForm";
import { ConfirmDelete, StepRowOps } from "../components/workbench/StepRowOps";
import { Workbench } from "../components/workbench/Workbench";
import type { Notice, WorkbenchModel, WorkbenchStep } from "../components/workbench/model";
import type { ActionId } from "../lib/actions";
import {
  capabilitiesFor,
  isShown,
  type CapabilityFacts,
  type CapabilityState,
} from "../lib/capabilities";
import {
  DISABLED_REASON,
  EDIT_BLOCKED_BY_RUN,
  NO_DELETE_SELECTION,
  NO_RERECORD_SELECTION,
  NO_STEPS_AFTER,
  NO_STEP_EDIT_TARGET,
  RANGE_NOT_CONTIGUOUS,
  OPEN_RUNNING_SESSION,
  PHASE_LABEL,
  SAVE_BEFORE_OPEN_BROWSER,
  SAVE_NEEDS_NAME,
  SAVE_THEN_OPEN_BROWSER,
  lockedFieldNotice,
  manualStepLabel,
  runFromStepLabel,
  saveEditsLabel,
  stepNumber,
  unsavedLeaveWarning,
} from "../lib/wording";
import type { Step } from "../types/generated/step";
import type { Test } from "../types/generated/step-dsl";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogTitle,
} from "../ui/AlertDialog";
import { Button } from "../ui/Button";


export interface EditViewProps {
  testId: string;
  /** 결과 국면에서 지목해 들어온 Step (FR-056·FR-180·FR-239). */
  focusStepId?: string | null;
  onBack: () => void;
  onRun?: (testId: string, fromStepIndex?: number) => void;
  /**
   * 브라우저 편집 세션을 연다 (006 FR-200). 지정한 Step 직전에서 멈춘다.
   *
   * `stepId` 를 함께 넘기는 이유는 세션이 끝난 뒤 **이 화면의 이 Step 으로** 돌아오기
   * 위해서다 (FR-204). 인덱스가 아니라 id 로 넘긴다 — 세션에서 Step 을 지우거나 순서를
   * 바꿨으면 인덱스는 다른 Step 을 가리킨다.
   */
  onOpenBrowserAt?: (
    testId: string,
    stepIndex: number,
    stepId: string | null,
    /**
     * 도착하면 수행할 지시문 (011 FR-374a · UC-011-23).
     *
     * 없으면 도착해서 **기록**을 켠다 (009 FR-291 그대로). 있으면 그 지시문을 수행한다 —
     * 두 길이 같은 조작 하나로 갈린다.
     */
    instruction?: string | null,
  ) => void;
  /**
   * 016 — 고른 구간으로 **재녹화 세션**을 연다 (FR-015·FR-018).
   *
   * `onOpenBrowserAt` 과 갈라 둔다. 그쪽은 「한 지점에 도착해 기록을 켠다」이고 이것은
   * 「구간을 교체한다」이며, 서버에서 다른 모드다 (`mode=rerecord`). 같은 콜백으로
   * 묶으면 인자로 갈래를 판정해야 하고, 그 판정이 화면과 서버 두 곳에 생긴다.
   */
  onRerecordRange?: (testId: string, stepIds: string[]) => void;
  /**
   * 026 — 고른 Step **하나**를 AI 가 고치는 세션을 연다 (FR-001·FR-005).
   *
   * `onRerecordRange` 와 갈라 둔다. **결과가 정반대이기 때문이다** — 재녹화는 고른
   * Step 을 버리고 새로 만들고, 이것은 남긴 채 고친다. 같은 콜백으로 묶으면 고른
   * 개수로 갈래를 판정하게 되고, 그러면 사용자가 누르기 전에 결과를 예측할 수 없는
   * 조작이 된다 (026 spec 결정 3).
   */
  onStepEdit?: (testId: string, stepId: string) => void;
  /** 실행 중이라는 안내가 가리킨 세션으로 이동한다 (005 FR-126). */
  onOpenSession?: (sessionId: string) => void;
  /** 결과 국면으로 이동 (FR-239 의 왕복). */
  onShowResult?: (testId: string, stepId?: string | null) => void;
  /** 실행 요청이 진행 중인가 (005 FR-127). 덮어쓰기 O1 의 근거다. */
  runPending?: boolean;
}

export const PENDING_ID_PREFIX = "pending-";
/**
 * 저장 전 삽입 Step 의 임시 식별자 접두어.
 *
 * 진짜 id 는 서버가 `allocate_step_id` 로 매긴다 (009 research R6). 화면이 번호를
 * 만들면 리코더가 매긴 번호와 충돌한다. 그래서 저장 전에는 **자리만** 나타내는 표식을 쓰고,
 * 저장 응답이 오면 서버가 매긴 목록으로 통째 교체된다.
 *
 * 이 접두어가 곧 「저장되지 않은 삽입」의 근거다 — 행의 「미저장」 칩(FR-310)과 옮기기·
 * 지우기가 이것을 본다.
 */

/**
 * 저장 전 삽입 연산 중 그 임시 id 를 만든 것의 자리 (FR-289).
 *
 * `preview` 가 붙이는 표식과 같은 규칙으로 되짚는다 — 표식을 만드는 곳과 읽는 곳이
 * 갈리면 「넣었다가 지웠는데 변경이 남는」 상태가 된다.
 */
function pendingInsertIndex(ops: EditOp[], pendingId: string): number {
  let seen = 0;
  for (let i = 0; i < ops.length; i += 1) {
    const op = ops[i];
    if (op === undefined || op.op !== "insert") continue;
    const at = Math.max(0, op.at);
    if (`${PENDING_ID_PREFIX}${at}-${op.spec.kind}` === pendingId) return i;
    seen += 1;
  }
  return seen > 0 ? -1 : -1;
}

/** 삽입 연산 하나를 미리보기 Step 으로 만든다. **표시 전용이며 저장되지 않는다.** */
function previewStep(op: Extract<EditOp, { op: "insert" }>, at: number): Step {
  const spec = op.spec;
  const id = `${PENDING_ID_PREFIX}${at}-${spec.kind}`;
  const base = { id, label: spec.label ?? manualStepLabel(spec), author: "human" as const,
    tab: spec.tab ?? 0, timeout_ms: spec.timeout_ms ?? 10_000, frame_url: null };
  if (spec.kind === "navigate") return { ...base, type: "navigate", url: spec.url } as Step;
  if (spec.kind === "close_tab") return { ...base, type: "close_tab" } as Step;
  if (spec.kind === "assert_url") {
    return {
      ...base,
      type: "assertion",
      assertion: { kind: "url", target: null, match: spec.match ?? "equals", value: spec.url },
    } as Step;
  }
  return {
    ...base,
    type: "assertion",
    assertion: { kind: "text", target: null, match: spec.match ?? "contains", value: spec.value },
  } as Step;
}

/**
 * 편집 연산 목록을 저장된 정의에 **표시용으로** 얕게 적용한다.
 *
 * **판정하지 않는다** (006 data-model §5). 여기서 "이 종류는 값을 못 갖는다" 를
 * 결정하면 서버와 두 벌이 된다. 서버가 거절하면 그 문구를 그대로 보여준다.
 */
function preview(test: Test, ops: EditOp[]): Test {
  let steps = test.steps as unknown as Step[];
  let name = test.name;
  let startUrl = test.start_url;

  for (const op of ops) {
    if (op.op === "insert") {
      /*
        미리보기용 Step 을 만든다. **id 는 서버가 매기므로 여기서는 임시 표식**이다
        (`PENDING_ID_PREFIX`). 그 표식이 「저장 전 삽입」을 나타내며 행의 「미저장」 칩과
        저장 직전 위치 계산이 그것을 본다 (FR-310 · research R7).

        **판정하지 않는다** — 값이 유효한지는 서버가 정한다. 여기서 정하면 두 벌이 된다.
      */
      const at = Math.max(0, Math.min(op.at, steps.length));
      steps = [...steps.slice(0, at), previewStep(op, at), ...steps.slice(at)];
    } else if (op.op === "update") {
      steps = steps.map((s) => {
        if (s.id !== op.step_id) return s;
        const next = { ...s } as Record<string, unknown>;
        if (op.label !== undefined) next.label = op.label;
        if (op.value !== undefined) next.value = op.value;
        if (op.timeout_ms !== undefined) next.timeout_ms = op.timeout_ms;
        if (op.tab !== undefined) next.tab = op.tab;
        if (op.url !== undefined) next.url = op.url;
        if (op.assertion_value !== undefined && "assertion" in s) {
          next.assertion = { ...s.assertion, value: op.assertion_value };
        }
        // 029 — 빈 칸은 「의도 없음」. 서버도 같은 규칙으로 저장한다.
        if (op.intent !== undefined) next.intent = op.intent?.trim() ? op.intent : null;
        // 020 FR-029 — 표시와 기록이 **함께** 사라진다. 미리보기도 저장 결과와 같아야
        // 한다 — 다르면 사용자가 저장 전에 본 것과 저장 후가 어긋난다.
        if (op.clear_mismatch === true && "mismatch" in s) next.mismatch = null;
        return next as unknown as Step;
      });
    } else if (op.op === "delete") {
      steps = steps.filter((s) => s.id !== op.step_id);
    } else if (op.op === "reorder") {
      const byId = new Map(steps.map((s) => [s.id, s]));
      steps = op.order.map((id) => byId.get(id)).filter((s): s is Step => s !== undefined);
    } else if (op.op === "set_name") {
      name = op.name;
    } else {
      startUrl = op.url;
    }
  }
  return { ...test, name, start_url: startUrl, steps: steps as unknown as Test["steps"] };
}

/**
 * 같은 Step 의 연속 `update` 를 하나로 합친다.
 *
 * 합치지 않으면 값 칸에 다섯 글자를 타이핑한 것이 변경 5건으로 세어진다 — 사용자가 센
 * 것과 화면이 말하는 것이 어긋나고, 그것은 FR-189 가 요구하는 것이 아니다.
 */
function mergeOps(ops: EditOp[], next: EditOp): EditOp[] {
  if (next.op === "update") {
    const at = ops.findIndex((o) => o.op === "update" && o.step_id === next.step_id);
    if (at >= 0) {
      const merged = { ...(ops[at] as object), ...next } as EditOp;
      return [...ops.slice(0, at), merged, ...ops.slice(at + 1)];
    }
  }
  /*
    009 FR-289 — 저장 전에 넣은 Step 을 지우면 **`insert` 연산 자체를 뺀다.**

    `insert` + `delete` 두 건으로 남기면 「저장할 변경 3건」이 사용자가 인지한 것과
    달라진다. 넣었다가 지운 것은 아무것도 하지 않은 것과 같아야 한다.
  */
  if (next.op === "delete" && next.step_id.startsWith(PENDING_ID_PREFIX)) {
    const at = pendingInsertIndex(ops, next.step_id);
    return at >= 0 ? [...ops.slice(0, at), ...ops.slice(at + 1)] : ops;
  }
  if (next.op === "reorder" || next.op === "set_name" || next.op === "set_start_url") {
    // 마지막 것만 의미가 있다. 쌓아 두면 변경 건수가 실제로 바뀐 것보다 많아진다.
    return [...ops.filter((o) => o.op !== next.op), next];
  }
  return [...ops, next];
}

export function EditView({
  testId,
  focusStepId = null,
  onBack,
  onRun,
  onOpenBrowserAt,
  onRerecordRange,
  onStepEdit,
  onOpenSession,
  onShowResult,
  runPending = false,
}: EditViewProps) {
  const [view, setView] = useState<DefinitionView | null>(null);
  const [ops, setOps] = useState<EditOp[]>([]);
  /**
   * 삭제 대상으로 고른 Step (011 FR-380 · UC-011-16).
   *
   * **id 로 갖는다** — 인덱스로 가지면 순서 변경 뒤 다른 Step 이 지워진다. 편집 국면은
   * 순서 변경이 잦은 곳이라 이 성질이 특히 중요하다.
   */
  const [deleteSelection, setDeleteSelection] = useState<string[]>([]);
  /** 복수 삭제 확인 대기 (FR-384). 목록 아래에서 개수·범위를 보인 뒤 지운다 */
  const [pendingBulk, setPendingBulk] = useState<string[] | null>(null);
  const [error, setError] = useState<ErrorInfo | null>(null);
  const [selected, setSelected] = useState<string | null>(focusStepId);
  const [detailOpen, setDetailOpen] = useState(focusStepId !== null);
  const [saving, setSaving] = useState(false);
  const [savedName, setSavedName] = useState<string | null>(null);
  /** 외부 변경 충돌. 화면을 옮기지 않고 그 자리에서 두 선택을 준다 (FR-209). */
  const [stale, setStale] = useState<{ revision: string } | null>(null);
  /** 이탈 확인 대기 중인 다음 행동 (FR-208). */
  const [leaving, setLeaving] = useState<null | (() => void)>(null);
  /** 볼 결과가 있는가 (조건 C13). 없으면 「결과 자세히 보기」가 이유와 함께 잠긴다. */
  const [hasResult, setHasResult] = useState(false);
  /** 029 FR-025 — 다시 찾기 이력. 실패는 「없다」로 읽는다 — 이력이 편집을 막을 이유가 없다 */
  const [refindHistory, setRefindHistory] = useState<RefindHistoryEntry[]>([]);
  /**
   * 삽입 입력면이 열려 있는가 (009 FR-285).
   *
   * **자연어 추가·검증 추가와 같은 문법이다** — 조작 하나가 그 자리에서 입력면을 여닫는다.
   * 닫혀 있으면 자리를 차지하지 않는다.
   */
  const [insertOpen, setInsertOpen] = useState(false);
  /**
   * 지우기 확인을 기다리는 Step (009 FR-302).
   *
   * **행 안에서 확인한다** — 겹침 대화상자를 쓰지 않는다. 행 조작의 결과를 행이 아닌
   * 곳에서 확인하면 대상이 무엇이었는지 다시 확인해야 한다. `TestList` 의 테스트 삭제가
   * 같은 방식이며 그 선례를 따른다.
   */
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  /**
   * 지시문으로 Step 을 더할 때 실어 보낼 문장 (011 FR-374).
   *
   * 팔레트의 자연어 입력칸이 이 값을 갖는다. 편집 국면에는 세션이 없으므로 여기서 바로
   * 보낼 수 없고, 브라우저가 열려 목표 자리에 **도착한 뒤에** 수행된다
   * (`App` 의 `instructionOnArrival`).
   *
   * **훅은 조기 반환 위에 모아 둔다.** 이 파일은 정의를 읽기 전에 `return` 하는 가지가
   * 여럿이라, 아래에 두면 렌더마다 훅 순서가 달라져 화면이 통째로 죽는다 — 실제로
   * 011 구현 중에 그 상태를 만들었고 `CapabilityUI` 가 즉시 잡았다.
   */
  const [nl, setNl] = useState("");

  const load = useCallback(() => {
    void definition
      .get(testId)
      .then((v) => {
        setView(v);
        setOps([]);
        setStale(null);
        setError(null);
      })
      .catch((exc: unknown) => setError(describeError(exc)));
  }, [testId]);

  useEffect(load, [load]);
  useEffect(() => {
    setSelected(focusStepId);
    setDetailOpen(focusStepId !== null);
  }, [focusStepId]);
  useEffect(() => {
    // 결과 유무는 **조회로만** 알 수 있다. 실패는 "없다" 로 읽는다 — 결과가 없는 것이
    // 404 의 정상적인 뜻이고, 그것 때문에 편집 화면이 오류를 띄울 이유는 없다.
    void tests
      .result(testId)
      .then(() => setHasResult(true))
      .catch(() => setHasResult(false));
    void tests
      .refindHistory(testId)
      .then((r) => setRefindHistory(r.entries))
      .catch(() => setRefindHistory([]));
  }, [testId]);

  const pending = ops.length;

  /**
   * 005 FR-166 계열 — 새로고침·탭 닫기로 미저장 변경을 잃지 않는다 (FR-208).
   *
   * 인앱 이동은 아래 `guard()` 가 막고, 브라우저 수준 이탈은 이것이 막는다. 초안을
   * 저장소에 넣지 않기로 했으므로(R8) 이 확인이 그 자리를 메운다.
   */
  useEffect(() => {
    if (pending === 0) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [pending]);

  /** 물어볼 것이 없을 때 묻지 않는다 (FR-208 시나리오 3). */
  const guard = (next: () => void) => {
    if (pending === 0) {
      next();
      return;
    }
    setLeaving(() => next);
  };

  const apply = (op: EditOp) => {
    setSavedName(null);
    setOps((prev) => mergeOps(prev, op));
  };

  /**
   * 여러 Step 을 **한 묶음으로** 지운다 (011 FR-382·FR-388).
   *
   * **라우트를 더하지 않는다.** 저장 요청이 이미 편집 연산 목록을 받으므로 `delete` 를
   * 여러 개 실으면 그대로 원자적 복수 삭제다 (research R5 · api-contract §2). 서버가
   * 하나라도 못 찾으면 파일을 쓰지 않는다.
   *
   * **id 로 보낸다.** 인덱스로 보내면 앞의 삭제가 뒤의 인덱스를 밀어 다른 Step 이
   * 지워진다 — 연산이 id 를 받는 것이 그 함정을 구조적으로 막는다.
   */
  const applyBulkDelete = (stepIds: string[]) => {
    setSavedName(null);
    setOps((prev) =>
      stepIds.reduce<EditOp[]>((acc, id) => mergeOps(acc, { op: "delete", step_id: id }), prev),
    );
    setDeleteSelection([]);
  };

  const revert = (index: number) => setOps((prev) => prev.filter((_, i) => i !== index));

  const save = (revision?: string) => {
    if (view === null || saving || pending === 0) return;
    setSaving(true);
    setError(null);
    void definition
      .save(testId, revision ?? view.revision, ops)
      .then((v) => {
        setView(v);
        setOps([]);
        setStale(null);
        setSavedName(v.test.name);
      })
      .catch((exc: unknown) => {
        const info = describeError(exc);
        if (info.code === "DEFINITION_STALE" && info.staleRevision) {
          // 화면을 옮기지 않는다. 사용자가 두 선택 중 하나를 고른다.
          setStale({ revision: info.staleRevision });
          return;
        }
        setError(info);
      })
      .finally(() => setSaving(false));
  };

  /**
   * 표시용 정의. **이른 반환보다 위에 있어야 한다** — 훅은 렌더마다 같은 순서로 불려야
   * 하고, 이른 반환 뒤에 두면 로딩 화면과 본 화면의 훅 개수가 달라진다.
   */
  const test = useMemo(() => (view === null ? null : preview(view.test, ops)), [view, ops]);

  if (error !== null && view === null) {
    return (
      <main className="max-w-[900px] my-s6 mx-auto py-0 px-s4">
        <ErrorNotice error={error} />
        <Button onClick={onBack}>
          목록으로
        </Button>
      </main>
    );
  }

  if (view === null || test === null) {
    return (
      <main className="p-s6 text-ink-2">
        불러오는 중…
      </main>
    );
  }

  /** 이른 반환 뒤의 확정된 정의. 클로저 안에서는 상태 변수의 좁힘이 유지되지 않는다. */
  const loaded = view;
  const dslSteps = test.steps as unknown as Step[];
  const current = dslSteps.find((s) => s.id === selected) ?? null;
  const currentIndex = current ? dslSteps.findIndex((s) => s.id === current.id) : -1;

  /*
    009 research R7 — 넣을 자리는 **미리보기 목록 기준**이다.

    `dslSteps` 는 저장된 정의에 미저장 연산을 적용한 결과다. 저장된 목록의 인덱스로 계산하면
    앞선 삽입·삭제·순서 변경이 가리키는 곳을 바꿔 버린다.

    고른 Step 이 없으면 **맨 뒤**다 — 「어디에 넣을지 먼저 고르세요」로 잠그지 않는다.
    맨 뒤에 넣는 것은 실무에서 가장 흔하고, 그것을 막을 근거가 없다.
  */
  const insertAt = currentIndex >= 0 ? currentIndex : dslSteps.length;
  const insertAtLabel =
    currentIndex >= 0 ? `Step ${stepNumber(currentIndex)}` : "목록 맨 뒤";

  const submitInsert = (spec: ManualStepSpec) => {
    apply({ op: "insert", at: insertAt, spec });
    setInsertOpen(false);
  };

  /*
    009 FR-298 — **행에서 바로 조작한다.**

    이전에는 팔레트가 「지목한 Step」을 대상으로 했으므로 옮기려는 Step 을 먼저 골라야
    했다. 여기서는 **그 행의 자리(index)를 인자로 받는다** — 고르는 조작이 끼지 않는다.
    그것이 세 칸 내리기를 여섯 번에서 세 번으로 줄이는 것의 전부다 (SC-503).
  */
  const runRowAction = (action: ActionId, index: number) => {
    const step = dslSteps[index];
    if (step === undefined) return;
    switch (action) {
      case "step.moveUp":
        move(index, -1);
        break;
      case "step.moveDown":
        move(index, 1);
        break;
      case "step.delete":
        // FR-302 — 확인을 거친다. 무엇이 지워지는지 그 행에서 보인다.
        setConfirmDelete(step.id);
        break;
      case "step.insertManual":
        // 그 행 **앞**에 넣는다 — 행을 고르고 입력면을 연다.
        setSelected(step.id);
        setInsertOpen(true);
        break;
      default:
        break;
    }
  };
  const sensitiveNames = (test.variables ?? []).filter((v) => v.sensitive).map((v) => v.name);
  const editable = view.editable;
  const lockedReason = (field: string) =>
    view.locked_fields.find((f) => f.field === field)?.reason ?? null;

  const steps: WorkbenchStep[] = dslSteps.map((step, index) => ({
    id: step.id,
    index,
    step,
    label: step.label,
    // 편집 국면에는 실행 결말이 없다. 「대기」로 두고 표식 자리를 비운다 (FR-223).
    outcome: "pending",
    durationMs: null,
    isPausedHere: false,
    // 009 FR-310 — 임시 표식을 가진 것이 저장 전 삽입이다 (`PENDING_ID_PREFIX`).
    isUnsaved: step.id.startsWith(PENDING_ID_PREFIX),
  }));

  const facts: CapabilityFacts = {
    definitionEditable: editable,
    hasSteps: steps.length > 0,
    hasPendingEdits: pending > 0,
    staleConflict: stale !== null,
    blockingSession: view.blocking_session_id != null,
    hasResult,
    runPending,
  };
  const capabilities = capabilitiesFor("editing", facts);

  const move = (index: number, delta: number) => {
    const to = index + delta;
    if (to < 0 || to >= dslSteps.length) return;
    // `noUncheckedIndexedAccess` 아래에서 자리 맞바꾸기를 안전하게 표현한다.
    const ids = dslSteps.map((s) => s.id);
    const order = ids.map((id, i) => (i === index ? ids[to] : i === to ? ids[index] : id));
    apply({ op: "reorder", order: order as string[] });
  };

  const openBrowserHere = (instruction: string | null = null) => {
    if (onOpenBrowserAt === undefined) return;
    /*
      **고른 Step 이 없으면 맨 끝이다** (2026-09-11 사용자 보고).

      그 전까지 이 조작은 Step 을 고르지 않으면 잠겼고, 그래서 「목록 맨 끝에 하나 더」
      를 할 길이 없었다 — 마지막 Step 을 고르면 그 **앞**에서 멈추고, 끝까지 실행하면
      대화할 수 없는 국면(`finished`)이 된다. 재녹화는 구간을 **교체**하므로 마지막
      Step 을 고르면 확정 때 그것이 지워진다.

      `dslSteps.length` 는 「마지막 Step 까지 전부 실행한 자리」다. 서버가 그 값을 받고
      (`pause_before_index`), 러너가 거기서 멈추며, 대화가 만든 Step 은 일시정지 위치
      뒤에 붙는다 (`_aim_compiler` · FR-023a) — 배선이 이미 있고 입구만 없었다.
    */
    if (current === null || currentIndex < 0) {
      onOpenBrowserAt(testId, dslSteps.length, null, instruction);
      return;
    }
    onOpenBrowserAt(testId, currentIndex, current.id, instruction);
  };

  /**
   * 006 FR-203 — 저장하지 않은 변경이 있으면 **먼저 저장한 뒤** 세션을 연다.
   *
   * 두 경로가 같은 Step 을 다르게 들고 있는 상태를 만들지 않는다.
   */
  const openBrowser = (instruction: string | null = null) => {
    afterSaving(() => openBrowserHere(instruction));
  };

  /**
   * 저장하지 않은 변경이 있으면 **먼저 저장한 뒤** 세션을 연다 (006 FR-203).
   *
   * `openBrowser` 안에 있던 것을 016 이 꺼냈다. 재녹화도 세션을 여는 조작이고
   * (FR-022), 같은 상황에서 다르게 굴면 사용자는 어느 쪽이 편집을 지키는지 외워야
   * 한다. **새 확인을 만들지 않는다** — 011 이 `openBrowser` 에서 세운 판단이다.
   */
  const afterSaving = (next: () => void) => {
    if (pending === 0) {
      next();
      return;
    }
    setSaving(true);
    void definition
      .save(testId, loaded.revision, ops)
      .then((v) => {
        setView(v);
        setOps([]);
        setSavedName(v.test.name);
        next();
      })
      /*
        011 FR-374c (UC-011-25) — **열기가 실패하면 시작하지 않는다.**

        저장이 실패하면 세션을 열지 않으므로 지시문도 돌지 않는다. 진행 표시를 켰다가
        끄는 경로가 없다 — 시작한 것처럼 보이면 사용자는 무엇이 남았는지 알 수 없다.
      */
      .catch((exc: unknown) => setError(describeError(exc)))
      .finally(() => setSaving(false));
  };

  /**
   * 016 — 고른 구간으로 재녹화를 시작한다 (FR-015·FR-016·FR-022).
   *
   * 구간 지정은 **삭제 대상 체크를 그대로 쓴다** (`step.toggleSelection`, 016 에서
   * 개칭). 체크 칸을 둘로 만들면 사용자가 어느 쪽에 체크할지 판단해야 한다.
   *
   * **FR-022(저장하지 않은 편집)는 `afterSaving` 이 처리한다.** api-contract §1 의
   * 초안은 확인 대화(저장하고 시작 / 저장하지 않고 시작 / 취소)를 새로 만들라고
   * 적었는데, 이 저장소에는 이미 규칙이 있었다 — 006 FR-203 「먼저 저장한 뒤 연다」이고
   * 011 이 「새 확인을 만들지 않는다」를 명시했다. 재녹화도 세션을 여는 조작이므로
   * 같은 규칙을 받는다. 없던 규칙을 만드는 것보다 있는 규칙을 따르는 쪽이 옳다.
   */
  /**
   * 고른 것이 목록에서 **이어져 있는가** (016 FR-016).
   *
   * 026 이 함수로 뽑았다 — 시작(`startRerecord`)과 **표 좁히기**(`narrowByAiEntry`)가
   * 같은 판정을 써야 하기 때문이다. 둘이 갈리면 활성으로 그린 버튼이 눌린 뒤 거절된다
   * (005 U-01 의 형태).
   */
  const selectedPositions = () =>
    deleteSelection
      .map((id) => dslSteps.map((s) => s.id).indexOf(id))
      .filter((i) => i >= 0)
      .sort((a, b) => a - b);

  const isContiguousSelection = () => {
    const positions = selectedPositions();
    const head = positions[0];
    const tail = positions[positions.length - 1];
    return (
      head !== undefined &&
      tail !== undefined &&
      positions.length > 0 &&
      tail - head === positions.length - 1
    );
  };

  function startRerecord() {
    if (onRerecordRange === undefined) return;
    if (deleteSelection.length === 0) return;

    const order = dslSteps.map((s) => s.id);
    const positions = selectedPositions();
    const contiguous = isContiguousSelection();

    if (!contiguous) {
      // **시작하지 않고 이유를 말한다** (FR-016). 서버까지 갔다 오면 그 사이 브라우저가
      // 뜬다 — 사용자는 창이 떴다 사라지는 것을 보고 무엇이 잘못됐는지 나중에 안다.
      setError(
        localError(
          "고른 Step 이 이어져 있지 않습니다.",
          "재녹화는 연속한 구간에만 할 수 있습니다. 이어진 Step 을 고르세요.",
        ),
      );
      return;
    }

    const ids = positions.map((i) => order[i]).filter((id): id is string => id !== undefined);
    afterSaving(() => onRerecordRange(testId, ids));
  }

  /**
   * 026 FR-001·FR-003 — 고른 Step **하나**를 AI 에게 고쳐 달라고 시작한다.
   *
   * **개수를 여기서 먼저 본다.** 서버도 거절하지만(api-contract §1), 화면이 먼저 말하면
   * 브라우저가 떴다 사라지는 것을 보지 않아도 된다 — `startRerecord` 가 연속성에 대해
   * 하는 것과 같은 판단이며 016 FR-016 이 세운 규칙이다.
   *
   * 미저장 편집은 기존 「저장하고 열기」(`afterSaving`)를 그대로 지난다. **새 확인을
   * 만들지 않는다** (FR-009 · 006 FR-203 · 011).
   */
  function startStepEdit() {
    if (onStepEdit === undefined) return;
    if (current === null) return;
    afterSaving(() => onStepEdit(testId, current.id));
  }

  /**
   * 027 — **이 화면이 할 수 있는 일** (FR-002).
   *
   * 조작에 잇는 것은 `actionWiring` 이 한다. 여기 있는 것은 「무엇을 할 수 있는가」
   * 뿐이고, 「언제 누를 수 있는가」는 조작표가 정한다 (FR-006).
   *
   * **선행 확인이 여기 산다** (FR-005) — 「먼저 저장하고 열기」 같은 이 화면 고유의
   * 절차는 능력 구현 안에 있고, 배선은 그것을 알지 못한다.
   */
  const capabilities_: ScreenCapabilities = {
    deleteStep: () => {
      if (current !== null) apply({ op: "delete", step_id: current.id });
    },
    moveStep: (direction) => {
      if (currentIndex >= 0) move(currentIndex, direction);
    },
    // **확인 대화는 여기 남는다** — 능력은 「지운다」이고 「물어본다」는 화면의 사정이다
    deleteSelected: () => {
      if (deleteSelection.length > 0) setPendingBulk(deleteSelection);
    },
    deleteAfter: () => {
      if (afterTargets.length > 0) setPendingBulk(afterTargets);
    },
    insertManual: () => setInsertOpen((v) => !v),
    /*
      027 — **이 조작이 세션 화면에만 있었다.** 편집 화면은 상세가 늘 열려 있는 구조라
      필요 없어 보였지만, 조작표는 두 국면 모두에서 쓸 수 있다고 말하고 있었다 —
      즉 눌릴 수 있는데 아무 일도 일어나지 않았다. 편집면을 합치면서 드러난 자리다.
    */
    openStepDetail: () => setDetailOpen(true),
    /*
      **FR-004·FR-005 의 자리다.** 셋 다 `guard()` 를 지난다 — 저장하지 않은 편집이
      있으면 먼저 확인하는 이 화면의 절차이고, 배선은 그것을 알지 못한다.
    */
    runAll: () => guard(() => onRun?.(testId)),
    runFrom: () => {
      if (currentIndex >= 0) guard(() => onRun?.(testId, currentIndex));
    },
    showResult: () => guard(() => onShowResult?.(testId, selected)),
    goBack: () => guard(onBack),
    save: () => save(),
    /*
      **FR-005 의 자리다.** 두 조작이 `openBrowser()` 를 지나고, 그 안에 「저장하지 않은
      편집이 있으면 먼저 저장하고 연다」가 있다 (006 FR-203 · 011). 세션 화면에는 그
      단계가 없다 — **선행 확인이 화면마다 다르고, 배선은 그것을 알지 못한다.**
    */
    recordStart: () => openBrowser(),
    addNaturalLanguage: () => {
      if (nl.trim() !== "") {
        openBrowser(nl.trim());
        setNl("");
      }
    },
  };

  const { run: runAction, wired } = makeRunAction(capabilities_, fallbackAction);

  /**
   * 아직 옮기지 않은 조작 (contracts §5).
   *
   * **이 화면 고유의 조작**과 아직 이전하지 않은 것이 함께 있다. 이전이 끝나면 전자만
   * 남는다.
   */
  function fallbackAction(action: ActionId) {
    switch (action) {


      case "save.overwriteStale":
        if (stale !== null) save(stale.revision);
        break;
      case "edits.revert":
        setOps([]);
        break;
      case "browser.openAt":
        openBrowser();
        break;
      /*
        011 FR-374a·FR-374b (UC-011-23·24) — **두 길이 대등해졌다.**

        이전에는 둘 다 `off("NEEDS_BROWSER", "browser.openAt")` 으로 잠겨 있었다. 조작은
        있었고 해소 방법도 맞았지만 사용자가 **두 걸음**을 걸어야 했고, 그래서 녹화와
        지시문이 대등하게 보이지 않았다 (사용자 보고 3).

        이제 누르면 화면이 그 걸음을 대신 걷는다. 저장하지 않은 변경이 있으면 기존
        「저장하고 열기」가 그대로 걸린다 — 새 확인을 만들지 않는다 (`openBrowser`).

        **둘 다 바꾼다.** 하나만 자동으로 열면 대등성이 다시 깨진다.
      */

      /*
        016 FR-015·FR-016·FR-022 — 고른 구간으로 재녹화 세션을 연다.

        **연속 구간인지 여기서 먼저 본다.** 서버도 거절하지만(api-contract §1), 화면이
        먼저 말하면 브라우저가 떴다 사라지는 것을 보지 않아도 된다.

        미저장 편집은 기존 `openBrowser` 의 「저장하고 열기」와 같은 확인을 지난다 —
        새 확인을 만들지 않는다 (FR-022 · 011 이 세운 규칙).
      */
      case "ai.rerecord":
        startRerecord();
        break;
      /*
        026 FR-001 — **재녹화와 나란한 자리의 다른 조작이다.**

        하나는 고른 Step 을 버리고 새로 만들고, 하나는 남긴 채 고친다. 결과가 정반대
        이므로 같은 처리로 보내지 않는다.
      */
      case "ai.stepEdit":
        startStepEdit();
        break;
      /*
        확정·버리기는 **세션 안의 조작이다** (`na("N3")`). 편집 국면에서는 해당 없음
        이므로 여기 닿지 않는다. 표가 그렇게 말하고 있으므로 아무 일도 하지 않는다.
      */
      case "ai.stepEditCommit":
      case "ai.stepEditDiscard":
        break;
      case "ai.chat":
        // 편집 국면에서는 잠겨 있다 (`off(NEEDS_SESSION)`). 해소 조작이 위를 가리키므로
        // 여기 닿는 일은 없지만, 닿아도 재녹화 시작으로 보낸다.
        startRerecord();
        break;
      case "session.open":
        if (loaded.blocking_session_id) onOpenSession?.(loaded.blocking_session_id);
        break;





      default:
        break;
    }
  }

  /**
   * 「이 뒤 전부」의 대상 (011 FR-383). **화면이 계산한다** — 서버 개념이 아니다.
   */
  const afterTargets =
    currentIndex >= 0 ? dslSteps.slice(currentIndex + 1).map((s) => s.id) : [];

  /** 지목한 Step 이 있어야 뜻이 있는 조작. 표는 국면을, 이것은 화면이 아는 사실을 본다. */
  const STEP_SCOPED: ActionId[] = [
    "step.moveUp",
    "step.moveDown",
    "step.delete",
    /*
      `browser.openAt` 은 **여기 없다** (2026-09-11 사용자 보고). 고른 Step 이 없어도
      뜻이 있는 조작이 됐다 — 그때는 목록 맨 끝에서 멈춘다 (`openBrowserHere`).
      잠가 두면 「맨 끝에 하나 더」를 할 입구가 사라진다.
    */
    /* 011 — 「어디 뒤인지」를 알아야 뜻이 있다. `deleteSelected` 는 아래에서 따로 좁힌다 */
    "step.deleteAfter",
  ];

  /**
   * 026 FR-032 — **두 AI 입구의 잠금 사유를 가른다.**
   *
   * 표는 국면을 보고, 이것은 **화면이 아는 사실**(고른 개수·이어져 있는가)을 본다 —
   * 011 이 `STEP_SCOPED` 로 세운 규칙 그대로다. 선택 조건을 표에 적을 수 없는 이유는
   * 그것이 국면이 아니라 지금 화면의 상태이기 때문이다.
   *
   * **네 사유가 서로 다르다.** 같은 문장이면 사용자는 어느 쪽을 만족시켜야 하는지 알
   * 수 없고, 그러면 두 조작을 나란히 둔 뜻이 없어진다.
   *
   * | 고른 상태 | `ai.rerecord` | `ai.stepEdit` |
   * |---|---|---|
   * | 없음 | 「다시 만들 Step 을 고르세요」 | 「고칠 Step 을 고르세요」 |
   * | 하나 | 가능 | 가능 |
   * | 여럿·연속 | 가능 | 「한 번에 한 Step 만」 |
   * | 여럿·불연속 | 「이어진 Step 을 고르세요」 | 「한 번에 한 Step 만」 |
   *
   * **`keep` 이다** — 체크 하나로 곧바로 해소되고, 감추면 왜 한쪽만 켜졌는지 알 수 없다.
   */
  const narrowByAiEntry = (id: ActionId, base: CapabilityState): CapabilityState => {
    if (base.kind !== "enabled") return base;
    const locked = (reason: string): CapabilityState => ({
      kind: "disabled",
      reason,
      remedy: null,
      visibility: "keep",
    });
    if (id === "ai.rerecord") {
      if (deleteSelection.length === 0) return locked(NO_RERECORD_SELECTION);
      if (!isContiguousSelection()) return locked(RANGE_NOT_CONTIGUOUS);
    }
    if (id === "ai.stepEdit") {
      /*
        **체크가 아니라 지목을 본다** (2026-09-30 사용자 보고).

        > 「편집 화면에서는 AI 에게 고쳐 달라기 버튼이 전혀 눌리지 않는다」

        026 은 체크 칸(`step.toggleSelection`)을 대상 지정에 썼다. 그것이 틀렸다 —
        화면에는 「고르기」가 **둘**이고 뜻이 다르다.

        | | 하는 법 | 무엇의 것인가 |
        |---|---|---|
        | 지목 | Step 행을 클릭 | 그 Step 하나를 본다 (상세가 열린다) |
        | 선택 | 체크 칸 | **여러 개**를 다룬다 (삭제 · 구간 재녹화) |

        「이 Step 하나를 고쳐 달라」는 **지목**이다. 체크 칸을 요구하면 사용자는 Step 을
        클릭해 골라 놓고도 「고르세요」를 듣는다 — 026 의 「선택하라는데 그런 것도 없음」이
        그것이었다.

        덤으로 두 AI 조작의 구분이 선명해진다: 재녹화는 **체크로 구간**, 고치기는
        **클릭으로 하나**.
      */
      if (currentIndex < 0) return locked(NO_STEP_EDIT_TARGET);
    }
    return base;
  };

  /** 011 — 고른 것이 없거나 뒤에 아무것도 없으면 잠근다 (FR-385 · UC-011-19). */
  const narrowByDeleteSelection = (id: ActionId, base: CapabilityState): CapabilityState => {
    if (base.kind !== "enabled") return base;
    if (id === "step.deleteSelected" && deleteSelection.length === 0) {
      return { kind: "disabled", reason: NO_DELETE_SELECTION, remedy: null, visibility: "keep" };
    }
    if (id === "step.deleteAfter" && currentIndex >= 0 && afterTargets.length === 0) {
      return { kind: "disabled", reason: NO_STEPS_AFTER, remedy: null, visibility: "keep" };
    }
    return base;
  };
  const narrowByPick = (id: ActionId, base: CapabilityState) =>
    STEP_SCOPED.includes(id) && currentIndex < 0 && base.kind === "enabled"
      ? ({
          kind: "disabled",
          reason: "먼저 Step 을 고르세요",
          remedy: { action: "step.select" as ActionId },
          // `keep` — Step 을 고르면 곧바로 풀린다 (`capabilities.ts` 의 REASON_VISIBILITY)
          visibility: "keep",
        } as const)
      : base;

  const needsTarget = (id: ActionId) =>
    currentIndex < 0 && capabilities[id].kind === "enabled"
      ? ({
          kind: "disabled",
          reason: "먼저 Step 을 고르세요",
          remedy: { action: "step.select" as ActionId },
          // `keep` — Step 을 고르면 곧바로 풀린다 (`capabilities.ts` 의 REASON_VISIBILITY)
          visibility: "keep",
        } as const)
      : capabilities[id];

  /*
    S-07 · FR-237 — 실행 조작은 **저장 여부와 무관하게** 같은 자리에 있다. 이전에는
    저장에 성공한 뒤에만 실행 버튼이 나타나, 사용자는 그것이 저장의 결과인지 원래
    있던 것인지 알 수 없었다.
  */
  /**
   * 저장할 수 있는가 (011 · 006 FR-195).
   *
   * 편집 국면은 세션과 규칙이 다르다 — **이름을 묻는 일이 원래 없다.** 저장된 정의를
   * 고치는 화면이므로 이름은 이미 있고, 라벨은 「변경 저장 (N건)」이다. 011 이 이 화면에
   * 고치는 것은 자리뿐이다 (팔레트 바닥 → 국면 띠).
   *
   * 화면이 좁히는 사실 둘: 바꾼 것이 없다, 이름을 비웠다. 뒤는 011 이 더한다 —
   * 이름 자리가 입력칸이 되면서 비울 수 있게 됐고, 이름 없는 테스트를 만들 수는 없다
   * (FR-366).
   */
  const nameEmpty = test.name.trim() === "";
  const saveCapability: CapabilityState =
    capabilities.save.kind !== "enabled"
      ? capabilities.save
      : nameEmpty
        ? { kind: "disabled", reason: SAVE_NEEDS_NAME, remedy: null, visibility: "keep" }
        : pending === 0
          ? { kind: "disabled", reason: DISABLED_REASON.C9, remedy: null, visibility: "keep" }
          : { kind: "enabled" };

  const phaseActions = (
    <>
      <ActionButton
        action="run.all"
        capability={capabilities["run.all"]}
        onRun={() => runAction("run.all")}
        onRemedy={runAction}
      />
      {/*
        ─── 저장·되돌리기 (011 · 007 계약 §2-7) ──────────────────────────────

        011 이전 이 둘의 집은 Step 패널 바닥의 조작 팔레트였다. 편집 화면에서 Step 을
        고친 뒤 저장하려면 목록을 다 지나 내려와야 했다 (사용자 보고 1).

        **순서는 실행 조작 뒤로 고정한다.** 세션 화면의 국면 띠와 같은 순서다 — 국면마다
        자리가 바뀌면 근육 기억이 서지 않는다 (FR-235).
      */}
      {isShown(saveCapability) && (
        <ActionButton
          action="save"
          capability={saveCapability}
          label={saveEditsLabel(pending, saving)}
          compact
          emphasis
          onRun={() => runAction("save")}
          onRemedy={runAction}
        />
      )}
      <ToolPanel label="편집 옵션"><div>
      <ActionButton
        action="run.from"
        capability={needsTarget("run.from")}
        label={runFromStepLabel(Math.max(currentIndex, 0))}
        onRun={() => runAction("run.from")}
        onRemedy={runAction}
      />
      {isShown(capabilities["edits.revert"]) && (
        <ActionButton
          action="edits.revert"
          capability={capabilities["edits.revert"]}
          compact
          onRun={() => runAction("edits.revert")}
          onRemedy={runAction}
        />
      )}
      </div></ToolPanel>
    </>
  );

  const headerActions = (
    <>
      <ActionButton
        action="session.open"
        capability={capabilities["session.open"]}
        label={OPEN_RUNNING_SESSION}
        compact
        onRun={() => runAction("session.open")}
        onRemedy={runAction}
      />
      <ActionButton
        action="result.show"
        capability={capabilities["result.show"]}
        compact
        onRun={() => runAction("result.show")}
        onRemedy={runAction}
      />
      <ActionButton
        action="nav.back"
        capability={capabilities["nav.back"]}
        compact
        onRun={() => runAction("nav.back")}
        onRemedy={runAction}
      />
    </>
  );

  const notices: Notice[] = [];
  // 006 FR-206 — 실행 중이면 화면은 열리되 읽기 전용이다. 감추지 않고 이유를 붙인다.
  if (!editable) {
    notices.push({
      id: "not-editable",
      tone: "warn",
      role: "status",
      message: EDIT_BLOCKED_BY_RUN,
      // 그 세션으로 가는 버튼은 **헤더에 하나** 있다 (FR-235). 여기 또 두면 같은 라벨이
      // 두 자리에 생기고, 사용자는 둘이 다른 것인지 확인하느라 멈춘다.
      nextAction: `「${OPEN_RUNNING_SESSION}」로 그 실행을 볼 수 있습니다.`,
      action: null,
      dismissible: false,
    });
  }
  for (const w of view.warnings) {
    notices.push({
      id: `warn-${w}`,
      tone: "warn",
      role: "status",
      message: w,
      nextAction: null,
      action: null,
      dismissible: false,
    });
  }
  if (error !== null) {
    notices.push({
      id: "error",
      tone: "error",
      role: "alert",
      message: error.message,
      nextAction: error.nextAction || null,
      action: null,
      dismissible: false,
    });
  }
  if (pending > 0 && onOpenBrowserAt) {
    // 006 FR-203 — 브라우저를 열기 전에 저장한다는 사실을 미리 말한다.
    notices.push({
      id: "save-before-browser",
      tone: "info",
      role: "note",
      message: SAVE_BEFORE_OPEN_BROWSER,
      nextAction: null,
      action: null,
      dismissible: false,
    });
  }

  const model: WorkbenchModel = {
    phase: "editing",
    testId,
    // 저장된 테스트를 고치는 화면이다 — 「초안」이 아니다 (005 U-03 과 같은 뿌리).
    testName: test.name,
    phaseBar: {
      phaseLabel: PHASE_LABEL.editing,
      phaseTone: "neutral",
      // 편집 국면에는 결말이 없다. 자리를 비운다 — 없는 결말을 지어내지 않는다.
      runSummary: null,
      progressLabel: `Step ${steps.length}개`,
    },
    /*
      T079·T105 — 브라우저를 여는 조작이 ③-a 대상 앱 슬롯 **안에** 있다 (FR-244·FR-261).

      2회차: 이 자리의 높이는 118px 다 (`layout.ts` 의 `editing.targetSlot`). 1회차에는
      남는 높이 전부(약 700px)를 가져갔고, 담는 것은 안내 두 줄과 버튼 하나였다
      (spec S-12). **자리를 없애지 않고 줄인다** — 없애면 「이 화면에는 원래 브라우저가
      없는 것」과 구별되지 않는다.
    */
    target: {
      kind: "open_browser",
      stepIndex: currentIndex >= 0 ? currentIndex : null,
      // 006 FR-203 — 저장하지 않은 변경이 있으면 라벨이 **먼저 저장한다는 사실**을 말한다.
      label: pending > 0 ? SAVE_THEN_OPEN_BROWSER : undefined,
    },
    /*
      ③-b 국면 작업 영역 — **편집 국면에서 실제로 하는 일이 여기 있다** (FR-257).

      2회차: 이 자리가 남는 높이 전부를 갖는다 (`layout.ts` 의 `editing.workArea`).
      1회차에는 같은 내용이 42px 띠(최대 45%)에 들어갔다 — 그것이 사용자가 다시 제기한
      것이고, 「국면 보조 영역」이라는 이름이 그 판단을 유도했다 (FR-218e-1).
    */
    work: {
      kind: "edit_fields",
      pendingCount: pending,
      warnings: [],
      stale,
      savedName,
      fields: (
        <EditFields
          sensitiveNames={sensitiveNames}
          ops={ops}
          steps={dslSteps}
          onRevert={revert}
          /*
            008 — Step 상세가 이 자리에 인라인으로 걸리면(`DETAIL_PLACEMENT.editing`)
            빈 상태 안내를 그리지 않는다. 「고칠 Step 을 고르세요」와 그 Step 의 편집면이
            함께 떠 있으면 화면이 두 가지를 주장한다.
          */
          stepFocused={selected !== null}
        />
      ),
    },
    steps,
    focusedStepId: selected,
    deleteSelection,
    detail:
      detailOpen && current !== null
        ? {
            step: current,
            index: currentIndex,
            // 편집 국면에는 그때의 시도 기록이 없다 — 그것은 결과 국면의 축이다.
            attempts: null,
            candidates:
              "target" in current
                ? current.target
                : current.type === "assertion"
                  ? (current.assertion.target ?? null)
                  : null,
            dropCandidates: current.type === "drag" ? current.drop_target : null,
            repickWaiting: null,
            failure: null,
          }
        : null,
    capabilities,
    notices,
    authoring: test.authoring_mode === "ai" ? "ai" : "record",
    pacing: null,
  };

  return (
    <>
      <Workbench
        model={model}
        refindHistory={refindHistory}
        /* 027 — 이 화면이 이어 둔 조작. 검사가 조작표와 대조한다 (FR-014) */
        wiredActions={wiredAttribute(wired)}
        phaseActions={phaseActions}
        /*
          011 UC-011-2 — 이름을 국면 띠 그 자리에서 고친다. 입력할 때마다 `set_name` 연산이
          쌓이므로 저장하지 않은 변경 건수가 실시간으로 는다 (006 FR-188~FR-190).
        */
        phaseName={{
          capability: capabilities["test.rename"],
          onChange: (v) => apply({ op: "set_name", name: v }),
          onRemedy: runAction,
        }}
        /* 011 — 삭제 대상 고르기 (UC-011-14·15) */
        deleteTargets={{
          selected: deleteSelection,
          capability: capabilities["step.toggleSelection"],
          allCapability: capabilities["step.selectAll"],
          onToggle: (stepId) =>
            setDeleteSelection((prev) =>
              prev.includes(stepId) ? prev.filter((id) => id !== stepId) : [...prev, stepId],
            ),
          onToggleAll: () =>
            setDeleteSelection((prev) =>
              prev.length === dslSteps.length ? [] : dslSteps.map((s) => s.id),
            ),
          onRemedy: runAction,
        }}
        /*
          016 R6 — **채팅은 세션 안에서만 산다.** 편집 화면의 자리는 보이되 잠기고
          「AI 로 다시 만들기」를 가리킨다 (`off(NEEDS_SESSION)`).

          감추지 않는 이유는 FR-234 다 — 감추면 이 기능이 있다는 사실을 알 방법이 없다.

          **026 이 이 가리킴을 바꾸지 않았다** (contracts/ui-contract §4). 세션을 여는
          조작이 둘이 됐지만, 대화 자리의 잠금은 「세션이 없다」이고 둘 중 어느 쪽으로
          열어도 풀린다. 기존 것을 계속 가리키는 쪽이 변화를 덜 만들고, 두 조작이
          있다는 사실은 바로 위 줄에서 **나란히 보이는 것**으로 전달된다.
        */
        leftExtra={
          <ChatPanel
            turns={[]}
            capability={capabilities["ai.chat"]}
            onSend={() => runAction("ai.rerecord")}
            onRemedy={runAction}
          />
        }
        headerActions={headerActions}
        /*
          009 FR-298 — 행 조작. `rowActions` 자리는 007 이 열어 두었고 넘기는 화면이
          없었다 (관찰 M-08). 이 화면이 첫 소비자다.
        */
        rowActions={(step) =>
          confirmDelete === step.id ? (
            <ConfirmDelete
              label={step.label}
              onConfirm={() => {
                apply({ op: "delete", step_id: step.id });
                setConfirmDelete(null);
              }}
              onCancel={() => setConfirmDelete(null)}
            />
          ) : (
            <StepRowOps
              index={step.index}
              total={steps.length}
              label={step.label}
              capabilities={capabilities}
              busy={saving}
              onRun={runRowAction}
            />
          )
        }
        stepEmptyNotice="이 테스트에는 Step 이 없습니다."
        stepFooter={
          <>
          {/* 011 UC-011-18 — 복수 삭제 확인. 세션 화면과 **같은 구현**을 쓴다 */}
          {pendingBulk !== null && (
            <BulkDeleteConfirm
              targets={pendingBulk}
            /* 011 FR-386 — 편집은 연산을 쌓았다가 저장할 때 보낸다 — `edits.revert` 로 되돌아간다 */
            revertible={true}
              steps={steps}
              busy={saving}
              onConfirm={() => {
                applyBulkDelete(pendingBulk);
                setPendingBulk(null);
              }}
              onCancel={() => setPendingBulk(null)}
            />
          )}
          <ActionPalette
            capabilities={capabilities}
            onRun={runAction}
            onRemedy={runAction}
            narrow={(id, base) =>
              narrowByAiEntry(id, narrowByDeleteSelection(id, narrowByPick(id, base)))
            }
            /*
              이 국면에서 자리가 다른 둘 — 브라우저 열기는 대상 앱 영역(T079), 충돌
              중의 덮어쓰기는 「다시 읽기」와 짝을 이루는 보조 영역(FR-209)이 갖는다.
            */
            hidden={stale !== null ? ["browser.openAt", "save.overwriteStale"] : ["browser.openAt"]}
            /*
              011 — 편집 국면에서도 지시문으로 Step 을 더한다 (FR-374).

              이전에는 빈 값·무동작이었다. 조작이 `NEEDS_BROWSER` 로 잠겨 있었으므로
              입력칸도 잠겼고, 사용자에게는 「여기서는 안 되는 것」으로 보였다.
            */
            nl={{
              value: nl,
              onChange: setNl,
              onSubmit: () => runAction("step.addNaturalLanguage"),
            }}
            insert={{
              open: insertOpen,
              form: (
                <InsertStepForm
                  atLabel={insertAtLabel}
                  busy={saving}
                  capability={capabilities["step.insertManual"]}
                  browserCapability={narrowByPick(
                    "browser.openAt",
                    capabilities["browser.openAt"],
                  )}
                  onSubmit={submitInsert}
                  onOpenBrowser={() => runAction("browser.openAt")}
                  onCancel={() => setInsertOpen(false)}
                />
              ),
            }}
            startUrl={test.start_url}
            onStartUrlChange={(v) => apply({ op: "set_start_url", url: v })}
            instruction={test.ai_instruction ?? null}
            stepCount={dslSteps.length}
            emptyHint="이 테스트에는 Step 이 없습니다."
          />
          </>
        }
        onSelectStep={(stepId) => {
          setSelected(stepId);
          setDetailOpen(true);
        }}
        onCloseDetail={() => setDetailOpen(false)}
        /*
          편집 국면의 나머지 필드(`tab`·`url`·`기대값`)를 상세 **안**에 얹는다.
          자리를 따로 만들면 국면마다 다른 상세가 다시 생긴다 (FR-230).
        */
        /*
           027 — **편집면을 공용에 맡긴다.** 이전에는 상세의 편집면을 끄고
           (`stepDetailOwnFields={false}`) 자기 것을 `stepDetailExtra` 로 끼웠다.
           편집면이 둘이면 한쪽에만 칸이 생기고, 실제로 「올릴 파일 이름」이 그랬다.

           `stepDetailExtra` 는 **남는다** — 거기 있는 잠긴 필드 안내는 이 화면이
           서버에게 받은 것이고, 국면 고유의 것이다 (FR-018).
         */
        stepDetailSensitiveNames={sensitiveNames}
        stepDetailOnFieldChange={(patch) => {
          if (current !== null) apply({ op: "update", step_id: current.id, ...patch });
        }}
        /*
          020 FR-027 — 결함 후보 표시 걷어내기. **일반 Step 편집과 같은 줄에 선다** —
          다른 변경과 함께 쌓이고, 함께 저장되고, 함께 되돌려진다. 별도 경로를 두면
          「이것만 즉시 반영되는」 편집이 생기고 저장 전 미리보기가 어긋난다.
        */
        onClearMismatch={(stepId) =>
          apply({ op: "update", step_id: stepId, clear_mismatch: true })
        }
        stepDetailExtra={
          current !== null ? (
            <>
              {/* Step 종류는 편집 대상이 아니다 — 지우고 새로 넣는 일이다 (006 FR-191). */}
              <p className="font-sans text-[12px] leading-[1.4] font-normal text-ink-3 m-0">
                {lockedFieldNotice(
                  lockedReason("steps[].type") ?? "delete_and_insert_instead",
                )}
              </p>
              {/*
                006 FR-191 — 잠긴 대상은 **모두** 이유를 밝힌다. 서버가 세 가지를
                보내는데 화면이 하나만 쓰면 `drag`·`assertion` Step 을 고른 사용자는
                왜 못 고치는지 알 수 없다.
              */}
              {"target" in current && (
                <p>
                  {lockedFieldNotice(lockedReason("steps[].target") ?? "live_browser_required")}
                </p>
              )}
              {current.type === "drag" && (
                <p>
                  {lockedFieldNotice(
                    lockedReason("steps[].drop_target") ?? "live_browser_required",
                  )}
                </p>
              )}
              {current.type === "assertion" && current.assertion.target && (
                <p>
                  {lockedFieldNotice(
                    lockedReason("steps[].assertion.target") ?? "live_browser_required",
                  )}
                </p>
              )}
            </>
          ) : null
        }
        onSaveStep={(patch) => {
          if (current === null) return;
          apply({ op: "update", step_id: current.id, ...patch });
        }}
        /*
          **감싸서 넘긴다.** `openBrowser` 를 그대로 주면 React 가 클릭 이벤트를 첫 인자로
          넘기고, 011 이 그 자리를 지시문으로 쓰기 시작했으므로 이벤트 객체가 지시문이
          된다 — 실제로 그 상태를 만들었고 `EditEntryPoints` 가 잡았다.
        */
        onOpenBrowser={() => openBrowser()}
        onReloadDefinition={load}
        onOverwriteStale={() => runAction("save.overwriteStale")}
        onAction={runAction}
        busy={saving}
      />

      {/* ─── 이탈 확인 (006 FR-208 · ui-contract §6) ────────────────────────── */}
      {/*
        017 T051 — 역할 alertdialog 를 단 div 에서 `AlertDialog` 로. 초점이 창 안의 「머무르기」에서 시작하고, Esc 가
        「머무르기」와 같으며, 바깥을 눌러도 닫히지 않고, 닫히면 연 자리로 돌아간다. 모양과 조작 줄은 실행 화면의 확인
        창과 **같은 부품**이다 — 되돌리는 조작이 먼저, 잃는 쪽(버리고 나가기)은 위험 형태, 주 선택이 끝 (SC-010).
      */}
      {leaving !== null && (
        <AlertDialog
          open
          onOpenChange={(open) => {
            if (!open) setLeaving(null);
          }}
        >
          <AlertDialogContent aria-describedby={undefined}>
            <AlertDialogTitle>{unsavedLeaveWarning(pending)}</AlertDialogTitle>
            <AlertDialogFooter>
              <AlertDialogCancel>머무르기</AlertDialogCancel>
              <Button
                variant="danger"
                onClick={() => {
                  const next = leaving;
                  setOps([]);
                  setLeaving(null);
                  next();
                }}
              >
                버리고 나가기
              </Button>
              <Button
                onClick={() => {
                  const next = leaving;
                  setLeaving(null);
                  save();
                  next();
                }}
              >
                저장하고 나가기
              </Button>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
    </>
  );
}

/**
 * 국면 보조 영역의 편집 국면 고유 내용.
 *
 * 테스트 이름·시작 주소·지시문은 **조작 팔레트**가 갖는다 (FR-235 — 조작마다 집이
 * 하나다). 여기 남는 것은 조작이 아닌 것 둘 — 민감 변수 공개와 개별 되돌리기다.
 */
function EditFields({
  sensitiveNames,
  ops,
  steps,
  onRevert,
  stepFocused,
}: {
  sensitiveNames: string[];
  ops: EditOp[];
  steps: Step[];
  onRevert: (index: number) => void;
  /** 이 자리에 Step 편집면이 함께 걸려 있는가 (008 · `DETAIL_PLACEMENT.editing`) */
  stepFocused: boolean;
}) {
  /*
    008 — **빈 자리를 빈 채로 두지 않는다.**

    이 영역은 007 2회차에 남는 높이 전부를 갖게 됐다 (FR-257). 그런데 담을 것이
    「민감 변수 안내」와 「저장하지 않은 변경」 둘뿐이라, 갓 들어온 편집 화면에서는 둘 다
    비어 화면의 절반이 아무 말도 하지 않았다. 1회차에는 같은 내용이 42px 띠에 있어서
    보이지 않던 공백이다.

    무엇을 하면 되는지 말한다 — 자리를 없애지는 않는다 (FR-261).
  */
  if (!stepFocused && sensitiveNames.length === 0 && ops.length === 0) {
    return (
      <div
        data-edit-fields-empty
        className="flex-1 min-h-0 flex flex-col items-center justify-center gap-[10px] text-center"
      >
        <svg className="text-ink-3" width="30" height="30" viewBox="0 0 32 32" fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="3" y="5" width="26" height="6" rx="1.5" />
          <rect x="3" y="13" width="26" height="6" rx="1.5" strokeDasharray="3 3" />
          <rect x="3" y="21" width="26" height="6" rx="1.5" strokeDasharray="3 3" />
        </svg>
        <div className="font-sans text-[14px] font-semibold leading-none">고칠 Step 을 고르세요</div>
        <div className="font-sans text-[12px] leading-[1.4] font-normal text-ink-3 max-w-[420px]">
          왼쪽 목록에서 수정할 Step을 선택하세요.
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-[10px]">
      {/* FR-212 — 어떤 변수가 민감인지 밝히고, 값은 화면에 오지 않는다고 말한다. */}
      {sensitiveNames.length > 0 && (
        <p className="font-sans text-[12px] leading-[1.4] font-normal text-ink-3 m-0">
          민감 변수 <span className="font-mono">{sensitiveNames.join(", ")}</span> (값은 표시되지
          않습니다)
        </p>
      )}

      {/* 개별 되돌리기 (006 FR-190). 되돌리기는 연산을 목록에서 빼는 것이다. */}
      {ops.length > 0 && (
        <div>
          <strong className="font-sans text-[12px] font-semibold leading-[1.4] text-ink-2">저장하지 않은 변경</strong>
          <ul className="font-sans text-[12px] leading-[1.4] font-normal text-ink-3 mt-[6px] mx-0 mb-0 pl-[18px]">
            {ops.map((op, i) => (
 <li key={`${op.op}-${i}`} className="flex items-center gap-[6px]">
                <span className="font-mono flex-1">{describeOp(op, steps)}</span>
                <Button variant="nav" onClick={() => onRevert(i)}>
                  되돌리기
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** 변경 하나를 사람이 읽을 수 있게 적는다. 무엇을 되돌리는지 알아야 고를 수 있다. */
function describeOp(op: EditOp, steps: Step[]): string {
  const numberOf = (id: string) => {
    const at = steps.findIndex((s) => s.id === id);
    return at >= 0 ? stepNumber(at) : id;
  };
  switch (op.op) {
    case "insert":
      return `Step ${stepNumber(op.at)} 자리에 ${manualStepLabel(op.spec)} 추가`;
    case "update": {
      const fields = [
        op.label !== undefined ? "이름" : null,
        op.value !== undefined ? "입력값" : null,
        op.timeout_ms !== undefined ? "대기 시간" : null,
        op.tab !== undefined ? "탭" : null,
        op.url !== undefined ? "주소" : null,
        op.assertion_value !== undefined ? "기대값" : null,
        op.intent !== undefined ? "의도" : null,
        op.clear_mismatch === true ? "결함 후보 표시 해제" : null,
      ].filter((f): f is string => f !== null);
      return `Step ${numberOf(op.step_id)} · ${fields.join("·")} 수정`;
    }
    case "delete":
      return `Step ${op.step_id} 삭제`;
    case "reorder":
      return "Step 순서 변경";
    case "set_name":
      return `테스트 이름 → ${op.name}`;
    case "set_start_url":
      return `시작 주소 → ${op.url}`;
  }
}
