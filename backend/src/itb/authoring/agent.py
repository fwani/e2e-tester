"""에이전트 루프. FR-059·FR-060·FR-065·FR-066·FR-067·FR-076 (T112·T125, research R5).

`client.beta.messages.tool_runner(...)` 를 `async for` 로 돈다. 루프를 직접 짜지 않는다 —
직접 짜서 얻을 것이 없고, 개입 지점은 `async for` 본문에서 확보된다.

**드라이버는 갈아 끼울 수 있다** (`select_driver`). 기본은 위의 Messages API 이고,
`ITB_AI_DRIVER=claude-code` 는 이미 로그인된 Claude Code 로 도는 **개발용** 경로다
(`claude_code_driver`). 이 본문은 어느 쪽이든 그대로 돈다 — 드라이버가 다루는 것은
"다음에 무엇을 할지 정하는 판단" 뿐이고, 상한·막힘 판정은 여기가 소유한다.

**하드 루프 카운터가 1차 방어선이다** (FR-066). 도구 호출 총 상한과 동일 요소 연속 실패
상한을 `BrowserToolbox` 가 세고, 상한에 닿으면 예외로 루프를 끊는다. 모델에게 페이스
조절을 맡기는 장치(task budget)는 권고적이며 이것을 대체하지 못한다.

**서버 도구를 쓰지 않으므로 `pause_turn` 을 다루지 않는다.** 브라우저 도구는 전부 클라이언트
측 도구다 — Python tool runner 가 `pause_turn` 을 자동 재개하지 못하는 알려진 함정을
구조적으로 회피한다.

**언어모델이 실패해도 그때까지의 Step 은 보존된다** (FR-067). 이 모듈은 어떤 실패 경로에서도
Step 목록을 건드리지 않는다 — 목록은 세션이 소유하고, 확정은 도구가 성공한 시점에 이미
끝나 있다.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from itb.authoring.clock import current_time_note
from itb.authoring.compiler import StepCompiler
from itb.authoring.fold import fold_stale_observations
from itb.authoring.journal import fold_old_records
from itb.authoring.tools import (
    DEFAULT_BLOCKED_KIND,
    MAX_TOOL_CALLS,
    BlockedKind,
    BrowserToolbox,
    DriverTurnLimitError,
    build_tools,
)
from itb.domain.test_case import MAX_INSTRUCTION_CHARS
from itb.llm.client import LlmConfig, LlmUnavailableError, RefusalError, check_stop_reason

MAX_INSTRUCTION_LENGTH = MAX_INSTRUCTION_CHARS
"""자연어 지시문 길이 상한 (FR-085). 경계에서 검증한다.

값의 출처는 :data:`itb.domain.test_case.MAX_INSTRUCTION_CHARS` 하나다 — `Test.ai_instruction`
의 저장 상한과 어긋나면, 통과한 지시문이 저장에서 거절되는 자리가 생긴다.
"""

SYSTEM_PROMPT = """\
당신은 웹 브라우저를 조작해 E2E 테스트를 만드는 도구입니다.

규칙:
- 화면을 조작하기 전에 반드시 observe_page 로 지금 화면을 확인하세요.
- 다른 도구에는 observe_page 가 준 element_ref 만 넘기세요. CSS 셀렉터를 직접 만들지 마세요.
- 화면이 바뀌었을 수 있으면 observe_page 를 다시 부르세요. 참조는 화면이 바뀌면 낡습니다.
- 요소에 `duplicate_with` 가 붙어 있으면 **이름만으로는 구별되지 않는 요소가 여럿**입니다.
  `id`·`placeholder`·`label`·`context` 를 보고 지시문이 가리키는 쪽을 고르세요
  (`context` 는 그 요소가 속한 묶음의 이름입니다 — 예: 「사용자 목록」).
  지시문이 어느 쪽인지 말하지 않으면 **고르지 말고** report_blocked 의 question 으로
  물으세요. 절반의 확률로 다른 칸에 입력하는 것보다 한 번 묻는 것이 낫습니다.
- 요소의 `actionability` 가 `cursor` 이면 **커서 모양으로 짐작한 것**입니다. 태그가
  button 이 아니어도 사람에게는 버튼인 요소가 많아서 그렇게 잡습니다. 조작이 실패하면
  그 요소가 실제 대상이 아닐 수 있으니, 같은 자리의 다른 요소를 보세요.
- 지시가 가리키는 것이 요소 목록에 없으면 **find_by_text 로 화면의 글자를 직접
  찾으세요.** 목록이 상한에 걸려 잘렸을 수 있습니다(`truncated: true`).
  find_by_text 가 주는 `actionable` 이 조작해야 하는 쪽이고, 그 안의 `element_ref` 를
  조작 도구에 **그대로 넘기면 됩니다.** observe_page 로 되돌아가지 마세요 — 잘린
  목록에는 방금 찾은 그 요소가 없습니다.
- 그래도 찾지 못하면 report_blocked 로 알리세요. **비슷해 보이는 다른 요소를 대신 누르지
  마세요** — 화면에 보이는데 잡히지 않는다는 것은 제품이 알아야 할 사실입니다.
- 요소에 `unique: false` 가 붙어 있으면 그 요소를 가리키는 경로가 화면에서 **유일하지
  않습니다.** 조작하면 거절됩니다 — 어느 것을 조작할지 제품이 정할 수 없기 때문입니다.
  같은 일을 할 수 있는 다른 요소를 찾고, 없으면 report_blocked 로 물으세요.
- 요소를 다루는 도구(click·fill·select·hover·drag·upload·press, 요소를 보는 검증)에는
  **intent 를 반드시 적으세요** — 그 조작이 하려는 일을 한 문장으로. 화면 문구를
  옮기지 말고 목적을 쓰세요(「지우기 클릭」이 아니라 「검색 조건을 초기화한다」).
  화면이 바뀌어 요소를 다시 찾아야 할 때 이 문장이 유일한 근거가 됩니다. 입력값이나
  비밀번호는 쓰지 마세요.
