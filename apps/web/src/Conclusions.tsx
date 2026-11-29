import type { Report } from "./types";
import { Badge } from "./ui";

export function Conclusions({
  report,
  showAllClaims,
  setShowAllClaims,
  onEvidence,
}: {
  report: Report;
  showAllClaims: boolean;
  setShowAllClaims: (value: boolean) => void;
  onEvidence: (id: string) => void;
}) {
  return (
    <section className="panel conclusions">
      <h2>结论概览</h2>
      {report.claims.length ? (
        report.claims
          .slice(0, showAllClaims ? undefined : 4)
          .map((claim, i) => (
            <div className="claim" key={i}>
              <Badge status={claim.status} />
              <p>{claim.text}</p>
              {claim.evidence_ids.map((id, j) => (
                <button key={id} className="evidence-link" onClick={() => onEvidence(id)}>
                  证据 {j + 1}
                </button>
              ))}
            </div>
          ))
      ) : (
        <p className="muted">当前报告没有生成结论，请查看影响列表和限制。</p>
      )}
      {report.claims.length > 4 && (
        <button className="evidence-link" onClick={() => setShowAllClaims(!showAllClaims)}>
          {showAllClaims ? "收起结论" : `展开全部 ${report.claims.length} 条结论`}
        </button>
      )}
      {report.limitations.length > 0 && (
        <details className="limitations" open>
          <summary>分析边界与未验证项 · {report.limitations.length}</summary>
          <ul>
            {report.limitations.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
