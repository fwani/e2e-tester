"""테스트 목록·조회·이름 변경·삭제·결과. FR-002~FR-007·FR-016·FR-050~FR-058."""

from __future__ import annotations

import contextlib
import pathlib
import re
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from itb.api.errors import (
    ApiError,
    ErrorCode,
    bad_request,
    conflict,
    not_found,
    not_implemented,
)
from itb.api.state import AppState, get_state
from itb.domain.manual_step import (
    CloseTabSpec,
    ManualStepSpec,
    NavigateSpec,
    build_step,
)
from itb.domain.run_result import Outcome, RunResult, RunScope
from itb.domain.step import STEP_ID_PATTERN, Step
from itb.domain.test_case import (
    GROUP_PREFIX_MAX_LENGTH,
    GROUP_PREFIX_PATTERN,
    MAX_TEST_NUMBER,
    RESERVED_PREFIX,
    AuthoringMode,
    Test,
    Variable,
    derive_variables,
    is_valid_test_id,
    number_of,
    prefix_of,
    undefined_variable_references,
    variable_reference,
)
from itb.execution.step_edits import (
    FieldNotSupportedError,
    ReorderMismatchError,
    StepNotFoundError,
    ValueNotSupportedError,
    allocate_step_id,
    delete_step,
    insert_step,
    reorder_steps,
    update_step,
)
from itb.secrets.keys import load_public_or_none
from itb.secrets.readiness import assess
from itb.secrets.store import SecretStore
from itb.storage import test_moves, trash
from itb.storage.repository import (
    ProjectError,
    ProjectRepository,
    ResultUnreadableError,
)
from itb.storage.yaml_io import DefinitionError

router = APIRouter(prefix="/api/tests", tags=["tests"])

State = Annotated[AppState, Depends(get_state)]


class FailureSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_index: int
    message: str


