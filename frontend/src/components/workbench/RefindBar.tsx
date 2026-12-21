/**
 * 다시 찾기 띠와 제안 비교 패널 (029 US1·US2 · ui-contract §3).
 *
 * `refind !== null` 일 때만 나타난다. `StepEditBar` 와 **자리가 같고 하는 일이 다르다** —
 * 이쪽은 정의를 바꾸지 않은 **제안**을 보여 주고, 사람이 받아들일 때만 대상이 바뀐다
 * (원칙 IV · PRD §15).
 *
 * 수락 가능 여부는 표가 정한다(C21). 화면이 제안 유무를 다시 판정하지 않는다.
 */
import { useState } from "react";

import type { RefindCandidate, RefindView } from "../../api/client";
import type { ActionId } from "../../lib/actions";
import type { CapabilityMap } from "../../lib/capabilities";
import { stepNumber } from "../../lib/wording";
import { Notice } from "../../ui/Notice";
import { ActionButton } from "./ActionButton";

export interface RefindBarProps {
  refind: RefindView;
  capabilities: CapabilityMap;
  /** AI 가 `report_blocked` 로 끝났으면 그 사유 (T039). 흐름이 바뀐 경우의 출구를 함께 말한다 */
  blockedReason?: string | null;
  onAccept: () => void;
  onReject: () => void;
  onRemedy?: (action: ActionId) => void;
}

export function RefindBar({
  refind,
  capabilities,
  blockedReason,
  onAccept,
  onReject,
  onRemedy,
}: RefindBarProps) {
  const proposal = refind.proposal;
  return (
    <Notice tone="ai" aria-label="다시 찾기" layout="w-full">
      <span className="font-semibold">
        다시 찾기 — {stepNumber(refind.target_index)} 「{refind.label}」
      </span>
      <span className="text-ink-3" data-cell="refind-status">
        {proposal !== null ? "제안이 왔습니다. 비교한 뒤 수락하거나 그만두세요" : "AI 가 찾는 중"}
      </span>
      <div className="ml-auto flex items-center gap-s2">
        <ActionButton
          action="ai.refindAccept"
          capability={capabilities["ai.refindAccept"]}
          emphasis
          onRun={onAccept}
          onRemedy={onRemedy}
        />
        <ActionButton
          action="ai.refindReject"
          capability={capabilities["ai.refindReject"]}
          onRun={onReject}
          onRemedy={onRemedy}
        />
      </div>
      {blockedReason ? (
        <p className="w-full text-ink-3" data-cell="refind-blocked">
          AI 가 찾지 못했습니다 — {blockedReason}. 화면 흐름이 바뀌었다면 「구간 다시 녹화」로
          그 구간을 새로 만드세요.
        </p>
      ) : null}
      {proposal !== null ? (
        <>
          {!refind.has_intent ? (
            <p className="w-full text-ink-3" data-cell="refind-no-intent">
              의도 기록이 없어 Step 이름과 옛 대상만으로 찾았습니다 — 꼼꼼히 확인하세요.
            </p>
          ) : null}
          <div className="refind-compare" aria-label="제안 비교">
            <RefindSide
              title="옛 대상"
              description={proposal.old_description}
              candidates={proposal.old_candidates}
              shotUrl={proposal.old_screenshot_url}
              missingShot="옛 화면 없음"
            />
            <RefindSide
              title="새 대상"
              description={proposal.new_description}
              candidates={proposal.new_candidates}
              shotUrl={proposal.new_screenshot_url}
              missingShot="지목 시점 화면 없음"
            />
          </div>
        </>
      ) : null}
    </Notice>
  );
}

function RefindSide({
  title,
  description,
  candidates,
  shotUrl,
  missingShot,
}: {
  title: string;
  description: string;
  candidates: RefindCandidate[];
  shotUrl: string | null;
  missingShot: string;
}) {
  // 마지막 통과 화면은 없을 수 있다(404). 깨진 그림 대신 사실을 말한다.
  const [broken, setBroken] = useState(false);
  return (
    <section className="refind-side">
      <h4>{title}</h4>
      <span>{description}</span>
      <ul className="refind-candidates">
        {candidates.map((c) => (
          <li key={`${c.kind}:${c.value}`}>
            {c.kind} · {c.value} ({c.status})
          </li>
        ))}
      </ul>
      {shotUrl !== null && !broken ? (
        <img className="refind-shot" src={shotUrl} alt={`${title} 화면`} onError={() => setBroken(true)} />
      ) : (
        <span className="refind-shot-missing">{missingShot}</span>
      )}
    </section>
  );
}
