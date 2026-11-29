import { useEffect, useState } from "react";
import { ChevronRight, Plus, X } from "lucide-react";
import { AgentPanel } from "./AgentPanel";
import { Conclusions } from "./Conclusions";
import { CreateAnalysis } from "./CreateAnalysis";
import { FollowupPanel } from "./FollowupPanel";
import { ImpactPanel } from "./ImpactPanel";
import { ReportHeader } from "./ReportHeader";
import { Sidebar } from "./Sidebar";
import { TestPlanPanel } from "./TestPlanPanel";
import { TracePanel } from "./TracePanel";
import { api, terminal, type Evidence, type Impact, type Repository, type Run } from "./types";

export function App() {
  const [repositories, setRepositories] = useState<Repository[]>([]),
    [runs, setRuns] = useState<Run[]>([]),
    [run, setRun] = useState<Run | null>(null);
  const [runId, setRunId] = useState(new URLSearchParams(location.search).get("run") || ""),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false),
    [creating, setCreating] = useState(false);
  const [repoId, setRepoId] = useState(""),
    [repoPath, setRepoPath] = useState(""),
    [base, setBase] = useState("HEAD~1"),
    [head, setHead] = useState("HEAD"),
    [mode, setMode] = useState<"direct" | "pr">("direct"),
    [question, setQuestion] = useState("");
  const [events, setEvents] = useState<{ event_id: string; state: string; message: string }[]>([]),
    [connection, setConnection] = useState(""),
    [selected, setSelected] = useState<Impact | null>(null),
    [tab, setTab] = useState("source"),
    [evidence, setEvidence] = useState<Evidence | null>(null),
    [evidenceError, setEvidenceError] = useState(""),
    [evidenceLoading, setEvidenceLoading] = useState(false),
    [filter, setFilter] = useState("");
  const report = run?.report;
  const [testJob, setTestJob] = useState<Run | null>(null);
  const [showAllClaims, setShowAllClaims] = useState(false);
  const [agent, setAgent] = useState(false);
  const [allowTests, setAllowTests] = useState(false);
  const attempt = Math.max(0, ...(run?.test_attempts || []).map((item) => item.attempt));
  const latestAttempt = run?.test_attempts?.find((item) => item.attempt === attempt);
  const testRunning = !!latestAttempt && !terminal(latestAttempt.status);
  useEffect(() => {
    if (latestAttempt)
      setTestJob({
        run_id: latestAttempt.execution_id,
        status: latestAttempt.status,
      });
  }, [latestAttempt?.execution_id, latestAttempt?.status]);
  useEffect(() => {
    if (!testJob || terminal(testJob.status)) return;
    const timer = setInterval(() => {
      api<Run>(`/jobs/${testJob.run_id}`)
        .then(setTestJob)
        .catch((e) => setError(String(e)));
    }, 1500);
    return () => clearInterval(timer);
  }, [testJob]);
  async function refresh() {
    try {
      const [repos, history] = await Promise.all([
        api<Repository[]>("/repositories"),
        api<Run[]>("/analyses"),
      ]);
      setRepositories(repos);
      setRuns(history);
      setRepoId((id) => id || repos[0]?.repo_id || "");
      setLoaded(true);
    } catch (e) {
      setError(String(e));
      setLoaded(true);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    if (run && runs.some((item) => item.run_id === run.run_id && item.status !== run.status)) {
      setRuns((old) =>
        old.map((item) => (item.run_id === run.run_id ? { ...item, status: run.status } : item)),
      );
    }
  }, [run, runs]);
  useEffect(() => {
    if (!runId) return;
    let alive = true;
    let finished = false;
    setRun(null);
    setTestJob(null);
    setSelected(null);
    setEvidence(null);
    setEvents([]);
    setError("");
    setConnection("连接进度中");
    const reload = () =>
      api<Run>(`/analyses/${runId}`)
        .then((r) => {
          if (alive) {
            setRun(r);
            if (terminal(r.status)) {
              setConnection("");
              finished = true;
            }
          }
        })
        .catch((e) => {
          if (alive) setError(String(e));
        });
    const source = new EventSource(`/api/analyses/${runId}/events`);
    source.onopen = () => setConnection("实时进度已连接");
    source.onmessage = (e) => {
      try {
        const event = JSON.parse(e.data);
        setEvents((old) =>
          old.some((item) => item.event_id === event.event_id) ? old : [...old, event].slice(-100),
        );
        void reload();
      } catch {
        setConnection("进度格式无效，定时刷新状态");
      }
    };
    source.onerror = () => {
      if (finished) {
        source.close();
        setConnection("");
      } else setConnection("进度连接中断，自动重连中；状态持续刷新");
    };
    void reload();
    const poll = setInterval(reload, 2500);
    return () => {
      alive = false;
      source.close();
      clearInterval(poll);
    };
  }, [runId]);
  useEffect(() => {
    if (!selected) return;
    let alive = true;
    setEvidence(null);
    setEvidenceError("");
    setEvidenceLoading(true);
    api<Evidence>(`/evidence/${selected.evidence_id}`)
      .then((value) => {
        if (alive) setEvidence(value);
      })
      .catch((e) => {
        if (alive) setEvidenceError(String(e));
      })
      .finally(() => {
        if (alive) setEvidenceLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selected]);
  function open(id: string) {
    setRunId(id);
    setCreating(false);
    history.replaceState(null, "", `?run=${encodeURIComponent(id)}`);
  }
  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function create() {
    await act(async () => {
      let id = repoId;
      if (repoPath.trim()) {
        const repo = await api<Repository>("/repositories", {
          path: repoPath.trim(),
        });
        id = repo.repo_id;
      }
      if (!id) throw new Error("请选择仓库或填写本地 Git 仓库路径");
      const result = await api<{ run_id: string }>("/analyses", {
        repo_id: id,
        base,
        head,
        mode,
        question: question || undefined,
        agent,
        allow_tests: allowTests,
      });
      open(result.run_id);
      await refresh();
    });
  }
  function newAnalysis() {
    setCreating(true);
    setError("");
  }
  async function showEvidence(id: string) {
    setEvidence(null);
    setEvidenceError("");
    setEvidenceLoading(true);
    try {
      setEvidence(await api<Evidence>(`/evidence/${id}`));
      setTab("source");
    } catch (e) {
      setEvidenceError(String(e));
    } finally {
      setEvidenceLoading(false);
    }
  }
  async function cancelAnalysis() {
    await act(async () => {
      await api(`/analyses/${runId}/cancel`, {});
      setRun(await api<Run>(`/analyses/${runId}`));
    });
  }
  async function runTests() {
    if (!report) return;
    await act(async () => {
      const submitted = await api<{ execution_id: string; status: string }>(
        `/analyses/${runId}/test-runs`,
        {
          plan_id: report.test_plan.plan_id,
          attempt: attempt + 1,
          ...(attempt > 0 ? { reason: "Retry requested after environment preparation" } : {}),
        },
      );
      setTestJob({ run_id: submitted.execution_id, status: submitted.status });
      setRun(await api<Run>(`/analyses/${runId}`));
    });
  }
  async function cancelTest(executionId: string) {
    await act(async () => {
      await api(`/analyses/${executionId}/cancel`, {});
      setTestJob(await api<Run>(`/jobs/${executionId}`));
    });
  }
  function startFollowup(value: NonNullable<Run["report"]>) {
    setRepoId(run?.payload?.repo_id || run?.repo_id || repoId);
    setBase(value.base.commit_sha);
    setHead(value.head.commit_sha);
    setMode("direct");
    setRepoPath("");
    setQuestion("");
    newAnalysis();
  }
  return (
    <div className="app">
      <Sidebar
        repositories={repositories}
        runs={runs}
        runId={runId}
        loaded={loaded}
        onNew={newAnalysis}
        onOpen={open}
        onRefresh={() => void refresh()}
        onSelectRepo={(repo) => {
          setRepoId(repo.repo_id);
          setRepoPath("");
          newAnalysis();
        }}
      />
      <main>
        <header className="topbar">
          <span>
            工作空间 <ChevronRight size={14} /> {creating ? "新建分析" : runId ? "分析报告" : "概览"}
          </span>
          <span className="muted">Python / pytest</span>
        </header>
        <div className="content">
          {error && (
            <div role="alert" className="error">
              {error}
              <button onClick={() => setError("")} aria-label="关闭错误">
                <X size={16} />
              </button>
            </div>
          )}
          {creating ? (
            <CreateAnalysis
              repositories={repositories}
              repoId={repoId}
              setRepoId={setRepoId}
              repoPath={repoPath}
              setRepoPath={setRepoPath}
              base={base}
              setBase={setBase}
              head={head}
              setHead={setHead}
              mode={mode}
              setMode={setMode}
              question={question}
              setQuestion={setQuestion}
              agent={agent}
              setAgent={setAgent}
              allowTests={allowTests}
              setAllowTests={setAllowTests}
              busy={busy}
              onSubmit={create}
              onBack={() => setCreating(false)}
            />
          ) : !runId ? (
            <section className="welcome">
              <div className="eyebrow">CHANGE WITH CONTEXT</div>
              <h1>看清变更，验证影响。</h1>
              <p>
                从代码差异到调用路径，再到回归测试。
                <br />
                每一个判断，都能回到对应版本的证据。
              </p>
              <button className="primary" onClick={newAnalysis}>
                <Plus size={17} />
                创建第一次分析
              </button>
              <div className="welcome-steps">
                {["比较两个代码快照", "追踪变更与潜在影响", "核对证据并执行测试"].map((s, i) => (
                  <div key={s}>
                    <span>0{i + 1}</span>
                    {s}
                  </div>
                ))}
              </div>
            </section>
          ) : !run ? (
            <div className="empty">正在加载分析报告…</div>
          ) : (
            <>
              <ReportHeader
                run={run}
                report={report}
                busy={busy}
                connection={connection}
                lastMessage={events.at(-1)?.message}
                onCancel={cancelAnalysis}
              />
              {report ? (
                <>
                  <div className="metrics">
                    <div>
                      <span>变更文件</span>
                      <strong>{report.changes.length}</strong>
                    </div>
                    <div>
                      <span>潜在影响</span>
                      <strong>{report.impacts.length}</strong>
                    </div>
                    <div>
                      <span>建议测试</span>
                      <strong>{report.test_plan.nodeids.length}</strong>
                    </div>
                    <div>
                      <span>执行记录</span>
                      <strong>{report.executions.length}</strong>
                    </div>
                  </div>
                  <Conclusions
                    report={report}
                    showAllClaims={showAllClaims}
                    setShowAllClaims={setShowAllClaims}
                    onEvidence={(id) => void showEvidence(id)}
                  />
                  {(report.agent_answer ||
                    (run.payload?.agent && ["durable", "langgraph"].includes(run.payload.agent_backend || ""))) && (
                    <AgentPanel
                      run={run}
                      onEvidence={(id) => void showEvidence(id)}
                      onOpen={open}
                      onRefresh={async () => setRun(await api<Run>(`/analyses/${runId}`))}
                    />
                  )}
                  <ImpactPanel
                    report={report}
                    filter={filter}
                    setFilter={setFilter}
                    selected={selected}
                    setSelected={setSelected}
                    tab={tab}
                    setTab={setTab}
                    evidence={evidence}
                    evidenceError={evidenceError}
                    evidenceLoading={evidenceLoading}
                  />
                  <TestPlanPanel
                    report={report}
                    runStatus={run.status}
                    busy={busy}
                    attempt={attempt}
                    testRunning={testRunning}
                    testJob={testJob}
                    onRunTests={runTests}
                    onCancelTest={cancelTest}
                  />
                  <FollowupPanel report={report} onFollowup={startFollowup} />
                </>
              ) : terminal(run.status) ? (
                <div className="panel empty">
                  本次分析没有报告。可以查看运行过程，或新建分析重试。
                  <button onClick={newAnalysis}>新建分析</button>
                </div>
              ) : (
                <div className="panel empty">分析进行中，报告准备完成后会自动显示。</div>
              )}
              <TracePanel events={events} report={report} />
            </>
          )}
          <footer>
            RepoScope <span>代码变更影响分析与回归验证</span>
          </footer>
        </div>
      </main>
    </div>
  );
}