class TestListRow(BaseModel):
    """`TestList` 화면 한 행 (FR-002·FR-005)."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    step_count: int
    authoring_mode: AuthoringMode
    outcome: Outcome | None = None
    last_run_at: str | None = None
    failure_summary: FailureSummary | None = None
    group_prefix: str = RESERVED_PREFIX
    """이 테스트가 속한 그룹의 접두어 (013 FR-438).

    **식별자에서 유도한다. 저장된 필드가 아니다** (013 data-model §3) — 소속을 별도
    필드로도 저장하면 접두어와 어긋날 수 있고, 어긋났을 때 어느 쪽이 맞는지 정할 근거가
    없다. 그룹 없는 테스트는 `TC` 다.
    """

    missing_secrets: list[str] = Field(default_factory=list)
    """값이 없어 **실행할 수 없는** 민감 변수 (019 FR-044).

    목록이 **누르기 전에** 보여 주기 위한 것이다. 누른 뒤에도 세션 생성이 같은 판정으로
    막지만, 그때는 사용자가 이미 기대를 갖고 눌렀다 — 공유받은 테스트를 처음 여는 사람에게
    그 차이가 크다.

    **행마다 조회를 따로 보내지 않는다.** 테스트 50건이면 요청이 51개가 되고, 목록이
    그리기도 전에 깜빡인다. 어차피 정의를 읽고 있으므로 여기서 함께 판정한다.
    """


class GroupSummary(BaseModel):
    """목록 위 그룹 띠가 그릴 것 (013 FR-440)."""

    model_config = ConfigDict(extra="forbid")

    prefix: str
    name: str | None
    """사람이 읽는 이름. 그룹 없음(`TC`)과 **정의가 없는 접두어**는 `null` 이다."""

    count: int
    """**걸러 보기를 적용하기 전** 개수다 (013 contracts §1).

    걸러 본 뒤에도 다른 그룹의 개수를 알아야 그리로 갈 수 있다.
    """


class TestCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    passed: int = Field(serialization_alias="pass")
    failed: int = Field(serialization_alias="fail")


class TestListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    counts: TestCounts
    groups: list[GroupSummary] = Field(default_factory=list)
    """테스트가 **있는** 그룹만 (013 FR-450). 비어 있는 그룹은 목록을 어지럽히지 않는다 —
    그룹을 고르는 자리(`GET /api/groups`)는 전부 싣는다."""

    tests: list[TestListRow]
    draft_count: int = 0
    """녹화되지 않은 초안 수 (014 FR-035).

    **초안 자체는 `tests` 에 섞지 않는다** (FR-027). 초안은 실행할 수 없으므로 목록의
    행과 같은 것을 할 수 없고, 같은 배열에 두면 화면이 매번 갈라 봐야 한다. 수만 여기서
    알려 주고 목록은 `GET /api/drafts` 가 준다.
    """

    problems: list[str] = Field(default_factory=list)
    """읽을 수 없는 정의 파일의 사유. 깨진 파일 하나가 목록을 막지 않는다."""


class RenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


class DeleteTestsRequest(BaseModel):
    """복수 삭제 (013 FR-426·FR-432 · contracts/api-contract.md §3).

    **`DELETE` 에 본문을 싣지 않는다.** 프록시·클라이언트에 따라 벗겨지고, 쿼리에 실으면
    목록이 길 때 URL 길이에 걸리며 삭제 대상이 접근 로그에 남는다. `POST …:delete` 는
    011 이 Step 복수 삭제에서 정한 형태이고 이 저장소가 이미 쓴다.
    """

    model_config = ConfigDict(extra="forbid")

    test_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1)


class MoveTestsRequest(BaseModel):
    """복수 그룹 이동 (013 FR-448 · contracts/api-contract.md §4)."""

    model_config = ConfigDict(extra="forbid")

    test_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1)
    to_prefix: str = Field(pattern=GROUP_PREFIX_PATTERN, max_length=GROUP_PREFIX_MAX_LENGTH)
    """`TC` 를 주면 **그룹에서 뺀다.**"""


class MovedTestView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_id: str
    to_id: str
    name: str


class MoveTestsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    moved: list[MovedTestView]


class RenumberTestsResponse(BaseModel):
    """번호 재정렬 결과 (2026-09-10 사용자 보고 2번).

    **바뀌지 않은 것도 센다.** 「아무 일도 안 일어난 것처럼 보인다」와 「이미 정리되어
    있었다」는 사용자에게 완전히 다른 사실이고, 목록만 돌려주면 둘이 구별되지 않는다.
    """

    model_config = ConfigDict(extra="forbid")

    renumbered: list[MovedTestView]
    """실제로 식별자가 바뀐 것들. 이미 제자리였던 테스트는 들어 있지 않다."""

    unchanged: int
    """이미 제자리였던 테스트 수."""


class TrashedTestView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    trashed_to: str | None
    """옮겨진 자리. **이 값이 되돌리는 방법 전부다** (FR-437a).

    `None` 이면 요청 시점에 이미 없어서 옮길 것이 없었다 (FR-436).
    """


class DeleteTestsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: list[TrashedTestView]


@router.get("")
async def list_tests(
    state: State,
    q: Annotated[str | None, Query(max_length=200)] = None,
    group: Annotated[str | None, Query(max_length=8)] = None,
) -> TestListResponse:
    """목록. `q`(이름·식별자)와 `group`(접두어)이 **함께** 걸린다 (013 FR-441).

    `group=TC` 는 그룹 없음만, 생략하면 전부다.
    """
    repo = state.require_repository()
    tests, problems = repo.list_tests()
    defined = {g.prefix: g.name for g in repo.read_project().groups}

    # 판정에 쓸 재료를 **한 번만** 읽는다. 행마다 열면 파일을 N 번 읽는다.
    secrets = SecretStore(repo.paths.secrets_file)
    key_present = load_public_or_none(state.key_paths) is not None

    rows: list[TestListRow] = []
    passed = failed = 0
    for t in tests:
        # 목록에서는 깨진 결과 파일 하나가 전체를 막지 않게 사유만 모은다 (FR-087).
        result, problem = repo.try_read_result(t.id)
        if problem is not None:
            problems.append(problem)
        outcome = result.outcome if result else None
        if outcome is Outcome.PASS:
            passed += 1
        elif outcome is Outcome.FAIL:
            failed += 1

        summary: FailureSummary | None = None
        if result and result.outcome is Outcome.FAIL and result.failed_step_index is not None:
            failing = next(
                (s for s in result.steps if s.index == result.failed_step_index), None
            )
            summary = FailureSummary(
                step_index=result.failed_step_index,
                message=(failing.error_message if failing and failing.error_message else "실패"),
            )

        rows.append(
            TestListRow(
                id=t.id,
                name=t.name,
                step_count=len(t.steps),
                authoring_mode=t.authoring_mode,
                outcome=outcome,
                last_run_at=result.finished_at.isoformat() if result else None,
                failure_summary=summary,
                group_prefix=prefix_of(t.id),
                missing_secrets=assess(t, secrets, key_available=key_present).missing_secrets,
            )
        )

    # **걸러 보기 전에 센다** (013 contracts §1). 걸러 본 상태에서도 다른 그룹의 개수를
    # 보고 그리로 갈 수 있어야 한다.
    counts_by_group: dict[str, int] = {}
    for r in rows:
        counts_by_group[r.group_prefix] = counts_by_group.get(r.group_prefix, 0) + 1

    if group:
        rows = [r for r in rows if r.group_prefix == group]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r.name.lower() or needle in r.id.lower()]

    return TestListResponse(
        counts=TestCounts(total=len(tests), passed=passed, failed=failed),
        groups=[
            # 그룹 정의가 없는 접두어도 싣는다 — 사용자가 그룹을 지웠거나 파일을 손으로
            # 옮긴 경우다. 목록을 막지 않고 접두어를 이름 삼아 보여준다 (data-model §3).
            GroupSummary(prefix=prefix, name=defined.get(prefix), count=n)
            for prefix, n in sorted(counts_by_group.items())
        ],
        tests=rows,
        draft_count=repo.drafts.count(),
        problems=problems,
    )


@router.get("/{test_id}")
async def get_test(test_id: str, state: State) -> Test:
    repo = state.require_repository()
    try:
        return repo.read_test(test_id)
    except ProjectError as exc:
        raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc
    except DefinitionError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc


@router.patch("/{test_id}")
async def rename_test(test_id: str, body: RenameRequest, state: State) -> Test:
    repo = state.require_repository()
    try:
        test = repo.read_test(test_id)
    except ProjectError as exc:
        raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc
    updated = test.model_copy(update={"name": body.name})
    repo.write_test(updated)
    return updated


@router.delete("/{test_id}")
async def delete_test(test_id: str, state: State) -> TrashedTestView:
    """테스트 하나를 **휴지통으로 옮긴다** (013 FR-437 · contracts/api-contract.md §2).

    **204 를 버린 것이 이 계약의 핵심 변경이다.** 옮겨진 위치를 돌려주지 않으면 사용자는
    되돌릴 수 없고, 그러면 「파괴하지 않는다」는 결정이 사용자에게는 삭제와 구별되지 않는다.

    **복수 삭제와 뜻이 같아야 한다** (SC-632). 같은 이름의 조작이 개수에 따라 결과가
    달라지면 사용자는 「삭제」 하나를 두 가지로 배워야 한다.
    """
    repo = state.require_repository()
    _require_not_running(state, test_id)
    if not _exists(repo, test_id):
        # **이미 없는 것을 실패로 보고하지 않는다** (013 FR-436). 사용자가 원한 결과가
        # 이미 이루어져 있다 — 012 FR-420 이 프로젝트 삭제에서 정한 것과 같은 규칙이다.
        return TrashedTestView(id=test_id, name=test_id, trashed_to=None)

    try:
        trashed = trash.move_test_to_trash(repo, test_id)
    except OSError as exc:
        raise ApiError(500, ErrorCode.TEST_DELETE_FAILED, str(exc)) from exc

    return TrashedTestView(
        id=test_id, name=_name_of(repo, test_id, trashed), trashed_to=str(trashed.entry)
    )


@router.post(":delete")
async def delete_tests(body: DeleteTestsRequest, state: State) -> DeleteTestsResponse:
    """여러 테스트를 한 번에 휴지통으로 옮긴다 (013 FR-432 · api-contract §3).

    **전부 되거나 전부 안 되거나.** 순서 규약은 `storage/test_moves.py` 가 갖는다 —
    삭제와 그룹 이동이 그것을 공유하므로, 여기에 두면 두 벌이 되고 한쪽만 고치면 다른
    쪽에서 되돌림이 빠진다.

    실패를 **두 코드로 가른다**: `TEST_DELETE_FAILED` 는 되돌렸으므로 요청 전과 같고,
    `TEST_DELETE_PARTIAL` 은 되돌리지 못해 일부가 휴지통에 남아 있다. 사용자가 할 일이
    다르다 — 앞은 다시 시도하면 되고 뒤는 자리를 확인해야 한다.
    """
    repo = state.require_repository()
    if len(set(body.test_ids)) != len(body.test_ids):
        raise bad_request(ErrorCode.DEFINITION_INVALID, "같은 테스트가 두 번 들어 있습니다.")

    names = {tid: _name_of(repo, tid, None) for tid in body.test_ids}

    def validate(test_id: str) -> None:
        _require_not_running(state, test_id)

    # **이미 없는 것은 건너뛴다** (013 FR-436). 「고른 뒤 목록이 밖에서 바뀌었다」가
    # 실제 상황이고, 그때 나머지까지 막으면 사용자는 원인을 알 수 없다.
    #
    # FR-432(전부 되거나 전부 안 되거나)와 어긋나지 않는다 — 없는 것은 **지울 필요가
    # 없는 것**이지 실패가 아니다.
    targets = [tid for tid in body.test_ids if _exists(repo, tid)]

    try:
        moved = test_moves.run_all(
            targets,
            validate=validate,
            do=lambda tid: trash.move_test_to_trash(repo, tid),
            undo=lambda _tid, trashed: trash.restore_test(repo, trashed),
        )
    except test_moves.PartialFailureError as exc:
        raise ApiError(
            500,
            ErrorCode.TEST_DELETE_PARTIAL,
            exc.reason,
            {"stranded": [{"test": s.target, "where": s.where} for s in exc.stranded]},
        ) from exc
    except test_moves.AllOrNothingError as exc:
        raise ApiError(500, ErrorCode.TEST_DELETE_FAILED, exc.reason) from exc

    return DeleteTestsResponse(
        deleted=[
            TrashedTestView(id=t.test_id, name=names[t.test_id], trashed_to=str(t.entry))
            for t in moved
        ]
    )


@router.post(":move")
async def move_tests(body: MoveTestsRequest, state: State) -> MoveTestsResponse:
    """여러 테스트의 그룹을 바꾼다 (013 FR-446·FR-448 · api-contract §4).

    **이것은 표시를 고치는 조작이 아니라 자산을 옮기는 조작이다** — 정의 파일 이름과
    실행 산출물 디렉터리가 함께 움직인다. 그래서 삭제와 **같은 원자성 규약**을 쓴다.

    번호는 그대로다. 접두어만 바뀐다 (`USER-003` → `DATA-003`).
    """
    repo = state.require_repository()
    if len(set(body.test_ids)) != len(body.test_ids):
        raise bad_request(ErrorCode.DEFINITION_INVALID, "같은 테스트가 두 번 들어 있습니다.")
    _require_known_group(repo, body.to_prefix)

    def validate(test_id: str) -> None:
        _require_not_running(state, test_id)

    targets = [tid for tid in body.test_ids if _exists(repo, tid)]

    try:
        moved = test_moves.run_all(
            targets,
            validate=validate,
            do=lambda tid: test_moves.move_test_to_group(repo, tid, body.to_prefix),
            undo=lambda _tid, m: test_moves.move_test_back(repo, m),
        )
    except test_moves.PartialFailureError as exc:
        # **이동 전용 코드다** (013 converge T059). `TEST_DELETE_PARTIAL` 의 안내는
        # 「휴지통에 남아 있습니다」인데 이동 실패에서는 휴지통이 아니라 **새 그룹
        # 자리**에 있다 — 그 문구를 재사용하면 사용자를 없는 곳으로 보낸다.
        raise ApiError(
            500,
            ErrorCode.TEST_MOVE_PARTIAL,
            exc.reason,
            {"stranded": [{"test": s.target, "where": s.where} for s in exc.stranded]},
        ) from exc
    except test_moves.AllOrNothingError as exc:
        raise ApiError(500, ErrorCode.TEST_MOVE_FAILED, exc.reason) from exc

    return MoveTestsResponse(
        moved=[
            MovedTestView(from_id=m.from_id, to_id=m.to_id, name=m.name) for m in moved
        ]
    )


@router.post(":renumber")
async def renumber_tests(state: State) -> RenumberTestsResponse:
    """테스트 번호의 빈자리를 없애 `001`부터 다시 붙인다 (2026-09-10 사용자 보고 2번).

    번호는 만들 때 순서대로 늘어나지만 **지우면 빈자리가 남는다** — `001·002·005·009`.
    사용자가 원한 것은 그 상태를 `001·002·003·004` 로 맞추는 한 번의 조작이다.

    ## 무엇을 지키는가

    - **접두어는 그대로다.** 그룹 소속은 이 조작의 관심사가 아니다 (`:move` 가 그 일을
      한다). `USER-005` 는 `USER-003` 이 되지 `TC-003` 이 되지 않는다.
    - **상대 순서는 그대로다.** 지금 번호가 작은 것이 계속 작다. 순서를 바꾸는 조작이라면
      사용자는 어느 테스트가 어디로 갔는지 목록에서 찾아야 한다.
    - **그룹마다 1번부터 매긴다** (014 3차 요청 · FR-039a). 013 은 접두어를 넘어 `1..N`
      을 한 벌로 나눠 줬지만, 번호를 그룹마다 세게 되면서 정리도 그룹 단위여야 한다 —
      전체에 이어 붙이면 `USER` 가 1~5, `DATA` 가 6~9 가 되어 사용자가 「그룹마다
      1번부터」로 정한 뜻과 어긋난다.

    ## 왜 충돌하지 않는가

    **그룹 안에서** 지금 번호가 작은 순서로 `1..N` 을 주므로 새 번호는 언제나 옛 번호
    이하다. i번째를 처리하는 시점에 `1..i-1` 은 이미 새 번호가 됐고 나머지는 전부 옛
    번호(= `i` 초과)를 쓰고 있으므로 `i` 는 반드시 비어 있다. 그룹이 다르면 애초에 자리를
    다투지 않는다. 임시 이름을 거치는 두 걸음이 필요 없다.

    삭제·그룹 이동과 **같은 원자성 규약**을 쓴다 (`storage/test_moves.py`).
    """
    repo = state.require_repository()
    tests, problems = repo.list_tests()

    # **읽을 수 없는 정의가 있으면 하지 않는다.**
    #
    # `list_tests` 는 깨진 파일을 건너뛴다 — 목록 화면에서는 옳은 판단이지만(하나가
    # 전체를 막지 않는다) 여기서는 그것이 **번호를 겹치게 만든다.** 건너뛴 파일이 쓰던
    # 번호는 빈자리로 보이고, 그 자리에 다른 테스트가 들어가면 **같은 그룹 안에** 같은
    # 번호가 둘이 된다.
    #
    # 되돌림이 그것을 막아 주기는 한다 (`find_test_path` 가 걸려 전부 되돌린다). 그래도
    # 먼저 거절하는 이유는 사용자가 받는 문장이 다르기 때문이다 — 「옮기다 실패했다」가
    # 아니라 「이 파일을 먼저 고치세요」다.
    if problems:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            "읽을 수 없는 테스트 정의가 있어 번호를 다시 붙이지 않았습니다. "
            "그 파일을 먼저 고치거나 지우세요.",
            problems=problems,
        )

    # **그룹마다 따로 1번부터 매긴다** (014 3차 요청).
    #
    # 번호를 그룹마다 세게 됐으므로 정리도 그룹 단위여야 한다 — 프로젝트 전체에 이어
    # 붙이면 `USER` 가 1~5, `DATA` 가 6~9 가 되어 사용자가 「그룹마다 1번부터」로 정한
    # 뜻과 어긋난다.
    #
    # 그룹 안에서는 **지금 번호가 작은 순서**를 지킨다. 그래야 새 번호가 언제나 옛 번호
    # 이하가 되어, 옮기는 도중에 서로의 자리를 뺏지 않는다.
    by_prefix: dict[str, list[Test]] = {}
    for t in tests:
        by_prefix.setdefault(prefix_of(t.id), []).append(t)

    over = [p for p, group in by_prefix.items() if len(group) > MAX_TEST_NUMBER]
    if over:
        raise bad_request(
            ErrorCode.DEFINITION_INVALID,
            f"「{over[0]}」 그룹의 테스트가 {MAX_TEST_NUMBER}개를 넘어 번호를 다시 "
            "붙일 수 없습니다. 그룹을 나누세요.",
        )

    plan: list[tuple[str, str]] = []
    for prefix in sorted(by_prefix):
        ordered = sorted(by_prefix[prefix], key=lambda t: number_of(t.id))
        plan.extend(
            (t.id, f"{prefix}-{number:03d}") for number, t in enumerate(ordered, start=1)
        )
    targets = [(old, new) for old, new in plan if old != new]
    unchanged = len(plan) - len(targets)

    def validate(pair: tuple[str, str]) -> None:
        # **전부 먼저 본다.** 하나라도 실행 중이면 아무것도 건드리지 않는다 — 절반만
        # 정리된 번호는 사용자가 손으로 되돌려야 하는 상태다.
        _require_not_running(state, pair[0])

    try:
        moved = test_moves.run_all(
            targets,
            validate=validate,
            do=lambda pair: test_moves.rename_test_id(repo, pair[0], pair[1]),
            undo=lambda _pair, m: test_moves.move_test_back(repo, m),
        )
    except test_moves.PartialFailureError as exc:
        raise ApiError(
            500,
            ErrorCode.TEST_MOVE_PARTIAL,
            exc.reason,
            {"stranded": [{"test": st.target, "where": st.where} for st in exc.stranded]},
        ) from exc
    except test_moves.AllOrNothingError as exc:
        raise ApiError(500, ErrorCode.TEST_MOVE_FAILED, exc.reason) from exc

    # **카운터를 건드리지 않는다** (014 3차 요청 · 수렴 2회차).
    #
    # 번호를 그룹마다 세게 되면서 `next_test_number` 는 아무도 읽지 않는 값이 됐다
    # (`allocate_test_id` 가 그 사실을 적어 두고 있다). 그런데 여기서는 여전히
    # `len(plan) + 1` 을 쓰고 있었고, 그것은 **프로젝트 전체의 테스트 수**다.
    #
    # 그룹 둘이 600개씩인 프로젝트(FR-039 아래 적법하다)에서 번호를 정리하면 1201 이
    # 써진다. `Project.next_test_number` 는 `le=MAX_TEST_NUMBER`(999)이고 pydantic 에
    # `validate_assignment` 가 없어 **쓰기는 조용히 성공한 뒤**, 다음번에 그 파일을 읽는
    # 순간 검증에서 터진다 — 프로젝트가 열리지 않는다. 실측으로 재현했다.
    #
    # 읽지도 않는 값 때문에 사용자의 프로젝트를 못 열게 만들 이유가 없다.

    return RenumberTestsResponse(
        renumbered=[
            MovedTestView(from_id=m.from_id, to_id=m.to_id, name=m.name) for m in moved
        ],
        unchanged=unchanged,
    )


# ─── 013 공용 도우미 ────────────────────────────────────────────────────────


def _require_known_group(repo: ProjectRepository, prefix: str) -> None:
    """모르는 그룹으로 옮기지 않는다 (013 FR-446).

    `TC` 는 「그룹 없음」이므로 언제나 갈 수 있다 — 정의가 필요 없다.
    """
    if prefix == RESERVED_PREFIX:
        return
    if prefix not in {g.prefix for g in repo.read_project().groups}:
        raise not_found(ErrorCode.GROUP_NOT_FOUND, f"그런 그룹이 없습니다: {prefix}")


def _exists(repo: ProjectRepository, test_id: str) -> bool:
    """그 테스트가 지금 있는가 (013 FR-436).

    **없는 것을 오류로 만들지 않는다.** 고른 뒤 목록이 밖에서 바뀌는 일이 실제로 있고,
    그때 사용자가 원한 결과(「이 테스트가 목록에서 사라진다」)는 이미 이루어져 있다.

    식별자 형식이 틀린 것은 다르다 — 그것은 있을 수 없는 요청이므로 거절한다.
    """
    try:
        return repo.find_test_path(test_id) is not None
    except ProjectError as exc:
        raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc


def _require_not_running(state: AppState, test_id: str) -> None:
    """살아 있는 세션이 있으면 거절한다 (013 FR-433).

    **거절은 요청을 받지 않은 것과 같아야 한다** — 브라우저를 닫지 않는다 (헌법 원칙 III).
    판정은 이미 있는 `active_session_for_test` 를 쓴다. 새 목록을 만들면 상태가 늘 때
    한쪽이 빠진다.
    """
    if state.sessions.active_session_for_test(test_id) is not None:
        raise ApiError(
            409,
            ErrorCode.TEST_IN_USE,
            f"실행 중인 브라우저가 있어 「{test_id}」을(를) 정리할 수 없습니다.",
        )


def _name_of(repo: ProjectRepository, test_id: str, trashed: object) -> str:
    """표시 이름. **읽지 못해도 실패하지 않는다.**

    이름 하나를 못 읽는다고 삭제를 막으면 깨진 테스트일수록 지울 수 없어진다.
    """
    with contextlib.suppress(Exception):
        return repo.read_test(test_id).name
    return test_id


class RunResultView(RunResult):
    """실행 결과 + 보조 문맥 (005 FR-152).

    `RunResult` 를 그대로 확장하므로 기존 클라이언트가 읽던 필드는 모두 그대로다.
    """

    last_full_run: RunResult | None = None
    """최근 **전체** 실행 (005 FR-152).

    부분 실행 결과 화면이 "최근 전체 실행: 5 / 7 통과" 를 함께 보여주기 위한 것이다.
    이전에는 부분 실행이 전체 실행 결과를 덮어써서, 사용자는 `5 / 7` → `0 / 7` 을 보고
    "고치다 더 망가뜨렸다" 고 읽었다 (U-02).

    이번 실행이 전체이면 `None` 이다 — 같은 것을 두 번 보여줄 이유가 없다.
    """


@router.get("/{test_id}/result")
async def get_result(test_id: str, state: State) -> RunResultView:
    """최근 실행 결과.

    **"결과 없음" 과 "결과를 읽을 수 없음" 을 구분한다.** 손상된 파일을 없는 것처럼
    보고하면 사용자는 방금 한 실행이 사라진 줄 안다 (FR-087, 헌법 §보안).
    """
    repo = state.require_repository()
    try:
        result = repo.read_result(test_id)
    except ResultUnreadableError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    if result is None:
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            f"{test_id} 의 실행 결과가 없습니다. 먼저 실행하세요.",
        )
    # 005 FR-152 — 부분 실행일 때만 최근 전체 실행을 함께 준다.
    #
    # 보조 표시가 없어도 주 결과는 온다. `read_full_result` 는 읽기 실패를 예외로 만들지
    # 않는다 — 보조 때문에 결과를 못 보게 하면 고치려던 것보다 나쁘다.
    full = repo.read_full_result(test_id) if result.scope is RunScope.PARTIAL else None
    return RunResultView(**result.model_dump(), last_full_run=full)


_ARTIFACT_MEDIA_TYPE = {
    "screenshot": "image/png",
    "console": "text/plain; charset=utf-8",
    "network": "text/plain; charset=utf-8",
}


@router.get("/{test_id}/result/artifacts/{kind}")
async def get_artifact(
    test_id: str,
    kind: Literal["screenshot", "console", "network", "trace"],
    state: State,
) -> FileResponse:
    """산출물 **내용**을 돌려준다 — 경로가 아니다 (UX U-03).

    예전에는 ``{"kind", "path"}`` JSON 을 돌려줬다. 화면은 그 경로를 ``<img src>`` 에
    넣어 깨진 이미지를 그렸고, 로그 탭은 ``.runs/TC-001/console.log`` 라는 상대 경로 한
    줄만 보여줬다. 결과 화면의 나머지는 다 살아 있는데 눈으로 확인하는 증거만 전부
    죽어 있었다. 사용자는 프로젝트 폴더 절대 경로를 따로 기억해 파인더로 찾아야 했다.
    """
    repo = state.require_repository()
    if kind == "trace":
        # MVP 미지원. `TRACE` 탭은 비활성으로 표시한다 (spec 디자인 차이 1).
        raise not_implemented(
            ErrorCode.NOT_SUPPORTED,
            "실행 추적(Trace)은 이번 범위에 없습니다. TRACE 탭은 비활성입니다.",
        )
    try:
        result = repo.read_result(test_id)
    except ResultUnreadableError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    if result is None:
        raise not_found(ErrorCode.TEST_NOT_FOUND, f"{test_id} 의 실행 결과가 없습니다.")
    mapping = {
        "screenshot": result.artifacts.failure_screenshot,
        "console": result.artifacts.console_log,
        "network": result.artifacts.network_log,
    }
    path = mapping[kind]
    if path is None:
        raise not_found(ErrorCode.TEST_NOT_FOUND, f"{kind} 산출물이 없습니다.")

    file = _artifact_file(repo.paths.root, path, kind)
    return FileResponse(file, media_type=_ARTIFACT_MEDIA_TYPE[kind])


def _artifact_file(root: pathlib.Path, path: str, what: str) -> pathlib.Path:
    """상대 경로를 실제 파일로 바꾸되 **프로젝트 밖은 거절한다**.

    결과 파일의 경로는 프로젝트 루트 기준 상대 경로다. 루트 밖을 가리키면 — 결과 파일이
    손으로 고쳐진 경우다 — 서빙하지 않는다 (FR-085 의 경계와 같은 이유).

    **011 이 함수로 뽑았다.** Step 별 화면 서빙이 같은 검사를 필요로 했고, 복제하면 한쪽만
    고쳐지는 날이 온다 — 그날 프로젝트 밖 파일이 나간다 (api-contract §3).
    """
    resolved = root.resolve()
    file = (
        (resolved / path).resolve()
        if not pathlib.Path(path).is_absolute()
        else pathlib.Path(path)
    )
    if resolved not in file.parents:
        raise bad_request(ErrorCode.INVALID_PATH, f"{what} 산출물 경로가 프로젝트 밖을 가리킵니다.")
    if not file.is_file():
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            f"{what} 산출물 파일이 없습니다: {path}",
            next_action="실행 산출물(.runs/)이 지워졌을 수 있습니다. 다시 실행하면 새로 남습니다.",
        )
    return file


@router.get("/{test_id}/result/steps/{index}/screenshot")
async def get_step_screenshot(test_id: str, index: int, state: State) -> FileResponse:
    """그 Step 이 끝난 시점의 화면 (011 FR-390 · api-contract §3).

    **`kind` 를 늘리지 않았다.** `GET …/result/artifacts/{kind}` 는 실행 전체에 하나씩인
    산출물을 위한 것이고 `kind` 별 media type 표가 그 전제 위에 있다. Step 별은 인덱스를
    갖는 다른 성질이라, `kind` 에 넣으면 인덱스를 실을 자리가 없다.

    **없음의 사유를 실어 보낸다** (FR-391·FR-396b). 「없습니다」만 돌려주면 화면은 민감 값
    때문에 남기지 않은 것과 촬영이 실패한 것을 구분할 수 없다.
    """
    repo = state.require_repository()
    if index < 0:
        raise bad_request(ErrorCode.DEFINITION_INVALID, "Step 번호는 0 이상이어야 합니다.")
    try:
        result = repo.read_result(test_id)
    except ResultUnreadableError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    if result is None:
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            f"{test_id} 의 실행 결과가 없습니다. 먼저 실행하세요.",
        )
    if index >= len(result.steps):
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            f"이 실행에는 Step 이 {len(result.steps)}개뿐입니다.",
        )

    step = result.steps[index]
    if step.screenshot is None:
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            step.screenshot_note or "이 Step 의 화면이 남아 있지 않습니다.",
            next_action="다시 실행하면 이 실행의 화면이 새로 남습니다.",
        )
    file = _artifact_file(repo.paths.root, step.screenshot, "화면")
    return FileResponse(file, media_type="image/png")


@router.get("/{test_id}/last-pass/{step_id}.png")
async def get_last_pass_screenshot(test_id: str, step_id: str, state: State) -> FileResponse:
    """그 Step 이 **마지막으로 통과했을 때의** 화면 (029 api-contract §5 · research R5).

    다시 찾기 비교 패널의 「옛 화면」이다. 없으면 404 — 화면이 「옛 화면 없음」으로 보인다.
    경로 조각은 **패턴으로 먼저 거른다** — 파일 경로를 만드는 값이라 순회를 막는다.
    """
    from itb.execution.artifacts import LAST_PASS_DIR  # noqa: PLC0415

    if not is_valid_test_id(test_id) or not re.fullmatch(STEP_ID_PATTERN, step_id):
        raise bad_request(ErrorCode.DEFINITION_INVALID, "테스트·Step 식별자 형식이 아닙니다.")
    repo = state.require_repository()
    file = repo.paths.run_dir(test_id) / LAST_PASS_DIR / f"{step_id}.png"
    if not file.is_file():
        raise not_found(
            ErrorCode.TEST_NOT_FOUND,
            "이 Step 이 통과했던 화면이 남아 있지 않습니다.",
        )
    return FileResponse(file, media_type="image/png")


class RefindHistoryEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: str
    step_id: str
    slot: str
    origin: str
    old_description: str
    new_description: str


class RefindHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[RefindHistoryEntry]
    """최신순 (029 api-contract §6). 파일이 없거나 손상이면 빈 목록."""


@router.get("/{test_id}/refind-history")
async def get_refind_history(test_id: str, state: State) -> RefindHistoryResponse:
    """다시 찾기 이력 (029 FR-025 · api-contract §6)."""
    from itb.storage.refind_history import read_history  # noqa: PLC0415

    if not is_valid_test_id(test_id):
        raise bad_request(ErrorCode.DEFINITION_INVALID, "테스트 식별자 형식이 아닙니다.")
    repo = state.require_repository()
    entries = read_history(repo.paths.run_dir(test_id))
    return RefindHistoryResponse(
        entries=[RefindHistoryEntry(**e) for e in reversed(entries)]
    )


# ─── 정의 편집 (006) ────────────────────────────────────────────────────────
#
# **왜 여기 있는가**: 저장된 테스트를 고치는 길이 세션에만 있었다. Step 을 바꾸는 API 가
# 전부 `/api/sessions/{id}/steps*` 이어서, 오탈자 하나를 고치려고 브라우저를 띄우고 대상
# 앱에 접속해야 했다 (006 E-08·E-09).
#
# **편집 규칙을 여기서 다시 만들지 않는다.** 연산은 `itb.execution.step_edits` 가 하고
# (그 모듈은 Playwright 를 임포트하지 않는다), 변수 파생은
# `itb.domain.test_case.derive_variables()` 가 한다. 세션 편집과 **같은 함수**다 —
# 두 벌이면 한쪽에서 규칙이 어긋난다 (006 research R2·R3·R5).
#
# **요청은 편집 결과가 아니라 편집 연산 목록이다.** 결과를 받으면 "어느 Step 종류가 값을
# 갖는가" 같은 판정이 화면으로 넘어가고, 그것이 두 번째 구현이 된다 (research R3).
#
# **언어모델을 부르지 않는다** (헌법 원칙 II, FR-210). 이 절의 어떤 경로도 작성(authoring)
# 계층에 닿지 않는다.


class UpdateStepOp(BaseModel):
    """Step 하나의 편집 가능한 필드를 고친다 (FR-183).

    **locator 관련 필드가 없는 것은 의도다.** 요소 후보는 살아 있는 페이지에서만 수집·검증
    되고(헌법 원칙 IV), 손으로 넣은 후보는 검증 상태를 얻을 수 없다. 그것을 `verified` 로
    적으면 거짓말이고, 아니면 조용히 무효인 편집이 된다 (FR-187 제외 결정, research R6).
    다시 집기는 살아 있는 세션의 `/steps/{id}/repick` 이 담당한다.

    **평문 민감 값을 받는 필드도 없다.** `value` 에는 참조(`{{NAME}}`)가 들어올 수 있을
    뿐이고, 실제 값은 비밀 값 엔드포인트가 다룬다 (FR-212·FR-215, research R10).
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["update"]
    step_id: str = Field(min_length=1, max_length=100)
    label: str | None = Field(default=None, min_length=1, max_length=200)
    value: str | None = Field(default=None, max_length=4000)
    timeout_ms: int | None = Field(default=None, ge=1, le=60_000)
    tab: int | None = Field(default=None, ge=0)
    url: str | None = Field(default=None, min_length=1, max_length=2000)
    assertion_value: str | None = Field(default=None, max_length=4000)
    clear_mismatch: bool = False
    """결함 후보 표시를 걷어낸다 (020 FR-027·FR-029).

    **불리언이고 `True` 일 때만 뜻이 있다.** 「표시를 붙인다」는 사람의 조작이 아니다 —
    어긋남은 작성 시점에 실제로 관찰된 사실이며, 손으로 만들 수 있게 두면 아무 때나
    「이건 원래 실패하던 거야」라고 적을 수 있다.

    표시와 기록이 **함께** 사라진다. 그것이 사용자 결정이다 (2026-09-28).
    """

    file_name: str | None = Field(default=None, min_length=1, max_length=255)
    """올릴 파일의 이름 (2026-09-09 · `upload` Step).

    세션 편집(`PATCH /sessions/{id}/steps/{step_id}`)과 **같은 칸을 갖는다.** 한쪽에만
    두면 「세션에서는 고칠 수 있는데 편집 화면에서는 못 고치는」 필드가 생기고, 006 이
    두 편집 경로를 하나의 `update_step` 으로 모은 이유가 무너진다.
    """

    intent: str | None = Field(default=None, max_length=200)
    """Step 의도 (029 FR-004). 세션 편집과 같은 칸 — **`null` 을 명시하면 지운다.**"""

    @model_validator(mode="after")
    def _at_least_one_field(self) -> Self:
        # 020 — `clear_mismatch` 는 불리언이라 `None` 검사에 걸리지 않는다. 그것만
        # 담긴 요청도 「고칠 것이 있는」 요청이므로 따로 본다.
        # 029 — `intent: null` 도 「지운다」는 고칠 것이다.
        if self.clear_mismatch or "intent" in self.model_fields_set:
            return self
        if all(
            getattr(self, f) is None
            for f in (
                "label",
                "value",
                "timeout_ms",
                "tab",
                "url",
                "assertion_value",
                "file_name",
            )
        ):
            msg = "update 연산은 고칠 필드를 최소 하나 지정해야 합니다."
            raise ValueError(msg)
        return self


