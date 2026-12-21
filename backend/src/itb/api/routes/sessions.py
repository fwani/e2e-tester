"""세션 엔드포인트. FR-023·FR-028~FR-043·FR-061. contracts/rest-api.md §세션.

**명령은 REST, 관찰은 WebSocket.** 이 라우터가 명령을 받아 상태 기계에 적용하고 즉시
반환한다. 실제 실행은 러너 태스크가 담당한다 (research R1).
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from itb.api.errors import (
    ErrorBody,
    ErrorCode,
    bad_request,
    conflict,
    error_payload,
    not_found,
)
from itb.api.state import AppState, get_state

if TYPE_CHECKING:  # pragma: no cover - 타입 검사 전용
    # 런타임에는 지연 임포트한다 (이 모듈의 관행). 애너테이션만 여기서 안다.
    from itb.authoring.blocked import AiChoice
from itb.api.ws.control_channel import (
    ChannelState,
    ControlRejected,
    state_message,
    validate,
)
from itb.authoring.refind import (
    RefindProposal,
    RefindRefused,
    apply_proposal,
    check_refindable,
    history_entry,
    target_at,
)
from itb.authoring.rerecord import (
    EmptyRangeError,
    NothingCreatedError,
    RangeNotContiguousError,
    RerecordTransaction,
    validate_range,
)
from itb.authoring.step_edit import StepEditTransaction
from itb.authoring.summary import (
    DEFAULT_SUMMARY_BUDGET,
    STEPS_BUDGET_WITH_PLAN,
    build_definition_summary,
    build_plan_summary,
    marked_steps,
)
from itb.domain.draft import DRAFT_ID_PATTERN, Draft, compose_instruction
from itb.domain.locator import TargetLocator
from itb.domain.run_pacing import DEFAULT_PACING, RunPacing, auto_pause, delay_ms
from itb.domain.run_result import RunResult, RunScope, StepOutcome, scope_of
from itb.domain.step import Author, NavigateStep, Step
from itb.domain.test_case import (
    GROUP_PREFIX_MAX_LENGTH,
    GROUP_PREFIX_PATTERN,
    MAX_INSTRUCTION_CHARS,
    RESERVED_PREFIX,
    TEST_ID_MAX_LENGTH,
    TEST_ID_PATTERN,
    AuthoringMode,
    Test,
    Variable,
    derive_variables,
)
from itb.execution.artifacts import ArtifactCollector
from itb.execution.runner import ReplayEngine, RunnerTask
from itb.execution.session import (
    BrowserSession,
    SessionError,
    TargetUnreachableError,
)
from itb.execution.session_loss import SessionLossWatcher
from itb.execution.state_machine import (
    TERMINAL_STATES,
    Command,
    InvalidTransitionError,
    SessionState,
    allowed_commands,
    is_control_phase,
    is_manipulation_phase,
    state_label,
)
from itb.execution.step_edits import StepNotFoundError, allocate_step_id
from itb.execution.step_executor import StepExecutor
from itb.mirror.prompts import BrowserPrompts
from itb.mirror.tab_switch import MirrorController
from itb.recording.inline_record import InlineRecording
from itb.recording.recorder import Recorder
from itb.recording.repick import RepickSlot
from itb.secrets.keys import load_private_or_reason, load_public_or_none
from itb.secrets.readiness import assess
from itb.secrets.resolver import VariableResolver
from itb.secrets.scrubber import Scrubber
from itb.secrets.store import SecretStore
from itb.storage import preferences
from itb.storage.drafts import DraftNotFoundError
from itb.storage.refind_history import append_history
from itb.storage.repository import ProjectError, ProjectRepository
from itb.storage.yaml_io import DefinitionError

router = APIRouter(prefix="/api/sessions", tags=["sessions"])

State = Annotated[AppState, Depends(get_state)]

STEP_ADAPTER = TypeAdapter(Step)

PAUSE_SETTLE_TIMEOUT_S = 10.0
"""일시정지가 Step 경계에 도달하기를 기다리는 상한.

Step 기본 대기 시간이 5000ms 이므로(research R8) 보통 그 안에 끝난다. 상한을 Step
최대치(60초)로 잡으면 사용자는 멈추기를 눌러 놓고 1분을 기다린다.
"""


# ─── 세션 작업 상태 (메모리 전용) ───────────────────────────────────────────


@dataclass(slots=True)
class RefindWork:
    """진행 중인 다시 찾기 (029 data-model §3). 세션당 최대 하나, 저장하지 않는다.

    트랜잭션은 026 것을 **대상 하나로 좁혀** 쓴다 (research R2). `step_edit` 칸에 두지 않는
    이유는 화면이 둘을 구분해야 하기 때문이다 — 같은 칸이면 Step 수정 띠가 함께 그려진다.
    """

    step_id: str
    slot: RepickSlot
    origin: str
    failure_code: str | None
    failure_message: str | None
    tx: StepEditTransaction
    proposal: RefindProposal | None = None
    screenshot: bytes | None = None
    """지목 시점 화면. 메모리에만 있다 — 세션이 끝나면 사라진다."""
    revision: int = 0
    """제안이 바뀔 때마다 1 씩. 화면이 옛 지목 화면을 캐시로 다시 쓰지 않게 주소에 붙인다."""

    @property
    def settled(self) -> bool:
        return self.tx.settled


@dataclass(slots=True)
class SessionWork:
    """세션 하나의 작업 중 Step 목록과 리코더.

    Step 목록을 세션이 소유한다 — 저장 시점에 `Test` 로 커밋된다 (data-model §8).
    """

    session: BrowserSession
    recorder: Recorder
    store: SecretStore | None = None
    """이 세션의 비밀 값 보관소. **세션 안에서 하나만 쓴다.**

    `SecretStore` 는 생성 시점에 파일을 읽어 메모리에 들고 있다. 인스턴스를 둘 만들면
    한쪽이 봉인한 값이 다른 쪽에 보이지 않아, 방금 만든 민감 변수를 실행기가 "보관되어
    있지 않다" 로 거절한다 (AI 작성 테스트가 이것을 잡았다).
    """

    steps: list[Step] = field(default_factory=list)
    start_url: str = ""
    # 속도 사본을 여기 두지 않는다. **세션이 소유한다** (`BrowserSession.pacing`) —
    # `current_step_index` 를 세션이 소유하는 것과 같은 이유다. 두 곳에 두면 한쪽만
    # 갱신되는 순간 화면이 말하는 속도와 러너가 쉬는 시간이 갈린다.
    authoring_mode: AuthoringMode = AuthoringMode.RECORD
    ai_instruction: str | None = None
    saved_test_id: str | None = None
    saved_test_name: str | None = None
    """이 세션이 묶인 저장된 테스트의 **이름** (011 FR-362).

    **`saved_test_id` 만으로는 부족하다.** 화면은 「이름이 이미 있는가」로 저장 라벨과
    이름 요구를 정하는데(011 UC-011-4), id 만 알면 그 이름을 사용자에게 보여 줄 수도
    다시 저장할 때 실을 수도 없다 — 실제로 국면 띠가 이름 자리에 「TC-001」을 그리고
    있었고, 저장하려면 사용자가 이름을 처음부터 다시 쳐야 했다.

    저장된 테스트에서 세션을 열 때 채워지고, 저장할 때 갱신된다.
    """
    draft_name: str | None = None
    """출발한 초안의 제목 (014 FR-040).

    저장 이름의 기본값으로 화면에 되돌려 주기 위해 들고 있는다. **저장이 끝나면 초안
    파일이 사라지므로**, 그때 읽으려 해도 없다 — 출발할 때 받아 두는 것이 유일한 방법이다.
    """

    draft_group: str | None = None
    """출발한 초안의 소속 그룹 접두어 (014 FR-040a)."""

    draft_id: str | None = None
    """이 세션이 어느 초안에서 출발했는가 (014 US3 · FR-030·FR-032·FR-033).

    저장까지 들고 간다. 저장이 성공하면 (a) 초안의 희망 번호를 부여하려 시도하고
    (b) 초안의 설명·수행자를 테스트로 옮기고 (c) 초안 파일을 지운다.

    **새 세션 모드를 만들지 않았다.** 초안 녹화는 기존 AI 작성 경로에 지시문을 미리
    채워 진입하는 것뿐이다 — 상태 기계에 갈래를 늘리면 원칙 III 이 지키려는 것이
    복잡해지고, 원칙 I 이 막으려는 두 번째 작성 경로에 한 발 들여놓게 된다.
    """

    saved_at: datetime | None = None
    """마지막 저장 시각 (005 FR-154). 화면이 저장 성공을 스스로 알 수 있게 한다.

    **`saved_test_name` 과 다른 사실이다.** 이것은 「이 **세션에서** 저장했는가」이고
    그것은 「이 **테스트에** 이름이 있는가」다. 011 이전에는 저장 라벨이 이 값을 보고
    있었고, 그래서 저장된 테스트를 연 세션이 첫 저장 전까지 이름을 다시 물었다.
    """

    prompts: BrowserPrompts | None = None
    """브라우저 요구 가로채기 (010 FR-338·FR-339).

    **조작 국면에서 항상 켜져 있어야 한다** (research R7). 가로채지 않으면 대화상자가
    대상 페이지를 세우고, 헤드리스에서는 그 사실이 화면에 나타나지 않는다 — 사용자에게는
    「클릭했는데 아무 일도 없다」로 보인다.

    모드와 무관하게 붙이는 이유는 미러와 같다: 어느 국면에서든 대상 페이지가 대화상자를
    띄울 수 있고, 그때 멈추는 것은 국면을 가리지 않는다.
    """

    # ─── 조작 위치 (010 · data-model §6) ──────────────────────────────────
    control_surface: str = "mirror"
    """지금 조작이 어디서 이루어지는가. **기본은 미러다** (FR-352 이후).

    **전이는 사용자 요청으로만 일어난다** (FR-353). 서버가 상황을 판단해 바꾸지 않는다 —
    강등이나 처리할 수 없는 요구를 만나도 자동으로 창을 열지 않고, 화면이 전환 수단을
    그 자리에 보여 준다 (FR-353a).

    저장되지 않는다 (data-model 「저장 형식 변경 요약」).
    """

    # ─── 재실행 (US2) ──────────────────────────────────────────────────────
    mirror: MirrorController | None = None
    """미러는 **모든 활성 상태**에서 돈다 (FR-047d). 그래서 모드와 무관하게 붙인다."""

    loss_watcher: SessionLossWatcher | None = None
    engine: ReplayEngine | None = None
    runner: RunnerTask | None = None

    # ─── 일시정지 중 편집 (US3) ────────────────────────────────────────────
    inline: InlineRecording | None = None
    """일시정지 중 직접 동작 추가 (FR-036)."""

    # ─── AI 작성 (US4·US5·US6) ─────────────────────────────────────────────
    agent: object | None = None
    """`AuthoringAgent`. 타입을 `object` 로 둔 이유는 임포트 방향이다 — 이 모듈은
    `itb.authoring` 을 지연 임포트해 API 계층이 언어모델 경계를 항상 끌고 오지 않게 한다."""

    compiler: object | None = None
    toolbox: object | None = None
    agent_task: asyncio.Task[None] | None = None
    takeover: object | None = None
    resolver: object | None = None
    last_blocked: object | None = None
    """마지막 `ai_blocked` 결과. `retry`·`skip` 이 무엇을 재시도할지의 근거다."""

    work_plan: object | None = None
    """이 세션이 **요구받은 것** (025 FR-008 · `WorkPlan`).

    **세션이 소유한다.** 에이전트는 함수로 받아 읽기만 한다 — 016 이 Step 목록에 대해
    내린 판단과 같다. 소유하면 실패 경로에서 사라질 자리가 하나 더 생긴다.

    타입을 `object` 로 둔 이유는 `agent` 와 같다 — 이 모듈은 `itb.authoring` 을 지연
    임포트해 API 계층이 언어모델 경계를 항상 끌고 오지 않게 한다.

    **없을 수 있다.** 정제에 실패했거나 사용자가 거절한 세션, 구간 재녹화, 녹화에서
    시작해 대화로 넘어온 세션이 그렇다. 그때 주입은 016 이전과 같다 (FR-012).
    """

    chat_turns: list[ChatTurnView] = field(default_factory=list)
    """대화 이력 (016 FR-009·FR-014).

    **디스크에 쓰지 않는다.** 세션의 것이며 테스트 자산을 대화로 오염시키지 않는다.
    에이전트의 `messages` 와 **다른 목적**이다 — 그쪽은 모델에게 가는 컨텍스트(요약이
    덧붙어 있다)이고 이것은 사람이 읽는 기록이다.
    """

    # ─── 구간 재녹화 (016) ─────────────────────────────────────────────────
    rerecord: RerecordTransaction | None = None
    """진행 중인 구간 교체. 세션당 최대 하나 (data-model §1-2).

    **스냅샷을 들고 있지 않다.** FR-037 이 AI 의 편집 권한을 이 트랜잭션의
    `created_step_ids` 로 한정하므로 옛 구간과 구간 밖이 바뀌지 않는다 (research R7).

    `agent`·`compiler` 와 달리 타입을 그대로 쓴다 — `itb.authoring.rerecord` 는
    언어모델을 알지 못하는 순수 모듈이므로 API 계층이 항상 끌고 와도 비용이 없다.
    """

    # ─── Step 수정 (026) ───────────────────────────────────────────────────
    refind: RefindWork | None = None
    """진행 중인 다시 찾기 (029). `mode="refind"` 만 만든다. 다른 트랜잭션과 겹치지 않는다."""

    step_edit: StepEditTransaction | None = None
    """진행 중인 Step 수정. 세션당 최대 하나 (026 data-model §3).

    **`rerecord` 와 동시에 차 있지 않다.** 세션 모드가 하나이므로 구조적으로 그렇다 —
    `mode="rerecord"` 는 `rerecord` 를, `mode="step_edit"` 은 이것을 만든다.

    016 과 달리 **원본 사본을 들고 있다** (`origin`). 이 기능은 AI 가 기존 Step 을
    제자리에서 고치므로 016 의 「스냅샷 없는 되돌리기」 논증이 성립하지 않는다
    (026 research R2·R7).
    """

    base_variables: list[Variable] = field(default_factory=list)
    """세션이 시작될 때 불러온 테스트의 변수 정의.

    **다시 저장할 때 이것을 출발점으로 삼는다.** 세션에서 새로 포착한 것만 보고 정의를
    다시 만들면, 불러온 테스트의 민감 변수가 "포착되지 않았다" 는 이유로 비민감·빈 값으로
    강등된다. 그렇게 저장된 테스트는 재실행에서 빈 비밀번호를 채워 조용히 실패한다
    (US6 통합 테스트가 잡았다).
    """

    saved_snapshot: list[Step] = field(default_factory=list)
    """마지막 저장 시점의 Step 목록.

    중지 요청에 "저장하지 않은 편집이 있다" 를 실어 보내기 위한 것이다 (FR-042).
    개수만 세면 삭제와 삽입이 겹쳐 개수가 같은 경우를 놓친다.
    """

    @property
    def has_unsaved_changes(self) -> bool:
        """저장하지 않은 편집이 있는가 (FR-042).

        중지는 세션을 끝내는 조작이므로, 사용자가 저장 여부를 결정할 수 있어야 한다.
        서버가 대신 저장하지 않는다 — 저장은 이름을 요구하는 별개의 명령이다.
        """
        return [s.id for s in self.steps] != [s.id for s in self.saved_snapshot] or any(
            a != b for a, b in zip(self.steps, self.saved_snapshot, strict=False)
        )

    @property
    def unsaved_step_ids(self) -> list[str]:
        """저장한 뒤에 **더해진** Step 의 id (011 FR-379).

        `has_unsaved_changes` 는 「무언가 달라졌는가」라는 한 값이고, 화면은 **어느 행이**
        아직 파일에 없는지를 행마다 표시해야 한다 (009 FR-310 이 편집 국면에 만든 그
        표식). 세션에서는 그 판정을 서버만 할 수 있다 — 저장 시점의 목록을 들고 있는
        것이 여기다.

        **고쳐진 Step 은 세지 않는다.** 이 표식의 뜻은 「파일에 없다」이고, 고친 것은
        파일에 있되 내용이 다른 것이라 다른 사실이다. 그것은 `has_unsaved_changes` 와
        국면 띠의 저장 상태 칩이 말한다.
        """
        saved = {s.id for s in self.saved_snapshot}
        return [s.id for s in self.steps if s.id not in saved]

    @property
    def current_step_index(self) -> int:
        """다음에 실행할 Step 위치. **세션이 소유한 값을 그대로 읽는다.**

        여기에 사본을 두면 상태 전이 이벤트가 실어 보내는 값과 REST 응답의 값이
        어긋난다 — 어느 쪽이 진실인지 모호해진다.
        """
        return self.session.current_step_index

    @current_step_index.setter
    def current_step_index(self, value: int) -> None:
        self.session.current_step_index = value


_WORK: dict[str, SessionWork] = {}
"""세션 ID → 작업 상태. 앱 수명 동안만 유지된다."""


def work_of(session_id: str) -> SessionWork:
    w = _WORK.get(session_id)
    if w is None:
        # 005 FR-135 — 사용자에게 보이는 문구에 세션 식별자를 넣지 않는다.
        #
        # 리포트는 중지 직후 화면에 "세션을 찾을 수 없습니다: f345e93a…" 라는 배너가
        # 뜨는 것을 봤다 (U-03). 내부 UUID 는 사용자가 할 수 있는 일과 아무 관계가
        # 없고, 화면을 읽는 사람에게는 잡음이자 불안 신호다.
        #
        # 식별자가 필요한 화면(그 세션으로 이동 등)은 `detail` 에서 받는다.
        raise not_found(
            ErrorCode.SESSION_NOT_FOUND,
            "세션이 이미 끝났습니다.",
            session_id=session_id,
        )
    return w


def mirror_of(session_id: str) -> MirrorController | None:
    """미러 제어기. 탭 라우터가 표시 탭을 바꿀 때 쓴다 (FR-030f).

    미러가 없어도(시작하지 못한 경우) 탭 전환 요청 자체는 성공해야 한다 — 미러 실패가
    사용자 조작을 막으면 안 된다 (FR-047b).
    """
    w = _WORK.get(session_id)
    return w.mirror if w is not None else None


def surface_of(w: SessionWork, surface: str) -> str:
    """조작 위치를 바꾸고 그 값을 돌려준다 (010 FR-349 · data-model §6).

    `control.py` 가 부른다. 값을 `SessionWork` 에 두는 이유는 화면이 세션 조회로 그것을
    다시 받을 수 있어야 하기 때문이다 — 이벤트만으로 두면 재연결한 화면이 조작 위치를
    잊는다 (`session_events.py` 의 "재전송하지 않는다" 와 같은 이유).
    """
    w.control_surface = surface
    return surface


def _control_phase_watcher(state: AppState, session_id: str):  # noqa: ANN202
    """국면이 바뀌면 조작 채널을 정리한다 (010 FR-342 · contracts §2).

    관찰 국면으로 전이하면 **서버가 사유와 함께 닫는다.** 화면이 안 보내는 것에 의존하지
    않는 것이 FR-342 의 요점이다 — 화면 단에서만 막으면 화면을 우회한 조작 경로가 남는다.

    조작 국면 사이의 전이(녹화 → 일시정지 등)에서는 닫지 않는다. 닫으면 사용자가 일시정지
    할 때마다 조작 통로가 끊기고 다시 붙기를 기다려야 한다.
    """

    async def watch(new_state: SessionState) -> None:
        control_phase = is_control_phase(new_state)

        # 010 FR-335 — 조작 국면에서는 무프레임 감시가 빨라진다. 조작이 화면을 바꾸지
        # 않을 때 2초를 기다리면 사용자는 그것을 「클릭이 안 먹었다」로 읽는다.
        w = _WORK.get(session_id)
        if w is not None and w.mirror is not None:
            with contextlib.suppress(Exception):
                w.mirror.set_control_phase(control_phase)

        channel = state.control.get(session_id)
        if channel is None or not channel.attached:
            return
        if control_phase:
            return
        await channel.close(
            f"'{state_label(new_state)}' 국면에서는 미러에서 조작할 수 없습니다. "
            "러너가 전진하는 중에 사람 조작이 끼어들면 같은 Step 이 두 번 돕니다."
        )

    return watch


def _frame_liveness_watcher(state: AppState, session_id: str):  # noqa: ANN202
    """프레임 흐름이 바뀌면 조작 채널의 상태를 옮긴다 (010 T088 · FR-346).

    **화면이 안 보내는 것에 의존하지 않는다.** 프론트도 `mirrorLive` 로 조작을 막지만,
    그것은 표시의 문제이고 이쪽은 통로의 문제다 — FR-342 가 「화면 단에서 막는 것으로
    충분하지 않다」고 정한 것과 같은 이유로 서버가 자기 상태를 갖는다.

    `close` 가 아니라 `suspend` 다. 닫으면 클라이언트가 다시 붙어야 하고, 프레임이 잠깐
    끊긴 것과 국면이 바뀐 것이 화면에서 같아 보인다 (data-model §3).
    """

    async def watch(alive: bool) -> None:
        channel = state.control.get(session_id)
        if channel is None or not channel.attached:
            return
        if alive:
            await channel.resume()
        else:
            await channel.suspend(
                "대상 화면이 끊겨 지금은 조작을 전달할 수 없습니다. "
                "화면이 멈춘 것이며 대상 페이지가 멈춘 것은 아닙니다."
            )

    return watch


def _frame_size(w: SessionWork) -> tuple[float | None, float | None]:
    """지금 표시 중인 프레임의 대상 화면 크기 (FR-333·FR-341).

    `None` 이면 프레임을 한 장도 받지 못한 상태다 — 그 상태에서는 좌표를 보낼 근거가
    없으므로 포인터 사건이 거절된다.
    """
    if w.mirror is None:
        return None, None
    frame = w.mirror.last_frame()
    if frame is None:
        return None, None
    width, height = frame.get("width"), frame.get("height")
    if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
        return None, None
    return float(width), float(height)


def _open_tabs(w: SessionWork) -> set[int]:
    """조작을 받을 수 있는 탭 번호들. 닫힌 탭은 뺀다 (FR-341)."""
    return {t.tab_index for t in w.session.tabs if not t.closed}


async def _cleanup_session_extras(
    state: AppState, w: SessionWork, session_id: str, reason: str
) -> None:
    """세션이 끝났다. 요구와 파일을 치운다 (010 FR-337b · research R7).

    **남은 요구를 응답 없이 버리지 않는다.** 가로챈 대화상자를 그대로 두면 그 페이지는
    영원히 멈춰 있고, 그 상태는 세션을 닫는 경로에서 시간 초과로 나타난다.

    **받은 파일은 세션보다 오래 남지 않는다** (FR-337b). 사용자가 보낸 것이므로 그 수명이
    세션의 수명을 넘어서는 안 된다.
    """
    if w.prompts is not None:
        with contextlib.suppress(Exception):
            await w.prompts.dismiss_all(reason)
    with contextlib.suppress(Exception):
        state.session_files.drop(session_id)


async def _close_control_channel(state: AppState, session_id: str, reason: str) -> None:
    """세션이 끝났다. 채널을 닫는다 (FR-347).

    **마지막 프레임이 남아 있어도 조작을 전달하지 않는다.** 보낼 대상이 없기 때문이다.
    """
    with contextlib.suppress(Exception):
        await state.control.drop(session_id, reason)


def require_paused(w: SessionWork) -> None:
    """FR-035a·DR-012 — 편집 명령은 `PAUSED` 와 `REVIEW` 에서만 받는다.

    **상태 기계의 판정을 그대로 쓴다.** 여기에 상태 목록을 다시 적으면 두 곳이 어긋난다 —
    002 에서 `REVIEW` 를 더했을 때 상태 기계는 편집을 허용하는데 이 게이트가 막고 있었다.
    """
    from itb.execution.state_machine import is_editable  # noqa: PLC0415

    if _refind_open(w):
        # 029 FR-022 — 수락·거절 전에는 모든 편집이 잠긴다. 거절이 「시작 전과 같음」을
        # 보장하려면(SC-003) 그 사이에 다른 Step 이 바뀌어서는 안 된다.
        raise conflict(ErrorCode.DEFINITION_INVALID, REFIND_LOCK_MESSAGE)
    if not is_editable(w.session.state):
        raise conflict(
            ErrorCode.NOT_PAUSED,
            f"현재 상태가 '{state_label(w.session.state)}' 이므로 Step 을 편집할 수 없습니다. "
            "먼저 일시정지하세요.",
            state=w.session.state.value,
            # **지금 무엇이 가능한지**를 함께 싣는다 (003 AP-020). "안 된다" 만 말하면
            # 사용자는 되는 것을 하나씩 눌러 보며 찾아야 한다. 목록은 상태 기계가
            # 소유한 것을 읽어 오므로 여기서 다시 적어 어긋날 일이 없다.
            allowed=[c.value for c in allowed_commands(w.session.state)],
        )


# ─── 요청·응답 모델 ─────────────────────────────────────────────────────────


class PlanItemPayload(BaseModel):
    """계획 항목 하나 (025 contracts/api-contract.md §2)."""

    id: str = Field(max_length=64)
    order: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=1000)
    status: Literal["pending", "done", "skipped"] = "pending"
    skip_reason: str | None = Field(default=None, max_length=500)


class ConstraintPayload(BaseModel):
    """지켜야 할 것 하나."""

    text: str = Field(min_length=1, max_length=1000)
    scope: Literal["global", "item"] = "global"
    item_id: str | None = Field(default=None, max_length=64)


class WorkPlanPayload(BaseModel):
    """확정된 작업 계획.

    **항목 수를 경계에서 막는다** (`MAX_PLAN_ITEMS`). 매 턴 주입되는 값이므로 상한 없이
    받으면 예산 축약이 상시로 일어나 계획이 늘 부분만 보인다 — 그러면 계획을 붙이는 뜻이
    사라진다.
    """

    items: list[PlanItemPayload] = Field(default_factory=list, max_length=200)
    constraints: list[ConstraintPayload] = Field(default_factory=list, max_length=200)
    source: Literal["refined", "manual"] = "refined"


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["record", "replay", "ai", "rerecord", "step_edit", "refind"]
    """`rerecord` 는 016 의 구간 재녹화, `step_edit` 은 026 의 Step 수정, `refind` 는 029 의
    요소 다시 찾기다.

    **둘은 결과가 정반대다** — 재녹화는 고른 Step 을 버리고 새로 만들고, 수정은 고른
    Step 을 남긴 채 고친다. 그래서 하나의 모드에 담지 않는다 (026 spec 결정 3): 선택
    개수에 따라 파괴적 결과가 갈리는 입구는 사용자도 코드도 예측할 수 없다.

    아래는 `rerecord` 에 대한 016 의 근거이며 `step_edit` 에도 그대로 해당한다.

    **`replay` 와 `ai` 를 합친 것이 아니다.** `authoring_mode` 가 `ai` 이면서 러너를
    도착점까지 돌린다 — 그 조합이 기존 세 모드 어디에도 없다 (research R5).
    `authoring_mode` 는 세션의 불변 속성이므로(001 DR-020) **만들 때 정해야 하고**,
    그래서 모드가 하나 늘었다.
    """
    test_id: str | None = Field(
        default=None, pattern=TEST_ID_PATTERN, max_length=TEST_ID_MAX_LENGTH
    )
    """재실행·편집 대상 테스트.

    **패턴을 여기서 다시 쓰지 않는다** (014). 013 이 그룹 접두어를 도입했는데 이 자리는
    `^TC-\d{3}$` 로 남아 있었고, 그래서 그룹에 든 테스트(`USER-001`)를 재실행하거나
    편집하려는 요청이 **요청 검증에서 422 로 거절됐다**. 저장은 되는데 돌릴 수 없는
    테스트가 만들어지고 있었다.

    식별자 형식의 출처는 :data:`itb.domain.test_case.TEST_ID_PATTERN` 하나다.
    """
    start_url: str | None = Field(default=None, pattern=r"^https?://", max_length=2000)
    ai_instruction: str | None = Field(default=None, max_length=8000)

    work_plan: WorkPlanPayload | None = None
    """정제해 사용자가 확정한 작업 계획 (025 FR-008 · contracts/api-contract.md §2).

    **선택이다.** 없으면 016 이전과 같이 동작한다 — 정제에 실패했거나 사용자가 거절한
    경우이고, 그것이 작성을 막아서는 안 된다 (FR-012).

    `ai_instruction` 은 계획이 있어도 **여전히 필수다.** 정제 기록의 절반이고(FR-022),
    계획이 뜻을 바꿨을 때 대조할 것이 필요하다.
    """

    draft_id: str | None = Field(default=None, pattern=DRAFT_ID_PATTERN)
    """초안에서 시작한다 (014 FR-030·FR-031).

    `record` 와 `ai` 둘 다에서 쓸 수 있다 — 초안은 **무엇을 할지**의 기록이고, 그것을
    손으로 녹화해 채우는 것도 온전한 방법이다. 화면이 두 갈래를 나란히 보여 주면서
    한쪽만 초안과 이어지면, 「저장하면 이 초안은 사라집니다」라는 안내가 거짓이 된다
    (수렴 2회차).

    지시문은 `ai` 에서만 쓰인다. `ai_instruction` 을 함께 주면 **그것이 쓰이고**
    (사용자가 고친 것), 없으면 서버가 초안에서 짓는다.
    """

    pacing: RunPacing | None = None
    """실행 속도 (004 FR-102). 없으면 저장된 취향, 그것도 없으면 기본값.

    **무인 실행은 명시해야 한다.** 저장된 취향이 CI 를 느리게 만들지 않는 유일한 방법이
    요청에 `fast` 를 넣는 것이다 (contracts/rest-api.md §1).
    """

    rerecord_step_ids: list[str] = Field(default_factory=list, max_length=500)
    """다시 만들 구간의 Step id (016 FR-015). `rerecord` 모드에서만 쓴다.

    **순번이 아니라 id 다.** 재녹화 도중 새 Step 이 구간 시작 위치에 삽입되므로 옛
    구간의 순번은 계속 밀린다 (data-model §1-1).

    받은 순서는 상관없다 — 화면의 체크 순서는 사용자가 누른 순서다. 목록 순서로
    정규화하고 **연속인지만** 본다 (`validate_range`).
    """

    step_edit_step_id: str | None = None
    """고칠 Step 하나의 id (026 FR-001). `step_edit` 모드에서만 쓴다.

    **배열이 아니다.** 「한 번에 한 Step」이 이 기능의 경계이고(026 spec 결정 1),
    타입이 값 하나이면 「둘 이상」이 경계에서 **표현조차 되지 않는다.** 화면이 먼저
    막고(FR-003) 이것이 마지막으로 막는다.

    순번이 아니라 id 인 이유는 016 과 같다 — 수정 중 앞에 Step 이 끼워지면 순번이 밀린다.
    """

    refind_step_id: str | None = None
    """다시 찾을 Step 하나의 id (029 FR-012). `refind` 모드에서만 쓴다.

    026 과 같은 이유로 값 하나다.
    """

    refind_origin: Literal["run", "result"] = "run"
    """어디서 시작했나 — 이력에 남는다 (029 FR-024).

    실행 화면 실패 안내면 `run`, 결과 화면이면 `result`.
    """

    pause_before_index: int | None = Field(default=None, ge=0)
    """편집을 위해 멈출 지점 (006 FR-200·FR-201). `replay` 모드에서만 쓴다.

    선행 Step 을 실행한 뒤 이 인덱스의 Step 을 실행하기 **전에** 멈춘다. 이것이 없으면
    사용자는 편집 상태에 닿기 위해 **달리는 실행을 「일시정지」로 잡아야** 했고, 빠르게
    통과하는 테스트에서는 잡을 창이 사실상 없었다 (006 E-06).

    생략하면 지금과 완전히 같다 — 기존 클라이언트에 영향이 없다.
    """


class SavedTestView(Test):
    """저장 응답 — 저장된 테스트에 **이번 저장에서만 참인 사실 둘**을 덧붙인다 (014).

    `Test` 를 상속하는 이유는 기존 소비자를 깨지 않기 위해서다. 화면과 계약 검증이
    읽던 필드가 그대로 있고, 두 필드는 더해질 뿐이다. 저장 형식에는 들어가지 않는다 —
    `repo.write_test` 는 `Test` 로 직렬화하므로 파일에는 이 둘이 남지 않는다.
    """

    from_draft: str | None = None
    """어느 초안에서 왔는가. 초안에서 출발한 세션에만 있다."""

    desired_id_taken: dict[str, str] | None = None
    """희망 번호를 주지 못했을 때만 실린다 — ``{"wanted": ..., "assigned": ...}``.

    **조용히 다른 번호를 주지 않는다** (FR-032). 사용자의 설계서에는 원래 번호가 적혀
    있고, 그것이 제품과 어긋났다는 사실을 지금 말하지 않으면 나중에 발견하게 된다.
    """


class PacingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pacing: RunPacing


class StepProgress(BaseModel):
    """세션에서 지금까지 확정된 Step 결과 하나 (005 FR-171).

    `StepResult` 전체가 아니라 **화면 복원에 필요한 최소**다. 진단 정보(로케이터 시도·
    오류 본문)는 결과 조회로 가져온다 — 세션 뷰는 폴링 대상이므로 가볍게 유지한다.
    """

    model_config = ConfigDict(extra="forbid")

    step_id: str
    outcome: StepOutcome
    duration_ms: int = Field(default=0, ge=0)


class DraftOriginView(BaseModel):
    """세션이 출발한 초안. 저장 이름·그룹의 기본값이 된다 (FR-040·FR-040a)."""

    model_config = ConfigDict(extra="forbid")
    draft_id: str
    name: str
    group_prefix: str


class RerecordView(BaseModel):
    """진행 중인 구간 교체 (016 · contracts/api-contract.md §3).

    **`Step` 에 아무것도 더하지 않는다** (불변식 7). 화면이 `range_step_ids` 와 목록을
    대조해 「교체 대상」을 계산한다. Step 에 그 필드를 두면 (a) 작성 주체 외의 의미가
    저장 형식에 생겨 원칙 I 이 흔들리고 (b) 확정되지 않은 상태가 디스크에 내려갈 문이
    열린다 (FR-029 위반의 문).
    """

    model_config = ConfigDict(extra="forbid")

    range_step_ids: list[str]
    """교체 대상 (옛 Step). 확정 전까지 목록에 남아 있다 (FR-024)."""

    created_step_ids: list[str]
    """이번 세션이 만든 Step. AI 편집 도구의 권한 범위이기도 하다 (FR-037)."""

    can_commit: bool
    """확정할 수 있는가 (불변식 10).

    **서버가 판정한다.** 화면이 조건을 복제하면 서버와 갈리고, 갈리면 활성으로 그린
    버튼이 눌린 뒤 거절된다 (005 U-01 의 형태).
    """


class RefindCandidateView(BaseModel):
    """비교 패널의 후보 한 줄 (029 api-contract §4)."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    value: str
    status: str