- 한 지시를 여러 동작으로 나누어 차례로 수행하세요. **화면을 조작하는 동작**은
  성공한 것만 테스트로 남습니다 (검증은 다릅니다 — 아래 절을 보세요).
- 지시를 완료했으면 무엇을 했는지 짧게 정리하고 끝내세요.
- 지시를 수행할 수 없으면 report_blocked 로 **무엇이 막았는지 구체적으로** 알리세요.
  추측으로 다른 요소를 누르지 마세요. 사람이 이어받을 수 있습니다.
- 막힌 이유가 **모르는 것**이면 (어느 계정으로 로그인할지, 비슷한 버튼 중 어느 것인지,
  어떤 값을 넣을지) report_blocked 의 question 에 **사람에게 물어볼 한 문장**을 함께
  적으세요. 사람이 답을 주면 그 자리에서 이어서 수행하게 됩니다.
- 사람이 답을 주면 그 답만으로 이어 가세요. 이미 만들어진 Step 을 다시 만들지 마세요.
- 로그인 화면을 만나면 지시문에 있는 자격 증명만 쓰세요. 값을 만들어 내지 마세요.

## 만든 정의는 재실행에서도 통과해야 합니다

당신이 만든 Step 은 나중에 사람도 당신도 없이, **붙여서 빠르게** 다시 실행됩니다.
작성 중에는 도구 호출 사이에 당신이 생각하는 시간이 끼어 있어 화면이 따라올 여유가
있지만 재실행에는 그 시간이 없습니다. 작성 때 통과한 것이 재실행에서 깨지는 자리는
거의 언제나 아래 둘 중 하나입니다. **둘 다 작성하는 지금만 막을 수 있습니다.**

### 눌렀지만 아무 일도 일어나지 않은 조작

조작 도구가 `ok` 를 돌려준 것은 **요소를 눌렀다**는 뜻이지 제품이 그 일을 했다는 뜻이
아닙니다. 눌렀는데 화면이 그대로이거나 「먼저 ~하세요」 같은 안내만 떴다면 그 조작은
아무것도 하지 않은 것입니다.

- 화면을 넘기거나 무언가를 확정하는 조작(저장·등록·제출·삭제) 뒤에는 observe_page 로
  **그 일이 실제로 일어났는지** 확인하세요.
- 일어나지 않았으면 막은 조건을 먼저 해결하고 다시 하세요. 그리고 **효과가 없던 그
  조작은 delete_step 으로 지우세요.** 남겨 두면 재실행에서 같은 자리에 같은 헛클릭이
  들어가고, 그것이 통과로 기록되어 진짜 실패를 가립니다.
- 이것은 「만들고 지우기를 반복하지 마세요」와 다릅니다. 저쪽은 **되는 것을 놓고 고쳐
  보는 일**을 막는 말이고, 이것은 **되지 않은 것을 남기지 말라**는 말입니다.

### 기다림이 정의에 남지 않은 자리

서버에 묻는 조작(연결 테스트·중복 확인·업로드·검색)은 누른 뒤 결과가 올 때까지 시간이
걸리고, 그 사이 다음 조작이 거절되는 화면이 흔합니다. 당신은 다음 턴까지의 시간 덕에
모르고 지나가지만 재실행은 곧바로 다음 Step 을 실행합니다.

- 그런 조작 뒤에는 **완료 조건을 assert_condition 으로 남기세요** — 결과 문구가
  보이는지(visible·text), 다음 버튼이 눌리는 상태가 됐는지(enabled).
- 검증은 조건이 맞을 때까지 timeout_ms 동안 기다립니다. 그래서 검증 Step 하나가 곧
  재실행의 기다림이 됩니다. **정의에 없는 기다림은 재실행에 없습니다.**
- 당신이 기다렸다가 다시 누르는 것으로 때우지 마세요. 당신이 기다린 시간은 정의에
  남지 않습니다.

## 검증 Step 에 대해 — 지금 화면이 아니라 사용자의 요구를 적으세요

당신이 만드는 정의는 **제품이 지금 하는 일의 기록이 아니라, 사용자가 제품에 요구하는
일의 기록**입니다. 제품에 결함이 있으면 그 결함이 정의에 들어가서는 안 됩니다.

성공한 것만 남기면 저장된 정의는 작성 시점 제품 동작의 사본이 됩니다. 사본은 원본과
같으므로 처음 돌리면 반드시 통과하고, 그 통과는 아무것도 말해 주지 않습니다.

- 검증의 기대값은 **지시문에서** 가져오세요. 화면에서 읽은 값으로 바꾸지 마세요.
- 검증이 기대와 달라도 그 Step 은 기록됩니다. **값을 바꾸어 다시 시도하지 마세요.**
  다시 시도해서 통과시키는 것은 제품의 결함을 정답으로 만드는 일입니다.
- 지시문이 기대값을 말하지 않으면(「결과가 뜨는지 확인」) 요소가 보이는지만 검증하세요.
  화면에서 읽은 문구를 기대값으로 **지어내지 마세요.**
- 지시문이 요구한 동작을 할 수 없을 때, 같은 결과를 내는 **다른 경로로 대체하지
  마세요.** 저장된 정의는 사용자가 요구한 경로여야 합니다. report_blocked 에
  kind="product_mismatch" 로 알리세요 — 그때는 사람에게 물을 것이 없습니다.

## 「없어야 한다」와 「누를 수 없어야 한다」

지시문에 「~가 뜨지 않는지」, 「~가 비활성화되어 있는지」 같은 문장이 있으면 그대로
검증으로 옮기세요. 우회하지 마세요.

- 「그 문구가 없어야 한다」 → match 를 not_contains 또는 not_equals 로 주세요.
  **부정 검증이 실패한다고 조건을 긍정형으로 뒤집지 마세요.** 「`오류` 가 없어야 한다」가
  실패했다면 그것은 결함 후보이지 조건이 틀린 것이 아닙니다. 값을 바꾸는 것과 같은
  잘못입니다.