class InsertStepOp(BaseModel):
    """Step 을 목록의 임의 위치에 넣는다 (009 FR-285 · 계약 §4-1).

    **세션 없는 편집에 삽입이 없던 것이 비대칭이었다.** 같은 화면에서 삭제와 순서 변경은
    되는데 추가만 안 됐다 (009 관찰 M-02). 006 이 그것을 뺀 근거는 원칙 IV 였고 그 판단은
    옳았다 — 다만 요소를 요구하지 **않는** 종류까지 함께 빠졌다 (M-11).

    ``spec`` 이 판별 유니온이므로 요소를 요구하는 종류는 **여기 도달하지 못한다.** 런타임
    검사가 아니라 타입이 막는다 (``itb.domain.manual_step``).

    ``at`` 은 **그 위치 앞**이다. 범위를 벗어나면 거절한다 — `insert_step` 은 클램프하지만
    (일시정지 위치를 기준으로 쓰이는 함수라서) 정의 편집에서 조용히 다른 자리에 넣는 것은
    사용자가 의도한 어떤 상태도 아니다.
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["insert"]
    at: int = Field(ge=0)
    spec: ManualStepSpec


class DeleteStepOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["delete"]
    step_id: str = Field(min_length=1, max_length=100)


class ReorderOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["reorder"]
    order: list[str] = Field(min_length=1)


class SetNameOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_name"]
    name: str = Field(min_length=1, max_length=200)


class SetStartUrlOp(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["set_start_url"]
    url: str = Field(min_length=1, max_length=2000)


EditOp = Annotated[
    InsertStepOp | UpdateStepOp | DeleteStepOp | ReorderOp | SetNameOp | SetStartUrlOp,
    Field(discriminator="op"),
]


class SaveDefinitionRequest(BaseModel):
    """편집 저장 요청 (FR-193·FR-209).

    `revision` 은 `GET /definition` 이 준 값이다. 되돌려 보내지 않으면 저장할 수 없다 —
    바탕이 바뀐 것을 모르고 덮어쓰는 경로를 만들지 않는다. "강제" 플래그는 두지 않는다:
    플래그는 습관이 되고, 습관이 되면 감지가 무의미해진다.
    """

    model_config = ConfigDict(extra="forbid")

    revision: str = Field(min_length=1, max_length=64)
    edits: list[EditOp] = Field(min_length=1)


class LockedField(BaseModel):
    """이 화면에서 고칠 수 없는 항목과 그 이유 (FR-191).

    `reason` 은 **문구 키**다. 문장은 화면이 만든다 — 서버가 UI 문구를 정하면 어휘 사전을
    한 곳에 모아 둔 규칙이 깨진다.
    """

    model_config = ConfigDict(extra="forbid")

    field: str
    reason: Literal[
        "live_browser_required", "delete_and_insert_instead", "record_only"
    ]


LOCKED_FIELDS: tuple[LockedField, ...] = (
    LockedField(field="steps[].target", reason="live_browser_required"),
    LockedField(field="steps[].drop_target", reason="live_browser_required"),
    LockedField(field="steps[].assertion.target", reason="live_browser_required"),
    LockedField(field="steps[].type", reason="delete_and_insert_instead"),
    LockedField(field="steps[].author", reason="record_only"),
    LockedField(field="ai_instruction", reason="record_only"),
)
"""편집 불가 항목의 **유일한 근거** (data-model §1 의 편집 가능 표).

