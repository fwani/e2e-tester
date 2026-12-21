import { IconButton } from "../../ui/IconButton";
import { ToolPanel } from "../../ui/ToolPanel";
/**
 * 통합 작업 화면의 껍데기 (007 T018 · FR-217·FR-218·FR-218c).
 *
 * **이 컴포넌트는 표시만 한다.** 데이터를 읽지 않고 명령을 만들지 않는다. 국면 어댑터
 * (`SessionScreen`·`ResultView`·`EditView`)가 `WorkbenchModel` 을 만들어 넘긴다 —
 * 소유와 표시를 나눈 것이 이 라운드의 구조적 수정이다 (research R2).
 *
 * ## 3층 구조
 *
 * 층의 구성·순서·개수는 **국면에 따라 바뀌지 않는다** (FR-218c).
 *
 *   ① 헤더 60px       — 제품 표시 · 구분선 · 경로 · 국면 알약
 *   ② 국면 띠 74px    — 국면 표시 → 테스트 이름 → 결말 요약 → 주요 조작
 *      알림            — 있을 때만
 *   ③ 본문             — 좌: 대상 앱 + 국면 보조 / 우: Step 목록 460px
 *      Step 상세       — 우측에서 겹치는 640px
 *
 * **60px 과 74px 은 007 이 새로 정한 값이 아니다.** 확정 디자인 5종
 * (`Main`·`RunnerPaused`·`Takeover`·`AiRecord`·`RunResult`)에 모두 있다. 460px 은 Step
 * 패널을 가진 3종이 공유한다 (research R1). 통합은 확정 디자인을 벗어나는 일이 아니라
 * 이미 공유되던 문법으로 나머지를 모으는 일이다.
 *
 * ## 폭
 *
 * 최소 기준 폭 1440px. 그보다 좁으면 재배치하지 않고 스크롤한다 (DC-011 유지). 넓으면
 * **좌측 대상 앱 영역만** 늘어나고 Step 패널 460px 은 고정이다 (FR-218a).
 */
import { ToastDock } from "../../ui/Toast";
import { useState, type CSSProperties, type ReactNode } from "react";
import { Button } from "../../ui/Button";
import { Input } from "../../ui/Input";
import { AiAuthoringPanel, type AuthoringEntry } from "./AiAuthoringPanel";
import type { WorkPlan } from "../../api/client";

import type { ArtifactKind, RefindHistoryEntry, RepickSlot } from "../../api/client";
import { Artboard } from "../design/Chrome";
import type { ActionId } from "../../lib/actions";
import type { CapabilityMap } from "../../lib/capabilities";
import { CHAT_SLOT_CLASS, STEP_FOOTER_MAX_CLASS, flexClassOf, splitFor } from "../../lib/layout";
import { NoticeStack } from "./NoticeStack";
import { PhaseBar, type PhaseGroupPick, type PhaseNameEdit } from "./PhaseBar";
import { StepDetail } from "./StepDetail";
import { StepList } from "./StepList";
import { TargetPane } from "./TargetPane";
import { WorkArea } from "./WorkArea";
import type { WorkbenchModel } from "./model";

import { Scrim } from "../../ui/Surface";


/** 최소 기준 폭. 확정 디자인 6종 공통값 (research R1). */
export const BASE_WIDTH = 1440;


export interface WorkbenchProps {
  model: WorkbenchModel;

