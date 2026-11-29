import { ExecutionPanel } from "./ExecutionPanel";
import { terminal, type Report, type Run } from "./types";
import { Badge } from "./ui";

export function TestPlanPanel({
  report,
  runStatus,
  busy,
  attempt,
  testRunning,
  testJob,
  onRunTests,
  onCancelTest,
}: {
  report: Report;
  runStatus: string;
  busy: boolean;
  attempt: number;
  testRunning: boolean;
  testJob: Run | null;
  onRunTests: () => Promise<void>;
  onCancelTest: (id: string) => Promise<void>;
}) {
  return (
    <section className="panel tests" id="test-evidence">
      <div className="section-heading">
        <div>
          <h2>回归测试计划</h2>
          <p className="muted">建议运行与执行结果分别记录；通过所选测试不代表所有行为都已验证。</p>
        </div>
        <button
          className="primary"
          disabled={
            busy ||
            (!report.test_plan.nodeids.length &&
              report.test_plan.status !== "collection_required" &&
              attempt === 0) ||
            !terminal(runStatus) ||
            testRunning ||
            attempt >= 3
          }
          onClick={() => void onRunTests()}
        >
          {busy
            ? "正在提交…"
            : attempt >= 3
              ? "已达 3 次验证上限"
              : attempt > 0
                ? "重试验证"
                : "运行建议测试"}
        </button>
      </div>
      <Badge status={report.test_plan.status} />
      {testJob && (
        <div className="progress">
          <span>测试任务</span>
          <Badge status={testJob.status} />
          {!terminal(testJob.status) && (
            <button disabled={busy} onClick={() => void onCancelTest(testJob.run_id)}>
              取消测试
            </button>
          )}
        </div>
      )}
      <div className="test-list">
        {report.test_plan.nodeids.map((id) => (
          <div key={id}>
            <code>{id}</code>
            <span className="muted">已选择</span>
          </div>
        ))}
      </div>
      {!report.test_plan.nodeids.length && (
        <p className="empty">
          {report.test_plan.status === "collection_required"
            ? "测试目录尚待收集。运行计划将先在隔离环境收集测试，再按保守范围执行。"
            : "没有可执行的测试候选，请查看选择理由与回退范围。"}
        </p>
      )}
      <details>
        <summary>选择理由与回退范围</summary>
        <pre>{JSON.stringify(report.test_plan.reasons, null, 2)}</pre>
      </details>
      {report.executions.map((execution, i) => (
        <ExecutionPanel key={i} value={execution} index={i} expanded={i === report.executions.length - 1} />
      ))}
    </section>
  );
}