화면이 이 목록을 따로 갖지 않게 서버가 준다. 두 곳에 두면 표가 갈리고, 갈린 표는
"눌러도 아무 일이 없는 칸" 을 만든다.
"""


class DefinitionView(BaseModel):
    """편집을 위한 정의 조회 응답 (FR-182·FR-206).

    `revision` 을 `Test` 안에 넣지 않는 이유: `Test` 는 저장되는 DSL 모델이고 파일 해시는
    파일의 성질이다. 넣으면 저장할 때 자기 해시를 자기 안에 적는 순환이 된다.
    """

    model_config = ConfigDict(extra="forbid")

    test: Test
    revision: str
    editable: bool
    blocked_by: Literal["running"] | None = None
    blocking_session_id: str | None = None
    """화면이 「실행 중인 세션 보기」 버튼을 만들기 위한 것.

    사용자에게 보이는 문장에는 세션 식별자를 넣지 않는다 (005 FR-135).
    """

    locked_fields: list[LockedField] = Field(default_factory=lambda: list(LOCKED_FIELDS))
    warnings: list[str] = Field(default_factory=list)
    """저장을 막지 않는 것들 (FR-216 · 순서 변경 경고). 막는 것은 오류로 낸다."""


def _view_of(
    test: Test, revision: str, blocking_session_id: str | None, warnings: list[str]
) -> DefinitionView:
    return DefinitionView(
        test=test,
        revision=revision,
        editable=blocking_session_id is None,
        blocked_by="running" if blocking_session_id is not None else None,
        blocking_session_id=blocking_session_id,
        locked_fields=list(LOCKED_FIELDS),
        warnings=warnings,
    )


def _read_for_edit(test_id: str, state: AppState) -> tuple[Test, str]:
    """정의와 지문을 함께 읽는다. **브라우저를 만들지 않는다** (FR-182)."""
    repo = state.require_repository()
    try:
        test = repo.read_test(test_id)
        revision = repo.definition_revision(test_id)
    except ProjectError as exc:
        raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc
    except DefinitionError as exc:
        # 깨진 파일을 반쯤 읽어 저장해 더 망가뜨리지 않는다 (FR-196).
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
    return test, revision


@router.get("/{test_id}/definition")
async def get_definition(test_id: str, state: State) -> DefinitionView:
    """편집을 위한 정의 조회 (FR-182).

    **실행 중이어도 200 이다.** 화면은 열리고 읽기 전용으로 그려진다 (FR-206) — 못 열게
    하면 사용자는 무엇이 실행 중인지도 볼 수 없다.
    """
    test, revision = _read_for_edit(test_id, state)
    return _view_of(test, revision, state.sessions.reservation_for_test(test_id), [])


def _sensitive_names(test: Test) -> set[str]:
    return {v.name for v in test.variables if v.sensitive}


def _value_before(test: Test, step_id: str) -> str | None:
    for step in test.steps:
        if step.id == step_id:
            return getattr(step, "value", None)
    return None


def _reject_plaintext_over_secret(test: Test, op: UpdateStepOp) -> None:
    """민감 참조를 평문 리터럴로 바꾸는 편집을 거절한다 (FR-213 · data-model V6).

    **판정 기준**: 편집 *전* 값이 `{{NAME}}` 이고 그 `NAME` 이 민감 변수인 경우만 본다.
    비민감 변수 참조를 평문으로 바꾸는 것은 정상 편집이므로 막지 않는다.
    """
    if op.value is None:
        return
    before = _value_before(test, op.step_id)
    if before is None:
        return
    sensitive = _sensitive_names(test)
    was_secret_ref = any(before == variable_reference(name) for name in sensitive)
    if not was_secret_ref:
        return
    if any(op.value == variable_reference(name) for name in sensitive):
        return  # 다른 민감 변수 참조로 바꾸는 것은 허용한다
    raise bad_request(
        ErrorCode.DEFINITION_INVALID,
        "민감 값은 정의 파일에 평문으로 넣을 수 없습니다.",
        next_action="값 자체는 「비밀 값」 화면에서 바꾸세요. 여기서는 참조만 다룹니다.",
        step_id=op.step_id,
    )


def _reorder_warning(before: list[str], after: list[str], test: Test) -> str | None:
    """순서 변경이 선행 상태를 깰 수 있다는 경고 (명세 Edge Case · research Q1).

    **막지 않는다.** 순서 변경 자체는 정상 편집이고, 무엇이 선행 상태인지는 대상 앱마다
    다르므로 제품이 단정할 수 없다. 규칙은 얕게 시작한다 — `navigate` Step 이 뒤로
    밀렸는지만 본다. 규칙이 늘어나면 별도 결정으로 다룬다.
    """
    kinds = {s.id: str(s.type) for s in test.steps}
    for step_id, kind in kinds.items():
        if kind != "navigate":
            continue
        if before.index(step_id) < after.index(step_id):
            return NAVIGATE_MOVED_BACK
    return None


NAVIGATE_MOVED_BACK = (
    "주소 이동 Step 이 뒤로 밀렸습니다. 로그인 같은 선행 상태가 필요한 Step 이 "
    "앞으로 왔을 수 있습니다 — 저장 후 「처음부터 실행」으로 확인하세요."
)
"""순서가 바뀌어 선행 상태가 깨질 수 있다는 경고. **한 곳에서만 만든다.**