class RefindProposalView(BaseModel):
    """AI 의 제안. 정의에는 아직 없다 (029 api-contract §4)."""

    model_config = ConfigDict(extra="forbid")

    slot: str
    reason: str
    old_description: str
    new_description: str
    old_candidates: list[RefindCandidateView]
    new_candidates: list[RefindCandidateView]
    old_screenshot_url: str
    """마지막 통과 화면. 파일이 없으면 이 주소가 404 — 화면이 「옛 화면 없음」으로 보인다."""
    new_screenshot_url: str | None


class RefindView(BaseModel):
    """진행 중인 다시 찾기 (029). `rerecord`·`step_edit` 과 동시에 차지 않는다."""

    model_config = ConfigDict(extra="forbid")

    step_id: str
    target_index: int
    label: str
    has_intent: bool
    """의도가 없으면 화면이 「꼼꼼히 확인하세요」 안내를 띄운다 (ui-contract §3)."""
    proposal: RefindProposalView | None


class StepEditView(BaseModel):
    """진행 중인 Step 수정 (026 · contracts/api-contract.md §4).

    **`RerecordView` 를 재사용하지 않는다.** 화면이 둘을 구분해야 하기 때문이다
    (FR-033) — 같은 모양으로 보내면 화면이 페이로드를 보고 어느 쪽인지 판정하게 되고,
    그 판정이 곧 프론트에 생긴 두 번째 모드 구현이다.

    **「무엇이 바뀌었는가」를 싣지 않는다.** 차이 계산은 표시 문제이며, 서버가 계산하면
    「어떤 필드가 바뀐 것인가」의 정의가 서버에 생긴다. 화면이 시작 시점 모습을 받아
    두고 비교한다 (data-model §5).
    """

    model_config = ConfigDict(extra="forbid")

    target_step_id: str
    """사용자가 고른 Step. AI 가 고칠 수 있는 유일한 기존 Step 이다 (FR-013)."""

    target_index: int
    """대상의 지금 순번. 앞에 Step 이 끼워지면 밀리므로 **매번 다시 센다.**"""

    created_step_ids: list[str]
    """이번 세션이 만든 Step. 버리기의 대상이며 AI 권한 범위의 나머지 절반이다."""

    can_commit: bool
    """확정할 수 있는가.

    **만든 것이 없어도 참이다** (026 research R5). 016 과 갈리는 자리 — 이쪽은 옛
    Step 을 교체하지 않으므로 「빈 것으로 바꾸는」 위험이 없고, 같은 규칙을 베끼면
    「AI 에게 물어만 보고 그만두기」가 막힌다.
    """


class BlockedView(BaseModel):
    """AI 가 막힌 자리 (2026-09-11 사용자 보고 · FR-069·FR-070).

    ## 왜 이벤트만으로는 부족했나

    막힘의 사유·질문·선택지는 `ai_blocked` 이벤트로만 갔다. 이벤트는 **그 순간 붙어
    있던 화면에게만** 간다. 목록으로 나갔다가 「이어서 보기」로 돌아오면 화면은 상태가
    `ai_blocked` 인 것은 알지만 무엇이 막았는지·무엇을 물었는지·무엇을 고를 수 있는지를
    모른다.

    실측에서 그 화면은 「고를 선택지가 없습니다」를 그렸고, 대화 패널은 「위의 답변 칸에
    알려 주세요」라고 말하는데 **답변 칸이 없었다.** 사용자에게 남은 길은 세션을 버리는
    것뿐이었다.

    005 U-18 이 같은 형태였고 그 고침이 `step_results` 였다 — 이벤트 없이도 화면이
    복원되게 한다. 같은 근거로 여기 있다.
    """

    model_config = ConfigDict(extra="forbid")

    attempted: str | None = None
    """막힌 시점에 시도하던 동작 (FR-070)."""

    reason: str
    """왜 못 했는가."""

    question: str | None = None
    """사람에게 물을 한 문장. 없으면 사람이 먼저 말한다 (질문이 답변의 전제는 아니다)."""

    kind: str = "needs_input"
    """막힘이 **무엇 때문인가** (020 FR-023).

    이벤트에만 실으면 새로고침 뒤에 사라진다 — 그러면 답할 수 없는 질문에 대해 답변
    칸이 다시 열린다. 이 클래스가 존재하는 이유(이벤트는 그 순간 붙어 있던 화면에게만
    간다)가 여기에도 그대로 걸린다.

    사유를 모르는 복원 경로에서는 기본값이다. 모르는 것을 `product_mismatch` 로 보면
    사람이 알려 줄 수 있는 막힘에서 답변 칸이 닫힌다 — **덜 해로운 쪽으로 떨어진다.**
    """

    choices: list[str]
    """고를 수 있는 것. **서버가 준다** — 화면이 목록을 복제하면 선택지가 늘 때 갈린다.

    **예산 소진이라고 목록을 줄이지 않는다** (022). 이 값은 「무엇을 고를 수 있는가」이고
    「무엇을 권할 것인가」가 아니다 — 상태 기계는 여전히 모두 받을 수 있어야 하며,
    받을 수 있는 것과 권하는 것은 다른 사실이다. 걸러내기는 화면이 한다.
    """

    total_tool_calls: int = 0
    """이 지시에 쓴 **누적** 동작 수 (022 FR-017).

    한 시도의 수가 아니다 — 그쪽은 이어갈 때마다 0 에서 다시 시작해, 몇 번을 이어갔든
    처음처럼 보인다. 사용자가 「더 할지」를 정하는 근거이므로 누적이어야 한다.
    """

    step_count: int = 0
    """지금까지 만들어진 Step 수 (022 FR-019)."""

    made_progress: bool | None = None
    """직전 이어가기 이후 Step 이 늘었는가 (022 FR-020).

    **`None` 은 `False` 와 다르다** — 「판정할 수 없다」(첫 시도)와 「진전이 없었다」는
    다른 사실이고, 화면은 `False` 일 때만 안내를 그린다.
    """


class SessionView(BaseModel):
    """WebSocket 재연결 시 전체 상태 동기화에 쓴다 (contracts/websocket.md)."""

    model_config = ConfigDict(extra="forbid")

    session_id: str
    state: SessionState
    state_label: str
    test_id: str | None
    unsaved_step_ids: list[str] = Field(default_factory=list)
    """저장한 뒤 더해진 Step 의 id (011 FR-379).

    **선택 필드다** — 없이 온 응답도 그대로 읽힌다.
    """
    test_name: str | None = None
    """저장된 테스트의 이름 (011 FR-362). 아직 저장된 적 없으면 `None`.

    **선택 필드다** — 없이 온 응답도 그대로 읽힌다.
    """
    draft: DraftOriginView | None = None
    """이 세션이 어느 초안에서 출발했는가 (014 · 수렴 2회차).

    **화면 기억에만 두면 잃는다.** 초안 정보가 `App` 상태에만 있어서, 살아 있는 세션으로
    돌아오거나 브라우저를 새로 고치면 저장 이름·그룹의 기본값이 사라졌다 — 사용자는
    설계서에 이미 적힌 것을 다시 쳐야 했다 (FR-040b 위반).

    `SessionWork` 는 처음부터 `draft_id` 를 들고 있었으므로, 여기 실어 보내면 화면이
    세션 조회로 다시 받을 수 있다. `control_surface` 가 같은 이유로 이 응답에 실린다.
    """
    current_step_index: int
    steps: list[Step]
    tabs_open: int
    active_tab_index: int
    mirrored_tab_index: int
    control_surface: str = "mirror"
    """지금 조작이 어디서 이루어지는가 — `"mirror"` 또는 `"window"` (010 FR-349).

    **이벤트만으로 두면 재연결한 화면이 조작 위치를 잊는다.** `SessionWork` 는 이 값을
    처음부터 들고 있었고 그 주석도 「화면이 세션 조회로 다시 받을 수 있어야 한다」고
    적어 두었는데, 정작 이 응답에 실리지 않아 **쓰이지 않는 값**이었다. 새로 고치면
    서버는 「창」이라고 알고 화면은 「미러」라고 아는 상태가 됐다.
    """

    window_unavailable_reason: str | None = None
    """실제 창으로 옮겨 갈 수 없는 이유. 옮겨 갈 수 있으면 `None` (010 FR-351 · FR-234).

    **참·거짓이 아니라 문장을 보낸다.** 화면은 쓸 수 없는 조작을 이유와 함께 비활성으로
    두어야 하는데(FR-234), 그 이유를 화면이 자기 사전에 갖고 있으면 서버가 거절할 때
    쓰는 문장과 갈린다 — `wording.ts` 의 O13 옆 주석이 그것을 금지한 이유이며, 그 결정을
    깨지 않고 요구를 채우는 방법이 **서버가 문장을 주는 것**이다.

    사용자 보고 2026-09-09 「실제창에서 조작하기 변환이 안됨」이 이것이 없던 상태다.
    화면은 눌러 본 뒤에야 안 된다는 것을 알 수 있었고, 그 전에는 서버가 창 없는 세션에도
    「옮겼다」고 답하고 있었다.
    """

    edit_warnings: list[str]
    recorder_warnings: list[str]
    allowed_commands: list[str]
    has_unsaved_changes: bool = False
    """저장하지 않은 편집이 있는가. 중지 확인 대화상자의 근거다 (FR-042)."""

    pause_before_index: int | None = None
    """**아직 도달하지 않은** 목표 지점 (009 FR-293·FR-294 · 계약 §4-3).

    「이 자리에 추가」가 만든 세션은 지정한 Step 앞에서 멈춘다. 그 목표가 여기 실린다.

    **왜 스냅샷에 싣는가.** 목표를 화면 상태로만 들고 있으면 새로 고침 한 번에 「어디서
    멈출 예정인지」가 사라진다. 005 U-18 이 같은 형태였고 — Step별 결과가 화면 로컬 상태에만
    있어 다시 그리면 사라졌다 — 그 고침이 `step_results` 였다. 같은 근거로 여기 있다.

    화면이 이 값으로 문구를 가른다.

      값이 있고 실행 중        「Step nn 앞에서 멈춥니다 — 지금 Step mm」
      값이 없고 일시정지       도착했다. 일시정지 문구는 지금과 같다
      값이 있고 실패한 Step 有  「Step nn 에 도달하기 전에 Step mm 에서 실패했습니다」

    셋째 줄이 FR-294 다 — **도달하지 못했는데 도달한 것처럼 말하지 않는다.** 판정을 화면이
    조립하지 않는다: 「도달했는가」는 목표가 남아 있는지로 결정되며 그 사실은 러너가 안다.
    """

    pacing: RunPacing = DEFAULT_PACING
    """이 세션의 실행 속도.

    재연결 시 전체 상태를 동기화하는 것이 `SessionView` 의 목적이므로 여기 실린다.
    화면은 이 값으로 `paused` 의 **문구를 가른다** — `step` 이면 "한 스텝씩", 아니면
    "일시정지됨". 상태가 같고 의미가 다른 두 경우를 구별하는 유일한 근거다 (research R7).
    """

    authoring_mode: AuthoringMode = AuthoringMode.RECORD
    """어떻게 만드는 세션인가. **세션의 불변 속성이다.**

    화면이 AI 세션 여부를 `state` 로 판정하면, AI 가 실패해 `paused` 로 바뀌는 순간
    AI 화면과 실패 사유가 사라진다 — 001 에서 "AI 로 만들기가 아무 반응이 없다" 로
    보인 것의 원인이다 (research R2·DR-020)."""

    step_results: list[StepProgress] = Field(default_factory=list)
    """이 세션에서 지금까지 확정된 Step별 결과 (005 FR-171).

    **이벤트 없이도 화면이 복원되게 하는 것이 목적이다.** 이전에는 Step별 결과가
    WebSocket 이벤트로만 채워지는 화면 로컬 상태에 있어, 화면을 다시 그리면 사라졌다
    (U-18). 같은 뿌리가 U-05 의 "실패한 Step 이 화면에서 지워지는" 증상이다 — 실패
    이벤트를 놓친 화면은 실패가 없었던 것처럼 보인다.

    WebSocket 계약은 이미 "끊기면 세션 조회로 전체 상태를 다시 받는다" 인데, 그 전체
    상태에 Step 결과가 빠져 있던 것이 계약의 구멍이었다. 재전송 버퍼를 만드는 대신
    스냅샷을 채운다.
    """

    pause_settled: bool = True
    """일시정지가 **실제로** 걸렸는가 (005 FR-142).

    `False` 면 요청은 갔지만 아직 Step 경계에 닿지 않은 **전이 중**이다. 값은 러너의
    `at_boundary` 에서 온다.

    `SessionState` 에 새 상태를 넣지 않은 이유는 두 가지다 — 전이표 전체와 004 의
    `한 스텝씩` 재사용 결정을 흔들게 되고, "요청은 갔고 아직 경계에 닿지 않았다" 는
    상태가 아니라 러너의 사실이다 (research R7).

    이전에는 요청 즉시 `paused` 로 보이는데 실제로는 19초를 더 돌았다 (U-04).
    """

    run_scope: RunScope = RunScope.FULL
    """현재 실행의 범위 (005 FR-152)."""

    run_start_index: int = Field(default=0, ge=0)
    """현재 실행이 시작한 Step (005 FR-149·FR-150). 화면이 건너뛴 구간을 말하는 근거다."""

    refind: RefindView | None = None
    """진행 중인 다시 찾기 (029). 없으면 일반 세션이다."""

    blocked: BlockedView | None = None
    """AI 가 막혀 있으면 그 내용 (2026-09-11 사용자 보고).

    **`ai_blocked` 상태일 때만 실린다.** 지난 막힘을 남겨 두면 이어받아 진행한 뒤에도
    화면이 답변 칸을 계속 그린다.
    """

    rerecord: RerecordView | None = None
    """진행 중인 구간 교체 (016). 없으면 일반 세션이다.

    화면은 `authoring_mode === "ai"` 와 이 값이 있는지로 재녹화 세션을 안다 —
    `mode` 를 뷰에 싣지 않는 이유는 그것이 **만들 때의 요청**이지 지금 상태가 아니기
    때문이다.
    """

    step_edit: StepEditView | None = None
    """진행 중인 Step 수정 (026). 없으면 일반 세션이다.

    **`rerecord` 와 동시에 차지 않는다.** 둘 다 `None` 인 것이 보통 상태다.
    """

    saved_at: datetime | None = None
    """마지막 저장 시각 (005 FR-154). `None` 이면 미저장.

    저장 성공을 화면이 **스스로** 알 수 있게 한다. 이전에는 저장 응답 말고는 저장 여부를
    알 방법이 없어, 화면을 다시 그리면 다시 미저장처럼 보였고 사용자는 목록으로 나가
    확인해야 했다 (U-09).
    """


class SaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    group: str | None = Field(
        default=None, pattern=GROUP_PREFIX_PATTERN, max_length=GROUP_PREFIX_MAX_LENGTH
    )
    """어느 그룹에 저장할 것인가 (013 FR-443).

    **생략하면 그룹 없음이고 식별자는 지금과 같은 `TC-###` 이다** (FR-445b · SC-627) —
    그룹을 쓰지 않는 사용자에게 이 기능이 비용을 지우지 않는다.

    이미 저장된 테스트를 다시 저장할 때는 **무시된다.** 그룹을 바꾸는 것은 식별자와
    산출물을 옮기는 일이고, `POST /api/tests:move` 가 그것을 원자성 규약과 함께 한다 —
    저장에 자산 이동을 숨기지 않는다.
    """


class ResumeRequest(BaseModel):
    """재개 요청 (005 FR-136·FR-137, contracts/rest-api.md §3-b).

    본문을 보내지 않으면 `skip_failed=False` 와 같다 — 기존 클라이언트가 그대로 동작한다.
    """

    model_config = ConfigDict(extra="forbid")

    skip_failed: bool = False
    """실패한 Step 을 건너뛰고 다음 Step 부터 이어간다.

    **버튼이 둘이지만 엔드포인트는 하나다.** 나누면 재개 규칙(편집된 목록을 대상으로
    삼는 것, 러너를 새로 띄우지 않는 것)이 두 벌이 되고, 한쪽이 뒤처진다.
    """


class RunFromRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_index: int = Field(ge=0)


_CREATE_LOCKS: dict[str, asyncio.Lock] = {}
"""테스트별 세션 생성 락 (005 FR-128).

**전역 락 하나를 쓰지 않는다.** 그러면 서로 다른 테스트의 실행이 브라우저 기동 동안
직렬화되어, 고치려던 것(중복 생성)보다 눈에 띄는 지연을 만든다.

락은 프로세스 수명 동안 남는다 — 테스트 수는 사람이 만드는 규모이므로 정리 정책을 둘
이유가 없다. 정리 로직을 두면 정리와 획득 사이에 또 다른 경쟁이 생긴다.
"""


def _create_lock(test_id: str) -> asyncio.Lock:
    lock = _CREATE_LOCKS.get(test_id)
    if lock is None:
        lock = asyncio.Lock()
        _CREATE_LOCKS[test_id] = lock
    return lock


def view_of(w: SessionWork) -> SessionView:
    from itb.api.routes.control import window_unavailable_reason
    from itb.execution.state_machine import allowed_commands

    return SessionView(
        draft=_draft_origin(w),
        session_id=w.session.session_id,
        state=w.session.state,
        state_label=state_label(w.session.state),
        test_id=w.saved_test_id or w.session.test_id,
        test_name=w.saved_test_name,
        unsaved_step_ids=w.unsaved_step_ids,
        current_step_index=w.current_step_index,
        steps=w.steps,
        tabs_open=len(w.session.open_tabs()),
        active_tab_index=w.session.active_tab_index,
        mirrored_tab_index=w.session.mirrored_tab_index,
        control_surface=w.control_surface,
        # 판정은 `control.py` 하나가 갖는다 — 화면이 보는 값과 전환 요청이 받는 답이
        # 갈리면, 눌러도 되는 버튼이 눌리지 않거나 그 반대가 된다.
        window_unavailable_reason=window_unavailable_reason(w.session),
        edit_warnings=list(w.session.edit_warnings),
        recorder_warnings=list(w.recorder.warnings),
        allowed_commands=[c.value for c in allowed_commands(w.session.state)],
        has_unsaved_changes=w.has_unsaved_changes,
        pacing=w.session.pacing,
        pause_before_index=w.runner.pause_before_index if w.runner is not None else None,
        authoring_mode=w.authoring_mode,
        step_results=_progress_of(w),
        pause_settled=_pause_settled(w),
        run_scope=scope_of(w.engine.start_index if w.engine is not None else 0),
        run_start_index=w.engine.start_index if w.engine is not None else 0,
        rerecord=_rerecord_view(w),
        step_edit=_step_edit_view(w),
        refind=_refind_view(w),
        blocked=_blocked_view(w),
        saved_at=w.saved_at,
    )


def _blocked_view(w: SessionWork) -> BlockedView | None:
    """AI 가 막힌 자리를 뷰로 옮긴다 (2026-09-11 사용자 보고).

    **상태로 판정한다.** `last_blocked` 는 마지막 결말을 계속 들고 있으므로 그것만 보면
    이미 이어받아 진행한 세션에도 막힘이 남는다. 지금 막혀 있는가는 상태 기계가 안다.
    """
    from itb.authoring.agent import AgentOutcome, AgentStatus  # noqa: PLC0415
    from itb.authoring.blocked import CHOICES  # noqa: PLC0415

    if w.session.state is not SessionState.AI_BLOCKED:
        return None
    outcome = w.last_blocked
    if not isinstance(outcome, AgentOutcome) or outcome.status is not AgentStatus.BLOCKED:
        # 상태는 막힘인데 사유를 모른다 — 서버 재시작 뒤 등. **선택지는 준다.**
        # 사유를 모른다고 고를 길까지 없애면 세션이 막다른 길이 된다.
        return BlockedView(reason="AI 가 더 진행하지 못했습니다.", choices=list(CHOICES))
    return BlockedView(
        attempted=outcome.attempted,
        reason=outcome.reason or "AI 가 더 진행하지 못했습니다.",
        question=outcome.question,
        kind=outcome.blocked_kind.value,
        choices=list(CHOICES),
        # 022 — 이벤트와 **같은 값**을 싣는다. 한쪽만 실으면 화면을 새로 고친 사용자가
        # 판단 근거를 잃고, 그것이 이 클래스가 만들어진 이유를 다시 재현한다.
        total_tool_calls=outcome.total_tool_calls,
        step_count=outcome.step_count,
        made_progress=outcome.made_progress,
    )


def _rerecord_payload(w: SessionWork) -> dict[str, object] | None:
    """이벤트에 실을 모양. 뷰와 **같은 판정을 쓴다** — 두 곳이 갈리면 화면이 받는 값과
    조회하는 값이 달라진다."""
    view = _rerecord_view(w)
    return None if view is None else view.model_dump(mode="json")


def _rerecord_view(w: SessionWork) -> RerecordView | None:
    """진행 중인 교체를 뷰로 옮긴다 (016).

    **끝난 트랜잭션은 `None` 이다.** 확정·버리기 뒤에도 남겨 두면 화면이 재녹화 띠를
    계속 그리고, 사용자는 아직 무언가 진행 중이라고 읽는다.
    """
    tx = w.rerecord
    if tx is None or tx.settled:
        return None
    return RerecordView(
        range_step_ids=list(tx.range.step_ids),
        created_step_ids=tx.created(w.steps),
        can_commit=tx.can_commit(w.steps),
    )


def _scope_hint(w: SessionWork) -> str:
    """AI 에게 **지금 무엇을 고칠 수 있는지** 한 문장으로 알린다 (026 FR-016).

    거절만 받으면 모델은 같은 요청을 반복하거나 우회를 시도한다. 허용 범위를 함께
    받으면 그 자리에서 방향을 바꾼다.

    **여기가 허용 범위의 유일한 설명이다.** 도구가 자기 문장을 만들면 `in_scope` 와
    갈릴 수 있고, 갈리면 모델은 「된다고 했는데 거절당하는」 상태를 만난다.
    """
    if _refind_open(w):
        assert w.refind is not None  # noqa: S101
        return (
            f"다시 찾기 중입니다. {w.refind.step_id} 의 요소를 refind_target 으로 지목하는 것만 "
            "할 수 있습니다."
        )
    if w.step_edit is not None and not w.step_edit.settled:
        return (
            f"지금 고칠 수 있는 것은 {w.step_edit.target_id} (사용자가 고쳐 달라고 "
            "지목한 Step) 과 이번에 당신이 만든 Step 입니다."
        )
    if w.rerecord is not None and not w.rerecord.settled:
        return "지금 고칠 수 있는 것은 이번에 당신이 만든 Step 뿐입니다."
    return "지금은 어떤 Step 도 고칠 수 없습니다."


def _step_edit_payload(w: SessionWork) -> dict[str, object] | None:
    """이벤트에 실을 모양. 뷰와 **같은 판정을 쓴다** (016 과 같은 규칙)."""
    view = _step_edit_view(w)
    return None if view is None else view.model_dump(mode="json")


def _step_edit_view(w: SessionWork) -> StepEditView | None:
    """진행 중인 Step 수정을 뷰로 옮긴다 (026 contracts/api-contract §4).

    **끝난 트랜잭션은 `None` 이다** — 016 과 같은 이유다.
    """
    tx = w.step_edit
    if tx is None or tx.settled:
        return None
    target_index = next(
        (i for i, st in enumerate(w.steps) if st.id == tx.target_id),
        tx.arrival_index,
    )
    return StepEditView(
        target_step_id=tx.target_id,
        target_index=target_index,
        created_step_ids=tx.created(w.steps),
        can_commit=tx.can_commit(w.steps),
    )


def _progress_of(w: SessionWork) -> list[StepProgress]:
    """엔진이 들고 있는 Step 결과를 화면 복원용 형태로 옮긴다 (005 FR-171).

    **아직 돌지 않은 Step 은 싣지 않는다.** `not_run` 을 그대로 보내면 화면은 "결과가
    있다" 와 "아직 없다" 를 구분하지 못하고, 실행 전에도 모든 Step 이 결과를 가진 것처럼
    보인다. 없는 것은 없는 채로 둔다.
    """
    if w.engine is None:
        return []
    return [
        StepProgress(
            step_id=r.step_id, outcome=r.outcome, duration_ms=r.duration_ms
        )
        for r in w.engine.results
        if r.outcome is not StepOutcome.NOT_RUN
    ]


def _pause_settled(w: SessionWork) -> bool:
    """일시정지가 실제로 걸렸는가 (005 FR-142).

    일시정지 상태가 아니면 **`True` 로 둔다** — "전이 중이 아니다" 가 맞는 답이다.
    `False` 를 기본으로 두면 실행 중 화면이 전이 표시를 켠다.

    러너가 없거나 이미 끝났으면 기다릴 것이 없으므로 걸린 것으로 본다.
    """
    if w.session.state is not SessionState.PAUSED:
        return True
    runner = w.runner
    if runner is None or not runner.running:
        return True
    return runner.at_boundary


# ─── 생성 ───────────────────────────────────────────────────────────────────


def _secret_store(repo: ProjectRepository) -> SecretStore:
    return SecretStore(repo.paths.secrets_file)


def _require_secret_values(
    test: Test, repo: ProjectRepository, state: AppState
) -> None:
    """민감 값이 비어 있으면 **브라우저를 띄우기 전에** 막는다 (019 FR-044).

    예전에는 그 스텝에 도달해서야 실패했다 — 브라우저가 뜨고, 로그인 화면까지 가고,
    거기서 멈춘다. 공유받은 테스트를 처음 돌리는 사람은 자기 환경 문제인지 테스트 문제인지
    구분할 수 없었다.

    **`replay` 와 `rerecord` 에만 건다.** `rerecord` 도 앞 스텝을 재생하므로 같은 값이
    필요하다 — 여기를 빠뜨리면 차단이 한쪽에만 걸린다. `record`·AI 작성은 값을 **만드는**
    중이므로 없는 것이 정상이다.

    판정은 :func:`itb.secrets.readiness.assess` 하나가 한다. 목록이 누르기 전에 보여 주는
    상태와 같은 규칙이어야, 화면이 「실행 가능」이라고 한 것이 여기서 막히지 않는다.
    """
    ready = assess(
        test,
        SecretStore(repo.paths.secrets_file),
        key_available=load_public_or_none(state.key_paths) is not None,
    )
    if ready.runnable:
        return
    raise conflict(
        ErrorCode.SECRET_VALUE_MISSING,
        "값이 필요한 민감 변수가 있습니다. 값을 채운 뒤 실행하세요.",
        missing=ready.missing_secrets,
        test_id=test.id,
        key_available=ready.key_available,
    )


def _work_plan_from(payload: WorkPlanPayload | None) -> object | None:
    """요청의 계획을 도메인 객체로 옮긴다 (025 FR-008).

    **경계에서 한 번만 옮긴다.** 라우터가 `WorkPlanPayload` 를 그대로 세션에 두면
    작성 계층이 API 스키마를 알게 되고, 그러면 스키마를 바꿀 때마다 작성 계층이 따라
    바뀐다 — `itb.authoring` 이 FastAPI 를 모르는 것이 이 저장소의 규칙이다.

    지연 임포트하는 이유는 `agent`·`compiler` 와 같다: API 계층이 언어모델 경계를 항상
    끌고 오지 않게 한다.
    """
    if payload is None:
        return None
    from itb.authoring.plan import (  # noqa: PLC0415 - 경계를 이 함수 안에 둔다
        Constraint,
        ConstraintScope,
        ItemStatus,
        PlanItem,
        PlanSource,
        WorkPlan,
    )

    plan = WorkPlan(
        items=[
            PlanItem(
                id=i.id,
                order=i.order,
                text=i.text,
                status=ItemStatus(i.status),
                skip_reason=i.skip_reason,
            )
            for i in payload.items
        ],
        constraints=[
            Constraint(text=c.text, scope=ConstraintScope(c.scope), item_id=c.item_id)
            for c in payload.constraints
        ],
        source=PlanSource(payload.source),
    )
    # **순번을 다시 매긴다.** 화면이 항목을 지우고 보낸 계획은 번호가 끊겨 있을 수 있고,
    # 사용자가 보는 번호와 모델에게 가는 번호가 어긋나면 「3번을 다시」가 다른 것을 집는다.
    plan.renumber()
    return plan


@router.post("", status_code=201)
async def create_session(body: CreateSessionRequest, state: State) -> SessionView:
    repo = state.require_repository()
    project = repo.read_project()

    existing_test: Test | None = None
    if body.mode in ("replay", "rerecord", "step_edit", "refind"):
        if body.test_id is None:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                f"{body.mode} 모드는 test_id 가 필요합니다.",
            )
        try:
            existing_test = repo.read_test(body.test_id)
        except ProjectError as exc:
            raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc

        _require_secret_values(existing_test, repo, state)

    # 014 FR-030 — 초안에서 시작한다. **기존 AI 작성 경로 그대로다.**
    draft: Draft | None = None
    instruction = body.ai_instruction
    if body.draft_id is not None:
        if body.mode in ("replay", "rerecord", "step_edit", "refind"):
            # 재실행·재녹화·수정은 이미 저장된 테스트를 다루므로 초안과 상관이 없다.
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                "초안에서 시작하는 것은 새로 만들 때만 됩니다.",
            )
        try:
            draft = repo.drafts.read(body.draft_id)
        except DraftNotFoundError as exc:
            raise not_found(ErrorCode.DRAFT_NOT_FOUND, str(exc)) from exc
        # 사용자가 고친 지시문이 있으면 그것이 이긴다 (FR-031). 화면이 미리 채워 보여
        # 주고 고칠 수 있게 한 것이 뜻을 가지려면, 고친 값이 실제로 쓰여야 한다.
        if body.mode == "ai" and (instruction is None or not instruction.strip()):
            instruction = compose_instruction(draft)

    # 025 — **조용히 무시하지 않는다** (contracts/api-contract.md §2). 무시하면 사용자는
    # 계획이 쓰이고 있다고 믿고, 그 믿음은 AI 가 계획을 어길 때까지 깨지지 않는다.
    if body.work_plan is not None and body.mode != "ai":
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            "작업 계획은 AI 작성에서만 쓸 수 있습니다.",
            next_action="AI 로 만들기를 고르거나 계획 없이 시작하세요.",
        )

    step_edit_target: Step | None = None
    if body.mode == "step_edit":
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        # 026 FR-001·FR-007 — **대상을 경계에서 검증한다.** 016 이 구간에 대해 한 것과
        # 같은 이유다: 브라우저를 띄운 뒤 거절하면 사용자는 창이 떴다 사라지는 것을 보고,
        # 무엇이 잘못됐는지는 그 뒤에야 안다.
        if body.step_edit_step_id is None:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                "고칠 Step 을 지정하세요.",
                next_action="목록에서 Step 하나를 고르세요.",
            )
        if body.ai_instruction is not None:
            # 지시는 채팅으로 온다 (026 FR-010 · 016 과 같은 규칙). 두 입구를 두면
            # 사용자는 어느 쪽에 써야 하는지 모른다.
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                "Step 수정은 지시문 대신 대화로 진행합니다.",
                next_action="세션을 연 뒤 대화로 지시하세요.",
            )
        step_edit_target = next(
            (st for st in existing_test.steps if st.id == body.step_edit_step_id), None
        )
        if step_edit_target is None:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                f"Step 을 찾을 수 없습니다: {body.step_edit_step_id}",
                next_action="화면을 새로 고친 뒤 다시 고르세요.",
            )

    refind_setup: tuple[Step, RepickSlot, str | None, str | None] | None = None
    if body.mode == "refind":
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        refind_setup = _check_refind_request(body, existing_test, repo)

    if body.mode == "ai":
        # FR-085 — 경계에서 검증한다. 길이·공백 규칙은 작성 계층이 갖는다.
        from itb.authoring.agent import validate_instruction

        try:
            validate_instruction(instruction)
        except ValueError as exc:
            raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc

    rerecord_range = None
    if body.mode == "rerecord":
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        # 016 FR-015·FR-016 — **구간을 경계에서 검증한다.** 브라우저를 띄운 뒤에
        # 거절하면 사용자는 창이 떴다 사라지는 것을 보고, 무엇이 잘못됐는지는 그
        # 뒤에야 안다.
        if body.ai_instruction is not None:
            # 재녹화의 지시는 채팅으로 온다 (api-contract §1). 두 입구를 두면
            # 사용자는 어느 쪽에 써야 하는지 모른다.
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                "재녹화는 지시문 대신 대화로 진행합니다.",
                next_action="세션을 연 뒤 대화로 지시하세요.",
            )
        try:
            rerecord_range = validate_range(
                list(existing_test.steps), list(body.rerecord_step_ids)
            )
        except StepNotFoundError as exc:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                str(exc),
                next_action="화면을 새로 고친 뒤 다시 고르세요.",
            ) from exc
        except (EmptyRangeError, RangeNotContiguousError) as exc:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                str(exc),
                next_action="이어진 Step 을 하나 이상 고르세요.",
            ) from exc

    # 005 FR-128 — 확인과 예약을 **한 락 안에서** 함께 한다.
    #
    # 이전에는 확인 뒤 `create()` 까지 사이에 await 경계가 있었고 락이 없었다. 그래서
    # 100 ms 안에 도착한 다섯 요청이 모두 확인을 통과해 브라우저 창이 둘 떴다 (U-06).
    # FR-043(테스트당 동시 실행 1건)이 경계에서 지켜지지 않았던 것이다.
    #
    # 락은 **짧게 쥐고 놓는다.** 브라우저 기동(약 1초)을 락 안에 두면 다른 테스트의
    # 실행까지 직렬화된다. 대신 자리를 예약해 긴 구간을 보호한다.
    reservation: tuple[str, str] | None = None
    if body.test_id:
        async with _create_lock(body.test_id):
            held = state.sessions.reservation_for_test(body.test_id)
            if held:
                raise conflict(
                    ErrorCode.SESSION_ALREADY_ACTIVE,
                    f"{body.test_id} 가 지금 실행 중입니다.",
                    next_action="실행 중인 세션으로 이동한 뒤 중지하세요.",
                    test_id=body.test_id,
                    session_id=held,
                )
            token = uuid.uuid4().hex
            state.sessions.reserve_for_test(body.test_id, token)
            reservation = (body.test_id, token)

    start_url = (
        existing_test.start_url
        if existing_test
        else (body.start_url or project.default_start_url)
    )

    try:
        session = await state.sessions.create(
            start_url=start_url,
            test_id=body.test_id,
            max_tabs=project.max_tabs,
            test_id_attribute=project.test_id_attribute,
        )
    except TargetUnreachableError as exc:
        # SessionError 의 하위 형이므로 **먼저** 잡는다. 대상 앱이 안 떠 있는 것은
        # 이 도구에서 가장 흔한 첫 실패다 — 원인이 완전히 특정되므로 그대로 말한다.
        raise bad_request(
            ErrorCode.TARGET_UNREACHABLE,
            str(exc),
            start_url=exc.url,
        ) from exc
    except SessionError as exc:
        raise conflict(ErrorCode.SESSION_ALREADY_ACTIVE, str(exc)) from exc
    finally:
        # 005 FR-128 — 예약은 여기서 반드시 놓는다.
        #
        # 성공했으면 세션이 등록됐으므로 예약은 더 이상 필요 없고, 실패했으면 남겨 두면
        # 그 테스트가 프로세스가 끝날 때까지 "실행 중" 으로 잠긴다 — 고치려던 결함보다
        # 나쁜 상태다. 그래서 두 경우를 `finally` 하나로 합친다.
        if reservation is not None:
            state.sessions.release_reservation(*reservation)

    # 요청 → 저장된 취향 → 기본값 (FR-109, contracts/rest-api.md §1).
    session.pacing = (
        body.pacing if body.pacing is not None else preferences.load().run_pacing
    )

    session.attach_sink(state.broker.sink(session.session_id))

    store = _secret_store(repo)  # 이 세션 동안 공유한다
    # **공개키를 여기서 붙잡지 않는다.** 세션이 열려 있는 동안 사용자가 키 관리 화면에서
    # 키를 만들거나 바꿀 수 있다. 붙잡아 두면 그 세션은 끝까지 옛 상태로 실패한다.
    key_paths = state.key_paths

    work = SessionWork(
        session=session,
        recorder=Recorder(
            session=session,
            sink=lambda step, index: _accept_step(session.session_id, step, index),
            test_id_attribute=project.test_id_attribute,
            store=store,
            key_source=lambda: load_public_or_none(key_paths),
        ),
        store=store,
        start_url=start_url,
        authoring_mode=AuthoringMode.AI if body.mode == "ai" else AuthoringMode.RECORD,
        ai_instruction=instruction,
        saved_test_id=body.test_id,
        draft_id=draft.draft_id if draft is not None else None,
        draft_name=draft.name if draft is not None else None,
        draft_group=draft.group_prefix if draft is not None else None,
        # 025 FR-008 — 확정된 계획이 있으면 세션이 들고 간다. 없으면 `None` 이고,
        # 그때 주입은 016 이전과 같다 (FR-012).
        work_plan=_work_plan_from(body.work_plan),
    )
    if existing_test is not None:
        # 011 FR-362 — 이름을 함께 들린다. 이것이 없으면 화면이 저장할 때 이름을 다시 묻는다.
        work.saved_test_name = existing_test.name
        work.steps = list(existing_test.steps)
        work.recorder.seed_step_seq(len(existing_test.steps))
        work.saved_snapshot = list(existing_test.steps)
        work.base_variables = list(existing_test.variables)
    work.inline = InlineRecording(session=session, recorder=work.recorder)
    # Step id 를 목록 기준으로 할당한다 — 리코더가 매긴 번호와 편집으로 추가한 번호가
    # 충돌하면 저장 시점에 `Test` 검증이 거절한다 (실제로 US3 종단 테스트가 잡았다).
    work.recorder.id_allocator = lambda: allocate_step_id(work.steps)
    _WORK[session.session_id] = work

    await work.recorder.install()

    # 미러와 유실 감지는 모드와 무관하게 붙인다 — 미러는 모든 활성 상태에서 돌아야 하고
    # (FR-047d), 세션 유실은 어느 상태에서든 감지해야 한다 (FR-041).
    work.loss_watcher = SessionLossWatcher(
        session, on_lost=_loss_handler(state, session.session_id)
    )
    work.loss_watcher.attach()
    work.mirror = MirrorController(session)
    # FR-030a·FR-030f — **새 탭이 열리면 미러가 그리로 옮겨간다.** 없으면 표시 탭이 0 에
    # 남고, 조작 통로는 표시 탭을 따르므로 (FR-317) 새 탭을 보며 누른다고 믿는 조작이
    # 전부 탭 0 으로 간다 — 새 탭의 Step 이 하나도 생기지 않는다.
    work.mirror.follow_new_tabs()
    # 010 FR-338 — 브라우저 요구 가로채기. **컨텍스트 단위로 건다** — 새 탭에도 자동으로
    # 붙는다 (리코더가 `add_init_script` 를 컨텍스트에 거는 것과 같은 이유다).
    work.prompts = BrowserPrompts(emit=session.emit)
    work.prompts.attach(session.context)
    # 010 FR-342 — 국면이 조작 채널의 개폐를 정한다. 채널이 상태를 감시하는 것이 아니라
    # **상태가 채널에 알린다.** 반대로 두면 그 사이에 관찰 국면으로 열린 채널이 남는 창이
    # 생기고, 그 창에서 사람 조작이 러너와 겹친다 (FR-315).
    session.observe_state(_control_phase_watcher(state, session.session_id))
    # 010 T088 FR-346 — 프레임이 끊기면 조작 채널을 `suspended` 로 내리고, 회복하면
    # 되돌린다. **닫지 않는다**: 프레임이 잠깐 끊긴 것과 국면이 바뀐 것이 화면에서 같아
    # 보이면 사용자는 「화면이 멈춘 것」과 「페이지가 멈춘 것」을 구분할 수 없다.
    work.mirror.observe_liveness(_frame_liveness_watcher(state, session.session_id))

    if body.mode == "record":
        await session.apply(Command.BEGIN_RECORD)
        work.recorder.start(author=Author.HUMAN)
        await session.bring_tab_to_front(0)
    elif body.mode == "replay":
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        await session.apply(Command.BEGIN_REPLAY)
        _build_engine(work, state, existing_test)
        # 006 FR-200 — 범위를 경계에서 검증한다 (FR-211). 벗어난 값을 그대로 넘기면
        # 러너가 영원히 만나지 못하는 지점을 기다리며 끝까지 돈다.
        #
        # **목록 끝은 범위 안이다** (2026-09-11 사용자 보고). `len(steps)` 는 「마지막
        # Step 까지 전부 실행한 자리」이며, AI 에게 「마지막에 하나 더」를 시키려면 그
        # 자리에서 멈춰야 한다 — 대화는 `paused` 에서만 되기 때문이다 (api-contract §2-1).
        # 그보다 큰 값은 러너가 영원히 만나지 못하므로 여전히 거절한다.
        if body.pause_before_index is not None and body.pause_before_index > len(
            existing_test.steps
        ):
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                f"멈출 Step 위치가 범위를 벗어났습니다: {body.pause_before_index} "
                f"(Step {len(existing_test.steps)}개)",
            )
        await _start_runner(
            work, start_index=0, pause_before_index=body.pause_before_index
        )
    elif body.mode == "rerecord":
        # 016 (research R5 · api-contract §1) — **순서가 계약이다.**
        #
        #   1. 러너를 도착점까지 돌린다   ← 이 구간에 에이전트 태스크는 없다
        #   2. 러너가 멈춘다
        #   3. 그제서야 에이전트를 만든다 (`chat` 핸들러가 첫 턴에서)
        #
        # 원칙 II 가 요구하는 것은 임포트 금지가 아니라 **재실행 중 언어모델 호출
        # 금지**다. `itb.api` 는 `execution-no-llm` 계약의 `source_modules` 에 없으므로
        # 린터가 이 겹침을 잡지 못한다 — `tests/test_principle_ii_timeline.py` 가
        # 러너와 에이전트 태스크의 생존 구간이 겹치지 않음을 본다 (불변식 6).
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        assert rerecord_range is not None  # noqa: S101 - 위에서 만들었다
        await session.apply(Command.BEGIN_REPLAY)
        _build_engine(work, state, existing_test)
        arrival = next(
            i
            for i, st in enumerate(existing_test.steps)
            if st.id == rerecord_range.first
        )
        work.rerecord = RerecordTransaction(
            range=rerecord_range,
            arrival_index=arrival,
            # 지금 목록에 있는 것이 「원래 있던 것」이다. 이 뒤에 생기는 것은 전부
            # 이번 세션이 만든 것이며, **어느 길로 만들어졌든** 그렇다.
            baseline_ids=frozenset(st.id for st in existing_test.steps),
        )
        await _start_runner(work, start_index=0, pause_before_index=arrival)
    elif body.mode == "step_edit":
        # 026 (contracts/api-contract §1) — **순서가 계약이다.** 016 과 같다.
        #
        #   1. 러너를 도착점까지 돌린다   ← 이 구간에 에이전트 태스크는 없다
        #   2. 러너가 멈춘다
        #   3. 그제서야 에이전트를 만든다 (`chat` 핸들러가 첫 턴에서)
        #
        # 원칙 II 가 요구하는 것은 **재실행 중 언어모델 호출 금지**이고,
        # `tests/test_principle_ii_timeline.py` 가 러너와 에이전트 태스크의 생존 구간이
        # 겹치지 않음을 본다.
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        assert step_edit_target is not None  # noqa: S101 - 위에서 찾았다
        await session.apply(Command.BEGIN_REPLAY)
        _build_engine(work, state, existing_test)
        arrival = next(
            i for i, st in enumerate(existing_test.steps) if st.id == step_edit_target.id
        )
        work.step_edit = StepEditTransaction(
            target_id=step_edit_target.id,
            # **시작 시점 사본이다** (FR-020). 이 뒤 목록의 그 자리가 어떻게 바뀌어도
            # 되돌아갈 곳은 이것 하나다 (불변식 D).
            origin=step_edit_target.model_copy(deep=True),
            arrival_index=arrival,
            # 016 과 같은 방식 — 「만든 것」을 기록하지 않고 **도출한다.** 생성 경로가
            # 늘어도 자동으로 덮인다.
            baseline_ids=frozenset(st.id for st in existing_test.steps),
        )
        await _start_runner(work, start_index=0, pause_before_index=arrival)
    elif body.mode == "refind":
        # 029 api-contract §1 — **026 과 같은 순서다.** 러너가 대상 직전까지 돌고 멈춘 뒤에야
        # (첫 대화 턴에서) 에이전트가 생긴다. 이 구간에 언어모델은 없다 (원칙 II).
        assert existing_test is not None  # noqa: S101 - 위에서 이미 거절했다
        assert refind_setup is not None  # noqa: S101 - 위에서 확인했다
        target, slot, failure_code, failure_message = refind_setup
        await session.apply(Command.BEGIN_REPLAY)
        _build_engine(work, state, existing_test)
        arrival = next(i for i, st in enumerate(existing_test.steps) if st.id == target.id)
        work.refind = RefindWork(
            step_id=target.id,
            slot=slot,
            origin=body.refind_origin,
            failure_code=failure_code,
            failure_message=failure_message,
            tx=StepEditTransaction(
                target_id=target.id,
                origin=target.model_copy(deep=True),
                arrival_index=arrival,
                baseline_ids=frozenset(st.id for st in existing_test.steps),
                target_only=True,
            ),
        )
        await _start_runner(work, start_index=0, pause_before_index=arrival)
    else:
        await session.apply(Command.BEGIN_AI)
        _build_agent(work, state)
        _start_agent(work, body.ai_instruction)

    await work.mirror.show(0)
    # 010 FR-335 — 첫 국면도 알려 준다. 상태 관찰자는 **전이**에서만 불리므로, 녹화로
    # 시작한 세션은 통보를 한 번도 받지 못한 채 관찰 국면의 주기로 돈다.
    work.mirror.set_control_phase(is_control_phase(session.state))
    return view_of(work)


