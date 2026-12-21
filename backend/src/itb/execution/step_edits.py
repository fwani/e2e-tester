"""Step 편집 연산. FR-035·FR-040a~d (T096). 헌법 원칙 III 불변식 3.

**이 모듈은 브라우저를 알지 못한다.** Playwright 를 임포트하지 않고, 세션도 받지 않는다.
받는 것은 Step 목록과 실행 위치뿐이고, 돌려주는 것은 새 목록·새 위치·경고 목록이다.

그 제약이 곧 요구사항이다. 편집은 **테스트 정의만 바꾸고 브라우저에 아무 명령도 보내지
않는다** (FR-040a, data-model §8 불변식 3). 편집 로직이 `Page` 를 손에 들고 있으면 "여기서
한 번만 되돌리면 편할 텐데" 가 언제든 들어올 수 있다. 손에 들지 않게 해 두면 그 유혹이
구조적으로 없다.

경고는 **판정 결과를 문장으로 만든 것**이다 (FR-040b). 편집 지점이 이미 실행된 구간에
있으면, 정의는 바뀌었지만 화면은 그대로라는 사실을 사용자가 알아야 한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import TypeAdapter

from itb.domain.step import IntentText, Step


class StepNotFoundError(Exception):
    """편집 대상 Step 이 목록에 없다."""

    def __init__(self, step_id: str) -> None:
        self.step_id = step_id
        super().__init__(f"Step 을 찾을 수 없습니다: {step_id}")


class ReorderMismatchError(Exception):
    """순서 목록이 현재 Step 집합과 다르다.

    부분 적용하지 않는다 — 절반만 옮긴 목록은 사용자가 의도한 어떤 상태도 아니다.
    """

    def __init__(self, expected: list[str], received: list[str]) -> None:
        self.expected = expected
        self.received = received
        super().__init__(
            "순서 목록이 현재 Step 집합과 다릅니다. "
            "모든 Step id 를 정확히 한 번씩 넣으세요."
        )


class ValueNotSupportedError(Exception):
    """입력값을 갖지 않는 Step 종류에 값을 지정했다."""

    def __init__(self, step_type: str) -> None:
        self.step_type = step_type
        super().__init__(f"{step_type} Step 은 입력값을 갖지 않습니다.")


class FieldNotSupportedError(Exception):
    """그 Step 종류가 갖지 않는 필드를 고치려 했다 (006 FR-183).

    `ValueNotSupportedError` 와 갈라 두지 않고 하나로 합칠 수도 있었지만, 기존 예외의
    메시지("입력값을 갖지 않습니다")가 이미 세션 편집 계약에 나가 있다. 그것을 일반화하면
    이미 나간 문구가 바뀐다.
    """

    def __init__(self, step_type: str, field: str) -> None:
        self.step_type = step_type
        self.field = field
        super().__init__(f"{step_type} Step 은 {field} 를 갖지 않습니다.")


@dataclass(slots=True)
class EditResult:
    """편집 결과. 원본을 바꾸지 않고 새 상태를 돌려준다.

    호출자(라우터)가 세션에 반영하고 이벤트를 발행한다 — 이벤트 발행을 이 모듈에 두면
    다시 세션을 알아야 하고, 그러면 브라우저와의 거리가 좁아진다.
    """

    steps: list[Step]
    current_step_index: int
    warnings: list[str] = field(default_factory=list)
    at_index: int = 0
    """삽입·수정이 일어난 위치. 이벤트 페이로드의 `at_index` 가 된다."""


def allocate_step_id(steps: list[Step]) -> str:
    """다음 Step id 를 만든다. **이미 쓰인 번호를 피한다.**

    개수만 세면 충돌한다. 리코더가 매긴 번호와 편집으로 추가한 번호가 같은 목록에 섞이고,
    목록 중간이 삭제되면 번호가 촘촘하지 않게 된다 — `step-01, step-02, step-05` 상태에서
    개수+1 은 `step-04` 를 만들지만 그다음 호출은 다시 `step-04` 를 만든다.

    Step id 중복은 저장 시점에 `Test` 검증이 잡지만, 그때는 사용자가 이미 작업을 끝낸
    뒤다. 만드는 순간에 피하는 것이 맞다.
    """
    used = {s.id for s in steps}
    number = len(steps) + 1
    while f"step-{number:02d}" in used:
        number += 1
    return f"step-{number:02d}"


_ALREADY_EXECUTED_TAIL = (
    "이 편집은 현재 브라우저 화면에 적용되지 않았습니다. "
    "화면을 원하는 상태로 만든 뒤 이어서 실행하세요."
)
"""FR-040b 의 뒷문장. **한 곳에서만 만든다.**

