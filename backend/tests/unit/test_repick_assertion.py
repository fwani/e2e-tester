"""검증 Step 의 대상 다시 집기 (029 T018, SC-005).

잡는 결함: 검증 Step 의 대상을 바꾸면서 조건·기댓값·비교 방식·표시 이름·의도까지 바뀌어,
테스트가 확인하던 사실이 몰래 달라진다.
"""

from __future__ import annotations

import pytest

from itb.domain.assertion import Assertion, AssertionKind, MatchMode
from itb.domain.locator import Candidate, CandidateStatus, TargetLocator
from itb.domain.step import AssertionStep
from itb.recording.repick import RepickSlot, apply_repick


def _loc(css: str) -> TargetLocator:
    return TargetLocator(css=Candidate(value=css, status=CandidateStatus.VERIFIED))


def test_only_the_watched_element_changes() -> None:
    before = AssertionStep(
        id="step-04",
        label="합계 확인",
        intent="합계가 3건인지 확인한다",
        assertion=Assertion(
            kind=AssertionKind.TEXT,
            target=_loc("#old"),
            value="3건",
            match=MatchMode.CONTAINS,
        ),
    )

    after = apply_repick(before, RepickSlot.ASSERTION_TARGET, _loc("#new"), "http://x/")

    assert isinstance(after, AssertionStep)
    assert after.assertion.target == _loc("#new")
    assert after.assertion.model_dump(exclude={"target"}) == before.assertion.model_dump(
        exclude={"target"}
    )
    assert after.model_dump(exclude={"assertion", "frame_url"}) == before.model_dump(
        exclude={"assertion", "frame_url"}
    )


def test_assertion_without_an_element_is_refused() -> None:
    url_check = AssertionStep(
        id="step-05",
        label="주소 확인",
        assertion=Assertion(kind=AssertionKind.URL, value="/list", match=MatchMode.CONTAINS),
    )
    with pytest.raises(ValueError, match="요소를 보지 않아"):
        apply_repick(url_check, RepickSlot.ASSERTION_TARGET, _loc("#x"))
