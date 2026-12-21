"""다시 찾기의 범위 (029 FR-011·FR-014·FR-017, T022).

잡는 결함: 다시 찾기가 범위를 벗어난다 — 대상 하나가 아닌 다른 Step 을 바꾸거나, Step 을
만들거나, 다시 모호해질 후보로 제안을 만들거나, 요소 찾기 실패가 아닌 Step 에서 열린다.
"""

from __future__ import annotations

import pytest

from itb.authoring.refind import (
    RefindRefused,
    apply_proposal,
    check_refindable,
    make_proposal,
)
from itb.authoring.tools import RefindToolbox
from itb.domain.locator import Candidate, CandidateStatus, TargetLocator
from itb.domain.step import ClickStep, Step
from itb.recording.repick import RepickSlot


def _loc(css: str, status: CandidateStatus = CandidateStatus.VERIFIED) -> TargetLocator:
    return TargetLocator(css=Candidate(value=css, status=status))


def _steps() -> list[Step]:
    return [
        ClickStep(id="step-01", label="검색", intent="검색한다", target=_loc("#search")),
        ClickStep(
            id="step-02",
            label="지우기 클릭",
            intent="검색 조건을 초기화한다",
            target=_loc("#clear"),
        ),
    ]


def test_ambiguous_only_candidates_make_no_proposal() -> None:
    step = _steps()[1]
    with pytest.raises(RefindRefused, match="후보가 없습니다"):
        make_proposal(step, RepickSlot.TARGET, _loc(".btn", CandidateStatus.AMBIGUOUS), None, "")


def test_accepting_changes_only_the_target_of_that_step() -> None:
    steps = _steps()
    proposal = make_proposal(
        steps[1], RepickSlot.TARGET, _loc("#reset"), None, "같은 영역의 초기화"
    )

    after = apply_proposal(steps, proposal)

    assert after[0] == steps[0]
    assert after[1].model_dump(exclude={"target", "frame_url"}) == steps[1].model_dump(
        exclude={"target", "frame_url"}
    )
    assert after[1].target == _loc("#reset")  # type: ignore[union-attr]


def test_only_element_lookup_failures_open_a_refind() -> None:
    step = _steps()[1]
    assert check_refindable(step, "ELEMENT_AMBIGUOUS") is RepickSlot.TARGET
    with pytest.raises(RefindRefused, match="요소를 찾지 못해 실패한 것이 아닙니다"):
        check_refindable(step, "STEP_FAILED")


async def test_refind_session_refuses_step_making_tools() -> None:
    made: list[object] = []

    async def on_step(step: object) -> None:  # pragma: no cover - 불리면 실패
        made.append(step)

    box = RefindToolbox(
        session=None,  # type: ignore[arg-type]
        executor=None,  # type: ignore[arg-type]
        allocate_step_id=lambda: "step-99",
        on_step=on_step,
    )
    for call in (box.click("e1", intent="누른다"), box.update_step("step-02", "label", "x")):
        assert "다시 찾기에서는" in (await call)["error"]
    assert made == []
