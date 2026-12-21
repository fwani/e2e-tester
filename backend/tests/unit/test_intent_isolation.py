"""의도·요소 맥락이 실행으로 새지 않는다 (029 FR-002 · SC-007, T006).

잡는 결함: 실행기나 후보 해석이 `intent`·`context` 를 읽어, 의도 문장에 따라 재실행 결과가
달라진다 — 헌법 원칙 II(결정적 재실행)를 어기는 부가 정보 의존.

**헌법 Gate 3 이 허용하는 원칙 가드다.** 결과 검사(의도 있음/없음 재실행 비교)는 의도를
읽는 새 분기가 실행되지 않는 한 통과해 버린다. 그래서 `test_mismatch_isolation.py` 와 같이
소스에서 이름의 부재를 고정한다. 생성기는 의도를 주석으로 실으므로 대상이 아니다.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

SRC = pathlib.Path(__file__).resolve().parents[2] / "src" / "itb"

GUARDED = ("execution/step_executor.py", "locator/strategy.py")
FORBIDDEN = ("intent", "context")


@pytest.mark.parametrize("relative", GUARDED)
def test_replay_never_reads_intent_or_context(relative: str) -> None:
    path = SRC / relative
    assert path.is_file(), f"{relative} 이 없다 — 옮겼다면 이 목록도 옮겨야 한다"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    reads = [
        node
        for node in ast.walk(tree)
        if (isinstance(node, ast.Attribute) and node.attr in FORBIDDEN)
        or (isinstance(node, ast.Constant) and node.value in FORBIDDEN)
    ]
    assert not reads, f"{relative} 이 의도·맥락을 읽는다 ({len(reads)}곳) — 원칙 II"
