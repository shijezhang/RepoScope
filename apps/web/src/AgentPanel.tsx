import { useEffect, useRef, useState } from "react";
import { api, statusLabel, terminal, type Run } from "./types";

type Hypothesis = {
  hypothesis_id: string; statement: string; status: string;
  evidence_ids: string[]; counterevidence_ids: string[];
  gaps: { question: string; kind: string; resolved: boolean }[];
};
type AgentState = {
  phase: string; version: number; reason?: string;
  plan: { goal: string; hypotheses: Hypothesis[]; next_action: string };
  approval?: { status: string; scope_hash: string; profile_id?: string; expires_at: number;
    base: { commit_sha: string }; head: { commit_sha: string } };
};
type AgentEvent = {
  event_id: number; kind: string; state: string; timestamp: number; tool?: string;
  status?: string; error_code?: string; seconds?: number; evidence_ids?: string[];
  decision?: { tool: string; summary: string }; reason?: string;
};
type AgentDetail = {
  state: AgentState | null;
  usage?: { input_tokens: number; output_tokens: number; charged_tokens: number;
    decisions: number; tools: number; active_seconds: number; unknown_usage: number };
  events: AgentEvent[];
};

const phaseLabel = (phase: string) => ({
  plan: "整理调查目标", investigate: "选择补查动作", act: "获取证据", assess: "检查证据与反例",
  await_input: "等待验证授权", synthesize: "整理结论", review: "复核答案", done: "调查结束",
  needs_attention: "等待结果核对", cancelled: "已取消", interrupted: "已中断",
}[phase] || phase);

