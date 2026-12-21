/**
 * 029 — 다시 찾기의 입구와 수락 배선 (ui-contract §1·§2·§5 · SC-009).
 *
 * 잡는 결함: ① 입구가 요소 찾기 실패가 아닌 실패에서도 열리거나, 잠긴 사유 없이 사라진다.
 * ② `refind` 제안이 띠의 수락 버튼까지 닿지 않는다 — props 를 빠뜨려도 타입 검사가 통과하는
 * 자리가 있다(026 교훈).
 */
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { SessionWorkbench } from "../src/pages/SessionScreen";
import { sessionProps } from "./helpers/session";
import { clickStep, sessionView } from "./helpers/workbench";

afterEach(cleanup);

function finishedWith(code: string) {
  const onRefind = vi.fn();
  render(
    <SessionWorkbench
      {...sessionProps({
        view: sessionView({ state: "completed", steps: [clickStep({ id: "st-1" })] }),
        outcomeOf: () => "fail",
        failure: { index: 0, message: "요소를 찾을 수 없습니다", code },
        onRefind,
      })}
    />,
  );
  const button = document.querySelector<HTMLButtonElement>('button[data-action="ai.refind"]');
  return { button, onRefind };
}

it("요소 찾기 실패면 입구가 열려 실패 Step 으로 가고, 다른 실패면 잠긴 사유를 말한다", () => {
  const open = finishedWith("ELEMENT_NOT_READY");
  expect(open.button, "입구가 없다").not.toBeNull();
  expect(open.button?.disabled).toBe(false);
  fireEvent.click(open.button as HTMLButtonElement);
  expect(open.onRefind).toHaveBeenCalledWith("st-1");
  cleanup();

  const locked = finishedWith("STEP_FAILED");
  expect(locked.button?.disabled).toBe(true);
  expect(document.querySelector('[data-disabled-reason="ai.refind"]')?.textContent).toContain(
    "요소를 찾지 못해 실패한 Step 에만",
  );
  // FR-011: 잠긴 이유만이 아니라 대신 할 일(직접 편집·구간 다시 녹화)까지 말한다.
  expect(document.querySelector('[data-disabled-reason="ai.refind"]')?.textContent).toContain(
    "구간을 다시 녹화",
  );
});

it("제안이 오면 띠의 수락 버튼이 열리고 누르면 수락 통로로 간다", () => {
  const onRefindAccept = vi.fn();
  render(
    <SessionWorkbench
      {...sessionProps({
        view: sessionView({
          state: "paused",
          steps: [clickStep({ id: "st-1", label: "지우기 클릭" })],
          refind: {
            step_id: "st-1",
            target_index: 0,
            label: "지우기 클릭",
            has_intent: false,
            proposal: {
              slot: "target",
              reason: "이름이 같다",
              old_description: "버튼 「지우기」",
              new_description: "버튼 「초기화」",
              old_candidates: [],
              new_candidates: [{ kind: "role", value: "button 초기화", status: "verified" }],
              old_screenshot_url: "/api/tests/TC-001/last-pass/st-1.png",
              new_screenshot_url: null,
            },
          },
        }),
        onRefindAccept,
      })}
    />,
  );
  expect(document.querySelector('[data-cell="refind-no-intent"]')).not.toBeNull();
  const accept = document.querySelector<HTMLButtonElement>('button[data-action="ai.refindAccept"]');
  expect(accept?.disabled).toBe(false);
  fireEvent.click(accept as HTMLButtonElement);
  expect(onRefindAccept).toHaveBeenCalledTimes(1);
});