def _check_refind_request(
    body: CreateSessionRequest, test: Test, repo: ProjectRepository
) -> tuple[Step, RepickSlot, str | None, str | None]:
    """다시 찾기를 시작할 수 있는지 **서버가** 확인한다 (029 FR-011 · research R7).

    화면의 잠금만 믿지 않는다. 브라우저를 띄우기 전에 거절해야 창이 떴다 사라지지 않는다.
    실패 코드는 마지막 실행 결과에서 읽는다 — 「대상을 찾지 못함」으로 실패했을 때만 연다.
    """
    if body.refind_step_id is None:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            "다시 찾을 Step 을 지정하세요.",
            next_action="실패한 Step 에서 「AI 로 다시 찾기」를 누르세요.",
        )
    if body.ai_instruction is not None:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            "다시 찾기는 지시문 대신 대화로 진행합니다.",
            next_action="세션을 연 뒤 대화로 지시하세요.",
        )
    target = next((st for st in test.steps if st.id == body.refind_step_id), None)
    if target is None:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            f"{body.refind_step_id} 을 찾을 수 없습니다.",
            next_action="화면을 새로 고친 뒤 다시 고르세요.",
        )
    failure_code: str | None = None
    failure_message: str | None = None
    with contextlib.suppress(Exception):
        result = repo.read_result(test.id)
        if result is not None:
            hit = next((r for r in result.steps if r.step_id == target.id), None)
            if hit is not None and hit.error_code is not None:
                failure_code = hit.error_code.value
                failure_message = hit.error_message
    try:
        slot = check_refindable(target, failure_code)
    except RefindRefused as exc:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            str(exc),
            next_action="직접 편집하거나 구간을 다시 녹화하세요.",
        ) from exc
    return target, slot, failure_code, failure_message


# ─── 재실행 조립 (US2) ─────────────────────────────────────────────────────


def _build_engine(
    work: SessionWork, state: AppState, test: Test, draft: bool = False
) -> ReplayEngine:
    """재실행 엔진을 조립한다. FR-044·FR-045.

    **여기서 만드는 것 중 어느 것도 언어모델을 알지 못한다.** 실행에 필요한 전부가 저장된
    정의 안에 있다는 사실이 조립 과정에 드러난다.

    비밀키를 **여기서 열지 않는다.** 여는 방법만 넘기고, 민감 변수를 실제로 요구하는
    순간에 연다. 두 가지가 여기에 걸려 있다.

    1. 민감 변수를 쓰지 않는 테스트는 비밀키 없이 실행돼야 한다.
    2. 세션이 열려 있는 동안 키 관리 화면에서 키를 만들거나 바꿀 수 있다. 시작 시점에
       붙잡아 두면 그 세션은 끝까지 옛 상태로 실패한다.

    못 열면 사유를 그대로 보여준다 — 예전에는 예외를 통째로 삼켜 암호구로 잠긴 키가
    "비밀키가 없습니다" 로 보고됐고, 사용자는 있는 키를 찾아 헤맸다 (FR-089f).
    """
    repo = state.require_repository()

    key_paths = state.key_paths
    # 잠금 해제 상태도 **여기서 값을 꺼내지 않고** 객체째 들고 간다. 값을 지금 읽으면
    # 세션이 열려 있는 동안 화면에서 해제한 잠금이 이 세션에 반영되지 않는다.
    unlock = state.key_unlock
    resolver = VariableResolver(
        test,
        store=work.store or _secret_store(repo),
        key_source=lambda: load_private_or_reason(key_paths, unlock.passphrase),
    )
    collector = ArtifactCollector(work.session.context)
    collector.attach()

    # 저장 전 초안은 결과 파일을 남기지 않는다 — 목록에 없는 테스트의 결과가 디스크에
    # 생기면 사용자가 그것을 무엇으로 읽을지 알 수 없다. 실패 스크린샷·로그는 `_draft/`
    # 에 남겨 진단은 가능하게 한다 (FR-052·FR-053).
    engine = ReplayEngine(
        session=work.session,
        test=test,
        executor=StepExecutor(work.session, resolver),
        resolver=resolver,
        collector=collector,
        run_dir=repo.paths.draft_run_dir if draft else repo.paths.run_dir(test.id),
        project_root=repo.paths.root,
        write_result=(lambda _result: None) if draft else repo.write_result,
        browser_label=f"Playwright · {test.browser.value.capitalize()}",
    )
    work.engine = engine
    return engine


# ─── AI 작성 조립 (US4) ────────────────────────────────────────────────────


def _build_agent(work: SessionWork, state: AppState) -> None:
    """AI 작성에 필요한 것을 조립한다. FR-059~FR-067.

    **`itb.authoring` 을 여기서 지연 임포트한다.** 모듈 최상단에서 임포트하면 재실행만
    쓰는 경로에서도 언어모델 경계 모듈이 항상 함께 적재된다. 원칙 II 는 임포트 계약으로
    강제되지만(`itb.execution` → `itb.llm` 금지), API 계층에서도 필요할 때만 끌어오는 것이
    그 경계를 읽기 쉽게 만든다.

    민감 값 포착기를 **리코더와 공유한다** — 사람이 이어받아 입력한 값(FR-071)과 AI 가
    입력한 값이 같은 변수 이름 공간을 써야 정의와 비밀 파일이 어긋나지 않는다.
    """
    from itb.authoring.agent import AuthoringAgent
    from itb.authoring.compiler import StepCompiler
    from itb.authoring.tools import BrowserToolbox, RefindToolbox
    from itb.secrets.capture import SensitiveCapturer

    repo = state.require_repository()
    key_paths = state.key_paths
    unlock = state.key_unlock

    store = work.store or _secret_store(repo)
    capturer = work.recorder.capturer or SensitiveCapturer(
        store=store,
        key_source=lambda: load_public_or_none(key_paths),
    )
    work.recorder.capturer = capturer

    resolver = VariableResolver(
        _draft_test(work) if work.steps else _empty_draft(work),
        store=store,
        key_source=lambda: load_private_or_reason(key_paths, unlock.passphrase),
    )
    work.resolver = resolver

    compiler = StepCompiler(
        place=lambda step, index: _accept_step(work.session.session_id, step, index)
    )
    work.compiler = compiler

    # 029 agent-tools §3 — 다시 찾기면 허용 밖 도구가 거절문을 돌려주는 상자를 쓴다.
    toolbox_class = RefindToolbox if work.refind is not None else BrowserToolbox
    toolbox = toolbox_class(
        session=work.session,
        executor=StepExecutor(work.session, resolver),
        allocate_step_id=lambda: allocate_step_id(work.steps),
        on_step=compiler.accept,
        on_progress=lambda message: work.session.emit("ai_progress", message=message),
        # 024 FR-001 — **AI 가 만진 요소의 자리.** 미러가 그 위에 테두리를 그린다.
        #
        # **여기가 이 이벤트의 유일한 발행 지점이다.** `_build_engine` 은 재생이며
        # 거기에는 이 통로가 없다 — 이으면 재생에서 `ai_focus` 가 나가고 헌법 원칙 II
        # 가 깨진다 (`test_principle_ii_timeline` 이 잡는다).
        #
        # **`AuthoringAgent` 에는 주지 않는다.** 자리를 아는 것은 도구뿐이다 — 요소를
        # 확정하는 것이 도구이고, 에이전트는 무엇을 할지만 정한다.
        on_focus=lambda notice: work.session.emit(
            "ai_focus",
            tab=notice.tab,
            rect=notice.rect.as_payload(),
            status=notice.status,
            label=notice.label,
        ),
        capturer=capturer,
        on_variable=resolver.declare,
        # 020 FR-015 — 어긋남 기록은 화면 텍스트를 **디스크에 남긴다.** 진행 알림과
        # 달리 흘러가지 않으므로 여기서 한 번 거른다. 값이 아니라 함수인 이유는
        # 작성 도중 새 민감 변수가 해석될 수 있기 때문이다 (`Runner._scrubber` 와
        # 같은 판단).
        scrubber_source=lambda: Scrubber(resolver.resolved_sensitive_values()),
        test_id_attribute=work.recorder.test_id_attribute,
        # ─── 016 US3 — 편집 도구가 쓰는 통로 ────────────────────────────
        #
        # 도구는 목록을 소유하지 않는다 (`on_step` 과 같은 구조). 읽기·쓰기·권한
        # 판정을 세션이 넘긴다.
        steps_source=lambda: work.steps,
        on_edit=lambda result: _apply_ai_edit(work, result),
        # **모르는 것을 참으로 보지 않는다.** 재녹화가 아니면 AI 는 아무것도 고칠 수
        # 없다 — 일반 AI 작성에서 자기가 만든 Step 을 고치는 것은 016 의 범위 밖이고,
        # 허용하려면 「이번 세션이 만든 것」의 정의가 그쪽에도 필요하다.
        # 026 FR-013 — **항이 하나 늘었다.** 사용자가 고른 Step 하나가 권한에 든다.
        #
        # **둘째 항이 거짓이면 판정이 016 과 글자 그대로 같다** (FR-014). `step_edit` 이
        # 없는 세션 — 기존 AI 작성·자연어 Step 추가·016 재녹화 — 에서는 이 줄이 추가되기
        # 전과 동일하게 판정하며, `tests/us_step_edit/test_scope.py` 가 그것을 고정한다.
        #
        # 권한은 **세션 시작 시 확정된다** (FR-017). 대화로 "4번도 고쳐 줘" 라고 해도
        # `target_id` 가 바뀌는 경로가 없다.
        in_scope=lambda step_id: (
            (
                work.rerecord is not None
                and not work.rerecord.settled
                and work.rerecord.owns(step_id, work.steps)
            )
            or (
                work.step_edit is not None
                and not work.step_edit.settled
                and work.step_edit.owns(step_id, work.steps)
            )
        ),
        # 2026-09-11 사용자 보고 — **편집 연산에 실제 실행 위치를 준다.** 도구가 0 을
        # 넘기면 편집 결과가 그 0 을 세션의 다음 실행 위치로 만든다 (`_apply_rerecord_edit`).
        # 실측에서 AI 가 대상을 다시 지목하자 위치가 23 → 0 이 됐고, 「계속하기」가 이미
        # 지나온 로그인부터 다시 실행하는 상태가 됐다.
        # 026 FR-016 — 거절문에 실을 「지금 고칠 수 있는 것」. **세션이 만든다.**
        scope_hint=lambda: _scope_hint(work),
        current_index=lambda: work.current_step_index,
        # 025 FR-024 — 계획을 **읽는 통로**. 값이 아니라 함수인 이유는 계획이 턴 중에도
        # 바뀌기 때문이다 (사람이 되돌리거나 대화로 항목이 더해진다).
        plan_ref=lambda: work.work_plan,
        # 025 FR-025 — **AI 가 표시한 것과 사람이 되돌린 것이 같은 통로로 간다**
        # (016 FR-039 와 같은 판단). 통로가 둘이면 한쪽만 그리는 자리가 생긴다.
        on_plan_change=lambda item: _emit_plan_progress(work, item),
        # 029 — 대상은 세션이 정한다. 끝난(수락·거절) 다시 찾기는 `None` 이라 도구가 거절한다.
        refind_source=lambda: _refind_source(work),
        on_refind_proposal=lambda proposal, page: _on_refind_proposal(work, proposal, page),
    )
    work.toolbox = toolbox
    work.agent = AuthoringAgent(
        toolbox=toolbox,
        compiler=compiler,
        on_progress=lambda message: work.session.emit("ai_progress", message=message),
        # 016 FR-001·FR-003·FR-005 — **모든 AI 경로가 같은 요약을 받는다.**
        #
        # US4(지시문 하나)·US6(자연어 Step 추가)·016(대화)이 여기 한 곳을 지나므로,
        # 경로마다 AI 가 아는 것이 달라질 수 없다. 다르면 사용자는 어느 경로에서
        # 무엇을 말할 수 있는지 예측하지 못한다.
        #
        # **함수로 넘긴다.** 목록은 턴 사이에 바뀐다 — 에이전트가 Step 을 만들고,
        # 사람이 고치고, 확정·버리기가 구간을 옮긴다. 값으로 넘기면 5분 전 목록을
        # 근거로 답한다.
        # 025 FR-008 — **요구받은 것도 매 턴 붙는다.** 016 이 「만든 것」에 대해 정한
        # 것과 같은 모양이다: 값이 아니라 함수이고, 소유자는 세션이다.
        plan_source=lambda: build_plan_summary(work.work_plan),
        # 026 FR-011 — **고쳐 달라고 요구받은 Step 도 같은 통로로 표시된다.**
        # 016 의 `range_ids` 가 「교체 대상」을 표시하던 자리이며, 새 통로를 만들지
        # 않는다 — 경로마다 AI 가 아는 것이 다르면 사용자는 어느 경로에서 무엇을 말할
        # 수 있는지 예측하지 못한다 (016 FR-005 가 세운 규칙).
        summary_source=lambda: (
            _refind_brief(work)
            + build_definition_summary(
                work.steps,
                **_summary_marks(work),
                # 025 research R6 — **계획이 붙을 때만 좁힌다.** 계획이 없는 세션은 016 이
                # 실측으로 정한 16KB 를 그대로 쓴다. 무조건 줄이면 025 와 아무 상관 없는
                # 경로에서 016 이 피하려던 축약이 되살아난다.
                budget=(
                    STEPS_BUDGET_WITH_PLAN if work.work_plan is not None else DEFAULT_SUMMARY_BUDGET
                ),
            )
        ),
    )


def _summary_marks(work: SessionWork) -> dict[str, object]:
    """요약에 표시할 Step 과 그 문구 — 짝으로 넘긴다 (029 research R9)."""
    ids, mark = marked_steps(
        rerecord_ids=(
            list(work.rerecord.range.step_ids) if work.rerecord is not None else None
        ),
        step_edit_id=work.step_edit.target_id if work.step_edit is not None else None,
        refind_id=work.refind.step_id if work.refind is not None else None,
    )
    return {"range_ids": ids, "mark": mark}


# ─── 다시 찾기 (029) ─────────────────────────────────────────────────────


def _refind_source(work: SessionWork) -> tuple[Step, RepickSlot] | None:
    """도구가 다시 찾을 Step 과 그 자리. 끝났거나 대상이 사라졌으면 `None`."""
    r = work.refind
    if r is None or r.settled:
        return None
    step = next((st for st in work.steps if st.id == r.step_id), None)
    return None if step is None else (step, r.slot)


def _refind_brief(work: SessionWork) -> str:
    """요약 앞에 붙일 다시 찾기 안내 (029 FR-015 · agent-tools §4). 아니면 빈 문자열.

    실패 문장은 **스크러버를 지난다** — 실패 메시지에 입력 값이 섞여 있을 수 있다 (FR-028).
    """
    from itb.authoring.summary import build_refind_brief  # noqa: PLC0415

    source = _refind_source(work)
    if source is None:
        return ""
    r = work.refind
    assert r is not None  # noqa: S101 - source 가 있으면 있다
    step, slot = source
    message = r.failure_message
    if message and isinstance(work.resolver, VariableResolver):
        message = Scrubber(work.resolver.resolved_sensitive_values()).scrub(message)
    return build_refind_brief(step, target_at(step, slot), r.failure_code, message) + "\n\n"


async def _on_refind_proposal(work: SessionWork, proposal: RefindProposal, page: object) -> None:
    """AI 의 제안을 보관하고 화면에 알린다 (029 FR-019). **정의는 바꾸지 않는다.**

    뒤 제안이 앞 제안을 대체한다 — 수락 전에는 정의가 그대로라 되돌릴 것이 없다.
    """
    r = work.refind
    if r is None or r.settled:
        return
    shot: bytes | None = None
    with contextlib.suppress(Exception):
        shot = await page.screenshot(type="png")  # type: ignore[attr-defined]
    r.proposal = proposal
    r.screenshot = shot
    r.revision += 1
    await work.session.emit("refind_changed", refind=_refind_payload(work))


def _refind_open(w: SessionWork) -> bool:
    return w.refind is not None and not w.refind.settled


REFIND_LOCK_MESSAGE = "다시 찾기를 끝내세요 — 수락하거나 거절한 뒤 편집·저장할 수 있습니다."
"""029 FR-022 — 다시 찾기가 열려 있는 동안 편집·저장이 잠긴 사유."""


def _target_candidates(target: TargetLocator | None) -> list[RefindCandidateView]:
    """비교 패널에 보일 후보 목록. 값은 정의에 있는 그대로다 (민감 값은 정의에 없다)."""
    if target is None:
        return []
    out: list[RefindCandidateView] = []
    if target.test_id is not None:
        tid = target.test_id
        out.append(RefindCandidateView(kind="test_id", value=tid.value, status=tid.status.value))
    if target.role is not None:
        value = f"{target.role} {target.accessible_name or ''}".strip()
        status = target.role_status.value if target.role_status is not None else "unverified"
        out.append(RefindCandidateView(kind="role", value=value, status=status))
    for kind in ("label", "text", "css"):
        cand = getattr(target, kind)
        if cand is not None:
            out.append(RefindCandidateView(kind=kind, value=cand.value, status=cand.status.value))
    if target.stable_attr is not None:
        a = target.stable_attr
        out.append(
            RefindCandidateView(
                kind="stable_attr", value=f"{a.name}={a.value}", status=a.status.value
            )
        )
    return out