순서 변경(`_reorder_warning`)과 삽입(`_insert_warnings`)이 같은 상황을 만들 수 있으므로
문장을 공유한다. 두 곳에서 만들면 같은 상황에 다른 안내가 나가고, 사용자는 두 상황이 다른
것이라고 읽는다.
"""


def _insert_warnings(steps: list[Step], op: InsertStepOp) -> list[str]:
    """삽입이 남기는 경고 (009 FR-312). **저장을 막지 않는다.**

    막지 않는 이유는 `_reorder_warning` 과 같다 — 무엇이 선행 상태인지는 대상 앱마다
    다르므로 제품이 단정할 수 없다. 규칙은 얕게 시작한다.

    `close_tab` 의 탭 번호를 저장 시점에 막지 않는 이유: 번호의 유효성이 **실행 흐름**에
    달려 있다. 앞선 Step 이 새 탭을 열면 유효해지고, 그 판단은 정의만 봐서는 못 한다.
    """
    notes: list[str] = []
    if isinstance(op.spec, CloseTabSpec) and op.spec.tab > 0:
        opened = {s.tab for s in steps[: op.at]}
        if op.spec.tab not in opened:
            notes.append(
                f"탭 {op.spec.tab} 은 이 자리까지의 Step 에 나오지 않습니다. "
                "실행할 때 그 탭이 없으면 이 Step 에서 실패합니다 — "
                "저장 후 「처음부터 실행」으로 확인하세요."
            )
    if isinstance(op.spec, NavigateSpec) and 0 < op.at < len(steps):
        notes.append(NAVIGATE_MOVED_BACK)
    return notes


def _apply_edits(test: Test, edits: list[EditOp]) -> tuple[Test, list[str]]:
    """편집 연산을 정의에 적용한다 (V4 · research R3).

    **연산은 `itb.execution.step_edits` 가 한다.** 이 함수가 하는 일은 연산을 그 모듈에
    넘기고 결과를 모으는 것뿐이다.

    `current_step_index=0` 으로 부른다 — 정의 편집에는 실행 위치가 없으므로 "이미 실행된
    구간을 고쳤다" 경고가 하나도 생기지 않는다. 그래서 그 모듈을 고치지 않고 쓸 수 있다.

    **전부 또는 전무다.** 하나라도 실패하면 예외가 올라가고 호출자는 파일을 쓰지 않는다 —
    절반 적용된 정의는 사용자가 의도한 어떤 상태도 아니다.
    """
    steps = list(test.steps)
    name = test.name
    start_url = test.start_url
    warnings: list[str] = []

    for op in edits:
        try:
            if isinstance(op, InsertStepOp):
                if op.at > len(steps):
                    raise bad_request(
                        ErrorCode.DEFINITION_INVALID,
                        f"넣을 위치가 범위를 벗어났습니다: {op.at} (Step {len(steps)}개)",
                        next_action="목록에서 넣을 자리를 다시 고른 뒤 저장하세요.",
                    )
                for note in _insert_warnings(steps, op):
                    if note not in warnings:
                        warnings.append(note)
                # id 는 서버가 매긴다 — 쓰인 번호를 피하는 규칙이 한 곳에 있다 (research R6).
                step = build_step(op.spec, allocate_step_id(steps))
                # `current_step_index=0` 은 다른 연산과 같다. 정의 편집에는 실행 위치가 없다.
                steps = insert_step(steps, 0, step, op.at).steps
            elif isinstance(op, UpdateStepOp):
                _reject_plaintext_over_secret(test, op)
                steps = update_step(
                    steps,
                    0,
                    op.step_id,
                    label=op.label,
                    value=op.value,
                    timeout_ms=op.timeout_ms,
                    tab=op.tab,
                    url=op.url,
                    assertion_value=op.assertion_value,
                    file_name=op.file_name,
                    clear_mismatch=op.clear_mismatch,
                    intent=op.intent,
                    clear_intent=(
                        "intent" in op.model_fields_set and not (op.intent or "").strip()
                    ),
                ).steps
            elif isinstance(op, DeleteStepOp):
                steps = delete_step(steps, 0, op.step_id).steps
            elif isinstance(op, ReorderOp):
                before = [s.id for s in steps]
                steps = reorder_steps(steps, 0, op.order).steps
                note = _reorder_warning(before, [s.id for s in steps], test)
                if note is not None and note not in warnings:
                    warnings.append(note)
            elif isinstance(op, SetNameOp):
                name = op.name
            else:
                start_url = op.url
        except StepNotFoundError as exc:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID, str(exc), step_id=exc.step_id
            ) from exc
        except (ValueNotSupportedError, FieldNotSupportedError) as exc:
            raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc
        except ValidationError as exc:
            # 029 — 의도 형식(줄바꿈·길이). 편집 핵심이 Step 모델과 같은 규칙으로 거절한다.
            raise bad_request(
                ErrorCode.DEFINITION_INVALID, "의도는 줄바꿈 없는 한 문장이어야 합니다."
            ) from exc
        except ReorderMismatchError as exc:
            raise bad_request(
                ErrorCode.DEFINITION_INVALID,
                str(exc),
                expected=exc.expected,
                received=exc.received,
            ) from exc

    if not steps:
        raise bad_request(
            ErrorCode.STEP_LIST_EMPTY,
            "Step 이 없는 테스트는 저장할 수 없습니다.",
            next_action="삭제를 되돌리거나 Step 을 추가한 뒤 다시 저장하세요.",
        )

    variables = derive_variables(
        steps,
        base_variables=test.variables,
        sealed_names={v.name for v in test.variables if v.sensitive},
    )
    try:
        updated = test.model_copy(
            update={
                "name": name,
                "start_url": start_url,
                "steps": steps,
                "variables": [Variable.model_validate(v) for v in variables],
                "updated_at": datetime.now(UTC),
            }
        )
        # `model_copy` 는 검증을 다시 돌리지 않는다. 저장 전에 한 번 더 통과시킨다 (V7).
        updated = Test.model_validate(updated.model_dump(mode="json"))
    except ValidationError as exc:
        raise bad_request(ErrorCode.DEFINITION_INVALID, str(exc)) from exc

    undefined = undefined_variable_references(updated.steps, updated.variables)
    for missing in undefined:
        warnings.append(
            f"{variable_reference(missing)} 을 참조하지만 그 변수의 값이 정의되지 "
            "않았습니다. 실행하면 빈 값이 채워집니다."
        )
    return updated, warnings


@router.put("/{test_id}/definition")
async def save_definition(
    test_id: str, body: SaveDefinitionRequest, state: State
) -> DefinitionView:
    """편집 저장 (FR-193). 검증 순서는 data-model §4 표 그대로다.

    V1 요청 형태(모델이 이미 했다) → V2 `revision` → V3 실행 중 → V4 연산 적용 →
    V5 Step 1개 이상 → V6 민감 참조 → V7 `Test` 검증 → V8 변수 파생 → V9 경고.
    """
    repo = state.require_repository()
    test, revision = _read_for_edit(test_id, state)

    # V2 — 읽은 뒤에 파일이 밖에서 바뀌었는가 (FR-209).
    if body.revision != revision:
        raise conflict(
            ErrorCode.DEFINITION_STALE,
            "이 테스트의 정의 파일이 편집을 시작한 뒤에 바뀌었습니다.",
            test_id=test_id,
            revision=revision,
            test=test.model_dump(mode="json"),
        )

    # V3 — 실행 중인 정의를 밑에서 바꾸지 않는다 (FR-207). 판정 근거는 005 의 예약 하나다.
    held = state.sessions.reservation_for_test(test_id)
    if held:
        raise conflict(
            ErrorCode.SESSION_ALREADY_ACTIVE,
            f"{test_id} 가 지금 실행 중입니다.",
            next_action="실행이 끝난 뒤에 저장하세요.",
            test_id=test_id,
            session_id=held,
        )

    updated, warnings = _apply_edits(test, body.edits)

    try:
        repo.write_test(updated)
    except ProjectError as exc:
        # 조용히 넘기지 않는다 (FR-198).
        raise bad_request(ErrorCode.STORAGE_WRITE_FAILED, str(exc)) from exc
    except OSError as exc:
        raise ApiError(
            status_code=500,
            code=ErrorCode.STORAGE_WRITE_FAILED,
            message=f"정의 파일을 저장하지 못했습니다: {exc}",
        ) from exc

    return _view_of(updated, repo.definition_revision(test_id), None, warnings)


# ─── 실행 준비 상태 (019 FR-044 · contracts §6) ─────────────────────────────


class ReadinessView(BaseModel):
    """지금 실행할 수 있는가.

    목록이 **누르기 전에** 보여 주기 위한 것이다. 같은 판정을 세션 생성이 다시 쓰므로
    (`itb.secrets.readiness.assess`), 화면이 「실행 가능」이라고 한 것이 서버에서 막히는
    일이 생기지 않는다.
    """

    model_config = ConfigDict(extra="forbid")

    runnable: bool
    missing_secrets: list[str] = Field(default_factory=list)
    """값이 없는 민감 변수. **이것만 실행을 막는다** (FR-044)."""

    empty_variables: list[str] = Field(default_factory=list)
    """값이 빈 비민감 변수. 막지 않고 경고한다 — 빈 문자열이 유효한 입력일 수 있다."""

    key_available: bool
    """이 설치에 키가 있는가 (FR-045). 없으면 민감 값을 채울 수 없다."""


@router.get("/{test_id}/readiness")
async def test_readiness(test_id: str, state: State) -> ReadinessView:
    """실행 전에 무엇이 비어 있는지 알린다 (019 FR-044).

    **복호화하지 않는다.** 있는지만 본다 — 판정하려고 열면 잠긴 키에서 실패하고,
    「잠겨 있다」와 「값이 없다」는 사용자가 할 일이 다른 별개의 사실이다.
    """
    repo = state.require_repository()
    try:
        test = repo.read_test(test_id)
    except ProjectError as exc:
        raise not_found(ErrorCode.TEST_NOT_FOUND, str(exc)) from exc

    state_of = assess(
        test,
        SecretStore(repo.paths.secrets_file),
        key_available=load_public_or_none(state.key_paths) is not None,
    )
    return ReadinessView(
        runnable=state_of.runnable,
        missing_secrets=state_of.missing_secrets,
        empty_variables=state_of.empty_variables,
        key_available=state_of.key_available,
    )
