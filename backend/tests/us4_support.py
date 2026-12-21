"""US4~US6 (AI 작성) 테스트 공용 도구.

**자격 증명 없이 AI 경로 전체를 검증한다.** 갈아 끼우는 지점은 `AuthoringAgent` 의
`driver` 하나이며, 그 자리에 **대본대로 도구를 부르는 가짜 모델**을 넣는다.

가짜 모델이 부르는 것은 실제 도구 객체다(`tool.call(...)`). 그래서 검증되는 것이 도구
표면·후보 수집·Step 실행·컴파일·이벤트 발행까지 실제 경로 전부이고, 대체되는 것은
"다음에 무엇을 할지 정하는 판단" 뿐이다 — 그 판단만이 언어모델의 몫이다.

`itb.authoring.agent._sdk_driver` 를 monkeypatch 하는 이유는, API 라우터가 에이전트를
직접 조립하기 때문이다. 라우터에 테스트용 인자를 뚫으면 그 인자가 제품 코드에 남는다.

## ⚠️ 이 드라이버가 덮지 못하는 것 (025 T006)

**SDK 의 `messages` 처리는 여기서 검증되지 않는다.** 이 드라이버는 `_sdk_driver` 를 통째로
대체하므로, 실제 tool runner 가 이력을 어떻게 다루는지가 검증 범위 밖이다.

그 빈칸이 실제 결함을 가렸다. SDK 의 tool runner 는 넘겨받은 `messages` 를 복사해 자기
안에서만 늘리고 호출자의 리스트를 건드리지 않는다 — 그래서 한 턴의 관찰·동작·막힘·응답이
턴이 끝나는 순간 버려지고 있었다. 사용자는 「대화가 거듭될수록 AI 가 딴 일을 한다」로
겪었고, 검증은 전부 통과하고 있었다 (025 research R1).

**SDK 와의 계약은 `tests/contract/test_tool_runner_history.py` 가 따로 못 박는다.** 이
드라이버로 확인할 수 없는 성질을 여기서 확인하려 들지 말 것 — 그러면 통과하는 거짓 검증이
하나 더 늘 뿐이다.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

TERMINAL_STATES = frozenset({"completed", "failed", "stopped", "lost"})

# ─── 대본 ───────────────────────────────────────────────────────────────────

Action = Callable[[dict[str, Any]], tuple[str, dict[str, Any]] | None]
"""마지막 관찰 결과를 받아 (도구 이름, 인자) 를 돌려준다. None 이면 아무것도 하지 않는다."""


def observe(tab: int = 0) -> Action:
    def action(_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return ("observe_page", {"tab": tab})

    return action


def _pick(state: dict[str, Any], predicate: Callable[[dict[str, Any]], bool]) -> str:
    """관찰 결과에서 요소 참조를 고른다. 없으면 테스트를 명확한 사유로 실패시킨다."""
    for element in state.get("elements") or []:
        if predicate(element):
            return str(element["element_ref"])
    names = [(e.get("tag"), e.get("name")) for e in state.get("elements") or []]
    pytest.fail(f"관찰 결과에서 대상 요소를 찾지 못했다. 관찰된 요소: {names}")
    raise AssertionError  # pragma: no cover


def click_named(name: str) -> Action:
    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        ref = _pick(state, lambda e: (e.get("name") or "") == name)
        return ("click", {"element_ref": ref, "intent": f"{name} 누르기"})

    return action


def fill_named(name: str, value: str) -> Action:
    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        ref = _pick(state, lambda e: (e.get("name") or "") == name)
        return ("fill", {"element_ref": ref, "value": value, "intent": f"{name} 입력"})

    return action


def fill_password(value: str) -> Action:
    """비밀번호 유형 필드에 값을 넣는다. 민감 값 처리 경로를 지난다 (FR-082a)."""

    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        ref = _pick(state, lambda e: e.get("type") == "password")
        return ("fill", {"element_ref": ref, "value": value, "intent": "비밀번호 입력"})

    return action


def select_named(name: str, value: str) -> Action:
    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        ref = _pick(state, lambda e: (e.get("name") or "") == name)
        return ("select", {"element_ref": ref, "value": value, "intent": f"{name} 고르기"})

    return action


def assert_url_contains(value: str) -> Action:
    def action(_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return (
            "assert_condition",
            {"kind": "url", "value": value, "match": "contains"},
        )

    return action


def assert_text(
    value: str,
    match: str = "equals",
    ref_name: str | None = None,
    timeout_ms: int | None = None,
) -> Action:
    """텍스트 검증 (020). **기대값을 지시문에서 받은 그대로 넘긴다.**

    `ref_name` 을 주면 그 요소를, 주지 않으면 화면 전체를 대상으로 한다.

    `timeout_ms` 는 021 이 더했다. **실패할 것을 아는 검증에 짧게 준다** — 021 부터
    값 비교 검증이 제한 시간까지 기다리므로, 기본값(10초)으로 두면 일부러 실패시키는
    검증 하나마다 10초가 붙는다. 제품의 대기 동작을 되돌리는 것이 아니라 검증이 재는
    것과 무관한 시간을 없애는 것이다.
    """

    def action(state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        args: dict[str, Any] = {"kind": "text", "value": value, "match": match}
        if timeout_ms is not None:
            args["timeout_ms"] = timeout_ms
        if ref_name is not None:
            args["element_ref"] = _pick(state, lambda e: (e.get("name") or "") == ref_name)
            args["intent"] = f"{ref_name} 글자 확인"
        return ("assert_condition", args)

    return action


def navigate_to(url: str) -> Action:
    def action(_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return ("navigate", {"url": url})

    return action


def click_missing() -> Action:
    """존재하지 않는 참조로 클릭한다. 도구 실패 경로를 만든다."""

    def action(_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        return ("click", {"element_ref": "e-does-not-exist", "intent": "없는 요소 누르기"})

    return action


def report_blocked(
    reason: str = "삭제 메뉴를 찾을 수 없습니다.",
    question: str | None = None,
    kind: str | None = None,
) -> Action:
    """수행 불가 선언. `question` 을 주면 **사람에게 물으며** 막힌다 (2026-09-10).

    `kind="product_mismatch"` 면 **제품이 지시문과 다르게 동작해** 막힌 것이다 (020
    FR-023). 그때는 질문이 붙지 않는다.
    """

    def action(_state: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        args: dict[str, Any] = {"reason": reason}
        if question is not None:
            args["question"] = question
        if kind is not None:
            args["kind"] = kind
        return ("report_blocked", args)

    return action


# ─── 가짜 모델 ──────────────────────────────────────────────────────────────


class _FakeMessage:
    """모델 응답 한 건. `stop_reason` 과 `content` 만 흉내 낸다."""

    def __init__(self, text: str, stop_reason: str = "end_turn") -> None:
        self.stop_reason = stop_reason
        self.content = [_FakeText(text)]


class _FakeText:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


def scripted_driver(script: Sequence[Action], stop_reason: str = "end_turn") -> Callable[..., Any]:
    """대본대로 도구를 부르는 가짜 모델.

    한 동작마다 메시지 하나를 낸다 — 실제 tool runner 도 턴마다 메시지를 내므로, 에이전트
    루프가 **매 턴 상한·실패 선언을 확인하는지**를 이 구조가 검증한다.
    """

    def driver(tools: list[Any], _messages: list[Any], _config: Any) -> Any:
        by_name = {tool.name: tool for tool in tools}

        async def run() -> Any:
            state: dict[str, Any] = {}
            for action in script:
                planned = action(state)
                if planned is None:
                    continue
                name, kwargs = planned
                tool = by_name.get(name)
                if tool is None:  # pragma: no cover - 대본이 표면을 벗어났다
                    pytest.fail(f"도구 표면에 없는 도구를 불렀다: {name}")
                result = await tool.call(kwargs)
                if name == "observe_page" and isinstance(result, dict):
                    state = result
                yield _FakeMessage(f"{name} 을 수행했습니다.", stop_reason)
            yield _FakeMessage("지시를 끝냈습니다.", stop_reason)

        return run()

    return driver


def install_driver(
    monkeypatch: pytest.MonkeyPatch, script: Sequence[Action], stop_reason: str = "end_turn"
) -> None:
    """라우터가 조립하는 에이전트에 가짜 모델을 끼운다."""
    from itb.authoring import agent as agent_mod

    monkeypatch.setattr(agent_mod, "_sdk_driver", scripted_driver(script, stop_reason))


def failing_driver(exc: Exception) -> Callable[..., Any]:
    """호출 자체가 실패하는 모델. 자격 증명 오류·거부를 흉내 낸다 (FR-067)."""

    def driver(_tools: list[Any], _messages: list[Any], _config: Any) -> Any:
        async def run() -> Any:
            raise exc
            yield  # pragma: no cover - 도달하지 않는다

        return run()

    return driver


# ─── 대기 ───────────────────────────────────────────────────────────────────


def wait_for_event(
    events: list[tuple[str, dict]], event_type: str, timeout_s: float = 60.0
) -> dict[str, Any]:
    """특정 이벤트가 도착할 때까지 기다린다.

    폴링 대상이 세션 상태가 아니라 **이벤트**인 이유는, AI 경로의 종료가 상태 전이 없이도
    일어나기 때문이다 — `ai_error` 는 세션을 유지한다 (FR-067).
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        for kind, payload in events:
            if kind == event_type:
                return dict(payload)
        time.sleep(0.02)
    kinds = [k for k, _ in events]
    pytest.fail(f"{timeout_s}초 안에 {event_type} 이벤트가 오지 않았다. 받은 이벤트: {kinds}")
    raise AssertionError  # pragma: no cover


def start_ai_session(
    client: TestClient, fixture_app: str, instruction: str, page: str = "login.html"
) -> str:
    """AI 작성 세션을 시작한다.

    `page` 는 **로그인 화면이 아닌 데서 시작하는 검증**을 위한 자리다 (2026-09-11). 기본값이
    있으므로 기존 호출은 그대로다 — 기본값을 지우면 대본 하나를 고치는 일이 스무 곳을
    고치는 일이 된다.
    """
    created = client.post(
        "/api/sessions",
        json={
            "mode": "ai",
            "start_url": f"{fixture_app}/{page}",
            "ai_instruction": instruction,
        },
    )
    assert created.status_code == 201, created.text
    return str(created.json()["session_id"])