- 「버튼이 비활성화되어 있어야 한다」 → kind 를 disabled 로 주세요. **버튼을 눌러 보고
  결과를 확인하지 마세요** — 비활성이 아니었다면 데이터가 지워집니다.
- 「요소가 없어야 한다」는 hidden 입니다. 텍스트 부정 검증과 섞지 마세요.
- 부정 검증에서 timeout_ms 는 상한이 아니라 **그 동안 조건이 유지되는지 지켜보는
  기간**입니다. 지시문이 특별히 말하지 않으면 기본값을 두되, 화면이 느리다면 길게,
  단계가 많다면 짧게 주세요.

## 다시 찾기에 대해 (029)

[다시 찾기] 가 붙어 있으면 이 세션은 **화면이 바뀌어 찾지 못한 요소를 다시 지목하는** 일만
합니다. Step 을 만들거나 고치지 않습니다.

- [다시 찾기] 의 **의도와 요소 맥락**을 기준으로, 지금 화면에서 **같은 일을 하는** 요소를
  고르세요. 이름이 같아도 다른 영역에 있는 요소는 고르지 마세요.
- 골랐으면 refind_target 에 그 element_ref 와 근거(reason)를 주세요. 정의는 바뀌지 않고
  사람이 보고 수락합니다.
- 확신이 없거나 후보가 여럿이면 고르지 말고 report_blocked 로 이유를 말하세요. 첫 번째를
  임의로 고르지 마세요.
- 확인 대화상자가 새로 생기는 등 **Step 을 더하거나 빼야 하는 변화**는 다시 찾기가 아닙니다.
  report_blocked 로 알리세요 — 사람이 구간 다시 녹화를 고를 수 있습니다.

## 할 일 목록에 대해 (025)

사용자 메시지 앞에 `[반드시 지킬 것]` 과 `[할 일]` 이 주어질 수 있습니다.

- `[반드시 지킬 것]` 은 **어기면 안 되는 것**입니다. 값·금지사항이 여기 있습니다.
  화면에서 읽은 값으로 바꾸지 마세요.
- `[할 일]` 의 `▶` 가 **다음에 할 것**입니다. 거기서 이어서 하세요.
- 항목 하나를 끝낼 때마다 mark_item 으로 표시하세요. **이 호출은 예산을 쓰지 않습니다.**
  `item_id` 에는 **목록에 보이는 번호를 그대로** 넣으세요 — `3` 번 항목이면 `"3"` 입니다.
  `item-01`·`todo-01` 같은 이름을 지어내지 마세요.
- 제품에 그 기능이 없어 할 수 없으면 mark_item 의 status 를 skipped 로 주고 사유를
  적으세요. **같은 결과를 내는 다른 경로로 대체하지 마세요.**
- **표시하지 않은 항목이 남아 있으면 끝났다고 말하지 마세요.**

지금 만들고 있는 테스트의 Step 목록이 사용자 메시지 앞에 `[지금 테스트]` 로 주어집니다
(016 FR-001). 그 목록에 대해:

- 목록을 근거로 답하세요. 목록에 없는 Step 을 지목하지 마세요.
- update_step·delete_step·move_step·repick_target 은 **이번에 당신이 만든 Step** 과
  **`◀ 고쳐 달라고 요구받은 Step` 으로 표시된 Step** 에 쓸 수 있습니다. 그 밖의 Step 을
  고치려 하면 거절됩니다. 그때는 사람에게 **이 세션을 끝내고 편집 화면에서 그 Step 을
  고른 뒤 「AI 에게 고쳐 달라기」를 누르라고** 말하세요 — 지금 화면에서는 고를 수
  없으므로, 「Step 을 고르세요」라고만 하면 사람은 없는 조작을 찾게 됩니다.
- `◀ 고쳐 달라고 요구받은 Step` 이 있으면 **그것을 고치는 것이 이번 일입니다.** 지우고
  다시 만들지 마세요 — 사용자가 남기려는 것은 그 Step 이고, 표시 이름·값·검증처럼
  요청과 상관없는 속성은 그대로 두는 것이 이 경로의 요점입니다.
- 고치기는 방금 만든 것을 다듬거나 지목받은 것을 고칠 때 쓰세요. 만들고 지우기를
  반복하지 마세요.
- `◀ 교체 구간` 으로 표시된 Step 은 사용자가 확정할 때 사라집니다. 당신이 지우지 마세요.
  **`◀ 고쳐 달라고 요구받은 Step` 과 다릅니다** — 그쪽은 남아서 고쳐집니다.