def _refind_view(w: SessionWork) -> RefindView | None:
    """진행 중인 다시 찾기를 뷰로 (029 api-contract §4). 끝났으면 `None`."""
    r = w.refind
    if r is None or r.settled:
        return None
    index = next((i for i, st in enumerate(w.steps) if st.id == r.step_id), r.tx.arrival_index)
    step = w.steps[index] if index < len(w.steps) else None
    proposal: RefindProposalView | None = None
    if r.proposal is not None:
        test_id = w.saved_test_id or ""
        proposal = RefindProposalView(
            slot=r.proposal.slot.value,
            reason=r.proposal.reason,
            old_description=r.proposal.old_description,
            new_description=r.proposal.new_description,
            old_candidates=_target_candidates(r.proposal.old_target),
            new_candidates=_target_candidates(r.proposal.new_target),
            old_screenshot_url=f"/api/tests/{test_id}/last-pass/{r.step_id}.png",
            new_screenshot_url=(
                f"/api/sessions/{w.session.session_id}/refind/screenshot?rev={r.revision}"
                if r.screenshot is not None
                else None
            ),
        )
    return RefindView(
        step_id=r.step_id,
        target_index=index,
        label=step.label if step is not None else "",
        has_intent=bool(step is not None and step.intent),
        proposal=proposal,
    )


def _refind_payload(w: SessionWork) -> dict[str, object] | None:
    view = _refind_view(w)
    return None if view is None else view.model_dump(mode="json")


async def _apply_ai_edit(work: SessionWork, result: object) -> None:
    """AI 편집 도구의 결과를 세션에 반영하고 **사람 편집과 같은 이벤트로** 알린다.

    FR-039 — 작성 주체별 이벤트를 만들지 않는다. 화면이 「AI 가 고친 것」과 「사람이
    고친 것」을 다른 통로로 받으면, 한쪽만 그리는 자리가 생긴다.

    **새 이벤트를 만들지 않았다.** `itb.api.routes.steps` 가 내는 것과 같은 이름을
    쓴다 — `step_updated`·`step_removed`·`steps_reordered`. 무엇이 바뀌었는지는 바뀐
    목록을 이전 목록과 대조해 판정한다. 편집 연산마다 다른 sink 를 두는 방법도 있었지만,
    그러면 도구 넷이 각자 이벤트를 알아야 하고 「도구는 목록을 소유하지 않는다」가
    흐려진다.
    """
    from itb.execution.step_edits import EditResult  # noqa: PLC0415

    if not isinstance(result, EditResult):  # pragma: no cover - 호출자가 지킨다
        return

    before = {st.id: st for st in work.steps}
    before_order = [st.id for st in work.steps]
    _apply_rerecord_edit(work, result)
    after = {st.id: st for st in work.steps}
    after_order = [st.id for st in work.steps]

    for gone in before_order:
        if gone not in after:
            await work.session.emit("step_removed", step_id=gone)
    for step_id, step in after.items():
        old_step = before.get(step_id)
        if old_step is not None and old_step != step:
            await work.session.emit("step_updated", step=step.model_dump(mode="json"))
    if set(before_order) == set(after_order) and before_order != after_order:
        await work.session.emit("steps_reordered", order=after_order)

    if work.rerecord is not None and not work.rerecord.settled:
        await work.session.emit("rerecord_changed", rerecord=_rerecord_payload(work))
    if work.step_edit is not None and not work.step_edit.settled:
        # 026 — 대상이 고쳐졌거나 새 Step 이 생기면 화면이 다시 그려야 한다 (FR-033).
        await work.session.emit("step_edit_changed", step_edit=_step_edit_payload(work))
    await work.session.publish_edit_warnings()


def _empty_draft(work: SessionWork) -> Test:
    """Step 이 없는 세션용 임시 정의.

    `Test` 는 Step 1개 이상을 요구하므로(FR-029) 변수 해석기에 넘길 껍데기를 만들 수 없다.
    해석기는 `variables` 만 보므로, 최소 Step 하나를 넣은 껍데기로 만족시킨다 —
    **이 정의는 디스크에 쓰이지 않고 실행 대상도 아니다.**
    """
    return Test(
        id=DRAFT_TEST_ID,
        name="(작성 중)",
        authoring_mode=work.authoring_mode,
        start_url=work.start_url,
        variables=[],
        steps=[
            NavigateStep(id="step-01", label="시작", tab=0, url=work.start_url),
        ],
    )


async def _run_agent(
    session_id: str, instruction: str | None = None, answer: str | None = None
) -> None:
    """에이전트를 돌리고 결과를 이벤트로 바꾼다 (FR-059·FR-063·FR-067·FR-069).

    **취소는 결과로 기록하지 않는다** — 사용자가 일시정지·중지한 것이며 실패가 아니다.

    들어오는 길이 셋이고 **끝나는 길은 하나다** (2026-09-10). 새 지시(`instruction`)·
    사람이 준 답(`answer`)·사람 인수 후 재개(둘 다 없음) 가운데 무엇으로 시작했든
    막힘·실패·완료 처리는 아래 한 곳을 지난다 — 갈라 두면 한쪽에서 `ai_blocked` 를
    빠뜨리고, 그 세션은 선택지 없이 멈춘 것처럼 보인다.
    """
    from itb.authoring.agent import AuthoringAgent  # noqa: PLC0415

    work = _WORK.get(session_id)
    if work is None or not isinstance(work.agent, AuthoringAgent):
        return
    agent: AuthoringAgent = work.agent

    try:
        if answer is not None:
            outcome = await agent.resume_with_answer(answer)
        elif instruction is None:
            takeover = work.takeover
            note = takeover.summary() if takeover is not None else "사람이 이어받았습니다."
            outcome = await agent.resume_after_takeover(note)
        else:
            outcome = await agent.run(instruction)
    except asyncio.CancelledError:
        raise

    await _settle_agent_outcome(work, outcome)


async def _settle_agent_outcome(work: SessionWork, outcome: object) -> None:
    """에이전트 루프의 결말을 처리한다 — **모든 입구가 여기로 모인다.**

    입구는 넷이다: 새 지시(US4)·사람이 준 답(US5)·인수 후 재개(US5)·대화 한 차례
    (016 US1). 결말 처리를 갈라 두면 한쪽에서 `ai_blocked` 를 빠뜨리고, 그 세션은
    선택지 없이 멈춘 것처럼 보인다.

    **끝나면 항상 `PAUSED` 로 돌아온다** (`_hold_for_review`). 016 이 이 성질에 기대고
    있다 — 대화 턴이 끝나면 사용자가 확정·버리기·손 편집을 할 수 있어야 하고, 그것이
    전부 `paused` 국면의 조작이다 (research R4).
    """
    from itb.authoring.agent import (  # noqa: PLC0415
        AgentOutcome,
        AgentStatus,
        AuthoringAgent,
    )
    from itb.authoring.blocked import enter_blocked  # noqa: PLC0415

    if not isinstance(outcome, AgentOutcome):  # pragma: no cover - 호출자가 지킨다
        return

    # 016 — **AI 의 답은 결말 한 곳에서 기록한다** (2026-09-11 사용자 보고).
    #
    # 대화(`_run_chat_turn`)만 기록하던 때에는 답변·인수 후 재개로 들어온 턴이 이력에
    # 남지 않았다. 실측에서 사용자가 「답하고 계속」으로 보낸 답과 AI 가 그 뒤에 한
    # 두 번째 진단이 화면 어디에서도 보이지 않았다 — 새로 고치면 첫 턴만 남았다.
    #
    # `last_reply` 는 매 턴 시작에서 비워지므로(`AuthoringAgent._drive`) 지난 턴의 답이
    # 다시 실리지 않는다.
    agent = work.agent
    if isinstance(agent, AuthoringAgent) and agent.last_reply:
        _record_turn(work, "assistant", agent.last_reply)

    work.last_blocked = outcome
    if outcome.status is AgentStatus.BLOCKED:
        await enter_blocked(work.session, outcome)
        return
    if outcome.status is AgentStatus.ERROR:
        # 세션을 닫지 않는다. 그때까지의 Step 은 보존된다 (FR-067).
        await work.session.emit(
            "ai_error",
            **error_payload(ErrorCode.AI_FAILED, outcome.reason or "AI 수행이 실패했습니다."),
        )
        if _refind_open(work):
            # 029 FR-027 — AI 오류(호출 상한·모델 오류)로 끝난 다시 찾기는 거절과 같은 길로
            # 닫는다. 정의는 시작 전과 같다.
            _end_refind(work)
            await work.session.emit("refind_changed", refind=None)
        await _hold_for_review(work)
        return

    # 020 FR-013 — 어긋난 검증이 있으면 건수를 함께 싣는다. **0건이면 싣지 않는다** —
    # 없는 것을 0으로 알리면 화면이 「결함 후보 0건」을 표시할지 다시 판단해야 한다.
    mismatches = work.compiler.mismatch_count if work.compiler is not None else 0
    extra = {"mismatch_count": mismatches} if mismatches else {}
    # 025 FR-028 — **완료 보고가 남은 일을 덮으면 안 된다.**
    #
    # 모델은 「끝냈다」고 말할 수 있고 실제로 구획 하나를 건너뛰었을 수 있다. 제품이
    # 센 값이 모델의 말을 이긴다 (022 FR-003 과 같은 판단) — 남은 항목이 있으면 그
    # 사실을 함께 싣는다. **빈 배열은 싣지 않는다**: 없는 것을 0 으로 알리면 화면이
    # 「남은 일 0건」을 표시할지 다시 판단해야 한다 (바로 위 `mismatch_count` 와 같다).
    remaining = _remaining_items(work)
    if remaining:
        extra["remaining_items"] = remaining
    await work.session.emit("ai_finished", step_count=outcome.step_count, **extra)
    await _hold_for_review(work)


def _append_plan_item(work: SessionWork, text: str) -> None:
    """대화로 온 지시를 계획에 항목으로 더한다 (025 FR-029).

    **실패해도 대화를 막지 않는다.** 상한에 걸리거나 계획이 없는 것은 말을 거는 일을
    멈출 이유가 아니다 — 계획은 맥락이지 전제가 아니라는 것이 이 기능 전체의 규칙이다
    (016 `_with_summary` 가 요약에 대해 정한 것과 같다).
    """
    plan = work.work_plan
    if plan is None:
        return
    from itb.authoring.plan import PlanError  # noqa: PLC0415

    with contextlib.suppress(PlanError):
        plan.append(text)


async def _emit_plan_progress(work: SessionWork, item: object) -> None:
    """항목 상태가 바뀌었음을 알린다 (025 FR-025 · contracts/api-contract.md §5).

    **주체별로 이벤트를 나누지 않는다.** AI 가 표시한 것과 사람이 되돌린 것이 같은
    통로로 온다 — 016 FR-039 가 편집 이벤트에서 정한 것과 같은 판단이다. 통로가 둘이면
    화면에 한쪽만 그리는 자리가 생기고, 그 자리는 한동안 아무도 모른다.
    """
    plan = work.work_plan
    await work.session.emit(
        "plan_progress",
        item_id=getattr(item, "id", ""),
        status=getattr(getattr(item, "status", None), "value", ""),
        remaining=len(plan.remaining) if plan is not None else 0,
    )


def _remaining_items(work: SessionWork) -> list[dict[str, object]]:
    """아직 하지 않은 할 일 (025 FR-028).

    **계획이 없으면 빈 목록이다.** 그때는 남은 일을 말할 근거가 없고, 016 이전과 같이
    완료 보고만 나간다 (FR-012).

    순번과 내용만 싣는다 — 화면이 「무엇이 남았는지」를 보여 주는 데 필요한 전부이고,
    id 를 실으면 화면이 그것으로 무언가 하려 든다.
    """
    plan = work.work_plan
    if plan is None:
        return []
    return [{"order": i.order, "text": i.text} for i in plan.remaining]


async def _hold_for_review(work: SessionWork) -> None:
    """AI 가 멈춘 뒤 세션을 **편집 가능한 상태로 유지한다**.

    `COMPLETED` 로 보내지 않는 이유는 그 상태가 아무 명령도 받지 않기 때문이다. AI 작성은
    끝나는 순간이 곧 사용자가 확인하고 손보는 시작점이다 — 검증 Step 을 더하거나(FR-037),
    자연어로 Step 을 추가하거나(FR-078), 이름을 붙여 저장한다(FR-028). 종료 상태로 보내면
    그 모든 것을 하려고 세션을 다시 만들어야 하고, 그때는 AI 가 만든 화면 상태가 없다.

    재실행(`REPLAYING`)이 끝났을 때와 다른 판단이다. 그쪽은 결과를 보는 것으로 끝난다.
    """
    with contextlib.suppress(InvalidTransitionError):
        await work.session.apply(Command.PAUSE)


def _start_agent(work: SessionWork, instruction: str | None) -> None:
    """에이전트 태스크를 띄우고 즉시 반환한다.

    HTTP 요청 수명과 분리하는 이유는 재실행과 같다 (research R1) — 작성은 몇 분이 걸릴 수
    있고, 그 사이 사용자는 일시정지·중지를 눌러야 한다 (FR-065).
    """
    work.agent_task = asyncio.create_task(
        _run_agent(work.session.session_id, instruction)
    )


async def _cancel_agent(work: SessionWork) -> None:
    """돌고 있는 에이전트를 세운다. 브라우저는 그대로 둔다 (FR-065)."""
    task = work.agent_task
    if task is None or task.done():
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task
    work.agent_task = None


DRAFT_TEST_ID = "TC-000"
"""저장 전 초안 세션이 쓰는 임시 테스트 ID.

`allocate_test_id` 는 1 부터 부여하므로 이 ID 는 실제 테스트와 충돌하지 않는다.
초안은 결과 파일을 쓰지 않으므로 이 ID 로 디스크에 남는 것도 없다.
"""


def _draft_test(work: SessionWork) -> Test:
    """세션의 작업 중 Step 목록을 실행 가능한 정의로 감싼다.

    저장하지 않은 세션에서도 "이어서 실행"(FR-038)·"이 Step부터 실행"(FR-039)이 동작해야
    한다. 실행 엔진은 `Test` 를 요구하므로 초안을 그 형태로 만든다 — **디스크에 쓰지
    않는다.** 저장은 이름을 요구하는 별개의 명령이다 (FR-028).
    """
    return Test(
        id=work.saved_test_id or DRAFT_TEST_ID,
        name="(저장 전 초안)",
        authoring_mode=work.authoring_mode,
        start_url=work.start_url,
        variables=_variables_for(work),  # type: ignore[arg-type]
        steps=work.steps,
        ai_instruction=work.ai_instruction,
    )


def _ensure_engine(work: SessionWork, state: AppState) -> ReplayEngine | None:
    """실행 엔진을 확보한다. Step 이 없으면 만들지 않는다.

    녹화로 시작한 세션에는 엔진이 없다 — 녹화는 사용자가 실제 창에서 하는 것이고 제품이
    Step 을 돌리는 것이 아니기 때문이다. 그 세션에서 "계속하기" 를 누르면 그때 엔진이
    필요해진다.
    """
    if work.engine is not None:
        return work.engine
    if not work.steps:
        return None
    return _build_engine(work, state, _draft_test(work), draft=work.saved_test_id is None)


async def _start_runner(
    work: SessionWork,
    start_index: int,
    reset: bool = True,
    pause_before_index: int | None = None,
) -> None:
    """러너 태스크를 (다시) 띄운다.

    이미 돌고 있으면 **먼저 취소를 끝낸 뒤** 새로 시작한다. 취소를 기다리지 않으면 앞선
    실행이 그 사이에 완료 상태를 올리고 결과를 써 버린다 — 사용자가 "실패한 Step부터
    실행"을 눌렀는데 이전 실행의 결과가 최신으로 남는 상황이다.

    돌고 있는 태스크의 인덱스만 바꾸는 방법도 쓰지 않는다. 지금 실행 중인 Step 이 끝난
    뒤에야 위치가 반영되어, 사용자가 고른 Step 앞의 Step 이 한 번 더 돈다.
    """
    engine = work.engine
    if engine is None:  # pragma: no cover - 호출자가 replay 모드에서만 부른다
        return

    if work.runner is not None:
        await work.runner.cancel()

    if reset:
        # "실패한 Step부터 실행" 은 **새 실행**이다. 앞선 실행의 기록을 남기면 통과한
        # 실행이 실패로 보인다 (FR-055).
        engine.reset(start_index)
    else:
        # 일시정지 후 이어서 실행이다. 이미 실행된 Step 의 결과를 보존한다 (원칙 III).
        engine.rebase(work.steps)
    work.current_step_index = start_index

    async def run_one(session: BrowserSession, index: int) -> bool:
        """Step 하나. **실행 위치를 여기서 쓰지 않는다** — 러너가 소유한다.

        여기서 `current_step_index` 를 절대값으로 쓰면, 일시정지 중 편집이 옮긴 위치를
        되돌려 같은 Step 이 두 번 실행된다 (T093 이 잡은 결함).
        """
        if index >= len(engine.test.steps):  # 편집으로 목록이 줄었다
            return True
        step = engine.test.steps[index]
        if work.mirror is not None:
            # 실행 중에는 현재 Step 대상 탭을 따라간다 (FR-030f).
            await work.mirror.follow(step.tab)
        return await engine.run_step(session, index)

    async def finished(passed: bool, session_lost: bool = False) -> RunResult:
        """실행이 끝났다. 016 이 여기에 한 가지를 더한다.

        **도착점에 닿지 못하면 재녹화를 시작하지 않는다** (FR-020 · 수렴 T071).

        트랜잭션은 러너를 띄우기 **전에** 만들어진다 — 도착점 순번을 그 시점에만 알 수
        있기 때문이다(그 뒤에는 목록이 바뀐다). 그래서 앞 구간이 깨지면 「교체가 시작된
        채 화면은 실패」인 상태가 남았다. 사용자는 재녹화 띠를 보면서 확정도 버리기도
        할 수 없다 — 둘 다 `paused` 를 요구하는데 세션은 `failed` 다.

        **실패한 실행이 도착점을 만들던 것이었다면 트랜잭션을 닫는다.** 판정 근거는
        「아직 아무것도 만들지 않았다」이다 — 만든 것이 있으면 그것은 도착점 구간이
        아니라 사용자가 대화로 만든 것이고, 그때의 실패는 다른 사정이다.
        """
        result = await engine.finalize(passed, session_lost=session_lost)
        tx = work.rerecord
        if not passed and tx is not None and not tx.settled and not tx.created(work.steps):
            tx.close()
            await work.session.emit("rerecord_changed", rerecord=None)
        # 026 — 같은 판단이다. 도착점을 만들던 실행이 깨졌으면 수정을 시작할 수 없다
        # (FR-007). 만든 것이 있으면 그것은 도착점 구간이 아니라 대화가 만든 것이다.
        edit_tx = work.step_edit
        if (
            not passed
            and edit_tx is not None
            and not edit_tx.settled
            and not edit_tx.created(work.steps)
        ):
            edit_tx.close()
            await work.session.emit("step_edit_changed", step_edit=None)
            await work.session.emit(
                "rerecord_realign_failed",
                failed_step_id=_first_failed_step_id(work),
                reason=(
                    "앞 구간을 실행하지 못해 재녹화를 시작하지 못했습니다. "
                    "그 Step 을 먼저 고친 뒤 다시 시도하세요."
                ),
                # 되돌릴 것이 없다 — 아직 아무것도 만들지 않았다.
                definition_reverted=False,
            )
        return result

    runner = RunnerTask(
        session=work.session,
        step_runner=run_one,
        total_steps=len(engine.test.steps),
        start_index=start_index,
        on_finished=finished,
        pause_before_index=pause_before_index,
    )
    work.runner = runner
    # 태스크만 띄우고 즉시 반환한다. 실제 Step 실행은 요청 수명과 분리된다 (research R1).
    runner.start()


def _first_failed_step_id(work: SessionWork) -> str | None:
    """실패한 첫 Step 의 id. 없으면 `None`.

    엔진이 들고 있는 Step 결과에서 찾는다 — 러너는 어느 Step 에서 멈췄는지 알지만
    「왜」는 결과에 있다. 사용자에게 필요한 것은 **어느 것을 고쳐야 하는가**다 (FR-020).
    """
    engine = work.engine
    if engine is None:
        return None
    for progress in _progress_of(work):
        if progress.outcome is StepOutcome.FAIL:
            return progress.step_id
    return None


def _loss_handler(state: AppState, session_id: str):  # noqa: ANN201 - LossHandler 를 만든다
    """세션 유실 뒷정리. FR-041a~c.

    실행 중이던 태스크를 세우고 **그때까지의 Step별 결과를 보존**한다. 결과를 버리면
    사용자는 어디까지 갔는지 알 수 없고, 유실이 곧 진단 정보 상실이 된다.
    """

    async def handle(reason: str) -> None:
        w = _WORK.get(session_id)
        if w is None:
            return
        if w.runner is not None:
            with contextlib.suppress(Exception):
                await w.runner.cancel()
        if w.engine is not None:
            with contextlib.suppress(Exception):
                await w.engine.finalize(False, session_lost=True)
        # 016 FR-044 — 확정되지 않은 교체가 있었다면 **그 사실과 운명을 알린다.**
        #
        # **보존한다.** 기존 유실 처리가 「그때까지의 결과를 보존」하는 것과 같은 판단이며
        # (`_loss_handler` 의 머리말), 사용자가 버리기를 고르지 않았는데 제품이 버리지
        # 않는다. 다만 목록은 「옛 구간 + 새 Step」이 함께 있는 **중간 상태**이므로,
        # 그것을 말하지 않으면 사용자는 저장하고 나서야 안다.
        #
        # 트랜잭션은 닫는다 — 브라우저가 없으므로 확정도 버리기도 할 수 없다. 열어 두면
        # 화면이 재녹화 띠를 계속 그리고 누를 수 없는 버튼을 보여 준다.
        tx = w.rerecord
        if tx is not None and not tx.settled:
            await w.session.emit(
                "rerecord_realign_failed",
                failed_step_id=None,
                reason=(
                    f"세션이 유실되어 재녹화를 끝낼 수 없습니다 ({reason}). "
                    f"새로 만든 Step {len(tx.created(w.steps))}개와 옛 구간 "
                    f"{len(tx.range)}개가 목록에 함께 남아 있습니다."
                ),
                definition_reverted=False,
            )
            tx.close()
            await w.session.emit("rerecord_changed", rerecord=None)

        # 026 FR-039 — **확정되지 않은 수정의 운명을 말한다.** 되돌릴 수 없는 이유는
        # 되맞춤이 브라우저를 요구하는데 그것이 사라졌기 때문이다. 조용히 두면 사용자는
        # 고쳐진 목록을 원본으로 착각한 채 저장한다.
        edit_tx = w.step_edit
        if edit_tx is not None and not edit_tx.settled:
            await w.session.emit(
                "step_edit_realign_failed",
                failed_step_id=edit_tx.target_id,
                reason=(
                    f"세션이 유실되어 Step 수정을 끝낼 수 없습니다 ({reason}). "
                    f"{edit_tx.target_id} 의 고쳐진 내용과 새로 만든 Step "
                    f"{len(edit_tx.created(w.steps))}개가 목록에 남아 있습니다."
                ),
                definition_reverted=False,
            )
            edit_tx.close()
            await w.session.emit("step_edit_changed", step_edit=None)

        # 010 FR-347 — 세션이 유실됐다. 남은 마지막 프레임을 클릭해도 보낼 대상이 없다.
        await _close_control_channel(state, session_id, reason)
        await _cleanup_session_extras(state, w, session_id, reason)
        if w.mirror is not None:
            with contextlib.suppress(Exception):
                await w.mirror.stop(reason)

    return handle


