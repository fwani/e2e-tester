/**
 * 007 T027 — 구현 개수 (SC-001 · SC-011).
 *
 * **사용자가 제기한 문제를 직접 센다.** "다 따로 만드니까 사용성이 떨어진다" 는 말의
 * 코드 상 형태가 이것이다 — Step 목록을 그리는 구현이 **4벌**, Step 상세가 **2벌**이었다.
 *
 * 2026-12-21 (헌법 v1.2.0 Gate 4) — 이행 예산(`REMAINING_BUDGET`)·옛 파일 목록·017 옛 대화상자
 * 심볼 검사를 지웠다. 예산은 0 으로 끝났고, 지운 파일을 다시 참조하면 `tsc` 가 잡는다
 * (migration done, TS 가 대신한다). 남은 것은 껍데기가 하나인가 — 통합 화면이 **또 하나의
 * 구현**이 되는 순간을 잡는 검사다.
 *
 * 파일 목록을 `node:fs` 가 아니라 `import.meta.glob` 으로 읽는 이유: `@types/node` 를
 * 들이지 않기 위해서다.
 */
import { describe, expect, it } from "vitest";

/** `src` 전체의 경로 → 소스 텍스트. 경로는 이 파일 기준의 상대 경로다. */
const SOURCES = import.meta.glob("../src/**/*.{ts,tsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

describe("구현 개수 (T027 · SC-001)", () => {
  /**
   * 2회차 SC-011 — **한 테스트를 다루는 국면은 스스로 껍데기를 만들지 않는다.**
   *
   * `Artboard` 를 직접 부르는 페이지가 있으면 그 화면은 자기 껍데기를 갖는다. 그것이
   * 1회차에 만들기 흐름의 껍데기가 3벌이던 형태다 (S-14). 국면 어댑터는 `Workbench`
   * 를 지나야 하고, `Workbench` 하나만 `Artboard` 를 부른다.
   *
   * `TestList`·`ProjectSetup`·`KeyManagement`·`SecretValues` 는 한 테스트의 국면이
   * 아니므로 예외다 (FR-217a). `ImportPreview`(014)도 같다 — 프로젝트 단위 조작이며
   * 다루는 대상이 테스트 하나가 아니라 **파일 하나**다.
   */
  it("국면 어댑터가 스스로 껍데기를 만들지 않는다 (SC-011 · FR-259)", () => {
    /** 한 테스트를 다루지 않는 화면 — 통합 대상이 아니다 (FR-217a) */
    const NOT_A_PHASE = [
      "TestList",
      "ProjectSetup",
      "KeyManagement",
      "SecretValues",
      "ImportPreview",
    ];

    const offenders = Object.entries(SOURCES)
      .filter(([path]) => /\/src\/pages\//.test(path))
      .filter(([path]) => !NOT_A_PHASE.some((n) => path.includes(n)))
      .filter(([, text]) => /<Artboard[\s>]/.test(text))
      .map(([path]) => path.replace(/^\.\.\/src\//, ""));

    expect(
      offenders,
      `국면 어댑터가 자기 Artboard 를 갖는다 — 껍데기가 둘이 된다:\n  ${offenders.join("\n  ")}`,
    ).toEqual([]);
  });

  it("Artboard 를 부르는 통합 껍데기가 하나다 (SC-003 · FR-217)", () => {
    const callers = Object.entries(SOURCES)
      .filter(([path]) => /\/src\/components\/workbench\//.test(path))
      .filter(([, text]) => /<Artboard[\s>]/.test(text))
      .map(([path]) => path.replace(/^\.\.\/src\//, ""));
    expect(callers).toEqual(["components/workbench/Workbench.tsx"]);
  });
});
