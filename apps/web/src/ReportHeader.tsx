import { Download } from "lucide-react";
import { statusLabel, terminal, type Report, type Run } from "./types";
import { Badge } from "./ui";

export function ReportHeader({
  run,
  report,
  busy,
  connection,
  lastMessage,
  onCancel,
}: {
  run: Run;
  report?: Report;
  busy: boolean;
  connection: string;
  lastMessage?: string;
  onCancel: () => Promise<void>;
}) {
  return (
    <>
      <div className="report-heading">
        <div>
          <div className="eyebrow">IMPACT ANALYSIS / {run.run_id.slice(0, 12)}</div>
          <h1>
            变更影响报告 <Badge status={run.status} />
            {report && (
              <Badge status={typeof report.completeness === "string" ? report.completeness : "unknown"} />
            )}
          </h1>
          <p className="muted">
            {report
              ? `${report.base.commit_sha.slice(0, 10)} → ${report.head.commit_sha.slice(0, 10)} · 报告版本 ${report.revision}`
              : "正在冻结快照并分析代码关系"}
          </p>
        </div>
        <div className="actions">
          {!terminal(run.status) && (
            <button disabled={busy} onClick={() => void onCancel()}>
              取消分析
            </button>
          )}
          {report && (
            <details className="export">
              <summary>
                <Download size={15} />
                导出报告
              </summary>
              <div>
                {["json", "markdown", "html"].map((f) => (
                  <a key={f} href={`/api/analyses/${run.run_id}/export?format=${f}`} download>
                    {f.toUpperCase()}
                  </a>
                ))}
              </div>
            </details>
          )}
        </div>
      </div>
      {run.payload?.agent &&
        report?.limitations.some((item) =>
          /model_unavailable|REPOSCOPE_LLM_MODEL|REPOSCOPE_LLM_API_KEY/.test(item),
        ) && (
          <div className="progress" role="status">
            模型补查未配置，本报告已降级为基础结构分析；未产生模型补查结论。
          </div>
        )}
      {run.error != null && (
        <div className="error" role="alert">
          {typeof run.error === "string" ? run.error : JSON.stringify(run.error)}
        </div>
      )}
      {!terminal(run.status) && (
        <div className="progress">
          <span className="dot" />
          {lastMessage || statusLabel(run.status)}
          <small>{connection}</small>
        </div>
      )}
    </>
  );
}