문장이 여러 곳에서 만들어지면 같은 상황에 다른 안내가 나가고, 사용자는 두 상황이 다른
것이라고 읽는다.
"""


def already_executed_warning(step: Step) -> str:
    """이미 실행된 **그 Step** 을 고쳤다 (FR-040b).

    ## 왜 번호가 아니라 이름인가 (009 FR-311)

    이전 판은 `f"step {index + 1:02d} 은 …"` 으로 **번호를 문장에 박았다.** 이 문장은
    세션의 `edit_warnings` 에 **쌓여 남는다** — 사용자가 읽기 전에 다른 편집이 일어날 수
    있다. 그 뒤 앞쪽에 Step 이 삽입되면(009 FR-285) 번호가 밀리고, 저장된 문장은 **다른
    Step 을 가리킨다.**

    번호는 **자리**이고 이름은 **정체성**이다. 삽입·삭제·순서 변경이 자리를 바꾸어도
    이름은 그 Step 을 계속 가리킨다. 그래서 쌓여 남는 문장에는 이름을 쓴다.

    실행 위치 안내(「Step 07 에서 멈춤」)처럼 **그 순간에 만들어 그 순간에 읽는** 문구는
    번호를 그대로 쓴다 — 자리를 말하는 것이 목적이기 때문이다.
    """
    return f"「{step.label}」은 이미 실행된 Step 입니다. {_ALREADY_EXECUTED_TAIL}"


def already_executed_region_warning() -> str:
    """이미 실행된 **구간**이 달라졌다 (FR-040b).

    순서 변경과 삽입은 특정 Step 하나가 아니라 구간의 모양을 바꾼다. 그때 어느 Step 을
    이름으로 지목하면 사용자는 그 Step 만 문제라고 읽는다 — 실제로는 그 자리 이후가 전부
    화면 상태와 어긋난다.

    **번호를 쓰지 않는 것이 009 FR-311 의 요구를 만족하는 방법이다** — 가리킬 자리 자체가
    바뀌는 상황이므로 자리를 말하지 않는다.
    """
    return f"이미 실행된 구간의 순서가 달라졌습니다. {_ALREADY_EXECUTED_TAIL}"


def _clamp(at: int | None, current: int, size: int) -> int:
    """삽입 위치를 목록 범위 안으로 맞춘다. 생략하면 일시정지 위치다."""
    target = current if at is None else at
    return max(0, min(target, size))


def insert_step(
    steps: list[Step], current_step_index: int, step: Step, at: int | None = None
) -> EditResult:
    """Step 을 삽입한다 (FR-035).

    `at` 을 생략하면 **일시정지 위치**에 넣는다 — 사용자가 지금 보고 있는 지점이다
    (FR-036·FR-079 가 같은 규칙을 쓴다).
    """
    index = _clamp(at, current_step_index, len(steps))
    # 삽입은 특정 Step 이 아니라 **구간**을 바꾼다 (009 FR-311).
    warnings = [already_executed_region_warning()] if index < current_step_index else []
    new_steps = [*steps[:index], step, *steps[index:]]
    # 실행 위치는 "다음에 실행할 Step" 이다. 일시정지 위치에 넣은 Step 은 **아직 수행되지
    # 않은 정의**이므로 그것이 다음에 실행될 것이 되어야 한다 — 위치를 밀면 사용자가 방금
    # 넣은 Step 이 조용히 건너뛰어진다. 앞쪽에 넣은 경우만 인덱스가 밀린다.
    #
    # 직접 동작 추가(FR-036)로 기록된 Step 은 **이미 수행된** 것이므로 규칙이 다르다.
    # 그 경로는 리코더 sink 가 실행 위치를 따로 전진시킨다.
    new_index = current_step_index + 1 if index < current_step_index else current_step_index
    return EditResult(new_steps, new_index, warnings, at_index=index)


def find_index(steps: list[Step], step_id: str) -> int:
    for i, s in enumerate(steps):
        if s.id == step_id:
            return i
    raise StepNotFoundError(step_id)


_INTENT: TypeAdapter[str | None] = TypeAdapter(IntentText)
"""의도 검증 — Step 모델과 같은 규칙 (빈 칸은 ``None``, 한 줄 200자)."""


def update_step(
    steps: list[Step],
    current_step_index: int,
    step_id: str,
    *,
    label: str | None = None,
    value: str | None = None,
    timeout_ms: int | None = None,
    tab: int | None = None,
    url: str | None = None,
    assertion_value: str | None = None,
    file_name: str | None = None,
    clear_mismatch: bool = False,
    intent: str | None = None,
    clear_intent: bool = False,
) -> EditResult:
    """표시 이름·입력값·타임아웃·탭·주소·기대값·파일 이름을 고친다 (FR-035·FR-082b·006 FR-183).

    Step 종류를 바꾸지 않는다. 종류가 바뀌면 대상 요소의 의미도 바뀌므로 그것은 삭제와
    삽입이며, 편집으로 위장하면 후보 묶음이 엉뚱한 종류에 남는다.

    **006 이 인자를 늘렸다** — `tab`·`url`·`assertion_value`. 정의 편집(세션 없는 편집)이
    이 세 가지를 요구하는데(006 FR-183), 그것을 위한 두 번째 편집 함수를 만들면 규칙이 두
    벌이 된다. 편집 핵심은 한 곳이므로 인자를 여기 더한다 (006 research R2·R3).

    **2026-09-09 이 `file_name` 을 더했다** (사용자 보고 — 파일 업로드 녹화). 같은 근거다:
    편집 핵심은 한 곳이므로 두 번째 편집 함수를 만들지 않고 인자를 여기 더한다.

    **020 이 `clear_mismatch` 를 더했다** (FR-027·FR-029). 같은 근거다 — 걷어내기는
    사람이 결함 해소를 확인한 뒤 하는 **의식적 편집**이고, 다른 Step 편집과 다르게 다룰
    이유가 없다. 편집 핵심이 한 곳이므로 두 번째 경로를 만들지 않는다.

    **029 가 `intent`·`clear_intent` 를 더했다** (FR-004). 같은 근거다. 사람이 고친 의도와
    AI 가 쓴 의도는 형식에서 구별되지 않는다 (원칙 I) — 그래서 같은 함수를 지난다.

    **`target` 을 받지 않는 것은 의도다.** 요소 후보는 살아 있는 페이지에서만 수집·검증되며
    (헌법 원칙 IV), 손으로 넣은 후보는 검증 상태를 얻을 수 없다. 다시 집기는
    `itb.recording.repick` 이 담당한다 (006 FR-187 제외 결정).
    """
    index = find_index(steps, step_id)
    current = steps[index]

    update: dict[str, object] = {}
    if label is not None:
        update["label"] = label
    if timeout_ms is not None:
        update["timeout_ms"] = timeout_ms
    if tab is not None:
        update["tab"] = tab
    if value is not None:
        if not hasattr(current, "value"):
            raise ValueNotSupportedError(str(current.type))
        update["value"] = value
    if url is not None:
        if not hasattr(current, "url"):
            raise FieldNotSupportedError(str(current.type), "url")
        update["url"] = url
    if file_name is not None:
        if not hasattr(current, "file_name"):
            raise FieldNotSupportedError(str(current.type), "file_name")
        update["file_name"] = file_name
    if assertion_value is not None:
        assertion = getattr(current, "assertion", None)
        if assertion is None:
            raise FieldNotSupportedError(str(current.type), "assertion_value")
        update["assertion"] = assertion.model_copy(update={"value": assertion_value})
    if intent is not None or clear_intent:
        # 모델 검증을 거친다 — `model_copy` 는 검증하지 않으므로 줄바꿈이 그대로 들어간다.
        update["intent"] = _INTENT.validate_python(None if clear_intent else intent)
    if clear_mismatch:
        # 020 FR-027·FR-029 — 표시와 **기록을 함께** 없앤다. 기록만 남기면 정의 파일에
        # 아무도 읽지 않는 죽은 데이터가 생기고, 「표시는 없는데 기록은 있는」 상태를
        # 모든 소비처(화면·내보내기·공유)가 따로 해석해야 한다.
        if not hasattr(current, "mismatch"):
            raise FieldNotSupportedError(str(current.type), "mismatch")
        update["mismatch"] = None

    updated = current.model_copy(update=update)
    new_steps = [*steps]
    new_steps[index] = updated
    warnings = [already_executed_warning(updated)] if index < current_step_index else []
    return EditResult(new_steps, current_step_index, warnings, at_index=index)


def delete_step(
    steps: list[Step], current_step_index: int, step_id: str
) -> EditResult:
    """Step 을 삭제한다 (FR-035).

    **이미 실행된 Step 도 삭제할 수 있다.** `RunnerPaused` 디자인의 대표 흐름이 실행이
    끝난 Step 03 을 지우는 것이다 (quickstart §5 4단계). 막지 않고 경고만 세운다.
    """
    index = find_index(steps, step_id)
    warnings = [already_executed_warning(steps[index])] if index < current_step_index else []
    new_steps = [*steps[:index], *steps[index + 1 :]]
    new_index = current_step_index - 1 if index < current_step_index else current_step_index
    return EditResult(new_steps, max(0, new_index), warnings, at_index=index)


def restore_step(
    steps: list[Step], current_step_index: int, origin: Step, at_index: int
) -> EditResult:
    """Step 하나를 **시작 시점 모습**으로 되돌린다 (026 FR-020·FR-022).

    ## 두 경우를 하나가 다룬다

    | 상황 | 하는 일 |
    |---|---|
    | 대상이 목록에 있다 (고쳐졌다) | 그 자리를 `origin` 으로 **교체**한다 |
    | 대상이 목록에 없다 (지워졌다) | `at_index` 로 클램프한 자리에 **되끼운다** |

    **둘째가 이 함수의 존재 이유다.** AI 는 대상 Step 을 지울 수 있고("이건 필요 없다"는
    정당한 수정이다), 지워진 Step 은 교체로 돌아오지 않는다. 라우터에서 `if` 로 가르면
    되돌리기 규칙이 라우터에 살게 되고, 그것이 원칙 I 이 금지하는 두 번째 구현이다
    (026 research R3).

    ## 식별자가 유지된다 (FR-029)

    `origin` 을 그대로 놓으므로 id 가 시작 시점과 같다. 고치는 것이지 갈아 끼우는 것이
    아니므로 실행 산출물(`.runs/`)과의 대응이 끊기지 않는다 — 016 FR-030a 가 식별자를
    다시 매기지 않기로 한 것과 같은 근거다.

    ## 실행 위치

    교체는 개수를 바꾸지 않으므로 위치도 바뀌지 않는다. 되끼우기는 `insert_step` 과 같은
    규칙을 쓴다 — 앞쪽에 들어가면 하나 밀린다.
    """
    try:
        index = find_index(steps, origin.id)
    except StepNotFoundError:
        # 지워졌던 것을 되끼운다. 그 사이 목록이 짧아졌으면 끝으로 붙는다.
        index = _clamp(at_index, current_step_index, len(steps))
        warnings = [already_executed_region_warning()] if index < current_step_index else []
        new_index = (
            current_step_index + 1 if index < current_step_index else current_step_index
        )
        return EditResult(
            [*steps[:index], origin, *steps[index:]], new_index, warnings, at_index=index
        )

    warnings = [already_executed_warning(steps[index])] if index < current_step_index else []
    new_steps = [*steps[:index], origin, *steps[index + 1 :]]
    return EditResult(new_steps, current_step_index, warnings, at_index=index)


class DuplicateStepIdsError(Exception):
    """같은 Step 을 두 번 지우라고 요청했다 (011 FR-388).

    조용히 무시하지 않는 이유: 요청이 그 자체로 앞뒤가 맞지 않으므로 화면이 무엇을
    보냈는지 되짚어야 한다. 중복을 걸러 진행하면 「3개 지웠습니다」라고 답한 뒤 실제로는
    2개가 지워진다.
    """

    def __init__(self, duplicated: list[str]) -> None:
        self.duplicated = duplicated
        super().__init__(f"같은 Step 이 여러 번 지정됐습니다: {', '.join(duplicated)}")


def delete_steps(
    steps: list[Step], current_step_index: int, step_ids: Sequence[str]
) -> EditResult:
    """여러 Step 을 **한 번에** 삭제한다 (011 FR-382·FR-388).

    ## 왜 `delete_step` 을 여러 번 부르지 않는가

    부분 적용이 생긴다. 세 개 중 두 번째가 없는 id 면 첫 번째는 이미 지워진 상태이고,
    그때 요청을 거절해도 목록은 되돌아가지 않는다. 사용자에게는 「지우지 못했습니다」라는
    답과 하나가 사라진 목록이 함께 남는다.

    그래서 **검증 → 새 목록 구성 → 반환** 순이다. 검증에서 걸리면 아무것도 만들지 않으므로
    호출자가 반영할 것도 없다 (`EditResult` 는 원본을 바꾸지 않는다).

    ## 실행 위치

    지운 것 중 실행 위치 **앞**에 있던 개수만큼 위치를 당긴다. `delete_step` 이 하나에
    대해 하는 일과 같고, 여러 개일 때 그것을 반복하면 같은 값이 나온다.

    ## 경고

    이미 실행된 Step 을 지우면 경고를 세운다 (FR-040a). **개수만큼 반복하지 않는다** —
    같은 문장이 세 번 쌓이면 알림이 그것으로 덮인다. `reorder_steps` 가 자리 하나를
    지목하지 않는 것과 같은 판단이다 (009 FR-311).
    """
    if not step_ids:
        # 대상이 없으면 아무것도 하지 않는다. 빈 요청은 라우터가 먼저 거절한다.
        return EditResult(list(steps), current_step_index, [], at_index=0)

    seen: set[str] = set()
    duplicated: list[str] = []
    for step_id in step_ids:
        if step_id in seen:
            duplicated.append(step_id)
        seen.add(step_id)
    if duplicated:
        raise DuplicateStepIdsError(sorted(set(duplicated)))

    # **전부 찾은 뒤에 지운다.** 하나라도 없으면 `StepNotFoundError` 가 여기서 나가고
    # 목록은 손대지 않은 상태로 남는다.
    indices = sorted(find_index(steps, step_id) for step_id in step_ids)

    removed_before = sum(1 for i in indices if i < current_step_index)
    executed_removed = removed_before > 0

    doomed = set(indices)
    new_steps = [s for i, s in enumerate(steps) if i not in doomed]
    warnings = [already_executed_region_warning()] if executed_removed else []
    return EditResult(
        new_steps,
        max(0, current_step_index - removed_before),
        warnings,
        at_index=indices[0],
    )


def reorder_steps(
    steps: list[Step], current_step_index: int, order: list[str]
) -> EditResult:
    """Step 순서를 바꾼다 (FR-035).

    **경고 판정은 "이미 실행된 구간이 달라졌는가" 다.** 실행 위치 앞의 순서가 그대로면
    화면 상태와 정의가 여전히 맞고, 달라졌으면 맞지 않는다. 개별 Step 이 얼마나 움직였는지
    세는 것보다 이 판정이 사용자가 알아야 하는 것에 정확히 대응한다.
    """
    by_id = {s.id: s for s in steps}
    if sorted(order) != sorted(by_id):
        raise ReorderMismatchError(sorted(by_id), list(order))

    executed_before = [s.id for s in steps[:current_step_index]]
    executed_after = order[:current_step_index]
    warnings: list[str] = []
    if executed_before != executed_after:
        # 어느 자리가 처음 달라졌는지 세지 않는다 (009 FR-311). 순서 변경은 그 자리
        # 이후가 전부 화면과 어긋나므로, 자리 하나를 지목하면 그것만 문제라고 읽힌다.
        warnings.append(already_executed_region_warning())

    return EditResult([by_id[i] for i in order], current_step_index, warnings)
