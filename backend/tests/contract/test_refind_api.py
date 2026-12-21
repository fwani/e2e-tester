"""다시 찾기 시작의 경계. 029 FR-011 · contracts/api-contract.md §1.

**서버가 실패 코드를 확인한다** — 화면의 잠금만 믿지 않는다 (research R7). 브라우저를 띄우기
전에 거절해야 하므로 이 검사는 브라우저 없이 돈다.
"""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime

from fastapi.testclient import TestClient

from itb.domain.error import ErrorCode
from itb.domain.locator import Candidate, CandidateStatus, TargetLocator
from itb.domain.run_result import Outcome, RunResult, StepOutcome, StepResult
from itb.domain.step import ClickStep
from itb.domain.test_case import AuthoringMode, Test
from itb.storage.repository import ProjectRepository


def _project_with_failed_click(client: TestClient, code: ErrorCode) -> None:
    created = client.post(
        "/api/project/create",
        json={"name": "다시 찾기", "default_start_url": "http://127.0.0.1:1/"},
    )
    assert created.status_code == 201, created.text
    repo = ProjectRepository.open(pathlib.Path(created.json()["root"]))
    target = TargetLocator(
        css=Candidate(value="#clear", status=CandidateStatus.VERIFIED)
    )
    repo.write_test(
        Test(
            id="TC-001",
            name="지우기",
            authoring_mode=AuthoringMode.RECORD,
            start_url="http://127.0.0.1:1/",
            steps=[ClickStep(id="step-01", label="지우기 클릭", target=target)],
        )
    )
    now = datetime.now(UTC)
    repo.write_result(
        RunResult(
            test_id="TC-001",
            outcome=Outcome("fail"),
            started_at=now,
            finished_at=now,
            total_ms=10,
            passed_count=0,
            total_count=1,
            browser="chromium",
            steps=[
                StepResult(
                    step_id="step-01",
                    index=0,
                    label="지우기 클릭",
                    outcome=StepOutcome.FAIL,
                    error_code=code,
                    error_message="기댓값과 다릅니다",
                )
            ],
        )
    )


def test_refind_is_refused_when_the_step_did_not_fail_to_find_its_element(
    client: TestClient,
) -> None:
    """잡는 결함: 요소 찾기 실패가 아닌 Step 으로 다시 찾기 세션이 열린다 (FR-011).

    `STEP_FAILED` 는 검증 불일치 등이 섞인 코드다 — 대상을 바꿔도 고쳐지지 않는 실패에
    AI 가 다른 요소를 지목하면, 수락한 사람은 테스트가 고쳐졌다고 믿는다.
    """
    _project_with_failed_click(client, ErrorCode.STEP_FAILED)

    resp = client.post(
        "/api/sessions",
        json={"mode": "refind", "test_id": "TC-001", "refind_step_id": "step-01"},
    )

    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["error"]["code"] == ErrorCode.DEFINITION_INVALID.value
    assert "요소를 찾지 못해 실패한 것이 아닙니다" in body["error"]["message"]