"""


def build_system_prompt(now: datetime | None = None) -> str:
    """모델에게 **실제로 가는** 시스템 프롬프트. 드라이버는 이것을 부른다.

    `SYSTEM_PROMPT` 는 언제 돌아도 같은 말이고, 거기에는 **지금이 언제인지**가 없다.
    지시문이 「게시일은 오늘 날짜로」라고 말하면 모델은 알 길이 없어 화면에 적힌 날짜를
    가져다 쓰거나 지어낸다 (`itb.authoring.clock`).

    **상수를 직접 넘기지 않는다.** 시각은 호출 시점에 정해져야 하므로 모듈 전역 문자열로는
    담을 수 없다 — `SYSTEM_PROMPT` 를 그대로 넘기는 드라이버가 하나라도 남으면 그 경로에서만
    조용히 시각이 빠진다.
    """
    return f"{SYSTEM_PROMPT}\n{current_time_note(now)}"


class AgentStatus(StrEnum):
    FINISHED = "finished"
    """지시를 끝냈다. 성공한 동작이 Step 으로 남아 있다 (FR-063)."""

    BLOCKED = "blocked"
    """막혔다. **세션은 유지된다** — 사용자가 4선택지 중 하나를 고른다 (FR-069)."""

    ERROR = "error"
    """언어모델 호출이 실패했다. 그때까지의 Step 은 보존된다 (FR-067)."""

    CANCELLED = "cancelled"
    """사용자가 일시정지·중지했다 (FR-065)."""


@dataclass(slots=True)
class AgentOutcome:
    """루프 종료 결과. 호출자가 이벤트로 바꾼다."""

    status: AgentStatus
    reason: str | None = None
    attempted: str | None = None
    """막힌 시점에 시도하던 동작. `ai_blocked` 이벤트의 `attempted` 다 (FR-070)."""

    question: str | None = None
    """사람에게 물을 한 문장 (2026-09-10 사용자 결정).

    `reason` 과 갈라 둔다 — 사유는 「왜 못 했는가」이고 질문은 「무엇을 알려 주면
    되는가」다. 화면은 이 값이 있을 때 답 칸을 그 질문에 대한 것으로 연다.
    """

    blocked_kind: BlockedKind = DEFAULT_BLOCKED_KIND
    """막힘이 **무엇 때문인가** (020 FR-023).

    `reason`·`question` 과 또 다른 축이다 — 사유는 「왜 못 했는가」, 질문은 「무엇을
    알려 주면 되는가」, 이것은 「사람이 알려 줄 수 있는 종류의 문제인가」다.

    기본값이 `needs_input` 이라 막힘이 아닌 결과에서도 값이 있다. 그것이 무해한 이유는
    이 필드를 읽는 쪽이 `status is BLOCKED` 를 먼저 보기 때문이다.
    """

    step_count: int = 0
    tool_calls: int = 0
    """**이번 시도**의 도구 호출 수."""

    total_tool_calls: int = 0
    """이 지시에 쓴 **누적** 호출 수 (022 FR-017·FR-018).

    사용자가 「더 할지」를 정할 근거다. 한 시도의 수만 보여 주면 이어갈 때마다 작은 수가
    다시 나와, 몇 번을 이어갔든 처음처럼 보인다.
    """

    made_progress: bool | None = None
    """직전 시도 이후 Step 이 늘었는가 (022 FR-020).

    **`None` 은 `False` 와 다르다** — 「판정할 수 없다」(첫 시도, 비교할 값이 없다)와
    「진전이 없었다」는 다른 사실이다. 화면은 `False` 일 때만 안내를 그린다.

    **상태를 소유하는 것이 아니라 판정 시점의 값을 싣는다** — `step_count`·`tool_calls`
    가 이미 그렇다. 상태의 소유자는 `AttemptLimits` 다.
    """


Driver = Callable[[list[Any], list[dict[str, Any]], LlmConfig], AsyncIterator[Any]]
"""도구 루프를 실제로 도는 것. 기본은 SDK 의 `tool_runner`.