  /** 국면 띠 오른쪽의 주요 조작. 어댑터가 `ActionButton` 으로 만들어 넘긴다 */
  phaseActions: ReactNode;
  /**
   * 국면 띠의 테스트 이름을 **그 자리에서** 고친다 (011 UC-011-2).
   *
   * `phaseActions` 와 같은 규율이다 — 국면 어댑터가 만들어 넘기고 이 컴포넌트는 자리만
   * 준다. 주지 않으면 이름은 읽기 전용 표시로 남는다.
   */
  phaseName?: PhaseNameEdit;
  /** 저장할 그룹 (013 FR-443). 국면 어댑터가 만든다 */
  phaseGroup?: PhaseGroupPick;
  /**
   * 알림 자리에 함께 오는 것 (실시간 통로 끊김 배너 등).
   *
   * `Notice` 로 표현할 수 없는 알림 — 조작 식별자를 갖지 않는 자체 버튼이 있는 것 —
   * 을 위한 자리다. **자리는 같다** — 알림이 국면마다 다른 곳에 나타나면 사용자는
   * 그것을 찾아야 한다 (T020 의 이유와 같다).
   */
  noticesExtra?: ReactNode;
  /** 헤더 오른쪽의 이동 조작 */
  headerActions?: ReactNode;
  /** Step 행 안의 편집 조작 */
  rowActions?: WorkbenchStepActions;
  /** Step 패널 헤더 오른쪽에 얹는 것 — **짧은 표식**의 자리다 */
  stepHeaderExtra?: ReactNode;
  /**
   * Step 패널 머리 아래 **한 줄 전체**의 띠 (2026-09-11 사용자 보고).
   *
   * 016 의 재녹화 띠가 산다. 처음에는 `stepHeaderExtra` 에 걸었고 머리 한 줄에서 60px
   * 남짓을 받아 확정·버리기 버튼이 보이지 않았다 (`StepList` 의 `band` 주석). 문장과
   * 조작을 가진 것은 자기 줄이 필요하다.
   */
  stepBand?: ReactNode;
  /**
   * 027 FR-014 — **이 화면이 실제로 이어 둔 조작들** (쉼표로 이은 문자열).
   *
   * 화면이 손으로 적지 않는다 — `actionWiring` 이 능력 묶음에서 도출한 값이다.
   * 검사가 이것을 조작표와 대조해 「표는 할 수 있다는데 눌러도 아무 일이 없는」 조작을
   * 잡는다 (contracts/wiring-contract §3).
   *
   * **표시에 영향을 주지 않는다.** 머리띠 `div` 의 속성일 뿐이다.
   */
  wiredActions?: string;
  /**
   * 좌측 열 **아래**에 얹는 것 (016).
   *
   * 016 의 대화 패널이 여기 산다. 배치 계약(007 FR-218·008)을 건드리지 않기 위해
   * 새 영역을 만드는 대신 확장 자리를 하나 더 뒀다 — 영역의 **순서와 개수**가 국면에
   * 따라 바뀌지 않는다는 성질(FR-218c)이 그대로여야 한다.
   *
   * `noticesExtra`·`stepHeaderExtra` 와 같은 종류의 자리이며, 없으면 **아무 자리도
   * 차지하지 않는다.**
   */
  leftExtra?: ReactNode;
  /** AI 작성 흐름에서만 진행과 대화를 독립 사이드바에 둔다. */
  aiAuthoringSidebar?: boolean;
  /**
   * 작성 현황에 쌓이는 **한 줄기 대화** (2026-09-28 사용자 요청).
   *
   * 사람이 쓴 것·AI 의 답·수행 자취가 **받은 순서 그대로** 들어 있다. 화면이 시각으로
   * 다시 세우지 않는다 — 셋이 같은 통로로 오므로 받은 순서가 실제 순서다.
   */
  authoringLog?: AuthoringEntry[];
  /** 이 세션이 요구받은 것과 진척 (025 US5). 없으면 아무것도 그리지 않는다. */
  workPlan?: WorkPlan | null;
  onRevertPlanItem?: (itemId: string) => void;
  /** 완료 보고와 함께 보일 남은 항목 (025 FR-028). */
  remainingItems?: { order: number; text: string }[];
  /** 세션을 열 때 사람이 준 지시문. 대화의 첫 차례로 선다 (FR-063). */
  authoringInstruction?: string | null;
  /** Step 이 0개일 때의 안내. 국면마다 다르다 */
  stepEmptyNotice?: ReactNode;
  /**
   * 삭제 대상 고르기 (011). `StepList` 로 그대로 내려간다.
   *
   * `rowActions`·`phaseName` 과 같은 규율이다 — 국면 어댑터가 만들고 이 컴포넌트는
   * 자리만 준다. 주지 않으면 체크 칸을 그리지 않는다 (UC-011-14).
   */
  deleteTargets?: Parameters<typeof StepList>[0]["deleteTargets"];
  /** 016 — 교체 대상인 Step id 들 (FR-024). `StepList` 로 그대로 내려간다 */
  rerecordTargets?: Parameters<typeof StepList>[0]["rerecordTargets"];
  /** 026 FR-033 — 지금 고치는 중인 Step (하나). **통과만 한다** */
  stepEditTarget?: Parameters<typeof StepList>[0]["stepEditTarget"];
  /** 029 FR-025 — 테스트의 다시 찾기 이력 전부. 지목한 Step 것만 상세로 내려간다 */
  refindHistory?: RefindHistoryEntry[];
  /** Step 패널 바닥의 조작 블록. **일곱 국면에서 같은 자리다** (FR-235) */
  stepFooter?: ReactNode;
  /**
   * Step 상세 안, 항목 순서 사이에 국면이 얹는 것 (FR-231).
   *
   * 편집 국면의 `tab`·`url`·`기대값` 처럼 **그 국면에만 있는 필드**의 자리다. 자리를
   * 따로 만들지 않고 상세의 항목 순서 안에 두는 이유는, 국면에 따라 같은 자리가 다른
   * 뜻을 갖지 않게 하는 것이다.
   */
  stepDetailExtra?: ReactNode;
  /**
   * Step 상세가 자기 편집 입력(표시 이름·입력값·대기 시간)을 갖는가 (008).
   *
   * 편집 국면은 `false` 다 — 그 국면은 `stepDetailExtra` 로 **입력할 때마다 변경 연산을
   * 쌓는** 편집면을 넣기 때문에, 둘을 함께 그리면 같은 값에 입력칸이 둘 생기고 커밋
   * 방식이 다른 둘이 한 화면에 놓인다 (006 FR-188~FR-190).
   */
  /**
   * 027 — Step 편집면에 넘길 민감 변수 이름. **통과만 한다**
   */
  stepDetailSensitiveNames?: string[];
  /**
   * 027 FR-004 — 편집면의 입력을 **즉시** 받는 통로. **통과만 한다**
   *
   * 편집 화면은 이것을 주고(연산을 쌓는다), 세션 화면은 주지 않는다(저장으로 모은다).
   */
  stepDetailOnFieldChange?: Parameters<typeof StepDetail>[0]["onFieldChange"];

