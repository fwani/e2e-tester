"""029 다시 찾기 통합 검사 공용 도구.

「화면 코드가 바뀌어 대상을 못 찾는다」를 **정의 쪽에서** 만든다 — 저장된 클릭 Step 의 대상을
없는 요소로 바꾸고, 마지막 결과에 `ELEMENT_NOT_READY` 를 남긴다. 실패하는 재실행을 한 번 더
돌리는 것과 결과가 같고, 그 경로(러너의 실패 분류)는 이 기능의 검사 대상이 아니다.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from itb.domain.error import ErrorCode
from itb.domain.locator import Candidate, CandidateStatus, TargetLocator
from itb.domain.run_result import Outcome, RunResult, StepOutcome, StepResult
from tests.excel_support import repo_of
from tests.us4_support import Action
from tests.us_rerecord.support import wait_for_state

GONE = TargetLocator(
    css=Candidate(value="#submit-before-redesign", status=CandidateStatus.VERIFIED),
    context="로그인 폼",
)


def break_click_target(client: TestClient, test_id: str) -> str:
    """마지막 클릭 Step 의 대상을 없는 요소로 바꾸고 그 Step 이 못 찾고 실패한 결과를 남긴다."""
    repo = repo_of(client)
    test = repo.read_test(test_id)
    index = max(i for i, st in enumerate(test.steps) if st.type.value == "click")
    broken = test.steps[index].model_copy(update={"target": GONE})
    steps = [*test.steps[:index], broken, *test.steps[index + 1 :]]
    repo.write_test(test.model_copy(update={"steps": steps}))
    now = datetime.now(UTC)
    repo.write_result(
        RunResult(
            test_id=test_id,
            outcome=Outcome("fail"),
            started_at=now,
            finished_at=now,
            total_ms=10,
            passed_count=index,
            total_count=len(steps),
            browser="chromium",
            steps=[
                StepResult(
                    step_id=st.id,
                    index=i,
                    label=st.label,
                    outcome=StepOutcome.PASS if i < index else StepOutcome.FAIL,
                    error_code=ErrorCode.ELEMENT_NOT_READY if i == index else None,
                )
                for i, st in enumerate(steps[: index + 1])
            ],
        )
    )
    return broken.id


def open_refind(client: TestClient, test_id: str, step_id: str) -> str:
    resp = client.post(
        "/api/sessions",
        json={"mode": "refind", "test_id": test_id, "refind_step_id": step_id},
    )
    assert resp.status_code == 201, resp.text
    sid = str(resp.json()["session_id"])
    wait_for_state(client, sid, {"paused"})
    return sid


def refind_named(name: str) -> Action:
    """관찰 결과에서 이름이 같은 요소를 다시 찾을 대상으로 지목한다 (가짜 모델의 판단)."""

    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        for element in state.get("elements") or []:
            if (element.get("name") or "") == name:
                ref = element["element_ref"]
                return ("refind_target", {"element_ref": ref, "reason": "이름이 같다"})
        raise AssertionError(f"관찰 결과에 {name} 이 없다")

    return action
