"""수락하면 그 Step 부터 이어서 실행된다. 029 US1 · FR-019·FR-020·FR-022.

quickstart 「손으로 확인」 2번의 자동판이다.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.us2_support import record_login, stop_quietly
from tests.us4_support import install_driver, observe
from tests.us_refind.support import GONE, break_click_target, open_refind, refind_named
from tests.us_rerecord.support import wait_for_state

pytestmark = pytest.mark.browser


def test_accepted_target_lets_the_run_continue_from_that_step(
    keyed_client: TestClient, fixture_app: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """잡는 결함: 수락한 대상으로 재실행이 통과하지 않거나, 대상 말고 다른 것이 바뀐다.

    제안이 있는 동안 저장이 잠기는 것(FR-022)도 같은 흐름에서 본다 — 잠기지 않으면 수락 전의
    정의가 디스크에 닿는다.
    """
    test_id = record_login(keyed_client, fixture_app)
    step_id = break_click_target(keyed_client, test_id)
    before = keyed_client.get(f"/api/tests/{test_id}").json()["steps"]

    install_driver(monkeypatch, [observe(), refind_named("로그인")])
    sid = open_refind(keyed_client, test_id, step_id)
    try:
        assert (
            keyed_client.post(
                f"/api/sessions/{sid}/chat", json={"text": "이 Step 의 대상을 다시 찾아 주세요."}
            ).status_code
            == 200
        )
        wait_for_state(keyed_client, sid, {"paused"})
        refind = keyed_client.get(f"/api/sessions/{sid}").json()["refind"]
        assert refind is not None and refind["proposal"] is not None, refind
        assert keyed_client.post(f"/api/sessions/{sid}/save", json={"name": "x"}).status_code == 409

        accepted = keyed_client.post(f"/api/sessions/{sid}/refind/accept")
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["history_saved"] is True

        after = keyed_client.get(f"/api/tests/{test_id}").json()["steps"]
        changed = [i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b]
        target_index = next(i for i, st in enumerate(after) if st["id"] == step_id)
        assert changed == [target_index], "대상 Step 하나만 바뀌어야 한다"
        assert after[target_index]["target"] != GONE.model_dump(mode="json", exclude_none=True)
        assert after[target_index]["label"] == before[target_index]["label"]

        assert keyed_client.post(f"/api/sessions/{sid}/resume").status_code == 200
        wait_for_state(keyed_client, sid, {"completed", "failed"})
        result = keyed_client.get(f"/api/tests/{test_id}/result").json()
        assert result["outcome"] == "pass", result
        history = keyed_client.get(f"/api/tests/{test_id}/refind-history").json()["entries"]
        assert [e["step_id"] for e in history] == [step_id]
    finally:
        stop_quietly(keyed_client, sid)