  /**
   * 결함 후보 표시를 걷어낸다 (020 FR-027).
   *
   * **없으면 조작이 그려지지 않는다.** 정의를 고칠 수 없는 국면(결과 화면)에서 눌리지
   * 않는 단추를 두면 사용자가 왜 안 되는지 묻게 된다.
   */
  onClearMismatch?: (stepId: string) => void;

  onSelectStep: (stepId: string) => void;
  onCloseDetail: () => void;
  onSaveStep?: (patch: {
    label?: string;
    value?: string;
    timeout_ms?: number;
    sensitive?: boolean;
  }) => void;
  onRepick?: (slot: RepickSlot) => void;
  onSelectArtifact?: (kind: ArtifactKind) => void;
  onOpenBrowser?: () => void;
  onChooseBlocked?: (choice: string, answer?: string) => void;
  onReloadDefinition?: () => void;
  onOverwriteStale?: () => void;
  onDismissNotice?: (id: string) => void;
  /**
   * AI 실패 배너를 **치운다** (2026-09-28 사용자 보고).
   *
   * > 「확인이 필요합니다 부분은, 한번 뜨면 제거가 안됨」
   *
   * 주지 않으면 X 가 서지 않는다 — 다른 확장 자리(`onDismissNotice`)와 같은 규율이다.
   */
  onDismissAiError?: () => void;
  /** 비활성 조작의 해소 방법을 눌렀을 때. 그 조작을 실제로 실행한다 */
  onAction?: (action: ActionId) => void;
  busy?: boolean;
}

type WorkbenchStepActions = NonNullable<
  Parameters<typeof StepList>[0]["rowActions"]