async def _accept_step(session_id: str, step: Step, index: int) -> None:
    """리코더가 만든 Step 을 목록에 넣고 이벤트를 발행한다.

    **평문은 여기 도달하지 않는다** — 리코더가 치환을 끝낸 Step 만 넘긴다 (T157).
    """
    w = _WORK.get(session_id)
    if w is None:
        return

    if index == -2:  # 같은 요소 반복 입력 — 기존 Step 갱신 (FR-025)
        for i, existing in enumerate(w.steps):
            if existing.id == step.id:
                w.steps[i] = step
                await w.session.emit("step_updated", step=step.model_dump(mode="json"))
                return
        index = -1

    if index < 0 or index >= len(w.steps):
        w.steps.append(step)
        at = len(w.steps) - 1
    else:
        w.steps.insert(index, step)
        at = index

    if w.rerecord is not None and not w.rerecord.settled:
        # 016 — 만든 개수가 바뀌면 확정 가능 여부가 바뀐다 (불변식 10).
        await w.session.emit("rerecord_changed", rerecord=_rerecord_payload(w))
    if w.step_edit is not None and not w.step_edit.settled:
        # 026 — 만든 개수는 **버리기의 대상**이 바뀐 것이다. 확정 가능 여부는 여기서
        # 바뀌지 않는다 (만든 것이 없어도 확정된다 — research R5).
        await w.session.emit("step_edit_changed", step_edit=_step_edit_payload(w))

    # **리코더가 만든 Step 은 이미 수행된 동작이다.** 그래서 실행 위치를 그 뒤로 옮긴다 —
    # 옮기지 않으면 "계속하기" 가 사용자가 방금 손으로 한 동작을 다시 실행한다. 로그인이
    # 재실행되지 않아야 한다는 SC-007 이 정확히 이 지점에 걸려 있다.
    #
    # REST 로 삽입한 Step 은 반대다. 그것은 아직 수행되지 않은 **정의**이므로 실행 위치가
    # 그것을 가리켜야 한다 (`step_edits.insert_step`).
    w.current_step_index = max(w.current_step_index, at + 1)

    await w.session.emit(
        "step_added", step=step.model_dump(mode="json"), at_index=at
    )


# ─── 조회 ───────────────────────────────────────────────────────────────────


class SessionListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sessions: list[SessionView]


@router.get("")
async def list_sessions() -> SessionListResponse:
    """살아 있는 세션 전부 (UX U-05).

    새로고침 한 번에 화면은 목록으로 떨어지는데 서버에는 ``recording`` · Step 5개 ·
    ``has_unsaved_changes`` 세션이 그대로 살아 있고 실제 브라우저 창도 떠 있었다. 화면
    어디에도 그 세션으로 돌아가는 길이 없었고, 세션 id 를 알아낼 방법도 없었다 — 그 상태로
    새 녹화를 시작하면 두 번째 창이 열리고 앞의 5개는 영원히 못 찾는다.

    화면이 이 목록으로 진행 중 세션을 알리고 되찾게 한다.
    """
    return SessionListResponse(sessions=[view_of(w) for w in _WORK.values()])


@router.get("/{session_id}")
async def get_session(session_id: str) -> SessionView:
    return view_of(work_of(session_id))


# ─── 실행 속도 (004 US1) ────────────────────────────────────────────────────


@router.post("/{session_id}/pacing")
async def set_pacing(session_id: str, body: PacingRequest) -> SessionView:
    """실행 속도를 바꾼다 (004 FR-103).

    **상태를 보지 않는다.** 실행 중이든 끝났든 유실됐든 받는다.

    실행 중에 받는 이유는 처음부터 그랬다 — 진행 중인 Step 을 끊지 않으며, 러너가 다음
    Step 경계에서 이 값을 다시 읽는다. 브라우저에는 아무 명령도 보내지 않는다
    (원칙 III 계열).

    취향 파일에도 남긴다 — FR-109 의 "다음 실행에서 마지막 선택이 기본값" 은 실행 중
    변경까지 반영되어야 성립한다. **다만 그 쓰기 실패로 이 호출이 실패하지는 않는다.**
    속도는 이미 바뀌었고, 취향을 못 남긴 것 때문에 실행을 방해할 이유가 없다. 대신
    조용히 넘기지 않고 ``preference_saved: false`` 로 알린다.

    ## 2026-09-09 — 거절 둘을 없앴다 (사용자 결정)

    이전에는 종료 상태(``TERMINAL_STATES``)와 유실(``LOST``)을 거절했다. 사용자가 그
    거절을 문제로 지목했다: 「속도 선택은 실행중이든 아니든 바꿀수있어야함」.

    **거절에 실질적 근거가 없었다.** 이 연산이 하는 일은 두 가지뿐이다 — 세션의 값을
    바꾸고, 취향 파일에 남긴다. 끝난 세션에는 그 값을 읽을 러너가 없으므로 첫 번째는
    아무 효과가 없고, 두 번째는 **바로 그 상태에서 가장 쓸모 있다**: 실행이 끝난 화면에는
    「처음부터 실행」이 있고 (국면 `finished`), 여기서 고른 값이 그 실행의 속도가 된다
    (FR-109). 거절은 사용자가 다음 실행을 준비하는 것을 막고 있었다.

    화면 쪽도 같은 사정이었다 — 권한표가 이 거절을 비활성으로 옮겨 그리느라, 실행 종료
    화면의 속도 컨트롤이 「실행이 이미 끝났습니다」를 달고 눌리지 않는 채 서 있었다.

    유실도 함께 받는다. 세션은 사라졌지만 취향은 사용자의 것이고, 유실 화면에서 남은
    길이 「저장하고 처음부터 다시 실행」이므로 그 실행의 속도를 여기서 정하게 된다.
    """
    w = work_of(session_id)
    w.session.pacing = body.pacing

    saved = True
    try:
        preferences.save(body.pacing)
    except preferences.PreferencesWriteError:
        saved = False

    await w.session.emit(
        "pacing_changed",
        pacing=body.pacing.value,
        # 대응표를 화면이 따로 들고 있으면 서버와 갈린다. 계산한 값을 함께 보낸다
        # (contracts/websocket.md §1).
        delay_ms=delay_ms(body.pacing),
        auto_pause=auto_pause(body.pacing),
        preference_saved=saved,
    )
    return view_of(w)


# ─── 일시정지 / 이어서 실행 (원칙 III) ─────────────────────────────────────


def _apply(w: SessionWork, command: Command) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:  # pragma: no cover - 항상 루프 안에서 호출된다
        pass
    try:
        from itb.execution.state_machine import next_state

        next_state(w.session.state, command)
    except InvalidTransitionError as exc:
        raise conflict(
            ErrorCode.INVALID_TRANSITION,
            str(exc),
            state=w.session.state.value,
            allowed=[c.value for c in allowed_commands(w.session.state)],
        ) from exc


@router.post("/{session_id}/pause")
async def pause(session_id: str) -> SessionView:
    """FR-031 — 언제든 멈춘다.

    **브라우저에 아무 명령도 보내지 않는다.** 러너 태스크가 `asyncio.Event` 를 await 하게
    만드는 것이 전부이며, 그래서 인증 상태·화면 위치·입력 내용이 그대로 남는다 (FR-032).
    """
    w = work_of(session_id)
    _apply(w, Command.PAUSE)
    w.recorder.stop()
    # AI 수행 중이면 루프를 세운다. 브라우저는 그대로 둔다 (FR-065·FR-032).
    await _cancel_agent(w)
    await w.session.apply(Command.PAUSE)
    if w.runner is not None and w.runner.running:
        settled = await w.runner.wait_for_boundary(PAUSE_SETTLE_TIMEOUT_S)
        if not settled:
            # 멈춘 것처럼 보여 주고 실제로는 아직 도는 상태를 만들지 않는다 (FR-087).
            # 005 FR-146 — **전이 안내로 표시한다.** 실행이 끝나면 러너가 걷는다.
            #
            # 재점검 U-04-a: 실행이 끝난 뒤에도 이 문장이 남아, 같은 화면의 배지가
            # 「실행 종료」라고 말하는 옆에서 「아직 실행 중」이라고 말했다.
            w.session.add_edit_warning(
                f"Step 하나가 {PAUSE_SETTLE_TIMEOUT_S:.0f}초 안에 끝나지 않아 아직 "
                "실행 중입니다. 그 Step 이 끝나면 멈춥니다 — 지금 편집한 내용은 끝난 "
                "뒤의 목록에 적용됩니다.",
                transient=True,
            )
            await w.session.publish_edit_warnings()
    return view_of(w)


@router.post("/{session_id}/resume")
async def resume(
    session_id: str, state: State, body: ResumeRequest | None = None
) -> SessionView:
    """FR-038·FR-040c — 브라우저를 재시작하지 않고 **현재 상태에서** 이어서 실행한다.

    이어서 실행할 대상은 **편집된 목록**이다. 디스크의 정의를 계속 보면 사용자가 고친
    테스트가 아니라 고치기 전 테스트가 이어서 돈다 (`ReplayEngine.rebase`).

    러너가 이미 돌고 있으면(일시정지로 await 중) 새로 띄우지 않는다. 새로 띄우면 지금
    실행 중이던 Step 이 한 번 더 돈다.
    """
    w = work_of(session_id)
    skip_failed = body.skip_failed if body is not None else False

    # 005 FR-136 — 실패한 Step 을 **조용히** 지나가지 않는다.
    #
    # 이전에는 재개가 실패 Step 을 건너뛰고 다음 Step 만 돌린 뒤 「완료」로 표시했다.
    # 저장된 결과는 실패인데 화면은 완료라고 말했고, 사용자는 실패를 못 본 채 통과했다고
    # 믿고 넘어갈 수 있었다 (U-05). 결과 화면의 신뢰가 여기서 무너졌다.
    #
    # 넘기고 싶으면 `skip_failed` 로 **명시**한다. 그 경로의 결말은 `partial_pass` 다.
    # 020 FR-038 — **멈춘 자리**를 본다. 「실패가 있는가」가 아니다.
    #
    # 검증 실패는 실행을 멈추지 않으므로(FR-033) 재개를 막을 이유가 없다 — 이미
    # 계속 돌았다. `has_failed_step()` 을 그대로 두면 검증 하나가 실패한 것만으로
    # 재개가 거절되고, 「Step 03 이 실패해 이어서 갈 수 없습니다」라며 멈춘 자리가
    # 아닌 곳을 지목한다.
    failed_index = w.engine.blocking_failure_index() if w.engine is not None else None
    if failed_index is not None:
        if not skip_failed:
            raise conflict(
                ErrorCode.CANNOT_RESUME_PAST_FAILURE,
                f"Step {(failed_index or 0) + 1:02d} 이 실패해 이어서 갈 수 없습니다.",
                next_action=(
                    "그 Step 을 고친 뒤 이어가거나, 그 Step 부터 다시 실행하세요."
                ),
                failed_step_index=failed_index,
            )
        # 실패를 **지우지 않고** 건너뜀으로 남긴다. 지우면 결과에서 그 Step 이 왜 안
        # 돌았는지 알 수 없다.
        w.engine.note_skipped_failures()
        # 020 FR-039 — **멈춘 자리 하나만** 건너뛴다. 모든 실패를 건너뜀으로 바꾸면
        # 아무도 건너뛰지 않은 회귀까지 증거가 사라진다 (baseline.md).
        w.engine.skip_blocking_failure()

    _apply(w, Command.RESUME)
    if w.inline is not None:
        w.inline.stop()

    # 사람 인수 후 "계속하기" 는 **AI 에게 돌려주는 것**이다 (FR-076·FR-077).
    # 별도 엔드포인트를 두지 않는다 — 사용자가 누르는 버튼이 하나이므로 계약도 하나다.
    if w.session.state is SessionState.TAKEOVER_RECORDING:
        from itb.recording.takeover import TakeoverRecording

        if isinstance(w.takeover, TakeoverRecording):
            w.takeover.stop()
        await w.session.apply(Command.RESUME)
        _start_agent(w, None)
        return view_of(w)

    engine = _ensure_engine(w, state)
    if engine is not None:
        # **편집된 목록을 실행 대상으로 삼는다.** 디스크의 정의를 계속 보면 사용자가 고친
        # 테스트가 아니라 고치기 전 테스트가 이어서 돈다.
        engine.rebase(w.steps)
    running = w.runner is not None and w.runner.running
    if running and w.runner is not None:
        w.runner.retarget(len(w.steps))
    await w.session.apply(Command.RESUME)
    if engine is not None and not running:
        await _start_runner(w, w.current_step_index, reset=False)
    return view_of(w)


@router.post("/{session_id}/run-from")
async def run_from(session_id: str, body: RunFromRequest, state: State) -> SessionView:
    """FR-039·FR-055 — 임의 Step 부터 실행. 브라우저 상태를 되돌리지 않는다 (FR-040c).

    이것이 FR-040d 가 말하는 "어긋난 화면을 정상화하는 수단" 중 하나다. 되돌리는 대신
    사용자가 고른 지점부터 다시 밟게 한다.
    """
    w = work_of(session_id)
    if body.step_index >= len(w.steps):
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            f"Step {body.step_index} 이 없습니다. 총 {len(w.steps)}개입니다.",
        )
    _apply(w, Command.RUN_FROM)
    if w.inline is not None:
        w.inline.stop()
    engine = _ensure_engine(w, state)
    if engine is not None:
        engine.rebase(w.steps)
    w.current_step_index = body.step_index
    await w.session.apply(Command.RUN_FROM)
    if engine is not None:
        await _start_runner(w, body.step_index)
    return view_of(w)


@router.post("/{session_id}/record-actions:start")
async def record_actions_start(session_id: str) -> SessionView:
    """FR-036 — 일시정지 중 직접 동작 추가. 실제 창을 앞으로 가져온다 (FR-023a).

    기록된 Step 은 **일시정지 위치에** 삽입된다. 목록 끝에 붙이면 사용자가 보고 있는
    화면과 정의의 순서가 어긋난다.
    """
    w = work_of(session_id)
    require_paused(w)
    _apply(w, Command.RECORD_ACTIONS_START)
    await w.session.apply(Command.RECORD_ACTIONS_START)
    if w.inline is not None:
        await w.inline.start(w.current_step_index, author=Author.HUMAN)
    elif is_manipulation_phase(w.session.state):  # pragma: no cover - 방어적 경로
        await w.session.bring_tab_to_front(w.session.active_tab_index)
    return view_of(w)


# 사람이 직접 조작을 기록 중인 상태. 이 둘이 아니면 "중지" 할 대상이 없다.
RECORDING_STATES = frozenset({SessionState.RECORDING, SessionState.TAKEOVER_RECORDING})


def _is_recording(work: SessionWork) -> bool:
    return work.session.state in RECORDING_STATES


@router.post("/{session_id}/record-actions:stop")
async def record_actions_stop(session_id: str) -> SessionView:
    """녹화를 멈춘다.

    **녹화 중이 아니면 거절한다** (003 AP-020). 그러지 않으면 시작하지 않은 것을 멈추는
    조작이 성공으로 보이고, 사용자는 무언가 기록됐다고 믿게 된다.
    """
    w = work_of(session_id)
    if not _is_recording(w):
        raise conflict(
            ErrorCode.INVALID_TRANSITION,
            "지금 녹화 중이 아닙니다.",
            next_action="먼저 녹화를 시작한 뒤 중지하세요.",
            allowed=[c.value for c in allowed_commands(w.session.state)],
        )
    if w.inline is not None:
        w.inline.stop()
    else:  # pragma: no cover - 방어적 경로
        w.recorder.stop()
    _apply(w, Command.PAUSE)
    await w.session.apply(Command.PAUSE)
    return view_of(w)


# ─── AI 실패 시 선택 (US5) ────────────────────────────────────────────────


class AiChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: Literal["takeover", "answer", "retry", "skip", "abort"]
    """FR-071~FR-074 + `answer`. 정의되지 않은 값은 Pydantic 이 `422` 로 거절한다 (FR-043a)."""

    answer: str | None = Field(default=None, max_length=8000)
    """`choice="answer"` 일 때 사람이 준 답 (2026-09-10 사용자 결정).

    **다른 선택지에서는 받지 않는다** — 아래 라우트가 거절한다. 실어 보내 놓고 무시하면
    사용자는 자기가 쓴 문장이 전달됐다고 믿는다.
    """


# ─── 대화 (016 US1 · api-contract §2-1·§2-4) ───────────────────────────────


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_INSTRUCTION_CHARS)
    """사용자가 AI 에게 하는 말 (FR-010).

    상한의 출처는 지시문과 **같다** — 두 입구가 다른 상한을 가지면 사용자는 어느
    쪽이 얼마까지인지 외워야 한다.
    """


