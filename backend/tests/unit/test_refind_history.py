"""다시 찾기 이력 파일. 029 FR-024~FR-026 · data-model §5."""

from __future__ import annotations

import pathlib

from itb.storage.refind_history import (
    MAX_ENTRIES,
    append_history,
    history_path,
    read_history,
)


def _entry(n: int) -> dict[str, str]:
    return {
        "at": f"2026-12-21T10:00:{n % 60:02d}+00:00",
        "step_id": f"step-{n:02d}",
        "slot": "target",
        "origin": "run",
        "old_description": "버튼 「지우기」",
        "new_description": "버튼 「초기화」",
    }


def test_a_corrupt_history_does_not_block_accepting_and_the_file_stays_bounded(
    tmp_path: pathlib.Path,
) -> None:
    """잡는 결함: 손상된 이력이 수락을 막거나 덮어써 사라지고, 이력이 끝없이 커진다."""
    history_path(tmp_path).write_text("{ 손상", encoding="utf-8")
    assert read_history(tmp_path) == []

    for n in range(MAX_ENTRIES + 5):
        append_history(tmp_path, _entry(n))

    assert (tmp_path / "refind-history.json.bak").read_text(encoding="utf-8") == "{ 손상"
    entries = read_history(tmp_path)
    assert len(entries) == MAX_ENTRIES
    assert entries[-1]["step_id"] == f"step-{MAX_ENTRIES + 4:02d}", "최근 것이 남는다"
