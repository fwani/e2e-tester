/**
 * 029 FR-004 — 의도를 지우면 저장 요청이 「지움」을 말한다.
 *
 * 잡는 결함: 의도 칸을 비우고 저장해도 요청에서 필드가 빠져(`undefined`) 서버가 옛 의도를
 * 그대로 둔다. 비운 것과 손대지 않은 것을 가르지 못하면 지우기가 불가능하다.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { StepDetail } from "../src/components/workbench/StepDetail";
import { capabilitiesFor } from "../src/lib/capabilities";
import { clickStep } from "./helpers/workbench";

afterEach(cleanup);

it("의도를 비우고 저장하면 intent: null 이 가고, 손대지 않으면 보내지 않는다", () => {
  const onSave = vi.fn();
  const step = { ...clickStep({ id: "step-01" }), intent: "검색 조건을 초기화한다" };
  render(
    <StepDetail
      detail={{
        step,
        index: 0,
        attempts: null,
        candidates: null,
        dropCandidates: null,
        repickWaiting: null,
        failure: null,
      }}
      capabilities={capabilitiesFor("paused", { definitionEditable: true, liveBrowser: true })}
      onSave={onSave}
      onRepick={() => undefined}
      onClose={() => undefined}
    />,
  );

  fireEvent.click(screen.getByRole("button", { name: "저장" }));
  expect(onSave.mock.calls[0]?.[0].intent).toBeUndefined();

  fireEvent.change(screen.getByLabelText("Step 의도"), { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "저장" }));
  expect(onSave.mock.calls[1]?.[0].intent).toBeNull();
});
