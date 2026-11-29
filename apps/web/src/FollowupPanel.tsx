import { ArrowRight } from "lucide-react";
import type { Report } from "./types";

export function FollowupPanel({ report, onFollowup }: { report: Report; onFollowup: (report: Report) => void }) {
  return (
    <section className="panel followup">
      <h2>继续分析</h2>
      <p className="muted">沿用本报告的固定提交创建新分析，保留原报告与证据。</p>
      <button onClick={() => onFollowup(report)}>
        以相同快照提出问题 <ArrowRight size={15} />
      </button>
    </section>
  );
}