export function AgentPanel({ run, onEvidence, onOpen, onRefresh }: {
  run: Run; onEvidence: (id: string) => void; onOpen: (id: string) => void; onRefresh: () => Promise<void>;
}) {
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const [head, setHead] = useState("");
  const [artifact, setArtifact] = useState<{ id: string; runId: string; value: unknown } | null>(null);
  const activeRun = useRef(run.run_id);
  activeRun.current = run.run_id;
  useEffect(() => {
    let alive = true;
    const refresh = () => api<AgentDetail>(`/analyses/${run.run_id}/agent`)
      .then(value => { if (alive) { setDetail(value); setError(""); } })
      .catch(e => { if (alive) setError(String(e)); });
    void refresh();
    const timer = !terminal(run.status) ? setInterval(refresh, 2000) : undefined;
    return () => { alive = false; clearInterval(timer); };
  }, [run.run_id, run.status, run.report?.revision]);
  const state = detail?.state;
  const usage = detail?.usage;
  const answer = run.report?.agent_answer;
  const review = run.report?.metadata?.agent?.semantic_review;
  const reviewMessage = review?.status === "completed"
    ? (review.changed ? "模型复核已修订文字，仍需检查语义" : "模型复核未修改答案")
    : review?.status === "failed" ? "模型复核未采纳，原答案已保留"
    : review?.status === "response_unknown" ? "复核响应未知，已停止自动重试"
    : review?.status === "skipped" ? (review.reason === "source_coverage_blocks_revision" ? "正文覆盖不足，未发送额外复核" : "复核已跳过，原答案保留")
    : review?.status === "pending" ? "模型复核处理中"
    : review?.status === "not_requested" ? "本次未请求源码复核" : "本次未记录额外源码复核";
  async function showArtifact(id: string) {
    const requestedRun = run.run_id;
    setError("");
    try {
      const value = await api<unknown>(`/analyses/${encodeURIComponent(run.run_id)}/agent/artifacts/${encodeURIComponent(id)}`);
      if (activeRun.current === requestedRun) setArtifact({ id, runId: requestedRun, value });
    } catch (e) { if (activeRun.current === requestedRun) setError(String(e)); }
  }
  async function resume(action: "approve" | "deny" | "continue") {
    if (!state) return;
    setBusy(true); setError("");
    try {
      await api(`/analyses/${run.run_id}/agent/resume`, {
        version: state.version, action, scope_hash: state.approval?.scope_hash,
      });
      await onRefresh();
    } catch (e) { setError(String(e)); } finally { setBusy(false); }
  }
  return <section className="panel agent-panel" aria-label="Agent 调查">
    <div className="section-heading">
      <div><div className="eyebrow">EVIDENCE-DRIVEN INVESTIGATION</div><h2>Agent 调查</h2></div>
      <span className="badge">{state ? phaseLabel(state.phase) : "等待调查记录"}</span>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
    {usage && <div className="agent-stats">
      <span>模型调用 <strong>{usage.decisions}</strong></span>
      <span>工具动作 <strong>{usage.tools}</strong></span>
      <span>实际 token <strong>{usage.input_tokens + usage.output_tokens}</strong></span>
      <span>预算记账 token <strong>{usage.charged_tokens}</strong></span>
      <span title="包含已记录耗时与结果不明动作的保守时间预留，不含等待授权">时长预算占用 <strong>{usage.active_seconds.toFixed(1)}s</strong></span>
      {usage.unknown_usage > 0 && <span>另有 {usage.unknown_usage} 次用量未知，已保守占用预算</span>}
    </div>}
    {state?.phase === "await_input" && state.approval && <div className="agent-approval" role="status">
      <h3>补充证据需要一次测试验证</h3>
      <p>使用已登记环境 {state.approval.profile_id || "尚未配置"}，比较 {state.approval.base.commit_sha.slice(0, 10)} → {state.approval.head.commit_sha.slice(0, 10)}。执行范围由当前测试计划决定。</p>
      <div className="actions">
        <button className="primary" disabled={busy} onClick={() => void resume("approve")}>授权本次验证</button>
        <button disabled={busy} onClick={() => void resume("deny")}>保留未验证结论</button>
      </div>
    </div>}
    {run.status === "interrupted" && state && state.phase !== "needs_attention" &&
      <button disabled={busy} onClick={() => void resume("continue")}>从已保存步骤继续</button>}
    {state?.phase === "needs_attention" && <p className="agent-approval">
      上一次请求或执行的结果尚不明确，调查已停止自动重试。请核对已有执行记录；已用预算和证据均已保留。
      {state.reason === "model_response_unknown" && <button disabled={busy} onClick={() => void resume("continue")}>保留未知请求预算并继续</button>}
      {state.reason === "execution_result_unknown" && <button disabled={busy} onClick={() => void resume("continue")}>核对已有执行记录</button>}
    </p>}
    {answer && <div className="agent-answer">
      <h3>调查回答 <span className="badge">{statusLabel(answer.completeness)}</span></h3>
      <p>{answer.summary}</p>
      <p className="agent-review-status">{reviewMessage}{!!review?.unreviewed_targets && ` · ${review.unreviewed_targets} 项未完成源码复核`}</p>
      {answer.claims.map(claim => <div className="agent-claim" key={claim.claim_id}>
        <p><span className="badge">{statusLabel(claim.status)}</span> {claim.text}</p>
        {claim.evidence_ids.map((id, index) => <button className="evidence-link" key={id} onClick={() => onEvidence(id)}>支持证据 {index + 1}</button>)}
        {claim.counterevidence_ids?.map((id, index) => <button className="evidence-link" key={id} onClick={() => onEvidence(id)}>反证 {index + 1}</button>)}
        {claim.execution_refs?.map(ref => <a className="evidence-link" key={`${ref.kind}-${ref.execution_id}`} href="#test-evidence">查看执行依据 · {ref.execution_id.slice(0, 8)}</a>)}
        {answer.relation_observations?.filter(row => row.claim_id === claim.claim_id).map((row, i) => <div className="agent-observation" key={`relation-${i}`}>
          <strong>{row.sides.join(" / ")} · {row.caller.label} → {row.callee.label}</strong>
          <span className="badge">{row.resolution === "resolved" ? "静态已解析" : row.resolution === "candidate" ? "候选关系" : "未解析"}</span>
          <p>核对的是本次记录的调用边，不代表运行时行为或整段结论已验证。</p>
          <button className="evidence-link" onClick={() => void showArtifact(row.artifact_id)}>查看调用查询记录</button>
        </div>)}
        {answer.query_observations?.filter(row => row.claim_id === claim.claim_id).map((row, i) => <div className="agent-observation" key={`query-${i}`}>
          <strong>{row.sides.join(" / ")} · {row.label} · {row.direction === "incoming" ? "调用方方向" : "被调用方方向"}</strong>
          <p>返回静态调用边：已解析 {row.returned_call_counts.resolved}，候选 {row.returned_call_counts.candidate}，未知 {row.returned_call_counts.unknown}。{row.truncated && "结果有截断。"}</p>
          <p>仅说明本次查询范围；空结果不等于不存在运行时调用方。</p>
          <button className="evidence-link" onClick={() => void showArtifact(row.artifact_id)}>查看范围与原始记录</button>
        </div>)}
      </div>)}
      {answer.execution_refs?.map(ref => <a className="evidence-link" key={`${ref.kind}-${ref.execution_id}`} href="#test-evidence">查看{ref.kind === "comparison" ? "测试对照" : "测试收集"} · {ref.execution_id.slice(0, 8)}</a>)}
      {answer.unknowns.length > 0 && <><h4>仍未确定</h4><ul>{answer.unknowns.map((text, i) => <li key={i}>{text}</li>)}</ul></>}
      {answer.next_steps.length > 0 && <><h4>下一步</h4><ul>{answer.next_steps.map((text, i) => <li key={i}>{text}</li>)}</ul></>}
      <p className="muted">引用校验核对版本与源码，不等于结论已经独立语义复核。</p>
      {artifact && artifact.runId === run.run_id && <details open className="agent-artifact">
        <summary>原始查询记录</summary>
        <p className="muted">本次调查的只读记录 · {artifact.id.slice(0, 12)}</p>
        <pre>{JSON.stringify(artifact.value, null, 2)}</pre>
        <button onClick={() => setArtifact(null)}>关闭查询记录</button>
      </details>}
    </div>}
    {state && <details open className="agent-plan">
      <summary>调查计划与证据缺口</summary>
      <p>{state.plan.goal}</p>
      {state.plan.hypotheses.map(hypothesis => <div key={hypothesis.hypothesis_id} className="agent-hypothesis">
        <strong>{hypothesis.statement}</strong><span className="badge">{statusLabel(hypothesis.status)}</span>
        <ul>{hypothesis.gaps.filter(gap => !gap.resolved).map((gap, i) => <li key={i}>{gap.question}</li>)}</ul>
      </div>)}
    </details>}
    <details className="agent-timeline" open>
      <summary>证据时间线 · {detail?.events.length || 0} 条记录</summary>
      <ol>{detail?.events.filter(event => event.kind !== "step_started").map(event => <li key={event.event_id}>
        <time>{new Date(event.timestamp * 1000).toLocaleTimeString()}</time>
        <div><strong>{event.decision?.summary || event.tool || phaseLabel(event.state)}</strong>
          {event.error_code && <p className="error">{event.error_code}</p>}
          {event.reason && <small>{event.reason}</small>}
          {event.seconds != null && <small> {event.seconds.toFixed(2)}s</small>}
          {event.evidence_ids?.map((id, i) => <button className="evidence-link" key={id} onClick={() => onEvidence(id)}>证据 {i + 1}</button>)}
        </div>
      </li>)}</ol>
      <a href={`/api/analyses/${run.run_id}/agent/replay`} download>导出离线回放记录（不重新执行）</a>
    </details>
    {terminal(run.status) && <form className="agent-followup" onSubmit={async e => {
      e.preventDefault(); setBusy(true); setError("");
      try {
        const child = await api<{ run_id: string }>(`/analyses/${run.run_id}/followups`, { question, ...(head.trim() ? { head: head.trim() } : {}) });
        onOpen(child.run_id);
      } catch (e) { setError(String(e)); } finally { setBusy(false); }
    }}>
      <label>围绕此分析追问<textarea required value={question} onChange={e => setQuestion(e.target.value)} placeholder="还有哪些路径没有得到验证？" /></label>
      <label>新 Head（可选）<input value={head} onChange={e => setHead(e.target.value)} placeholder="留空使用相同快照" /></label>
      <p className="muted">追问创建关联任务，保留原报告。切换版本会重新建立证据；执行授权不继承。</p>
      <button className="primary" disabled={busy || !question.trim()}>创建追问任务</button>
    </form>}
  </section>;
}
