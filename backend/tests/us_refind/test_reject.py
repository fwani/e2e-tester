"""거절하면 원래대로 둔다. 029 US2 · FR-021·FR-027 · SC-003."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.excel_support import repo_of
from tests.us2_support import record_login, stop_quietly
from tests.us4_support import failing_driver, install_driver, observe
from tests.us_refind.support import break_click_target, open_refind, refind_named
from tests.us_rerecord.support import wait_for_state

pytestmark = pytest.mark.browser


def _definition_bytes(client: TestClient, test_id: str) -> bytes:
    repo = repo_of(client)
    return repo.test_path(repo.read_test(test_id)).read_bytes()


def test_reject_leaves_the_definition_byte_identical(
    keyed_client: TestClient, fixture_app: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """잡는 결함: 거절했는데 정의가 달라지거나, 세션이 도착점을 떠난다 (SC-003)."""
    test_id = record_login(keyed_client, fixture_app)
    step_id = break_click_target(keyed_client, test_id)
    before = _definition_bytes(keyed_client, test_id)

    install_driver(monkeypatch, [observe(), refind_named("로그인")])
    sid = open_refind(keyed_client, test_id, step_id)
    try:
        arrival = keyed_client.get(f"/api/sessions/{sid}").json()["current_step_index"]
        keyed_client.post(f"/api/sessions/{sid}/chat", json={"text": "다시 찾아 주세요."})
        wait_for_state(keyed_client, sid, {"paused"})
        assert keyed_client.get(f"/api/sessions/{sid}").json()["refind"]["proposal"] is not None

        view = keyed_client.post(f"/api/sessions/{sid}/refind/reject")
        assert view.status_code == 200, view.text
        assert view.json()["refind"] is None
        assert view.json()["state"] == "paused"
        assert view.json()["current_step_index"] == arrival
        assert _definition_bytes(keyed_client, test_id) == before
    finally:
        stop_quietly(keyed_client, sid)


def test_an_ai_error_closes_the_refind_like_a_reject(
    keyed_client: TestClient, fixture_app: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """잡는 결함: AI 오류 뒤 다시 찾기가 열린 채 남아 편집·저장이 계속 잠긴다 (FR-027)."""
    from itb.authoring import agent as agent_mod

    test_id = record_login(keyed_client, fixture_app)
    step_id = break_click_target(keyed_client, test_id)
    before = _definition_bytes(keyed_client, test_id)

    monkeypatch.setattr(agent_mod, "_sdk_driver", failing_driver(RuntimeError("모델 오류")))
    sid = open_refind(keyed_client, test_id, step_id)
    try:
        keyed_client.post(f"/api/sessions/{sid}/chat", json={"text": "다시 찾아 주세요."})
        view = wait_for_state(keyed_client, sid, {"paused"})
        assert view["refind"] is None
        assert _definition_bytes(keyed_client, test_id) == before
    finally:
        stop_quietly(keyed_client, sid)


def test_stopping_the_session_closes_the_refind_like_a_reject(
    keyed_client: TestClient, fixture_app: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """잡는 결함: 종료한 세션에 다시 찾기가 남아 저장이 잠기고 종료 뒤에도 수락된다 (FR-027)."""
    test_id = record_login(keyed_client, fixture_app)
    step_id = break_click_target(keyed_client, test_id)
    before = _definition_bytes(keyed_client, test_id)

    install_driver(monkeypatch, [observe(), refind_named("로그인")])
    sid = open_refind(keyed_client, test_id, step_id)
    try:
        keyed_client.post(f"/api/sessions/{sid}/chat", json={"text": "다시 찾아 주세요."})
        wait_for_state(keyed_client, sid, {"paused"})
        assert keyed_client.get(f"/api/sessions/{sid}").json()["refind"]["proposal"] is not None

        stopped = keyed_client.post(f"/api/sessions/{sid}/stop")
        assert stopped.status_code == 200, stopped.text
        assert stopped.json()["refind"] is None
        assert keyed_client.post(f"/api/sessions/{sid}/refind/accept").status_code == 409
        assert _definition_bytes(keyed_client, test_id) == before
    finally:
        stop_quietly(keyed_client, sid)
