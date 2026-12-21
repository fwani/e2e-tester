"""도구 표면과 Step 종류의 1:1 대응. FR-086·research R5 (T106).

**이 테스트가 원칙 I 의 에이전트 쪽 증거다.** 도구가 Step 종류와 1:1 이면 "AI 결과를
결정적 Step 으로 컴파일"(FR-061)이 별도 변환이 아니라 기록의 부산물이 되고, 컴파일 단계에서
표현 불가능한 동작을 만나 실패하는 경우가 원리적으로 없다.

대응이 깨지는 방향은 둘이다.

1. **Step 종류가 늘었는데 도구가 없다** — 사람은 만들 수 있는데 AI 는 못 만든다.
   Step 종류가 8종이 된 뒤(T161) 실제로 이 상태였고 T163 이 회복했다.
2. **도구가 늘었는데 Step 이 없다** — 성공한 동작을 저장할 수 없다. `execute_javascript`
   가 그 예이며, 그래서 두지 않는다 (FR-086).

두 방향을 모두 고정한다. 자격 증명이 필요하지 않다 — 표면을 검사할 뿐이다.
"""

from __future__ import annotations

import inspect

from itb.authoring.tools import STEP_PRODUCING_TOOLS, TOOL_NAMES, BrowserToolbox

FORBIDDEN_TOOL_HINTS = (
    "execute_javascript",
    "eval",
    "evaluate",
    "shell",
    "exec",
    "screenshot_click",
    "request",
)
"""두어서는 안 되는 도구의 이름 조각.

`execute_javascript` 는 표현할 수 있는 Step 이 없고 FR-086(브라우저 조작 범위를 넘는 동작
금지)에도 걸린다. 셸 실행은 헌법 §보안이 금지한다.
"""


def test_hover_and_drag_are_covered() -> None:
    """T163 — hover·drag 가 도구 표면에 있다.

    이 둘이 없으면 plan.md 원칙 I 게이트의 PASS 근거("도구 표면이 Step 종류와 1:1")가
    참이 아니고, T113 컴파일러가 그 근거에 의존한다.
    """
    assert "hover" in STEP_PRODUCING_TOOLS
    assert "drag" in STEP_PRODUCING_TOOLS


def test_toolbox_implements_every_declared_tool() -> None:
    """선언한 도구 이름마다 실제 메서드가 있다.

    목록과 구현이 갈리면 SDK 에 넘긴 스키마와 실행되는 코드가 달라진다.
    """
    for name in TOOL_NAMES:
        method = getattr(BrowserToolbox, name, None)
        assert method is not None, f"도구 {name} 의 구현이 없다"
        assert inspect.iscoroutinefunction(method), f"{name} 은 async 여야 한다"


def test_no_arbitrary_execution_tool_exists() -> None:
    """FR-086 — 임의 실행 도구가 없다. **부재를 테스트로 고정한다.**"""
    for name in TOOL_NAMES:
        for hint in FORBIDDEN_TOOL_HINTS:
            assert hint not in name, f"금지된 도구가 표면에 있다: {name}"

    surface = {
        name
        for name, value in vars(BrowserToolbox).items()
        if inspect.iscoroutinefunction(value) and not name.startswith("_")
    }
    assert surface == set(TOOL_NAMES), (
        f"선언되지 않은 공개 도구가 있다: {surface - set(TOOL_NAMES)}"
    )


async def test_element_tools_refuse_to_act_without_an_intent() -> None:
    """잡는 결함: AI 가 의도 없이 요소 Step 을 만들어, 화면이 바뀐 뒤 다시 찾을 근거가 없다.

    029 FR-001·SC-006. 거절은 실패 계수에 들지 않는다 — 형식 오류이지 조작 실패가 아니다.
    요소 조작은 하나의 공통 경로(`_act_on_element`)를 지나므로 대표로 둘만 본다: 그 경로를
    지나는 `click`, 그 전에 민감 값을 봉인할 수 있는 `fill`.
    """
    made: list[object] = []

    async def on_step(step: object) -> None:  # pragma: no cover - 불리면 실패
        made.append(step)

    box = BrowserToolbox(
        session=None,  # type: ignore[arg-type]
        executor=None,  # type: ignore[arg-type]
        allocate_step_id=lambda: "step-99",
        on_step=on_step,
    )

    for call in (box.click("e1"), box.fill("e1", "값", intent="  ")):
        result = await call
        assert "intent" in result["error"]
    assert made == []
    assert box.limits.failures_by_element == {}
