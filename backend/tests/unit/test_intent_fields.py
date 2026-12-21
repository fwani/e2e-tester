"""Step 의도·요소 맥락 — 정의 형식의 하위 호환 (029 FR-006, T002).

잡는 결함: 이 기능 이전에 저장된 정의가 읽히지 않거나, 다시 저장하면 파일이 바뀌어
git diff 가 모든 Step 에 `intent: null` 을 더한다.
"""

from __future__ import annotations

import pathlib

import pytest
from pydantic import ValidationError

from itb.domain.locator import TargetLocator
from itb.domain.step import ClickStep
from itb.domain.test_case import Test
from itb.storage.yaml_io import dump_model, load_model

LEGACY = """\
id: TC-001
name: 검색 초기화
authoring_mode: record
start_url: http://127.0.0.1:4300/login.html
steps:
- type: click
  id: step-01
  label: 지우기 클릭
  target:
    role: button
    accessible_name: 지우기
"""


def test_legacy_definition_resaves_without_new_keys(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "TC-001.yaml"
    path.write_text(LEGACY, encoding="utf-8")
    test = load_model(path, Test)

    step = test.steps[0]
    assert isinstance(step, ClickStep)
    assert step.intent is None
    assert step.target.context is None

    dump_model(path, test)
    text = path.read_text(encoding="utf-8")
    assert "intent" not in text
    assert "context" not in text


def test_intent_and_context_round_trip(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "TC-001.yaml"
    path.write_text(LEGACY, encoding="utf-8")
    test = load_model(path, Test)
    step = test.steps[0]
    new = step.model_copy(
        update={
            "intent": "검색 조건을 초기화한다",
            "target": step.target.model_copy(update={"context": "검색 조건 › 지우기"}),
        }
    )
    dump_model(path, test.model_copy(update={"steps": [new]}))

    again = load_model(path, Test).steps[0]
    assert again.intent == "검색 조건을 초기화한다"
    assert again.target.context == "검색 조건 › 지우기"


@pytest.mark.parametrize("bad", ["두 줄\n의도", "가" * 201])
def test_intent_rejects_newlines_and_overlength(bad: str) -> None:
    with pytest.raises(ValidationError):
        ClickStep(
            id="step-01",
            label="클릭",
            intent=bad,
            target=TargetLocator(role="button", accessible_name="지우기"),
        )


def test_blank_intent_means_none() -> None:
    step = ClickStep(
        id="step-01",
        label="클릭",
        intent="   ",
        target=TargetLocator(role="button", accessible_name="지우기"),
    )
    assert step.intent is None
