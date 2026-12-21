"""실패한 자리에서 AI 로 요소 다시 찾기. 029 FR-014~FR-024 (research R2·R3·R7).

## 무엇을 하는가

화면 코드가 바뀌어 저장된 Step 이 요소를 찾지 못하면, 사람이 「AI 로 다시 찾기」를 누른다.
AI 는 지금 화면을 보고 **같은 일을 하는 요소 하나**를 지목하고(`refind_target`), 이 모듈이
그것을 **제안**으로 만든다. 정의는 사람이 수락할 때까지 바뀌지 않는다 (원칙 IV · PRD §15 —
자동 적용 self-healing 금지).

## 이 모듈은 재실행 경로에 없다

`itb.authoring` 아래에 있으므로 import 계약 `execution-no-llm` 이 실행·저장 계층에서 이것을
가져오는 것을 막는다 (원칙 II · research R11). 다시 찾기는 **작성 경로**다.

## 세션을 모른다

순수 데이터와 순수 함수다 — `step_edit.py` 와 같은 판단이다. 보관·이벤트는 호출자의 일이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from itb.authoring.summary import describe_target
from itb.domain.error import ErrorCode
from itb.domain.locator import TargetLocator
from itb.domain.step import AssertionStep, DragStep, Step
from itb.recording.repick import RepickSlot, apply_repick

REFINDABLE_CODES = frozenset({ErrorCode.ELEMENT_NOT_READY.value, ErrorCode.ELEMENT_AMBIGUOUS.value})
"""「대상을 찾지 못함」 (research R7). 이 둘일 때만 다시 찾기가 열린다.

`STEP_FAILED` 는 검증 불일치·후보 없음 등이 섞여 있어 코드만으로 대상 문제인지 알 수 없다.
"""

REFIND_TOOLS = frozenset(
    {"observe_page", "list_tabs", "find_by_text", "report_blocked", "refind_target"}
)
"""다시 찾기 세션에서 쓸 수 있는 도구 (agent-tools §3). 나머지는 거절한다."""

REFIND_TOOL_REFUSAL = (
    "다시 찾기에서는 대상 Step 의 요소를 지목하는 것만 할 수 있습니다. 쓸 수 있는 도구: "
    "observe_page, list_tabs, find_by_text, refind_target, report_blocked. 흐름이 바뀌었다면 "
    "report_blocked 로 알리세요 — 사람이 구간 다시 녹화를 고를 수 있습니다."
)

FIRST_TURN = "이 Step 의 대상을 지금 화면에서 다시 찾아 주세요."
"""다시 찾기 세션의 첫 지시문 — 사용자가 입력하지 않아도 화면이 보낸다 (api-contract §1)."""


class RefindRefused(ValueError):
    """다시 찾기를 시작하거나 제안을 만들 수 없다. 메시지가 사용자·모델에게 그대로 간다."""


@dataclass(frozen=True, slots=True)
class RefindProposal:
    """AI 가 지목한 새 대상. **정의에 반영되지 않은** 임시 상태 (data-model §3)."""

    step_id: str
    slot: RepickSlot
    old_target: TargetLocator | None
    new_target: TargetLocator
    new_frame_url: str | None
    reason: str

    @property
    def old_description(self) -> str:
        return describe_target(self.old_target) or "(묘사 없음)"

    @property
    def new_description(self) -> str:
        return describe_target(self.new_target) or "(묘사 없음)"


def refind_slot(step: Step) -> RepickSlot:
    """이 Step 에서 다시 찾을 자리. 요소를 보지 않는 Step 이면 거절한다.

    끌어다 놓기는 **끄는 쪽**이다 — 실패 결과는 어느 끝이 없었는지 말하지 않고, 놓는 쪽만
    바뀐 경우는 사람이 다시 집기로 고칠 수 있다.
    """
    if isinstance(step, AssertionStep):
        if step.assertion.target is None:
            raise RefindRefused("이 Step 은 화면 요소를 쓰지 않아 다시 찾을 대상이 없습니다.")
        return RepickSlot.ASSERTION_TARGET
    if getattr(step, "target", None) is None:
        raise RefindRefused("이 Step 은 화면 요소를 쓰지 않아 다시 찾을 대상이 없습니다.")
    return RepickSlot.TARGET


def target_at(step: Step, slot: RepickSlot) -> TargetLocator | None:
    """그 자리의 지금 대상."""
    if slot is RepickSlot.ASSERTION_TARGET:
        return step.assertion.target if isinstance(step, AssertionStep) else None
    if slot is RepickSlot.DROP_TARGET:
        return step.drop_target if isinstance(step, DragStep) else None
    return getattr(step, "target", None)


def check_refindable(step: Step, failure_code: str | None) -> RepickSlot:
    """다시 찾기를 시작할 수 있는가 (FR-011 · api-contract §1). 서버가 다시 확인한다."""
    slot = refind_slot(step)
    if failure_code not in REFINDABLE_CODES:
        raise RefindRefused(
            "이 Step 은 요소를 찾지 못해 실패한 것이 아닙니다. 직접 편집하거나 다시 녹화하세요."
        )
    return slot


def make_proposal(
    step: Step,
    slot: RepickSlot,
    new_target: TargetLocator,
    new_frame_url: str | None,
    reason: str,
) -> RefindProposal:
    """제안을 만든다. **확보된 후보가 없으면 만들지 않는다** (FR-017).

    「값이 있는 후보」가 아니라 「검증을 통과한 후보」를 센다 — 여러 요소를 가리키는 후보만
    있으면 그 제안을 수락해도 재실행이 다시 모호함으로 실패한다.
    """
    if new_target.usable_candidate_count() < 1:
        raise RefindRefused(
            "그 요소는 확실히 다시 찾을 수 있는 후보가 없습니다(모두 여러 요소에 걸리거나 "
            "검증 실패). 다른 요소를 고르거나 report_blocked 로 알리세요."
        )
    return RefindProposal(
        step_id=step.id,
        slot=slot,
        old_target=target_at(step, slot),
        new_target=new_target,
        new_frame_url=new_frame_url,
        reason=" ".join(reason.split())[:300],
    )


def apply_proposal(steps: list[Step], proposal: RefindProposal) -> list[Step]:
    """수락 — 그 Step 의 대상만 바꾼 목록 (FR-020·FR-023).

    사람의 다시 집기와 **같은 함수**(`apply_repick`)를 지난다. 그래서 수락한 Step 은 사람이
    다시 집은 Step 과 형식에서 구별되지 않는다 (원칙 I). 표시 이름·값·의도·기댓값은 그대로다.
    """
    out: list[Step] = []
    found = False
    for step in steps:
        if step.id == proposal.step_id:
            step = apply_repick(step, proposal.slot, proposal.new_target, proposal.new_frame_url)  # type: ignore[assignment]  # noqa: PLW2901
            found = True
        out.append(step)
    if not found:
        raise RefindRefused(f"{proposal.step_id} 을 찾을 수 없습니다.")
    return out


def history_entry(
    proposal: RefindProposal, origin: str, at: datetime | None = None
) -> dict[str, Any]:
    """이력 한 건 (data-model §5). **묘사 문자열만** 담는다 — 값·화면·대화는 없다 (FR-028)."""
    return {
        "at": (at or datetime.now(UTC)).isoformat(timespec="seconds"),
        "step_id": proposal.step_id,
        "slot": proposal.slot.value,
        "origin": origin,
        "old_description": proposal.old_description,
        "new_description": proposal.new_description,
    }