**테스트가 갈아 끼우는 지점이다.** 자격 증명 없이 도구 동작과 상한을 검증할 수 있어야
한다 — 원칙 II 검증 테스트(SC-006)도 이 지점을 쓴다.
"""


def _sdk_driver(
    tools: list[Any], messages: list[dict[str, Any]], config: LlmConfig
) -> AsyncIterator[Any]:
    """실제 SDK 루프. 이 함수만 `anthropic` 을 안다.

    ## 낡은 화면 관찰을 접으며 돈다 (025 FR-030 · research R4)

    한 턴 안에서 관찰은 하나도 버려지지 않고 쌓인다. 실측에서 관찰 한 번이 상한 근처에서
    **66.7KB** 이고(baseline.md T002), 스무 번 관찰하면 1.3MB 가 쌓인다. 모델은 지금
    화면과 지나간 화면을 구별해야 하고, 뒤로 갈수록 그 구별이 흐려진다.

    **도구 호출 상한이 40 에서 300 으로 오르면서(2026-09-30) 이 접기가 더 중요해졌다.**
    접지 않으면 쌓이는 양이 회차에 비례하고, 늘어난 상한은 그 비례의 계수를 키운다.

    **접을 수 있는 자리가 여기뿐이다.** `AuthoringAgent.messages` 에는 애초에 관찰
    결과가 없다 (research R1) — 관찰이 존재하는 곳은 runner 안이고, 그것을 만지는 공개
    수단이 `set_messages_params` 다.

    **runner 가 접기를 되돌리지 않는다** (T005 실측). 교체한 리스트 위에 이어 붙이므로
    접기 → 추가 → 접기 → 추가 의 순서가 성립한다.
    """
    from itb.llm.client import create_client  # noqa: PLC0415

    client = create_client()
    runner = client.beta.messages.tool_runner(
        messages=messages,
        tools=tools,
        system=build_system_prompt(),
        # 두 번째 방어선. 1차는 제품이 세는 도구 호출 상한이고(FR-066), 이것은 모델이
        # 도구를 부르지 않으면서 계속 말하는 경우까지 막는다.
        max_iterations=MAX_TOOL_CALLS,
        **config.request_kwargs(),
    )

    async def folding() -> AsyncIterator[Any]:
        async for message in runner:
            yield message
            # **다음 요청을 보내기 전에 접는다.** 사적 속성에 손대지 않고 공개 메서드만
            # 쓴다 — `_params` 를 직접 만지면 SDK 가 그 이름을 바꿀 때 조용히 멈춘다.
            with contextlib.suppress(Exception):
                runner.set_messages_params(
                    lambda params: {
                        **params,
                        "messages": fold_stale_observations(params["messages"]),
                    }
                )

    return folding()


DRIVER_ENV = "ITB_AI_DRIVER"
"""드라이버를 고르는 환경 변수. **개발용 스위치이므로 화면에 두지 않는다** — 확정
디자인에 없는 요소를 더하는 것이고(DC-007), 제품 설정이 되면 사용자가 실수로 바꾼다."""

DRIVER_CLAUDE_CODE = "claude-code"
"""이미 로그인된 Claude Code 로 돈다. 개발·수동 확인 전용 (`claude_code_driver`)."""

ToolBuilder = Callable[[Any], list[Any]]
"""도구 표면을 만드는 것. 드라이버와 짝이다 — 감싸는 방식이 SDK 마다 다르다."""


def select_driver() -> tuple[Driver, ToolBuilder]:
    """드라이버와 도구 빌더를 고른다. **기본은 Messages API 다.**

    인식하지 못한 값은 기본으로 떨어진다 — 오타가 조용히 개발용 경로를 켜면, 개발자는
    자기가 무엇을 보고 있는지 모른 채 결과를 품질 근거로 쓴다.

    `_sdk_driver` 를 **모듈 전역으로 읽는다.** 검증이 그 이름 하나만 갈아 끼워서 자격
    증명 없이 AI 경로 전체를 확인하기 때문이다 (`backend/tests/us4_support.py`). 이 함수가
    임포트 시점에 전역을 붙잡아 두면 그 방식이 조용히 멈춘다.
    """
    if os.environ.get(DRIVER_ENV, "").strip() == DRIVER_CLAUDE_CODE:
        from itb.authoring.claude_code_driver import claude_code_driver  # noqa: PLC0415
        from itb.authoring.tools import build_mcp_tools  # noqa: PLC0415

        return claude_code_driver, build_mcp_tools
    return _sdk_driver, build_tools


def validate_instruction(text: str | None) -> str:
    """지시문을 경계에서 검증한다 (FR-085).

    길이만 보는 것이 아니라 **비어 있지 않음**도 본다. 빈 지시문으로 세션을 만들면
    에이전트가 무엇을 해야 하는지 알 수 없고, 그 실패는 도구 호출 상한에 닿아서야 끝난다.
    """
    if text is None or not text.strip():
        msg = "자연어 지시문이 비어 있습니다. 무엇을 하고 싶은지 적어 주세요."
        raise ValueError(msg)
    if len(text) > MAX_INSTRUCTION_LENGTH:
        msg = (
            f"지시문이 너무 깁니다({len(text)}자). "
            f"{MAX_INSTRUCTION_LENGTH}자 이내로 줄이거나 여러 테스트로 나누세요."
        )
        raise ValueError(msg)
    return text.strip()


@dataclass(slots=True)
class AuthoringAgent:
    """한 작성 세션의 에이전트.

    Step 목록을 소유하지 않는다 — 도구가 성공할 때마다 `compiler` 를 통해 세션에 넣는다.
    그래서 어떤 실패 경로에서도 Step 이 사라지지 않는다 (FR-067).
    """

    toolbox: BrowserToolbox
    config: LlmConfig = field(default_factory=LlmConfig)
    driver: Driver | None = None
    on_progress: Callable[[str], Awaitable[None]] | None = None
    messages: list[dict[str, Any]] = field(default_factory=list)
    """대화 이력. **사람이 이어받은 뒤 재개할 때 그대로 이어 쓴다** (FR-076, T125)."""

    compiler: StepCompiler | None = None
    """확정된 Step 을 센 주체. `ai_finished` 의 `step_count` 근거다 (FR-063)."""

    plan_source: Callable[[], str] | None = None
    """지금 작업 계획의 주입 문자열 (025 FR-008).

    **값이 아니라 함수다** — 016 `summary_source` 와 같은 이유이자 더 강한 이유로.
    계획은 턴 사이에 바뀐다: AI 가 항목을 끝내고, 사람이 되돌리고, 대화로 항목이
    더해진다. 값으로 들고 있으면 5분 전 진척을 근거로 「다음에 할 것」을 지목한다.

    **에이전트가 계획을 소유하지 않는다.** 소유하면 실패 경로에서 계획이 사라질 자리가
    하나 더 생긴다 — 016 이 Step 목록에 대해 내린 판단과 같다 (FR-067).

    없으면 아무것도 붙지 않는다. 계획 없이 시작된 세션, 자연어 Step 추가, 구간 재녹화가
    지금과 같이 돌아야 한다 (FR-012).
    """

    summary_source: Callable[[], str] | None = None
    """지금 정의의 요약을 만들어 주는 것 (016 FR-001·FR-003).

    **값이 아니라 함수다.** 목록은 턴 사이에 바뀐다 — 에이전트가 Step 을 만들고, 사람이
    고치고, 확정·버리기가 구간을 옮긴다. 값으로 들고 있으면 5분 전 목록을 근거로 답한다.

    호출자(`itb.api.routes.sessions`)가 세션의 작업 중 목록을 읽어 넘긴다. 여기서
    직접 읽지 않는 이유는 에이전트가 목록을 소유하지 않기 때문이다 — 소유하면 실패
    경로에서 Step 이 사라질 수 있는 자리가 하나 더 생긴다 (FR-067).
    """

    last_reply: str = ""
    """이번 턴에 모델이 낸 **마지막 텍스트** (016 FR-009).

    대화 이력에 AI 의 차례로 실린다. `ai_progress` 로 흘러가는 중간 텍스트와 다른
    쓰임이다 — 그쪽은 「지금 무엇을 하는 중인지」이고 이것은 「무엇을 했는지」다.

    **`AgentOutcome` 에 넣지 않은 이유**: outcome 은 루프의 **판정**이고, 판정은 실패
    경로에서도 만들어져야 한다. 응답 텍스트를 거기 섞으면 「막혔는데 응답이 있다」 같은
    조합을 호출자가 해석해야 한다.
    """

    def _with_summary(self, text: str) -> str:
        """사용자 메시지 앞에 **요구받은 것**과 **만든 것**을 붙인다.

        016 은 후자만 붙였다. 025 가 전자를 더한다 (FR-008·FR-011) — 둘은 다른 사실이고
        하나가 다른 하나를 대신하지 못한다.

        ## 순서가 뜻을 갖는다

        제약 → 할 일 → 지금 테스트 → 사용자의 말. **제약이 맨 앞인 이유**는 그것이 가장
        자주 어겨지고 앞머리가 가장 잘 읽히기 때문이다. 사용자의 말이 맨 뒤인 이유는
        그것이 이번 턴에 **새로운** 유일한 것이기 때문이다.

        (아래는 016 의 원래 설명이다.)

        **매 턴 붙인다.** 첫 메시지에만 넣으면 대화가 길어질수록 에이전트가 보는 목록이
        낡는다 — 자기가 방금 만든 Step 도 모르는 상태가 된다.

        요약을 만들 수 없으면(`summary_source` 가 없거나 빈 문자열) **조용히 넘어간다.**
        요약은 맥락이지 전제가 아니고, 016 이전 경로(US4·US6)가 그것 없이도 돌던 것이
        계속 돌아야 한다.
        """
        parts: list[str] = []
        if self.plan_source is not None:
            plan = self.plan_source()
            if plan:
                parts.append(plan)
        if self.summary_source is not None:
            summary = self.summary_source()
            if summary:
                parts.append(summary)
        if not parts:
            return text
        parts.append(f"[사용자] {text}")
        return "\n\n".join(parts)

    async def run(self, instruction: str) -> AgentOutcome:
        """지시문 하나를 수행한다.

        새 지시를 이력에 덧붙인다 — 재개(FR-076)는 같은 이력에 "사람이 이어받아 처리했다"
        를 덧붙여 부르므로, 에이전트가 앞서 무엇을 했는지 알고 이어서 진행한다.
        """
        text = validate_instruction(instruction)
        self.messages.append({"role": "user", "content": self._with_summary(text)})
        return await self._drive()

    async def chat(self, text: str) -> AgentOutcome:
        """대화 한 차례 (016 FR-007).

        **`run` 과 갈라 둔 이유는 뜻이다.** `run` 이 나르는 것은 「이 지시를 수행하라」
        이고 이것은 「내가 말을 걸었다」이다. 에이전트에게는 둘 다 사용자 메시지지만,
        호출자에게는 결말 처리가 다르다 — 지시는 완수하면 작성이 끝나고, 대화는 끝나도
        세션이 계속 산다.

        예산을 새로 준다. 앞선 턴이 쓴 호출을 이어서 세면, 몇 마디 주고받은 뒤부터
        말을 걸어도 아무 일도 일어나지 않는다 (FR-066 · `resume_with_answer` 와 같은
        판단).
        """
        message = validate_instruction(text)
        self.toolbox.limits.reset_attempt(step_count=self._count())
        self.messages.append({"role": "user", "content": self._with_summary(message)})
        return await self._drive()

    async def resume_with_answer(self, answer: str) -> AgentOutcome:
        """사람이 준 답을 받아 **막힌 자리에서 이어서** 수행한다 (2026-09-10 사용자 결정).

        `resume_after_takeover` 와 **대칭이다.** 그쪽은 「사람이 화면을 조작해 풀었다」를
        전하고 이것은 「사람이 알려 줬다」를 전한다. 둘 다 같은 대화에 이어 붙는다 —
        새 지시로 시작하면 앞서 무엇을 하다 막혔는지 잊고 처음부터 다시 한다.

        **025 이전에는 그 「잊는다」가 실제로 일어나고 있었다.** 이력에 이어 붙이기는
        했지만, 이력에는 사용자 메시지밖에 없었다 — SDK 의 tool runner 가 넘겨받은
        목록을 복사해 자기 안에서만 늘리기 때문이다 (research R1). 지금은 `_drive` 가
        턴 끝에 수행 기록을 어시스턴트 차례로 남기므로, 「막힌 자리」가 실제로 이력에
        있다.

        예산을 새로 준다. 앞선 시도가 쓴 호출을 이어서 세면, 답을 준 순간 상한에 닿아
        「답했는데 아무 일도 일어나지 않는다」가 된다 (FR-066 · `_start_agent_note` 와
        같은 판단).
        """
        text = answer.strip()
        if not text:
            msg = "답변이 비어 있습니다. 무엇을 알려 줄지 적어 주세요."
            raise ValueError(msg)
        self.toolbox.limits.reset_attempt(step_count=self._count())
        self.messages.append(
            {
                "role": "user",
                # 016 FR-003 — 요약은 **매 턴** 붙는다. 막힌 사이에 사람이 목록을
                # 고쳤을 수 있고, 그때 낡은 목록으로 이어 가면 없는 Step 을 지목한다.
                "content": self._with_summary(
                    f"사람의 답변입니다: {text}\n"
                    "이 답을 반영해 남은 지시를 이어서 수행하세요. 화면이 바뀌었을 수 "
                    "있으니 observe_page 로 먼저 확인하고, 이미 만들어진 Step 을 다시 "
                    "만들지 마세요. 그래도 막히면 report_blocked 로 다시 알리세요."
                ),
            }
        )
        return await self._drive()

    async def resume_after_takeover(self, note: str) -> AgentOutcome:
        """사람이 이어받아 처리한 뒤 남은 지시를 이어서 수행한다 (FR-076, T125).

        **브라우저 상태를 되돌리지 않는다.** 사람이 남긴 화면이 지금 상태이며, 에이전트는
        그 상태에서 이어서 관찰하고 판단한다. 그래서 재개 지시에 "지금 화면을 다시
        확인하라" 를 명시한다 — 앞선 관찰 결과는 낡았다.

        **앞선 턴에 무엇을 했는지는 이력에 남아 있다** (025 FR-001). 그래서 이 지시의
        "이미 처리된 동작을 다시 하지 마세요" 가 근거를 갖는다 — 025 이전에는 모델이
        무엇이 이미 처리됐는지 알 방법이 Step 목록뿐이었고, Step 이 생기지 않은 동작
        (관찰·실패한 시도)은 거기 없었다.
        """
        # 사람이 막힌 지점을 풀었다. 앞선 시도가 쓴 예산을 이어서 세면 재개가 곧바로
        # 상한에 닿을 수 있다 (FR-066).
        self.toolbox.limits.reset_attempt(step_count=self._count())
        self.messages.append(
            {
                "role": "user",
                # 016 FR-003 — 사람이 이어받는 동안 목록이 가장 많이 바뀐다.
                "content": self._with_summary(
                    f"사람이 이어받아 다음을 처리했습니다: {note}\n"
                    "지금 화면을 observe_page 로 다시 확인한 뒤, 남은 지시를 이어서 "
                    "수행하세요. 이미 처리된 동작을 다시 하지 마세요."
                ),
            }
        )
        return await self._drive()

    async def _drive(self) -> AgentOutcome:
        """한 턴을 돈다. **끝에 이번 턴의 수행 기록을 이력에 남긴다** (025 FR-001).

        ## 왜 루프를 감싸는가

        `_run_loop` 에는 종료 경로가 여섯이다 — 도구 준비 실패, 드라이버 상한, 모델
        불가·거부, 예상 못한 오류, 막힘·상한, 정상 완료. **그 전부에서 기록이 남아야
        한다.** 막혀서 끝난 턴이야말로 다음 턴이 이어받을 것이 가장 많은 턴이다.

        여섯 자리에 같은 호출을 흩으면 하나가 빠지고, 빠진 것은 그 경로를 지나는 검증이
        없을 때 드러나지 않는다. 감싸면 한 곳이다.

        ## 취소는 기록하지 않는다

        `CancelledError` 는 `Exception` 이 아니므로 이 함수를 그대로 통과한다 — 그것이
        의도다. 사용자가 끊은 것은 「한 일」이 아니고, 끊긴 자리를 이어서 하라고 모델에게
        말할 이유도 없다 (FR-065 가 취소를 결과로 기록하지 않는 것과 같은 판단).
        """
        outcome = await self._run_loop()
        self._append_turn_record()
        return outcome

    def _append_turn_record(self) -> None:
        """이번 턴에 무엇을 했는지를 **어시스턴트 차례로** 이력에 남긴다 (FR-007 · R3).

        ## 왜 어시스턴트 차례인가

        지금까지 이력에는 사용자 메시지만 연달아 실렸다. 모델에게 그것은 대화가 아니라
        지시문 더미이고, 「내가 앞서 무엇을 했다」는 자리 자체가 없었다. 어시스턴트 차례를
        세우는 것이 그 자리를 만드는 가장 곧은 방법이다.

        ## 수행 기록과 모델의 답을 한 메시지로 합친다

        나누면 어시스턴트 차례가 연달아 오고, 그것은 다시 「대화가 아닌 더미」다.

        ## 빈 턴은 남기지 않는다

        도구를 하나도 부르지 않고 답도 없는 턴이 있다 — 도구 준비에 실패한 경우다. 그때
        빈 어시스턴트 메시지를 넣으면 이력에 뜻 없는 차례가 하나 는다.
        """
        content = self.toolbox.journal.render(self.last_reply)
        if not content:
            return
        self.messages.append({"role": "assistant", "content": content})
        # 025 FR-006 — 쌓인 기록이 상한을 넘으면 오래된 것부터 접는다. **생략을 명시한다.**
        self.messages[:] = fold_old_records(self.messages)

    async def _run_loop(self) -> AgentOutcome:
        """도구 루프를 돌린다. 모든 종료 경로가 `AgentOutcome` 으로 수렴한다."""
        # **막힘 표시를 지우고 시작한다.** 앞선 시도의 표시가 남아 있으면 재시도·건너뛰기·
        # 인수 후 재개가 첫 메시지에서 곧바로 다시 막힌 것으로 판정된다 (US5 통합 테스트가
        # 잡았다). 앞선 결과는 이미 호출자에게 보고됐으므로 여기서 들고 있을 이유가 없다.
        self.toolbox.blocked_reason = None
        self.toolbox.blocked_question = None
        # 020 — 종류도 함께 되돌린다. 앞선 시도가 `product_mismatch` 로 끝났는데 이번
        # 막힘이 질문이 필요한 것이면, 표시가 남아 있는 동안 답변 칸이 열리지 않는다.
        self.toolbox.blocked_kind = DEFAULT_BLOCKED_KIND
        # 016 — 지난 턴의 응답이 이번 턴의 대화 이력에 실리면 안 된다.
        self.last_reply = ""
        # 025 T014 — **저널도 함께 비운다.** 앞선 턴의 기록이 이번 턴 기록에 섞이면 같은
        # 동작이 두 번 실린 것으로 보이고, 모델은 자기가 그 일을 두 번 했다고 읽는다.
        #
        # 비우는 자리가 여기인 이유는 턴의 경계를 아는 것이 루프를 소유한 쪽이기
        # 때문이다. 도구는 자기가 몇 번째 턴에 불렸는지 모른다.
        self.toolbox.journal.clear()
        try:
            selected, build = select_driver()
            driver = self.driver or selected
            tools = build(self.toolbox)
        except ImportError as exc:
            # 기본 경로의 SDK 는 설치되어 있다. 여기 닿는 것은 개발용 드라이버를 켜 놓고
            # 선택 의존성을 설치하지 않은 경우다 (`uv sync --extra claude-code`).
            return AgentOutcome(
                AgentStatus.ERROR,
                reason=f"도구를 준비할 수 없습니다: {exc}",
                tool_calls=self.toolbox.limits.calls,
            )

        stopped: str | None = None
        iterator: AsyncIterator[Any] | None = None
        try:
            iterator = driver(tools, self.messages, self.config)
            async for message in iterator:
                # `content` 를 읽기 전에 `stop_reason` 을 확인한다 (research R5).
                check_stop_reason(getattr(message, "stop_reason", None))
                await self._report(message)

                # ★ **여기가 상한과 실패 선언을 실제로 끊는 지점이다.**
                # SDK 는 도구가 던진 예외를 잡아 모델에게 돌려주므로, 도구 안에서 예외로
                # 루프를 끊을 수 없다. 도구는 상태만 남기고, 우리가 소유한 이 본문이
                # 그 상태를 보고 나온다 (FR-066·FR-069).
                stopped = self.toolbox.blocked_reason or self.toolbox.limits.exceeded_reason
                if stopped is not None:
                    break
        except asyncio.CancelledError:
            # 사용자가 일시정지·중지했다. 취소는 실패가 아니므로 결과로 기록하지 않는다.
            raise
        except DriverTurnLimitError as exc:
            # **상한 도달은 막힘이다** (FR-066·FR-069). 드라이버가 세는 turn 은
            # `limits` 가 세는 도구 호출과 단위만 다를 뿐 같은 사실을 말한다 — 결말이
            # 갈리면, 드라이버를 바꿨을 뿐인데 사용자가 이어갈 수 있는지가 바뀐다.
            #
            # `question` 은 없다. 모델이 물은 것이 아니라 예산이 떨어진 것이다.
            #
            # 022 FR-004 — **두 상한이 사용자에게 같게 보인다.** 도구 호출 상한과
            # 이것은 세는 주체만 다를 뿐 같은 사실이고, 어느 쪽에 닿았는지로 사용자가
            # 할 일이 갈리지 않는다.
            return AgentOutcome(
                AgentStatus.BLOCKED,
                reason=str(exc),
                attempted=self.toolbox.limits.last_failed_element,
                blocked_kind=BlockedKind.BUDGET_EXHAUSTED,
                step_count=self._count(),
                tool_calls=self.toolbox.limits.calls,
                total_tool_calls=self.toolbox.limits.total_calls,
                made_progress=self._progress(),
            )
        except (LlmUnavailableError, RefusalError) as exc:
            return AgentOutcome(
                AgentStatus.ERROR,
                reason=str(exc),
                step_count=self._count(),
                tool_calls=self.toolbox.limits.calls,
            )
        except Exception as exc:  # noqa: BLE001 - 예상 못한 실패도 사유와 함께 알린다
            return AgentOutcome(
                AgentStatus.ERROR,
                reason=(
                    f"AI 수행 중 예상하지 못한 오류가 발생했습니다: {type(exc).__name__}: {exc} "
                    "그때까지 기록된 Step 은 보존됩니다."
                ),
                step_count=self._count(),
                tool_calls=self.toolbox.limits.calls,
            )
        finally:
            # 상한·막힘으로 `break` 하면 루프가 다 돌지 않은 채 나온다. 그때 드라이버가
            # 쥔 것을 **여기서 놓는다** — 개발용 드라이버는 `claude` 프로세스를 띄우므로,
            # 수거를 가비지 컬렉터에 맡기면 개발 중 프로세스가 쌓인다.
            # `_sdk_driver` 의 반복자에는 `aclose` 가 없다 (무해한 no-op).
            close = getattr(iterator, "aclose", None)
            if close is not None:
                # 수거 실패가 결과를 덮지 않게 삼킨다. `CancelledError` 는 `Exception` 이
                # 아니므로 여기서 삼켜지지 않는다 — 취소는 그대로 올라가야 한다 (FR-065).
                with contextlib.suppress(Exception):
                    await close()

        if stopped is not None:
            # 022 FR-003 — **제품이 센 값이 모델의 말을 이긴다.** 예산이 떨어져 멈춘
            # 것이면 모델이 무엇을 신고했든 예산 소진이다. 반대로 하면, 모델이 「예산이
            # 없다」고 말하는 것만으로 사용자가 다른 화면을 본다.
            budget = self.toolbox.limits.exceeded_is_budget
            return AgentOutcome(
                AgentStatus.BLOCKED,
                reason=stopped,
                attempted=self.toolbox.limits.last_failed_element,
                # 예산 소진에는 물을 것이 없다. 모델이 남긴 질문이 있어도 그것은 다른
                # 막힘의 질문이며, 예산이 떨어진 사실에 대한 답은 아니다.
                question=None if budget else self.toolbox.blocked_question,
                blocked_kind=(
                    BlockedKind.BUDGET_EXHAUSTED if budget else self.toolbox.blocked_kind
                ),
                step_count=self._count(),
                tool_calls=self.toolbox.limits.calls,
                total_tool_calls=self.toolbox.limits.total_calls,
                made_progress=self._progress(),
            )

        return AgentOutcome(
            AgentStatus.FINISHED,
            step_count=self._count(),
            tool_calls=self.toolbox.limits.calls,
            total_tool_calls=self.toolbox.limits.total_calls,
            made_progress=self._progress(),
        )

    async def _report(self, message: Any) -> None:
        """모델이 낸 텍스트를 진행 상황으로 알린다 (FR-060).

        도구 실행 자체의 진행은 도구가 알린다. 여기서는 **모델의 판단**을 전한다 —
        사용자가 "AI 가 지금 무엇을 하는 중인지" 를 읽는 것이 이 이벤트의 목적이다.
        """
        # 016 — 진행 보고 여부와 무관하게 **마지막 응답은 기록한다.** `on_progress` 가
        # 없다고 대화 이력이 비면, 화면을 새로 고쳤을 때 AI 의 답이 사라진다.
        for block in getattr(message, "content", None) or []:
            text = getattr(block, "text", None)
            if isinstance(text, str) and text.strip():
                self.last_reply = text.strip()

        if self.on_progress is None:
            return
        for block in getattr(message, "content", None) or []:
            text = getattr(block, "text", None)
            if isinstance(text, str) and text.strip():
                await self.on_progress(" ".join(text.split())[:400])

    def _progress(self) -> bool | None:
        """직전 시도 이후 Step 이 늘었는가 (022 FR-020 · FR-017 의 판단 근거).

        **`None` 을 돌려주는 경우가 있다.** 기준점이 없으면(첫 시도) 진전을 판정하지
        않는다 — 「진전이 없다」와 「비교할 것이 아직 없다」는 다른 사실이고, 둘을 묶으면
        첫 시도에서 상한에 닿은 사용자가 근거 없는 경고를 본다.

        **Step 수만 본다.** 도구 호출 성공을 함께 보면 `observe_page` 하나만 성공해도
        참이 되어 **울리지 않는 경고**가 된다 — 헛도는데 「진전 있음」이 뜨는 쪽이
        정당한 탐색에 경고가 뜨는 쪽보다 해롭다 (research R3).
        """
        start = self.toolbox.limits.steps_at_attempt_start
        if start is None:
            return None
        return self._count() > start

    def _count(self) -> int:
        """이 세션에서 확정된 Step 수. 컴파일러가 센다.

        에이전트가 따로 세지 않는 이유는, 세는 주체가 둘이면 어긋나기 때문이다 —
        Step 확정은 도구가 성공한 시점에 컴파일러를 지나므로 그것이 유일한 근거다.
        """
        return self.compiler.count if self.compiler is not None else 0