>;

export function Workbench({
  model,
  phaseActions,
  phaseName,
  phaseGroup,
  noticesExtra,
  headerActions,
  rowActions,
  stepHeaderExtra,
  stepBand,
  wiredActions,
  leftExtra,
  aiAuthoringSidebar = false,
  authoringLog = [],
  workPlan = null,
  onRevertPlanItem,
  remainingItems = [],
  authoringInstruction = null,
  stepEmptyNotice,
  deleteTargets,
  rerecordTargets,
  stepEditTarget,
  refindHistory,
  stepFooter,
  stepDetailExtra,
  stepDetailSensitiveNames,
  stepDetailOnFieldChange,
  onClearMismatch,
  onSelectStep,
  onCloseDetail,
  onSaveStep,
  onRepick,
  onSelectArtifact,
  onOpenBrowser,
  onChooseBlocked,
  onReloadDefinition,
  onOverwriteStale,
  onDismissNotice,
  onDismissAiError,
  onAction,
  busy = false,
}: WorkbenchProps) {
  const [aiOpen, setAiOpen] = useState(true);
  const [asideWidth, setAsideWidth] = useState(340);
  const showAi = aiOpen && model.detail === null;
  const aiAttention = model.work?.kind === "ai_progress" || model.work?.kind === "takeover_guide"
    ? model.work.blocked !== null ? "답변 대기" : model.work.error !== null ? "오류 확인 필요" : null
    : null;
  const capabilities: CapabilityMap = model.capabilities;

  /**
   * 세로 배분 — **국면으로 한 번 조회한다** (FR-256 · `lib/layout.ts`).
   *
   * 표시 컴포넌트가 배분표를 직접 읽지 않는다. 읽게 하면 각자 해석하게 되고, 그것이
   * 1회차에 두 파일이 각자 하드코딩한 것과 같은 상태다 (spec S-12).
   */
  const split = splitFor(model.phase);
  const targetClass = flexClassOf(split.targetSlot);
  const workClass = flexClassOf(split.workArea);

  /*
    Step 상세 — **구현도 하나, 자리도 하나다** (FR-229·FR-230).

    008 은 자리를 국면별 표(`DETAIL_PLACEMENT`)로 뺐고 편집 국면만 ③-b 인라인이었다.
    사용자가 그 배치를 문제로 보고했다 (2026-09-09 — 「한쪽에 뜨도록 해야함」). 자리는
    우측 겹침 하나로 돌아왔고 표는 없어졌다 (`lib/layout.ts` 의 그 자리 주석).
  */
  /**
   * 지목한 Step 의 화면 (011). 모델의 Step 목록에서 지목한 것을 찾아 꺼낸다.
   *
   * **`WorkbenchStep` 에서 읽는다** — 상세 모델(`StepDetail`)에 넣지 않은 이유는 그것이
   * 「정의와 그때 시도한 것」의 모음이고, 화면은 **행의 사실**이기 때문이다. 결과 목록의
   * 행이 이미 그 값을 들고 있다.
   */
  const focusedStep = model.steps.find((s) => s.id === model.focusedStepId);
  const detailShot =
    focusedStep === undefined || focusedStep.screenshotUrl === undefined
      ? undefined
      : {
          url: focusedStep.screenshotUrl,
          note: focusedStep.screenshotNote ?? "이 Step 의 화면이 남아 있지 않습니다.",
        };

  const detailNode =
    model.detail === null ? null : (
      <StepDetail
        detail={model.detail}
        capabilities={capabilities}
        /*
          011 UC-011-20 — 지목한 Step 의 화면. **모델에서 온다** — 이 컴포넌트는 데이터를
          읽지 않는다 (007 의 소유와 표시 분리). 결과 국면 어댑터만 값을 채운다.
        */
        shot={detailShot}
        sensitiveNames={stepDetailSensitiveNames}
        refindHistory={
          model.detail.step !== null
            ? (refindHistory ?? []).filter((e) => e.step_id === model.detail?.step?.id)
            : []
        }
        onFieldChange={stepDetailOnFieldChange}
        busy={busy}
        onSave={onSaveStep ?? (() => undefined)}
        onRepick={onRepick ?? (() => undefined)}
        onClose={onCloseDetail}
        onRemedy={onAction}
        extraFields={stepDetailExtra}
        onClearMismatch={
          onClearMismatch !== undefined && model.detail.step !== null
            ? () => onClearMismatch(model.detail!.step!.id)
            : undefined
        }
      />
    );

  return (
    /*
      `fill` — **화면 전체 높이를 창에 맞추고 Step 목록이 스크롤한다.**

      이전에는 `minHeight` 만 있어 Step 이 쌓일수록 아트보드가 길어졌다. 목록에는 이미
      `overflowY: auto` 가 있었지만 부모가 무한히 늘어나므로 스크롤할 것이 남지 않았고,
      그 결과 헤더·국면 띠·미러가 위로 밀려 올라갔다 — 사용자가 Step 을 볼수록 지금
      무엇이 일어나는지를 보지 못하게 된다.

      창이 기준 높이(900)보다 작으면 `minHeight` 가 이겨 종전처럼 페이지가 스크롤한다.
    */
    <Artboard
      width={BASE_WIDTH}
      minHeight={900}
      fill
      // 머리띠는 가로 스크롤 영역 밖이다 — 좁은 창에서 본문이 스크롤해도 창 폭에 선다 (017 B-11 · layout-contract-v3 L3).
      header={
        <div data-shell="header" data-wired-actions={wiredActions} className="workbench-toolbar">
          <PhaseBar bar={model.phaseBar} testName={model.testName} rename={phaseName} group={phaseGroup}
            testId={model.testId}
            actions={<>{phaseActions}{aiAuthoringSidebar && <Button layout="ai-steps-switch" onClick={() => { onCloseDetail(); setAiOpen(false); }}>Steps 보기</Button>}{aiAuthoringSidebar && <Button aria-expanded={showAi} aria-controls="ai-authoring-sidebar" onClick={() => { onCloseDetail(); setAiOpen(!showAi); }}>{aiAttention ?? "AI 작성 현황"} · {showAi ? "접기" : "열기"}</Button>}<ToolPanel label="화면 메뉴" triggerSize="md" icon="more"><div>{headerActions}</div></ToolPanel></>} />
        </div>
      }
    >
      <ToastDock />

      {/* ─── 층③ 본문 ──────────────────────────────────────────────────────── */}
      {/*
        `position: relative` 는 Step 상세 겹침 패널의 기준이다. `Artboard` 를 고치지
        않고 여기서 기준을 잡는다 — `Artboard` 는 확정 디자인 8종이 공유하는 껍데기이므로
        007 이 그 안쪽 배치를 바꾸지 않는다.
      */}
      <div className="flex-1 min-h-0 flex relative" data-ai-layout={aiAuthoringSidebar || undefined} data-ai-open={showAi} data-ai-detail={model.detail !== null} style={{ "--ai-aside-width": `${asideWidth}px` } as CSSProperties}>
        {/*
          알림 — **한 자리이고, 화면을 밀어내지 않는다** (2026-09-09 사용자 보고).

          ## 무엇이 문제였나

          이전에는 국면 띠 바로 아래 **문서 흐름 안에** 있었다. 자리를 하나로 모은 것은
          007 T020 의 옳은 결정이었지만, 흐름 안에 있으면 알림이 뜰 때마다 아래 전부가
          그만큼 내려간다. 사용자가 보고한 것: 「알림으로 인해 아래 화면들이 내려가는데,
          화면이 내려가서 문제」. 미러가 줄고, 보고 있던 Step 행의 자리가 바뀐다.

          ## 왜 사라지는 토스트가 아닌가

          사용자는 「토스트로 만들어야함」이라고 적었고, 요구의 실체는 **화면을 밀지 말라**
          는 것이다. 그러나 이 저장소는 알림을 사라지게 두지 않는다 — 005 FR-154·FR-158
          (U-09)이 「토스트로 끝내지 않는 이유는 사라지면 근거가 남지 않기 때문이다」로
          정했고, 실패 사유·세션 유실·저장 안내는 사용자가 다시 읽어야 하는 것들이다.

          그래서 **띄우기만 한다**: 겹쳐 뜨고, 스스로 사라지지 않는다. 지울 수 있는 것은
          지금처럼 「닫기」로 지운다.

          ## 자리 — **오른쪽 위** (2026-09-10 사용자 결정)

          「토스트 알림의 위치를 오른쪽 위로 정의한다 (mac 의 알림과 같은 개념)」.

          2026-09-09 에는 좌측 영역 **아래쪽**이었다. 근거는 「위쪽에 두면 미러의 머리를
          가린다」였는데, 그 자리는 미러가 있는 국면에서만 뜻이 있었다 — 결과·편집
          국면에서는 본문 위 아무 데나였다. 자리를 뷰포트에 고정하면 그 차이가 사라지고,
          「알림은 늘 같은 데서 뜬다」가 국면을 넘어 성립한다 (FR-235 와 같은 성질).

          형태는 `ui/Toast` 의 `TOAST_VIEWPORT_CLASSES` **하나**가 갖는다 (017 B-01 · Phase 10).
          이 자리는 전에 그 문자열을 복사해 따로 적었고, 2026-09-11 에 국면 띠 몫을 고칠 때
          이 복사본이 빠져 결과·녹화 화면의 알림이 국면 띠를 덮었다. 복사본을 두지 않는다.
        */}
        {/*
          **알림 층을 여기서 그리지 않는다** (2026-09-16 · 017 Phase 10).

          층은 앱 뿌리(`ui/Toast` 의 `<Toaster>`)에 하나뿐이고, 자리는 화면 아래다 — 오른쪽 위에
          두었던 것이 Step 패널의 머리 줄과 첫 행들을 가렸다(N-02). `NoticeStack` 은 이제 자리를
          모르고 알림을 부품에 넘기기만 한다.

          `noticesExtra` 는 **알림이 아니라 흐름 안 띠**다(실시간 연결 끊김 · 초안에서 시작).
          층에 얹혀 있었을 뿐이므로 본문 맨 위 제자리에 둔다 — 띄우지 않고, 자리를 차지한다.
        */}
        <NoticeStack notices={model.notices} onAct={onAction} onDismiss={onDismissNotice} />
        {noticesExtra !== undefined && noticesExtra !== null && (
          <div data-workbench-notice-band className="absolute top-0 left-0 right-0 z-10 p-s3 flex flex-col gap-s2">
            {noticesExtra}
          </div>
        )}

        {/*
          좌 — ③-a 대상 앱 슬롯 + ③-b 국면 작업 영역. 남는 **폭**을 가져간다 (FR-218a).
          두 자리의 **순서와 개수**는 국면에 따라 바뀌지 않고 (FR-218c), 세로 비율만
          국면이 정한다 (FR-256).
        */}
        {/*
          좌 — 대상 앱 + 국면 작업 영역. **남는 폭 전부** (FR-218a).

          `data-workbench-left-column` 은 011 이 더한 표식이다. Step 상세가 이 영역 **위로**
          겹치므로(밀어내지 않으므로), 「상세를 열고 닫아도 이 열의 폭 선언이 같은가」를
          검사가 셀 수 있어야 한다 (UC-011-8).
        */}
        <StepList
          steps={model.steps}
          authoring={model.authoring}
          focusedStepId={model.focusedStepId}
          onSelect={onSelectStep}
          rowActions={rowActions}
          headerExtra={stepHeaderExtra}
          band={stepBand}
          emptyNotice={stepEmptyNotice}
          deleteTargets={deleteTargets}
          rerecordTargets={rerecordTargets}
          stepEditTarget={stepEditTarget}
          footer={stepFooter}
          footerMax={STEP_FOOTER_MAX_CLASS[model.phase]}
        />
        <div data-workbench-left-column data-workbench-phase={model.phase} className="flex-1 min-w-0 flex flex-col">
          <TargetPane
            target={model.target}
            sizeClass={targetClass}
            sizeKind={split.targetSlot.kind}
            capabilities={capabilities}
            onSelectArtifact={onSelectArtifact}
            onOpenBrowser={onOpenBrowser}
            onRemedy={onAction}
          />
          {/*
            국면 작업 영역이 없으면 **자리를 차지하지 않는다.** 그것 때문에 다른 영역의
            자리가 바뀌어서는 안 된다 (FR-218e) — 배분표가 그 국면에서 ③-a 를 `fill` 로
            정하므로 아래가 없어지면 위가 그만큼 늘어난다. 영역의 순서·개수는 그대로다.
          */}
          {model.phase === "editing" && model.detail !== null && (
            <div data-workbench-detail-layer data-edit-detail-inline>{detailNode}</div>
          )}
          {model.work !== null && (!aiAuthoringSidebar || !["ai_progress", "takeover_guide"].includes(model.work.kind)) && (
            <WorkArea
              work={model.work}
              sizeClass={workClass}
              sizeKind={split.workArea.kind}
              chooseBlocked={capabilities["ai.chooseBlocked"]}
              onChooseBlocked={onChooseBlocked}
              onReload={onReloadDefinition}
              onOverwriteStale={onOverwriteStale}
              onDismissError={onDismissAiError ?? null}
              busy={busy}
            />
          )}
          {/*
            016 — 대화 패널. 없으면 자리를 차지하지 않는다 (`WorkArea` 와 같은 규칙).
            대상 앱과 작업 영역 **아래**인 이유: 대화는 화면을 보면서 하는 일이고,
            화면을 밀어내면 그 전제가 깨진다.

            ## 배분을 내려 준다 (2026-09-11 사용자 보고)

            > 「ai 대화가 미리보기 화면을 덮쳐서 아무것도 보이지 않는다」

            016 은 이 자리를 **선언 없이** 걸었다. 선언이 없는 flex 자식은 최소 높이가
            「내용 전체」이고, 위의 대상 앱 슬롯은 `flex-1`(basis 0)이라 더 줄일 것이
            없다 — 그래서 대화가 길어질수록 미러가 0 에 가까워졌다. 화면을 밀어내지
            않는다는 위 전제가 **선언으로 뒷받침되지 않은 상태**였다.

            그래서 다른 두 자리와 같은 규율을 받는다: 크기는 이 컴포넌트가 아니라
            `lib/layout.ts` 가 정하고(`CHAT_SLOT_CLASS`), 여기서는 자리만 준다. 껍데기
            `div` 를 한 겹 두는 이유는 `leftExtra` 가 `ReactNode` 라 props 로 크기를
            내려줄 수 없기 때문이다 — `WorkArea` 처럼 `sizeClass` 를 받게 하면 이 확장
            자리에 오는 것이 무엇이든 대화 패널의 사정을 알아야 한다.

            여백과 경계는 **③-b 와 같은 것을 쓴다** (`WorkArea` 의 그 줄). 016 은 이
            자리를 맨몸으로 걸어서 대화 문장이 창 왼쪽 끝에 붙어 있었다 — 위의 두 자리와
            달리 「자리」로 읽히지 않고, 미러 아래로 흘러나온 것처럼 보인다. 새 값을
            만들지 않는다: 셋째 자리도 좌측 열의 자리이므로 같은 문법을 받는다.
          */}
          {!aiAuthoringSidebar && leftExtra != null && leftExtra !== false && (
            <div
              data-workbench-left-extra
              className={`border-t border-hair-2 bg-sunken-2 ${CHAT_SLOT_CLASS} py-s3 px-s4`}
            >
              {leftExtra}
            </div>
          )}
        </div>

        {aiAuthoringSidebar && (
          <aside id="ai-authoring-sidebar" className="ai-authoring-sidebar" hidden={!showAi} aria-label="AI 작성 현황">
            <div className="ai-sidebar-heading">
              <h2>AI 작성 현황</h2>
              <IconButton label="AI 작성 현황 접기" icon="collapse" variant="ghost" onClick={() => setAiOpen(false)} />
            </div>
            <label className="ai-sidebar-width">패널 너비
              <Input aria-label="AI 작성 패널 너비" type="range" min="300" max="440" step="20" value={asideWidth} onChange={(event) => setAsideWidth(Number(event.target.value))} />
            </label>
            <AiAuthoringPanel entries={authoringLog} instruction={authoringInstruction} work={model.work} status={aiAttention ?? model.phaseBar.phaseLabel}
              chooseBlocked={capabilities["ai.chooseBlocked"]} onChooseBlocked={onChooseBlocked} busy={busy}
              onDismissError={onDismissAiError ?? null}
              plan={workPlan} onRevertItem={onRevertPlanItem} remainingItems={remainingItems}>
              {leftExtra}
            </AiAuthoringPanel>
          </aside>
        )}
        {aiAuthoringSidebar && model.detail !== null && (
          <aside data-workbench-detail-layer className="ai-step-detail" aria-label="Step 상세">{detailNode}</aside>
        )}

        {/* 우 — Step 목록 460px 고정 */}


        {/*
          Step 상세 — **모든 국면에서 이 자리다** (FR-230 · 2026-09-09 사용자 보고).

          007 이 자리를 하나로 고정한 이유는 S-05 였고, 그 실제 원인은 구현이 둘이라
          갈라진 것이었다. 008 은 그 사실에 근거해 자리를 국면별 표로 뺐지만, 사용자가
          필요로 한 것은 **자리도 하나**라는 성질이었다 — 같은 것을 보는 곳이 두 군데면
          매번 어디를 볼지 판단해야 한다.

          ## 2026-09-10 (011) — 오른쪽에서 왼쪽으로

          사용자 보고: 「STEP 상세 는 오버레이로 오른쪽으로 뜨고있는데 스텝리스트 왼쪽으로
          수정한다」. `right: 0` 이면 상세가 **Step 목록을 덮는다** — 방금 고른 행을 보면서
          상세를 읽을 수 없고, 무엇을 골랐는지 확인하려면 닫아야 했다.

          `right-steps`(= `--w-steps` = `STEP_PANEL_WIDTH`) 로 목록 왼쪽 가장자리에 붙인다. 1440px 기준으로 상세
          640px 왼쪽에 대상 앱 340px 가 남는다.

          **겹침은 유지한다** (clarify 결정 1). 대상 앱을 밀어 나란히 놓으면 최소 기준
          폭에서 미러가 **상시로** 좁아지는데, 상세가 닫혀 있는 시간이 열려 있는 시간보다
          길다. 볼 때만 가리는 쪽이 총비용이 작다.

          **`left: 0` 이 필요하다** (UC-011-9). 없으면 절대 배치 상자가 내용 폭으로 줄어들고,
          판 옆의 빈 자리에서 클릭이 그 아래 미러에 닿는다 — 010 이 미러 조작을 만들었으므로
          사용자가 보이지 않는 곳을 실제로 조작하게 된다. 층이 그 영역을 덮어 삼킨다.
        */}
        {model.detail !== null && model.phase !== "editing" && !aiAuthoringSidebar && (
          <Scrim
            data-workbench-detail-layer
            strength="soft"
            /*
              `right-steps` 는 Step 패널 폭(`--w-steps` = 460px)이다 — 상세가 목록을
              덮지 않는다는 계약이 이 한 값에 걸려 있다.

              DC-011 — 창이 확정 디자인의 기준 폭(640px)보다 좁으면 **기준 폭을 유지한
              채 스크롤한다.** 겹침이 절대 배치라 페이지 스크롤이 닿지 않으므로 가로
              스크롤을 여기서 준다. 없으면 좁은 창에서 판이 잘린 채 접근할 수 없다.
            */
            layout="absolute top-0 left-steps right-0 bottom-0 flex justify-end z-20 overflow-x-auto overflow-y-auto"
          >
            {detailNode}
          </Scrim>
        )}
      </div>
    </Artboard>
  );
}
