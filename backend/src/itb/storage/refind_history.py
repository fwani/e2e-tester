"""다시 찾기 이력. 029 FR-024~FR-026 · data-model §5.

`.runs/<ID>/refind-history.json` 에 **수락한 것만** 덧붙인다. 묘사 문자열만 담는다 — 값·화면·대화는
없다 (FR-028). 테스트 식별자는 파일 위치가 대신하므로, 이동·삭제·휴지통이 `.runs/<ID>` 와 함께
이 파일을 데려간다 (FR-026).

## 손상을 덮어쓰지 않는다

읽을 수 없으면 「이력 없음」으로 보인다. 다음 수락 때 손상 파일을 `.bak` 으로 옮기고 새로
쓴다 — 바로 덮어쓰면 사람이 손으로 살릴 수 있었던 기록이 사라진다.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
from typing import Any

from itb.storage.atomic import write_text

HISTORY_FILE = "refind-history.json"
HISTORY_VERSION = 1
MAX_ENTRIES = 50
"""최근 50건 (data-model §5). 오래된 것부터 버린다."""

_KEYS = ("at", "step_id", "slot", "origin", "old_description", "new_description")


def history_path(run_dir: pathlib.Path) -> pathlib.Path:
    return run_dir / HISTORY_FILE


def _parse(path: pathlib.Path) -> list[dict[str, str]] | None:
    """읽은 항목. 파일이 없으면 빈 목록, **손상이면 `None`**."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        return None
    out: list[dict[str, str]] = []
    for raw in data["entries"]:
        if not isinstance(raw, dict) or not all(isinstance(raw.get(k), str) for k in _KEYS):
            return None
        out.append({k: raw[k] for k in _KEYS})
    return out


def read_history(run_dir: pathlib.Path) -> list[dict[str, str]]:
    """저장된 순서(오래된 것부터). 없거나 손상이면 빈 목록."""
    return _parse(history_path(run_dir)) or []


def append_history(run_dir: pathlib.Path, entry: dict[str, Any]) -> None:
    """한 건 덧붙인다. 실패하면 `OSError` — 호출자가 「이력을 남기지 못함」으로 알린다."""
    path = history_path(run_dir)
    entries = _parse(path)
    if entries is None:
        # 손상 — 옮겨 두고 새로 시작한다.
        with contextlib.suppress(OSError):
            path.replace(path.with_suffix(".json.bak"))
        entries = []
    entries.append({k: str(entry[k]) for k in _KEYS})
    run_dir.mkdir(parents=True, exist_ok=True)
    write_text(
        path,
        json.dumps(
            {"version": HISTORY_VERSION, "entries": entries[-MAX_ENTRIES:]},
            ensure_ascii=False,
            indent=2,
        ),
    )