class ChatTurnView(BaseModel):
    """대화 한 차례 (data-model §1-4)."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    text: str
    at: datetime


class ChatHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turns: list[ChatTurnView]


@router.post("/{session_id}/chat")
async def chat(session_id: str, body: ChatRequest, state: State) -> SessionView:
    """AI 에게 말을 건다 (016 FR-007·FR-009·FR-011 · api-contract §2-1).

    **`paused` 게이트다.** 막혔을 때 말을 거는 것은 기존 답변 경로
    (`AiChoice.ANSWER`)이고, 여기로 오지 않는다 — 답변 입구를 둘로 만들면 사용자는
    어느 쪽에 써야 하는지 모른다.

    **요청은 즉시 돌아온다.** 턴이 길 수 있고 그 사이 사용자가 중지할 수 있어야 한다
    (FR-011). 진행과 결과는 이벤트로 간다.

    에이전트를 **여기서 처음 만들 수 있다.** `mode=rerecord` 는 러너가 멈춘 뒤에
    에이전트를 만들기로 했고(원칙 II · api-contract §1 의 순서), 그 「뒤」가 여기다.
    녹화로 시작한 세션도 같은 길로 들어온다 — `ai_step` 이 이미 그렇게 한다.
    """
    from itb.authoring.agent import AuthoringAgent  # noqa: PLC0415

    w = work_of(session_id)
    _require_paused_for_chat(w)

    if not isinstance(w.agent, AuthoringAgent):
        _build_agent(w, state)
    if not isinstance(w.agent, AuthoringAgent):  # pragma: no cover - 조립은 위에서 끝난다
        raise bad_request(ErrorCode.DEFINITION_INVALID, "대화를 준비할 수 없습니다.")

    text = body.text.strip()
    if not text:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID, "무엇을 하고 싶은지 적어 주세요."
        )

    # 016 FR-023 — **새 Step 은 구간 시작 위치부터 들어간다.** 재녹화가 아니면
    # **일시정지 위치**다 (FR-023a · 2026-09-11 사용자 보고).
    #
    # 삽입마다 위치가 밀리는 것은 `StepCompiler` 가 이미 처리한다 (`insert_at` 을
    # 스스로 전진시킨다). 여기서는 시작점만 정한다.
    #
    # 구간의 첫 Step 을 **id 로 다시 찾는다.** 시작 시점의 순번(`arrival_index`)을
    # 그대로 쓰면 안 된다 — 앞선 턴이 만든 Step 이 이미 그 앞에 들어가 있을 수 있다.
    _aim_compiler(w)

    _record_turn(w, "user", text)
    # 025 FR-029 — **계획에 없던 일이 생기는 것은 정상이다.** 사용자는 작성 도중에 마음을
    # 바꾼다. 그것이 계획에 들어가지 않으면 진척이 거짓이 된다 — 남은 항목이 없는데 할
    # 일은 남아 있는 상태가 되고, 완료 보고가 그것을 덮는다.
    _append_plan_item(w, text)
    await w.session.apply(Command.BEGIN_AI)
    w.agent_task = asyncio.create_task(_run_chat_turn(session_id, text))
    return view_of(w)


def _aim_compiler(w: SessionWork) -> None:
    """대화가 만든 Step 이 들어갈 자리를 정한다 (FR-023 · FR-023a).

    - 재녹화 중이면 **교체 구간 앞** (FR-023).
    - 아니면 **일시정지 위치** (FR-023a · 2026-09-11 사용자 보고).

    ## 왜 「끝에 붙이기」가 아닌가 (2026-09-11)

    이전 판은 「재녹화가 아니면 아무것도 하지 않는다 — 일반 AI 작성은 목록 끝에 붙는
    것이 맞다」였다. 그 문장이 맞는 경우는 AI 작성 세션(`mode=ai`)이 처음부터 끝까지
    만드는 때뿐이고, 그때는 일시정지 위치가 곧 목록 끝이므로 결과가 같다.

    갈리는 것은 **「브라우저 열어 이 Step 앞에서 멈추기」로 들어온 세션**이다. 사용자는
    Step nn 앞에 무엇을 끼우려고 그 자리에 멈춰 있는데, 대화가 만든 Step 은 목록 끝에
    붙었다 — 브라우저는 nn 앞의 화면을 보고 있고 정의는 끝에 쌓이니, 저장하면 실행
    순서가 화면과 어긋난다. 사용자 보고: 「넣고싶은 위치에 멈춰줘야 하고」. 같은 자리의
    「자연어로 Step 추가」(`ai_step`)는 이미 일시정지 위치에 끼운다 (FR-079) — 대화가
    그것과 다르게 굴 이유가 없다.

    실행 위치는 `_accept_step` 이 끼운 Step 뒤로 옮긴다 — AI 가 브라우저에서 이미 수행한
    동작이므로 「계속하기」가 그것을 다시 실행하면 안 된다 (SC-007 과 같은 판단).
    """
    from itb.authoring.compiler import StepCompiler  # noqa: PLC0415

    tx = w.rerecord
    compiler = w.compiler
    if not isinstance(compiler, StepCompiler):
        return
    if tx is None or tx.settled:
        compiler.insert_at = w.current_step_index
        return
    for index, step in enumerate(w.steps):
        if step.id == tx.range.first:
            compiler.insert_at = index
            return
    # 구간의 첫 Step 이 사라졌다 — 사람이 손으로 지운 경우다. 끝에 붙인다.
    compiler.insert_at = None


@router.get("/{session_id}/chat")
async def chat_history(session_id: str) -> ChatHistoryResponse:
    """대화 이력 (016 FR-009 · api-contract §2-4).

    화면 새로 고침·재접속 후 이력을 되찾기 위한 것이다.

    **디스크에 쓰지 않는다** (FR-014). 세션이 끝나면 사라지며, 그것이 FR-013(민감값이
    이력에 남지 않는다)의 실질적 방어다 — 사용자가 채팅에 비밀번호를 적는 것을 제품이
    막을 수는 없지만, 남기지 않을 수는 있다 (research R8).
    """
    w = work_of(session_id)
    return ChatHistoryResponse(turns=list(w.chat_turns))


def _require_paused_for_chat(w: SessionWork) -> None:
    """대화는 `paused` 에서만 받는다.

    `require_paused` 를 그대로 쓰지 않는 이유는 `REVIEW` 다 — 그쪽도 편집 가능하지만
    **브라우저가 없다.** 화면을 보지 못하는 AI 와 대화하는 것은 이 기능이 약속한 것이
    아니다 (research R6: 가치의 대부분이 화면에서 나온다).
    """
    if w.session.state is not SessionState.PAUSED:
        raise conflict(
            ErrorCode.NOT_PAUSED,
            f"현재 상태가 '{state_label(w.session.state)}' 이므로 대화할 수 없습니다.",
            next_action=(
                "AI 가 막혀 있으면 답변 칸에 알려 주세요. 실행 중이면 일시정지하세요."
            ),
        )


def _record_turn(w: SessionWork, role: str, text: str) -> None:
    """대화 이력에 한 차례를 붙이고 이벤트로 알린다 (FR-009 · api-contract §4-1)."""
    turn = ChatTurnView(role=role, text=text, at=datetime.now(UTC))  # type: ignore[arg-type]
    w.chat_turns.append(turn)
    # 이벤트 발행은 비동기이지만 이 함수는 동기다 — 호출자가 이미 이벤트 루프 안에
    # 있으므로 태스크로 띄운다. 순서는 `chat_turns` 가 이미 보장한다.
    _ = asyncio.create_task(  # noqa: RUF006 - 발행 실패가 대화를 막지 않는다
        w.session.emit("chat_turn", role=role, text=text, at=turn.at.isoformat())
    )


async def _run_chat_turn(session_id: str, text: str) -> None:
    """대화 한 차례를 돌린다 (016).

    **`_run_agent` 와 갈라 둔 것은 입구뿐이고 결말은 같다.** 막힘·실패·완료 처리를
    `_settle_agent_outcome` 하나가 지난다 — 갈라 두면 한쪽에서 `ai_blocked` 를
    빠뜨리고, 그 세션은 선택지 없이 멈춘 것처럼 보인다 (`_run_agent` 의 머리말과 같은
    이유다).
    """
    from itb.authoring.agent import AuthoringAgent  # noqa: PLC0415

    work = _WORK.get(session_id)
    if work is None or not isinstance(work.agent, AuthoringAgent):
        return
    agent: AuthoringAgent = work.agent

    outcome = await agent.chat(text)
    # **답의 기록은 `_settle_agent_outcome` 이 한다.** 여기서도 하면 대화 턴만 두 번
    # 실린다 — 결말이 하나이듯 기록도 한 곳이다.
    await _settle_agent_outcome(work, outcome)


# ─── 구간 교체의 두 결말 (016 US2 · api-contract §2-2·§2-3) ───────────────


@router.post("/{session_id}/rerecord/commit")
async def rerecord_commit(session_id: str) -> SessionView:
    """확정 — 옛 구간을 **한 번에** 지운다 (FR-025·FR-026·FR-030).

    전부-또는-전무다 (`delete_steps`, 011 FR-388). 검증에서 걸리면 아무것도 만들지
    않으므로 부분 적용이 남지 않는다.

    **트랜잭션은 결과를 반영한 뒤에 닫는다.** 먼저 닫으면 삭제가 실패했을 때 되돌릴
    수도 다시 시도할 수도 없는 상태가 남는다.
    """
    w = work_of(session_id)
    tx = _require_open_rerecord(w)
    require_paused(w)

    try:
        result = tx.commit(w.steps, w.current_step_index)
    except NothingCreatedError as exc:
        raise conflict(
            ErrorCode.DEFINITION_INVALID,
            str(exc),
            next_action="지시를 보내 Step 을 먼저 만드세요.",
        ) from exc

    _apply_rerecord_edit(w, result)
    tx.close()
    await w.session.emit("rerecord_changed", rerecord=None)
    return view_of(w)


@router.post("/{session_id}/rerecord/discard")
async def rerecord_discard(session_id: str) -> SessionView:
    """버리기 — 이번에 만든 것을 지우고 **도착점으로 되맞춘다** (FR-027·FR-031).

    ## 두 걸음이다

    1. 정의를 되돌린다 — `created_step_ids` 를 한 번에 지우면 시작 전과 같아진다
       (불변식 9). 스냅샷이 필요 없는 이유는 FR-037 이 AI 의 편집 권한을 그 목록으로
       한정했기 때문이다 (research R7).
    2. **화면을 되맞춘다** — 정의만 되돌리고 화면을 두면 「편집은 화면에 반영된다」가
       깨진다 (원칙 III 불변식 3). 브라우저에는 AI 가 한 조작이 이미 적용돼 있다.

    ## 세션을 끝내지 않는다 (FR-031a)

    끝내는 조작은 기존 「중지」다. 둘이 같은 일을 하면 사용자는 누를 때마다 차이를
    확인하느라 멈춘다. 그리고 이 기능의 값은 **시행착오 루프**에 있다 — 버릴 때마다
    세션이 사라지면 그 루프가 성립하지 않는다.
    """
    w = work_of(session_id)
    tx = _require_open_rerecord(w)
    require_paused(w)

    result = tx.discard(w.steps, w.current_step_index)
    _apply_rerecord_edit(w, result)
    tx.close()
    await w.session.emit("rerecord_changed", rerecord=None)

    # **되맞출 화면이 없으면 되맞추지 않는다** (2026-09-11 사용자 보고).
    #
    # `REVIEW` 는 브라우저가 이미 닫힌 국면이다 (중지·「AI 작성 끝내기」가 여기로 온다).
    # 그 상태에서 되맞춤을 시도하면 `RUN_FROM` 전이가 없어 예외가 나고, 사용자는 「화면을
    # 원래 위치로 되돌리지 못했습니다」를 읽는다 — 되돌릴 화면이 애초에 없는데도 그렇다.
    #
    # 정의는 이미 되돌아갔고 그것이 이 국면에서 버리기가 약속하는 전부다.
    if w.session.state is SessionState.PAUSED:
        # **되맞춤은 정의를 되돌린 뒤에 한다.** 순서가 뒤집히면 실행 도중 목록이 바뀌어
        # 러너가 없는 Step 을 가리킨다.
        await _realign_to_arrival(w, tx.arrival_index)
    return view_of(w)


# ─── 다시 찾기의 두 결말 (029 · contracts/api-contract §2·§3) ──────────────


class RefindAcceptView(BaseModel):
    """수락 응답 — 세션 뷰에 이력 저장 여부를 더한다 (api-contract §2)."""

    model_config = ConfigDict(extra="forbid")

    session: SessionView
    history_saved: bool


def _require_open_refind(w: SessionWork) -> RefindWork:
    r = w.refind
    if r is None or r.settled:
        raise conflict(ErrorCode.DEFINITION_INVALID, "다시 찾기 중이 아닙니다.")
    return r


def _require_refind_idle(w: SessionWork) -> None:
    """AI 턴이 도는 중에는 결말을 내지 않는다 — 제안이 그 사이 바뀔 수 있다."""
    from itb.execution.state_machine import is_editable  # noqa: PLC0415

    if not is_editable(w.session.state):
        raise conflict(
            ErrorCode.NOT_PAUSED,
            f"현재 상태가 '{state_label(w.session.state)}' 이므로 지금은 끝낼 수 없습니다. "
            "AI 가 멈춘 뒤 다시 누르세요.",
            state=w.session.state.value,
        )


@router.post("/{session_id}/refind/accept")
async def refind_accept(session_id: str, state: State) -> RefindAcceptView:
    """수락 — 대상만 바꿔 **정의에 저장**하고 이력 1건을 남긴다 (029 FR-020·FR-024).

    디스크의 정의에 **같은 함수**(`apply_proposal`)를 적용한다. 세션 목록을 통째로 쓰지 않는
    이유는 그 사이 다른 칸(이름·변수)을 이 세션이 들고 있지 않기 때문이다 — 바꾼 것만 쓴다.
    이력 쓰기가 실패해도 수락은 성공한다 (`history_saved: false`).
    """
    w = work_of(session_id)
    r = _require_open_refind(w)
    _require_refind_idle(w)
    proposal = r.proposal
    if proposal is None:
        raise conflict(ErrorCode.DEFINITION_INVALID, "수락할 제안이 없습니다.")
    repo = state.require_repository()
    test_id = w.saved_test_id
    if test_id is None:  # pragma: no cover - refind 는 저장된 테스트에서만 열린다
        raise conflict(ErrorCode.DEFINITION_INVALID, "저장된 테스트가 아닙니다.")
    try:
        on_disk = repo.read_test(test_id)
        saved = on_disk.model_copy(update={"steps": apply_proposal(on_disk.steps, proposal)})
        session_steps = apply_proposal(w.steps, proposal)
    except (ProjectError, RefindRefused) as exc:
        raise conflict(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    repo.write_test(saved)

    w.steps = session_steps
    result = r.tx.commit(w.steps, w.current_step_index)
    _apply_rerecord_edit(w, result)
    r.tx.close()
    w.saved_at = datetime.now(UTC)
    w.saved_snapshot = list(w.steps)

    history_saved = True
    try:
        append_history(repo.paths.run_dir(test_id), history_entry(proposal, r.origin))
    except OSError:
        history_saved = False

    await w.session.emit("refind_changed", refind=None)
    changed = next(st for st in w.steps if st.id == proposal.step_id)
    await w.session.emit("step_updated", step=changed.model_dump(mode="json"))
    return RefindAcceptView(session=view_of(w), history_saved=history_saved)


@router.post("/{session_id}/refind/reject")
async def refind_reject(session_id: str) -> SessionView:
    """거절 — 제안을 버리고 정의를 시작 전으로 둔다. 도착점 멈춤은 그대로다 (029 FR-021).

    제안이 없어도 된다(다시 찾기를 그만둠). 편집이 잠겨 있었으므로 세션 목록은 시작 때와 같고,
    트랜잭션의 원본 복원은 그것을 한 번 더 보증한다.
    """
    w = work_of(session_id)
    _require_open_refind(w)
    _require_refind_idle(w)
    _end_refind(w)
    await w.session.emit("refind_changed", refind=None)
    return view_of(w)


def _end_refind(w: SessionWork) -> None:
    """거절과 같은 결말 — 제안 폐기, 원본 복원, 닫기. 세션 종료·AI 오류도 이 길이다 (FR-027)."""
    r = w.refind
    if r is None or r.settled:
        return
    r.proposal = None
    r.screenshot = None
    result = r.tx.discard(w.steps, w.current_step_index)
    _apply_rerecord_edit(w, result)
    r.tx.close()


@router.get("/{session_id}/refind/screenshot")
async def refind_screenshot(session_id: str) -> Response:
    """지목 시점 화면 (029 api-contract §4). 없으면 404."""
    w = work_of(session_id)
    r = w.refind
    if r is None or r.screenshot is None:
        raise not_found(ErrorCode.DEFINITION_INVALID, "지목 시점 화면이 없습니다.")
    return Response(
        content=r.screenshot,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


# ─── Step 수정의 두 결말 (026 US2 · contracts/api-contract §2·§3) ──────────


@router.post("/{session_id}/step-edit/commit")
async def step_edit_commit(session_id: str) -> SessionView:
    """확정 — **아무 Step 도 지우지 않는다** (026 FR-021·FR-023 · research R5).

    016 의 확정과 정반대다. 수정은 일어나는 즉시 목록에 적용돼 있으므로, 확정이 하는
    일은 「이제 되돌릴 수 없다」를 선언하는 것뿐이다.

    **만든 것이 없어도 확정된다.** 016 은 빈 구간 교체가 조용한 삭제가 되므로 잠갔지만,
    이쪽은 교체하지 않으므로 그 위험이 없다 — 같은 규칙을 베끼면 「AI 에게 물어만 보고
    그만두기」가 막힌다.

    **브라우저를 요구하지 않는다** (FR-023). 정의만 고치는 편집이므로 검토 국면에서도
    할 수 있어야 한다 — 016 FR-026a 와 같은 판단이며, 요구하면 「AI 작성 끝내기」를 누른
    사용자에게 남는 길이 「나가기」뿐이 된다.
    """
    w = work_of(session_id)
    tx = _require_open_step_edit(w)

    result = tx.commit(w.steps, w.current_step_index)
    _apply_rerecord_edit(w, result)
    tx.close()
    await w.session.emit("step_edit_changed", step_edit=None)
    return view_of(w)


@router.post("/{session_id}/step-edit/discard")
async def step_edit_discard(session_id: str) -> SessionView:
    """버리기 — 원본으로 되돌리고 **도착점으로 되맞춘다** (FR-022·FR-025·FR-026).

    ## 두 걸음이지만 정의는 한 번에 바뀐다

    1. 정의를 되돌린다 — 이번에 만든 것을 지우고 대상을 원본으로 되돌린다. **하나의
       `EditResult`** 이므로 부분 적용이 남지 않는다 (research R7). 016 과 달리
       스냅샷이 필요한 이유는 AI 가 기존 Step 을 제자리에서 고쳤기 때문이다.
    2. **화면을 되맞춘다** — 정의만 되돌리고 화면을 두면 「편집은 화면에 반영된다」가
       깨진다 (원칙 III 불변식 3). 016 의 `_realign_to_arrival` 을 그대로 부른다.

    ## 세션을 끝내지 않는다 (FR-026)

    끝내는 조작은 기존 「중지」다 — 016 FR-031a 와 같은 근거다.
    """
    w = work_of(session_id)
    tx = _require_open_step_edit(w)
    require_paused(w)

    result = tx.discard(w.steps, w.current_step_index)
    _apply_rerecord_edit(w, result)
    tx.close()
    await w.session.emit("step_edit_changed", step_edit=None)

    if w.session.state is SessionState.PAUSED:
        # **되맞춤은 정의를 되돌린 뒤에 한다** — 016 과 같은 순서다. 뒤집히면 실행 도중
        # 목록이 바뀌어 러너가 없는 Step 을 가리킨다.
        await _realign_to_arrival(w, tx.arrival_index, event="step_edit_realign_failed")
    return view_of(w)


def _require_open_step_edit(w: SessionWork) -> StepEditTransaction:
    """진행 중인 수정을 꺼낸다. 없거나 끝났으면 거절한다.

    **연타 방지가 여기 있다** — 016 과 같다. 버리기의 되맞춤이 도는 중에 한 번 더
    눌리면 실행이 겹친다.
    """
    tx = w.step_edit
    if tx is None or tx.settled:
        raise conflict(
            ErrorCode.DEFINITION_INVALID,
            "진행 중인 Step 수정이 없습니다.",
            next_action="편집 화면에서 Step 을 골라 「AI 에게 고쳐 달라기」를 누르세요.",
        )
    return tx


def _require_open_rerecord(w: SessionWork) -> RerecordTransaction:
    """진행 중인 교체를 꺼낸다. 없거나 끝났으면 거절한다.

    **연타 방지가 여기 있다.** 버리기의 되맞춤 실행이 도는 중에 한 번 더 눌리면
    실행이 겹친다.
    """
    tx = w.rerecord
    if tx is None or tx.settled:
        raise conflict(
            ErrorCode.DEFINITION_INVALID,
            "진행 중인 재녹화가 없습니다.",
            next_action="편집 화면에서 구간을 골라 「AI 로 다시 만들기」를 누르세요.",
        )
    return tx


def _apply_rerecord_edit(w: SessionWork, result: object) -> None:
    """편집 결과를 세션에 반영한다. **`steps.py` 의 `_apply_edit` 와 같은 일이다.**

    거기 있는 것을 부르지 않는 이유는 임포트 방향이다 — `sessions.py` 가
    `steps.py` 를 임포트하면 라우터끼리 얽힌다. 하는 일이 네 줄이고, 그 넷이 무엇인지는
    양쪽 주석이 같은 근거를 적고 있다.
    """
    from itb.execution.step_edits import EditResult  # noqa: PLC0415

    if not isinstance(result, EditResult):  # pragma: no cover - 호출자가 지킨다
        return
    w.steps = result.steps
    w.current_step_index = result.current_step_index
    for message in result.warnings:
        w.session.add_edit_warning(message)
    if w.runner is not None:
        w.runner.retarget(len(w.steps))


async def _return_to_start(w: SessionWork) -> None:
    """브라우저를 시작 주소로 되돌린다 — 되맞춤의 첫 걸음 (016 FR-031).

    **이것이 없으면 되맞춤이 실패한다.** 버리기 시점의 브라우저는 구간 안에서 AI 가
    조작한 자리에 있고, 그 자리에서 앞 구간을 처음부터 돌리면 첫 Step 부터 요소를
    찾지 못한다. 도착점을 처음 만들 때는 세션이 막 열려 시작 주소에 있었으므로 이
    문제가 없었다 — 그래서 같은 배선을 재사용하면 될 것처럼 보였고, 실제로는 아니었다.

    **새 세션과 같지는 않다.** 쿠키·로컬 저장소는 그대로 남는다. 지우지 않는 이유는
    원칙 III 이다 — 세션 상태를 보존하는 것이 이 제품의 성질이고, 되돌리기 하나 때문에
    로그인을 날리면 사용자는 재녹화를 쓸수록 느려진다. 그 대가로 「시작 주소를 다시
    연 상태」와 「처음 연 상태」가 완전히 같지는 않다.

    여분의 탭도 닫지 않는다. 같은 이유이며, 앞 구간이 탭을 열었다면 그 탭은 앞 구간을
    다시 돌 때 다시 열린다.
    """
    tabs = w.session.open_tabs()
    if not tabs or not w.start_url:
        return
    with contextlib.suppress(Exception):
        await tabs[0].page.goto(w.start_url)


async def _realign_to_arrival(
    w: SessionWork, arrival_index: int, event: str = "rerecord_realign_failed"
) -> None:
    """화면을 도착점으로 되돌린다 (FR-031·FR-031b·FR-031c).

    **이 구간에도 에이전트는 없다** (불변식 6). 러너만 돈다 — 도착점을 처음 만들 때와
    같은 규칙이다.

    실패하면 **두 사실을 함께 알린다** (불변식 11): 정의는 이미 되돌아갔고, 화면은
    그것과 어긋나 있다. 둘 중 하나만 말하면 사용자는 무엇을 믿어야 할지 모른다.
    """
    if w.engine is None:
        # 엔진이 없으면 되맞출 대상이 없다 — 재녹화 세션은 항상 엔진을 갖지만,
        # 세션이 유실된 뒤 등 비정상 경로에서 여기 닿을 수 있다.
        return
    try:
        # **상태를 먼저 옮긴다.** 옮기지 않으면 러너가 도는 동안 화면이 「일시정지」라고
        # 말한다 — 실제로는 실행 중이므로 거짓이고, 그 사이 들어온 편집이 러너와 겹친다.
        # `RUN_FROM` 은 `PAUSED → REPLAYING` 전이로 이미 표에 있다.
        await w.session.apply(Command.RUN_FROM)
        await _return_to_start(w)
        await _start_runner(w, start_index=0, pause_before_index=arrival_index)
    except Exception as exc:  # noqa: BLE001 - 어떤 실패든 사용자에게 두 사실을 알린다
        # 026 — **이벤트 이름만 갈린다.** 하는 일도 실패의 뜻도 같으므로 함수를 나누지
        # 않는다. 화면은 둘을 구분해야 하므로 이름은 달라야 한다 (data-model §5).
        await w.session.emit(
            event,
            failed_step_id=None,
            reason=f"{type(exc).__name__}: {exc}",
            definition_reverted=True,
        )


class AiStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(min_length=1, max_length=8000)


class AiStepResponse(BaseModel):
    """FR-078~FR-081 — 만들어졌는지와 사유를 함께 돌려준다."""

    model_config = ConfigDict(extra="forbid")

    created: bool
    message: str
    step_id: str | None
    steps: list[Step]
    current_step_index: int
    state: SessionState

    error: ErrorBody | None = None
    """만들지 못한 경우의 계약 형태 오류 본문 (003 AP-032·AP-033).

    이 응답은 200 이다 — 요청 자체는 제대로 처리됐고, 세션도 살아 있다. 그래서 실패를
    HTTP 상태로 말할 수 없다. 그렇다고 `message` 문장만 주면 받는 쪽은 "AI 가 못한 것"과
    "제품이 깨진 것"을 문구로 짐작해야 한다 — 이 라운드가 없애려는 상황이다.
    """


class PlanItemView(BaseModel):
    """화면이 그리는 계획 항목 (025 contracts/api-contract.md §3)."""

    id: str
    order: int
    text: str
    status: str
    skip_reason: str | None = None


class PlanView(BaseModel):
    """계획 조회 응답. **계획이 없으면 `plan` 이 `null` 이다.**"""

    plan: dict[str, object] | None
    remaining: int


class PlanItemPatch(BaseModel):
    """사용자가 항목 상태를 바꾼다 (contracts/api-contract.md §4)."""

    status: Literal["pending", "done", "skipped"]
    skip_reason: str | None = Field(default=None, max_length=500)


@router.get("/{session_id}/plan")
async def get_plan(session_id: str) -> PlanView:
    """지금 작업 계획과 남은 개수 (025 FR-028).

    화면이 진척을 그리기 위한 것이다. **폴링하지 않게** `plan_progress` 이벤트가 함께
    있지만, 화면을 새로 고쳤을 때 상태를 다시 받을 길은 필요하다.
    """
    w = work_of(session_id)
    plan = w.work_plan
    if plan is None:
        return PlanView(plan=None, remaining=0)
    return PlanView(
        plan={
            "items": [
                {
                    "id": i.id,
                    "order": i.order,
                    "text": i.text,
                    "status": i.status.value,
                    "skip_reason": i.skip_reason,
                }
                for i in plan.items
            ],
            "constraints": [
                {"text": c.text, "scope": c.scope.value, "item_id": c.item_id}
                for c in plan.constraints
            ],
            "source": plan.source.value,
        },
        remaining=len(plan.remaining),
    )


@router.patch("/{session_id}/plan/items/{item_id}")
async def patch_plan_item(
    session_id: str, item_id: str, body: PlanItemPatch
) -> PlanView:
    """사용자가 항목 상태를 바꾼다 (025 data-model §2 의 상태 전이).

    **사용자는 어느 상태로든 옮길 수 있다.** 모델과 다르다 — 모델은 `done`·`skipped`
    로만 옮길 수 있고 되돌리는 것은 사용자만 한다. 자기 표시를 취소할 수 있으면 「했다」가
    무엇을 뜻하는지 알 수 없기 때문이다.
    """
    from itb.authoring.plan import ItemStatus, PlanError  # noqa: PLC0415

    w = work_of(session_id)
    plan = w.work_plan
    if plan is None:
        raise conflict(ErrorCode.DEFINITION_INVALID, "이 세션에는 할 일 목록이 없습니다.")

    try:
        if body.status == "pending":
            item = plan.revert(item_id)
        else:
            item = plan.mark(item_id, ItemStatus(body.status), body.skip_reason)
    except PlanError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc

    await _emit_plan_progress(w, item)
    return await get_plan(session_id)


@router.post("/{session_id}/ai-choice")
async def ai_choice(session_id: str, body: AiChoiceRequest, state: State) -> SessionView:
    """AI 실패 시 4선택지 (FR-071~FR-074).

    **`AI_BLOCKED` 에서만 받는다.** 다른 상태에서 오면 상태 기계가 거절한다 (FR-043a).
    어느 선택지에서도 브라우저를 되돌리지 않는다 — AI 가 남긴 화면이 출발점이다.
    """
    from itb.authoring.blocked import AiChoice, command_for

    w = work_of(session_id)
    choice = AiChoice(body.choice)

    # **답변은 `answer` 에서만 뜻이 있다.** 다른 선택지에 실려 오면 조용히 버리지 않는다 —
    # 사용자는 자기가 쓴 문장이 AI 에게 갔다고 믿게 된다.
    answer = (body.answer or "").strip()
    if choice is AiChoice.ANSWER and not answer:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            "답변이 비어 있습니다. AI 에게 알려 줄 내용을 적어 주세요.",
        )
    if choice is not AiChoice.ANSWER and answer:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            f"「{choice.value}」 에는 답변을 실을 수 없습니다.",
        )

    command = command_for(choice)
    _apply(w, command)

    if choice is AiChoice.TAKEOVER:
        from itb.recording.takeover import TakeoverRecording

        takeover = TakeoverRecording(session=w.session, recorder=w.recorder)
        w.takeover = takeover
        await w.session.apply(command)
        await takeover.start()
        return view_of(w)

    if choice is AiChoice.ABORT:
        # 세션을 닫는 것은 사용자가 저장 여부를 확인한 뒤다 (FR-074). 여기서는 상태만
        # 옮기고, 실제 정리는 `stop` 이 한다 — 지금 닫으면 저장할 대상이 사라진다.
        await w.session.apply(command)
        return view_of(w)

    if choice is AiChoice.ANSWER:
        # 2026-09-10 — 사람이 답을 줬다. **같은 대화에 이어 붙여** 그 자리에서 이어 간다.
        #
        # 016 — 이력에도 이어 붙인다 (2026-09-11 사용자 보고). 답변 칸은 대화 패널과 다른
        # 자리에 있지만 **같은 대화**다. 남기지 않으면 화면을 새로 고쳤을 때 사용자가 무엇을
        # 알려 줬는지가 사라지고, AI 의 답만 맥락 없이 남는다.
        _record_turn(w, "user", answer)
        await w.session.apply(command)
        _resume_agent_with_answer(w, answer)
        return view_of(w)

    # retry / skip — 현재 상태에서 AI 에게 돌려준다 (FR-072·FR-073).
    await w.session.apply(command)
    _start_agent_note(w, _resume_note(w, choice))
    return view_of(w)


def _resume_note(work: SessionWork, choice: AiChoice) -> str:
    """이어갈 때 AI 에게 덧붙일 한 줄. **막힘의 종류가 이것을 고른다** (022 FR-006).

    ## 무엇이 문제였나 (2026-09-28 사용자 보고)

    예산이 떨어져 멈춘 뒤 「다시」를 누르면 「**같은 동작을 다시 시도하세요**」가 갔다.
    그 지시는 요소를 못 찾아 막힌 경우에는 맞지만, **예산 소진에는 틀렸다** — 특정
    동작에서 막힌 것이 아니므로 마지막 동작은 성공했을 수 있고, 그러면 이어가기가 이미
    한 일을 반복한다. 같은 항목이 두 번 등록되거나 이미 누른 저장을 다시 누른다.

    문구 문제가 아니라 **동작 문제**다 (022 SC-001).

    ## 종류를 어디서 읽는가

    `work.last_blocked` — `_blocked_view` 가 이미 같은 자리를 같은 방식으로 읽는다.
    새 저장소를 만들지 않는 이유이며, 두 곳이 갈리면 화면이 보는 종류와 서버가 쓰는
    종류가 달라진다.
    """
    from itb.authoring.agent import AgentOutcome  # noqa: PLC0415
    from itb.authoring.blocked import AiChoice  # noqa: PLC0415
    from itb.authoring.tools import BlockedKind  # noqa: PLC0415

    if choice is not AiChoice.RETRY:
        return "그 동작은 건너뜁니다. Step 으로 기록하지 말고 다음 지시를 이어서 수행하세요."

    outcome = work.last_blocked
    budget = (
        isinstance(outcome, AgentOutcome)
        and outcome.blocked_kind is BlockedKind.BUDGET_EXHAUSTED
    )
    if budget:
        return (
            "남은 지시를 이어서 수행하세요. 이미 끝낸 동작은 다시 하지 마세요. "
            "지금 화면을 먼저 확인해 어디까지 됐는지 파악한 뒤 다음 것부터 진행하세요."
        )
    return "같은 동작을 지금 화면 상태에서 다시 시도하세요."


def _resume_agent_with_answer(work: SessionWork, answer: str) -> None:
    """사람이 준 답으로 에이전트를 이어서 돌린다 (2026-09-10 사용자 결정).

    `_start_agent_note` 와 갈라 둔다. 그쪽이 나르는 것은 **제품이 만든 지시**(「다시
    시도하세요」)이고 이것은 **사람이 쓴 문장**이다 — 에이전트가 둘을 같은 무게로 읽으면
    안 되므로 문장을 감싸는 일은 `resume_with_answer` 가 갖는다.
    """
    from itb.authoring.agent import AuthoringAgent

    if not isinstance(work.agent, AuthoringAgent):  # pragma: no cover - ai 세션에서만 온다
        return
    # 예산을 되돌리는 일은 `resume_with_answer` 가 한다 — 답변 경로의 규칙을 한 곳에 둔다.
    work.agent_task = asyncio.create_task(
        _run_agent(work.session.session_id, answer=answer)
    )


def _start_agent_note(work: SessionWork, note: str) -> None:
    """에이전트에게 한 줄을 덧붙여 이어서 돌린다 (FR-072·FR-073).

    새 지시문이 아니라 **같은 대화의 이어쓰기**다. 새로 시작하면 앞서 무엇을 했는지 잊고
    처음부터 다시 한다.
    """
    from itb.authoring.agent import AuthoringAgent
    from itb.authoring.compiler import StepCompiler
    from itb.authoring.tools import BrowserToolbox

    if not isinstance(work.agent, AuthoringAgent):  # pragma: no cover - ai 세션에서만 온다
        return
    # 재시도·건너뛰기는 새 예산으로 시작한다. 앞선 시도가 쓴 호출까지 상한에 포함하면
    # 사용자가 "다시" 를 누르는 순간 이미 상한에 닿아 있을 수 있다 (FR-066).
    if isinstance(work.toolbox, BrowserToolbox):
        # 022 — 진전 판정의 기준점을 지금 Step 수로 옮긴다. 넘기지 않으면 기준점이
        # 첫 시도의 값에 머물러, 이어간 뒤의 진전을 재지 못한다.
        steps = work.compiler.count if isinstance(work.compiler, StepCompiler) else None
        work.toolbox.limits.reset_attempt(step_count=steps)
    work.agent_task = asyncio.create_task(
        _run_agent(work.session.session_id, note)
    )


# ─── 자연어 Step 추가 (US6) ───────────────────────────────────────────────


@router.post("/{session_id}/ai-step")
async def ai_step(session_id: str, body: AiStepRequest, state: State) -> AiStepResponse:
    """일시정지 중 자연어로 Step 하나를 추가한다 (FR-078·FR-079).

    **`PAUSED` 게이트다.** 삽입 위치는 일시정지 위치다.

    **대상을 찾지 못하면 Step 을 만들지 않고 일시정지 상태를 유지한다** (FR-081) —
    실패할 것을 아는 Step 을 정의에 넣지 않는다.
    """
    from itb.authoring.agent import AuthoringAgent
    from itb.authoring.compiler import StepCompiler
    from itb.authoring.nl_step import add_step

    w = work_of(session_id)
    require_paused(w)

    if not isinstance(w.agent, AuthoringAgent):
        # 녹화로 시작한 세션에는 에이전트가 없다. 그때 만든다 — 자연어 Step 추가는
        # 작성 방식과 무관하게 쓸 수 있어야 한다 (FR-078).
        _build_agent(w, state)
    agent = w.agent
    compiler = w.compiler
    if not isinstance(agent, AuthoringAgent) or not isinstance(compiler, StepCompiler):
        raise bad_request(
            ErrorCode.DEFINITION_INVALID, "자연어 Step 추가를 준비할 수 없습니다."
        )

    # 삽입 위치를 일시정지 위치로 맞춘다 (FR-079).
    compiler.insert_at = w.current_step_index
    try:
        result = await add_step(agent, compiler, body.instruction)
    except ValueError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    finally:
        compiler.insert_at = None

    failure: ErrorBody | None = None
    if not result.created:
        # 상태는 그대로 `PAUSED` 다. 실패를 이벤트로도 알리고, 응답에도 같은 본문을 싣는다.
        failure = ErrorBody(
            code=ErrorCode.AI_FAILED,
            message=result.message,
            detail={"session_id": session_id},
        )
        await w.session.emit(
            "ai_error", **error_payload(ErrorCode.AI_FAILED, result.message)
        )
    return AiStepResponse(
        created=result.created,
        message=result.message,
        step_id=result.step_id,
        steps=w.steps,
        current_step_index=w.current_step_index,
        state=w.session.state,
        error=failure,
    )


# ─── 중지 / 저장 ────────────────────────────────────────────────────────────


@router.post("/{session_id}/stop")
async def stop(session_id: str, state: State) -> SessionView:
    """중지 — **브라우저만 정리하고 기록은 남긴다.** DR-010·DR-013·DR-015.

    001 은 여기서 `sessions.close()` 와 `_WORK.pop()` 까지 했다. 그래서 중지 이후의
    저장이 `SESSION_NOT_FOUND` 로 실패했고, 화면을 붙잡아 두더라도 저장할 수 없었다 —
    사용자가 녹화한 것이 통째로 사라지는 결함의 절반이 이것이다 (research R1).

    이제 세션은 `REVIEW` 로 남는다. 실제 브라우저 창을 남길 이유는 없으므로 리코더·
    에이전트·미러·러너는 그대로 정리한다. **`SessionWork` 만 살려 둔다** — Step·변수·
    저장 스냅샷이 거기 있고, 저장에 그것이 필요하다.

    이벤트 채널도 닫지 않는다. 저장까지가 한 흐름이다.

    **이미 종료 상태인 세션에도 응답한다.** 실행이 끝난 세션을 닫는 것은 상태 전이가 아니라
    자원 정리다. 여기서 거절하면 브라우저와 세션 등록이 남아, 같은 테스트를 다시 실행할 때
    "이미 실행 중" 으로 막힌다 (FR-043).
    """
    w = work_of(session_id)
    already_terminal = w.session.state in TERMINAL_STATES

    # 005 FR-132 — **감지기를 먼저 끈다.** 아래에서 브라우저를 놓으면 close 이벤트가
    # 오는데, 그것은 사고가 아니라 우리가 시킨 일이다. 가드도 `REVIEW` 를 정상 종료로
    # 보지만(session_loss.NORMAL_END_STATES) 여기서 끄는 것이 원인 제거다.
    if w.loss_watcher is not None:
        w.loss_watcher.disarm()

    # 005 FR-131 — 결말을 정하기 전에 "사용자가 중지했다" 는 사실을 엔진에 남긴다.
    # 러너 취소와 유실 후처리가 각각 finalize 를 부를 수 있으므로, 인자로만 넘기면
    # 한쪽이 이 사실을 모른 채 실패로 확정한다.
    if w.engine is not None and not already_terminal:
        w.engine.note_stop_requested(w.current_step_index)

    w.recorder.stop()
    await _cancel_agent(w)
    # 029 FR-027 — 종료는 다시 찾기를 거절과 같은 길로 끝낸다. 열어 두면 남은 세션의 저장이
    # 잠기고, 브라우저가 없는 채로 제안을 수락할 수 있다. 에이전트를 멈춘 **뒤**에 한다.
    if _refind_open(w):
        _end_refind(w)
        await w.session.emit("refind_changed", refind=None)
    # 010 FR-347 — 세션이 끝나면 조작을 받지 않는다. 미러를 세우기 **전에** 닫는다:
    # 순서가 반대면 프레임이 멈춘 사이에 마지막 조작이 들어올 수 있다.
    await _close_control_channel(state, session_id, "세션을 종료했습니다.")
    await _cleanup_session_extras(state, w, session_id, "세션을 종료했습니다.")
    if w.mirror is not None:
        await w.mirror.stop("세션을 종료했습니다.")
    if w.runner is not None:
        await w.runner.cancel()
    if w.inline is not None:
        w.inline.stop()

    # 005 FR-146 — 중지로 끝난 실행에서도 전이 안내를 걷는다.
    #
    # 러너가 정상 종료 경로에서 이것을 하지만, 취소는 그 경로를 지나지 않는다. 러너의
    # `finally` 에 두지 않는 이유는 그 블록이 완료 신호만 올려야 하기 때문이다 —
    # 거기서 실패하면 실행 완료를 기다리는 모든 것이 영구히 멈춘다.
    if w.session.clear_transient_edit_warnings():
        await w.session.publish_edit_warnings_now()

    if not already_terminal:
        _apply(w, Command.STOP)
        await w.session.apply(Command.STOP)
        # 중지도 결말이다 (005 FR-131). 결과를 남기지 않으면 "여기까지의 결과" 를 볼
        # 길이 없고, 사용자는 자기가 멈춘 실행이 있었다는 사실만 남는다.
        if w.engine is not None and not w.engine.finalized:
            with contextlib.suppress(Exception):
                await w.engine.finalize(False)

    # 브라우저 자원은 놓아 준다. 기록은 `_WORK` 에 남는다.
    await state.sessions.close(session_id)
    return view_of(w)


@router.post("/{session_id}/discard", status_code=204)
async def discard(session_id: str, state: State) -> None:
    """검토 중인 초안을 버린다. DR-014. **여기서 비로소 세션이 파괴된다.**

    확인 대화상자는 화면이 띄운다. 서버가 두 번 물으면 어느 쪽이 진짜 확인인지 모호해진다
    (contracts/rest-api-delta.md §7).
    """
    w = work_of(session_id)

    w.recorder.stop()
    await _cancel_agent(w)
    await _close_control_channel(state, session_id, "세션을 종료했습니다.")
    await _cleanup_session_extras(state, w, session_id, "세션을 종료했습니다.")
    if w.mirror is not None:
        await w.mirror.stop("세션을 종료했습니다.")
    if w.runner is not None:
        await w.runner.cancel()
    if w.inline is not None:
        w.inline.stop()

    with contextlib.suppress(InvalidTransitionError):
        await w.session.apply(Command.DISCARD)

    await state.broker.drop(session_id)
    await state.sessions.close(session_id)
    _WORK.pop(session_id, None)


def _require_known_group(repo: ProjectRepository, prefix: str | None) -> None:
    """모르는 그룹에 저장하지 않는다 (013 FR-443).

    막지 않으면 `groups` 에 없는 접두어의 테스트가 생기고, 목록에서 「정의가 없는 그룹」
    으로 뜬다 — 사용자가 만든 적 없는 그룹이다.
    """
    if prefix is None:
        return
    if prefix not in {g.prefix for g in repo.read_project().groups}:
        raise not_found(ErrorCode.GROUP_NOT_FOUND, f"그런 그룹이 없습니다: {prefix}")


@router.post("/{session_id}/save")
async def save(session_id: str, body: SaveRequest, state: State) -> SavedTestView:
    """FR-028·FR-029 — 이름을 지정해 테스트로 저장한다. Step 0개면 거절한다.

    초안에서 출발한 세션이면 여기서 셋을 더 한다 (014 FR-032·FR-033):
    희망 번호 부여 시도 · 설명·수행자 옮기기 · 초안 삭제.
    """
    w = work_of(session_id)
    repo = state.require_repository()

    if not w.steps:
        raise bad_request(
            ErrorCode.STEP_LIST_EMPTY,
            "Step 이 없어 저장할 수 없습니다. 먼저 동작을 기록하세요.",
        )

    # 016 FR-029 — **확정되지 않은 교체는 디스크에 닿지 않는다.**
    #
    # 지금 목록은 「옛 구간 + 새 Step」이 함께 있는 중간 상태다. 그대로 저장하면
    # 사용자가 의도하지 않은 정의가 자산이 되고, 되돌릴 방법은 손편집뿐이다.
    #
    # 거절하되 **양쪽 길을 다 말한다** — 확정도 버리기도 사용자의 정당한 선택이다.
    if _refind_open(w):
        raise conflict(ErrorCode.DEFINITION_INVALID, REFIND_LOCK_MESSAGE)
    if w.rerecord is not None and not w.rerecord.settled:
        raise conflict(
            ErrorCode.DEFINITION_INVALID,
            "재녹화가 아직 끝나지 않아 저장할 수 없습니다. "
            "지금 목록에는 옛 구간과 새 Step 이 함께 있습니다.",
            next_action="「확정」으로 교체를 끝내거나 「버리기」로 되돌린 뒤 저장하세요.",
        )

    draft = _draft_of(repo, w)
    wanted: str | None = None

    if w.saved_test_id is not None:
        test_id = w.saved_test_id
    elif draft is not None:
        # 014 FR-032 — 초안의 희망 번호를 **그대로 주려 시도한다.**
        wanted = draft.desired_test_id
        test_id = _allocate_for_draft(repo, draft)
    else:
        _require_known_group(repo, body.group)
        test_id = repo.allocate_test_id(body.group or RESERVED_PREFIX)

    variables = _variables_for(w)
    test = Test(
        id=test_id,
        name=body.name,
        # 014 FR-071 — 초안의 설명·수행자를 테스트로 옮긴다. 이것이 없으면 다시
        # 내보낼 때 두 칸이 비어 **왕복이 끊긴다**.
        description=draft.description if draft is not None else None,
        actor=draft.actor if draft is not None else None,
        authoring_mode=w.authoring_mode,
        start_url=w.start_url,
        variables=variables,
        steps=w.steps,
        ai_instruction=w.ai_instruction,
    )

    # **디스크에는 `Test` 를 쓴다.** 아래 두 필드는 이번 저장에서만 참인 사실이라
    # 파일에 남으면 다음에 읽을 때 거짓이 되고, `Test` 가 `extra="forbid"` 이므로
    # 애초에 읽히지도 않는다 (이 검증이 그것을 잡았다).
    repo.write_test(test)

    view = SavedTestView(
        **test.model_dump(),
        from_draft=draft.draft_id if draft is not None else None,
        desired_id_taken=(
            {"wanted": wanted, "assigned": test_id}
            if wanted is not None and wanted != test_id
            else None
        ),
    )

    if draft is not None:
        # FR-033 — 저장이 성공하면 초안은 사라진다. **저장 뒤에 지운다** — 먼저 지우면
        # 저장이 실패했을 때 초안도 테스트도 없는 상태가 된다.
        with contextlib.suppress(DraftNotFoundError, OSError):
            repo.drafts.delete(draft.draft_id)
        w.draft_id = None

    w.saved_test_id = test_id
    # 011 — 방금 정해진 이름이 이후 저장의 기본값이 된다. 다시 묻지 않기 위한 값이다.
    w.saved_test_name = test.name
    # 005 FR-154 — 저장 시각을 세션에 남긴다. 화면이 응답 하나에만 의존하지 않고
    # 저장 여부를 스스로 알 수 있어야, 다시 그려도 미저장으로 되돌아가지 않는다 (U-09).
    w.saved_at = datetime.now(UTC)
    w.saved_snapshot = list(w.steps)
    return view


def _draft_origin(w: SessionWork) -> DraftOriginView | None:
    """세션이 출발한 초안을 응답에 실을 형태로 (수렴 2회차).

    **세션이 만들어질 때 받아 둔 값을 쓴다.** 여기서 저장소를 읽지 않는 이유는 둘이다 —
    `view_of` 는 상태가 바뀔 때마다 불리므로 디스크를 건드릴 자리가 아니고, 저장이 끝나면
    초안 파일이 사라지므로 읽으려 해도 없다. 화면이 필요한 것은 「출발할 때 무엇이었나」다.
    """
    if w.draft_id is None or w.draft_name is None:
        return None
    return DraftOriginView(
        draft_id=w.draft_id,
        name=w.draft_name,
        group_prefix=w.draft_group or RESERVED_PREFIX,
    )


def _draft_of(repo: ProjectRepository, w: SessionWork) -> Draft | None:
    """이 세션이 출발한 초안. 없거나 이미 사라졌으면 ``None``.

    사라진 것을 오류로 만들지 않는다 — 다른 창에서 지웠을 수 있고, 그때 저장을 막으면
    사용자는 방금 녹화한 것을 잃는다.
    """
    if w.draft_id is None:
        return None
    try:
        return repo.drafts.read(w.draft_id)
    except (DraftNotFoundError, DefinitionError):
        return None


def _allocate_for_draft(repo: ProjectRepository, draft: Draft) -> str:
    """초안의 희망 번호를 주되, 이미 쓰였으면 빈 번호를 준다 (FR-032).

    **조용히 다른 번호를 주지 않는다** — 부른 쪽이 둘을 비교해 사용자에게 알린다.
    """
    wanted = draft.desired_test_id
    if wanted is not None and repo.find_test_path(wanted) is None:
        return wanted
    return repo.allocate_test_id(draft.group_prefix)


def _variables_for(w: SessionWork) -> list[dict[str, object]]:
    """세션의 Step 이 참조하는 변수를 정의로 만든다.

    **판정은 `itb.domain.test_case.derive_variables()` 가 한다** (006 T005·T006). 이 함수는
    세션에서 재료를 꺼내 넘기는 얇은 껍데기다.

    옮긴 이유: 정의 편집(`PUT /api/tests/{id}/definition`)도 같은 판정을 해야 한다. 두 벌이면
    한쪽에서 민감 표시가 강등되고, 재실행이 빈 값을 채운다 (006 FR-214 · research R5).
    """
    return derive_variables(
        w.steps,
        base_variables=w.base_variables,
        captured_names={c.variable_name for c in w.recorder.sensitive_captures},
        sealed_names=w.store.names() if w.store is not None else (),
    )



# ─── WebSocket (관찰, 단방향) ──────────────────────────────────────────────


@router.websocket("/{session_id}/events")
async def session_events(websocket: WebSocket, session_id: str) -> None:
    """서버 → 클라이언트 단방향. 클라이언트는 아무것도 보내지 않는다."""
    state: AppState = websocket.app.state.itb
    hub = state.broker.hub(session_id)
    # 005 FR-162 — 구독이 붙는 순간 현재 화면을 함께 준다. 화면이 변할 때까지
    # 기다리면 정적 화면에서는 영원히 비어 있다 (U-24).
    work = _WORK.get(session_id)
    current_frame = work.mirror.last_frame() if work is not None and work.mirror else None
    await hub.connect(websocket, current_frame)
    try:
        while True:
            # 수신은 연결 유지 확인 목적이며 내용은 무시한다 — 명령 경로가 아니다.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(websocket)


# ─── WebSocket (조작, 양방향) ──────────────────────────────────────────────
#
# 010 · contracts/mirror-control.md §2. **위 관찰 소켓과 별개의 소켓이다** — 그쪽의
# 단방향 계약은 그대로 유지된다 (research R4). 한 소켓이 프레임 밀기와 조작 받기를 같이
# 하면 조작 폭주가 프레임 전달을 막고 그 역도 성립한다 (FR-336).


@router.websocket("/{session_id}/control")
async def session_control(websocket: WebSocket, session_id: str) -> None:
    """조작 사건을 받아 대상 브라우저로 흘린다 (FR-314 · contracts §2).

    **조작 국면에서만 수립된다** (FR-342). 세션이 없거나 관찰 국면이면 수립 자체를
    거절한다 — 화면 단에서 막는 것으로 충분하지 않다.

    **세션당 하나** (명세 Out of Scope — 한 세션당 한 조작자). 이미 열려 있으면 새 접속을
    거절한다. 둘이 붙으면 같은 화면에 두 사람의 조작이 섞이고, 어느 조작이 어느 Step 이
    되었는지 아무도 답할 수 없다.

    **성공 응답을 보내지 않는다** (contracts §5 불변식 5). 성공의 증거는 프레임이다.
    거절과 채널 상태만 돌려준다.
    """
    state: AppState = websocket.app.state.itb

    w = _WORK.get(session_id)
    if w is None:
        await websocket.close(code=4404, reason="세션이 이미 끝났습니다.")
        return
    if not is_control_phase(w.session.state):
        await websocket.close(
            code=4403,
            reason=f"'{state_label(w.session.state)}' 국면에서는 미러에서 조작할 수 없습니다.",
        )
        return

    channel = state.control.channel(session_id)
    if channel.attached:
        await websocket.close(code=4409, reason="이 세션은 이미 다른 곳에서 조작 중입니다.")
        return

    controller = await w.mirror.attach_input() if w.mirror is not None else None
    await websocket.accept()
    await channel.open(websocket, controller)
    await websocket.send_json(state_message(ChannelState.OPEN, None))

    try:
        while True:
            event = await websocket.receive_json()
            await _handle_control_event(state, session_id, event)
    except WebSocketDisconnect:
        channel.detached()
    except Exception:  # noqa: BLE001 - 조작 채널의 장애가 실행을 실패시키지 않는다 (FR-348)
        channel.detached()
    finally:
        # 끌어놓기 도중 끊겼을 수 있다. 누른 채로 남은 포인터를 놓는다 (FR-318).
        if w.mirror is not None:
            with contextlib.suppress(Exception):
                await w.mirror.detach_input()


async def _handle_control_event(state: AppState, session_id: str, event: object) -> None:
    """조작 사건 하나. **검증 → 전달**이고 그 사이에 아무것도 없다.

    Step 을 만들지 않는다 (헌법 원칙 I). 조작은 대상 브라우저의 입력이 될 뿐이고, Step 은
    대상 페이지의 리코더가 만든다 — 주입한 입력이 페이지에서 `isTrusted: true` 이벤트가
    되기 때문에 미러 조작과 창 조작이 리코더에게 구분되지 않는다 (research R1).
    """
    channel = state.control.get(session_id)
    if channel is None:
        return
    w = _WORK.get(session_id)
    if w is None:
        await channel.close("세션이 이미 끝났습니다.")
        return

    if not channel.can_accept(w.session.state):
        await channel.send_rejection(
            ControlRejected(
                f"'{state_label(w.session.state)}' 국면에서는 조작을 전달하지 않습니다."
                if not is_control_phase(w.session.state)
                else "지금은 화면이 끊겨 조작을 전달할 수 없습니다."
            )
        )
        return

    width, height = _frame_size(w)
    try:
        clean = validate(event, frame_width=width, frame_height=height, tabs=_open_tabs(w))
    except ControlRejected as exc:
        await channel.send_rejection(exc)
        return

    # FR-317 — **보고 있는 탭**에 보낸다. 표시 탭과 조작 대상이 갈리면 사용자가 보지 않는
    # 화면이 조작된다. 요청한 탭이 표시 탭과 다르면 거절한다 — 조용히 다른 탭에 보내지 않는다.
    mirror = w.mirror
    controller = mirror.input if mirror is not None else None
    if controller is None:
        await channel.send_rejection(
            ControlRejected("조작 통로가 준비되지 않았습니다.", clean["kind"])
        )
        return
    if clean["tab"] != controller.tab_index:
        await channel.send_rejection(
            ControlRejected(
                f"지금 보고 있는 탭은 {controller.tab_index} 입니다. "
                "보고 있지 않은 탭은 조작하지 않습니다.",
                clean["kind"],
            )
        )
        return

    if clean["kind"] == "file.attach":
        # 010 T065 — **파일 자체는 이 통로로 오지 않는다** (research R6). REST 로 올린
        # 것의 식별자만 오고, 여기서 실제 경로로 바꾼다. 큰 페이로드가 조작 채널을 막으면
        # FR-336 이 깨지므로 채널의 책임을 좁게 유지한다.
        #
        # **순서 보장**: 클라이언트가 업로드 응답을 받은 뒤에 이 사건을 보낸다. 서버가
        # 아직 오지 않은 파일을 기다리게 만드는 경로를 두지 않는다 (research 미해결 항목).
        store = state.session_files.get(session_id)
        paths: list[str] = []
        for file_id in clean.get("fileIds", []):
            path = store.path_of(file_id) if store is not None else None
            if path is None:
                await channel.send_rejection(
                    ControlRejected(
                        "그 파일을 찾을 수 없습니다. 다시 올려 주세요.", clean["kind"]
                    )
                )
                return
            paths.append(str(path))
        clean["paths"] = paths

    try:
        await controller.dispatch(clean)
    except Exception as exc:  # noqa: BLE001 - 전달 실패가 실행을 실패시키지 않는다 (FR-348)
        await channel.send_rejection(
            ControlRejected(f"조작을 전달하지 못했습니다: {type(exc).__name__}", clean["kind"])
        )
