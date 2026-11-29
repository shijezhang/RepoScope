import { ArrowRight } from "lucide-react";
import type { Repository } from "./types";

type Mode = "direct" | "pr";

export function CreateAnalysis({
  repositories,
  repoId,
  setRepoId,
  repoPath,
  setRepoPath,
  base,
  setBase,
  head,
  setHead,
  mode,
  setMode,
  question,
  setQuestion,
  agent,
  setAgent,
  allowTests,
  setAllowTests,
  busy,
  onSubmit,
  onBack,
}: {
  repositories: Repository[];
  repoId: string;
  setRepoId: (value: string) => void;
  repoPath: string;
  setRepoPath: (value: string) => void;
  base: string;
  setBase: (value: string) => void;
  head: string;
  setHead: (value: string) => void;
  mode: Mode;
  setMode: (value: Mode) => void;
  question: string;
  setQuestion: (value: string) => void;
  agent: boolean;
  setAgent: (value: boolean) => void;
  allowTests: boolean;
  setAllowTests: (value: boolean) => void;
  busy: boolean;
  onSubmit: () => Promise<void>;
  onBack: () => void;
}) {
  return (
    <section className="panel create-panel">
      <div className="eyebrow">NEW ANALYSIS</div>
      <h1>从一组变更开始</h1>
      <p className="muted">比较固定 Git 提交，追踪潜在影响，并生成可执行的回归测试计划。</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void onSubmit();
        }}
      >
        <label>
          已登记仓库
          <select
            value={repoId}
            onChange={(e) => {
              setRepoId(e.target.value);
              setRepoPath("");
            }}
          >
            <option value="">选择仓库</option>
            {repositories.map((r) => (
              <option value={r.repo_id} key={r.repo_id}>
                {r.name || r.path}
              </option>
            ))}
          </select>
        </label>
        <label>
          或登记本地 Git 仓库
          <input
            value={repoPath}
            onChange={(e) => setRepoPath(e.target.value)}
            placeholder="/absolute/path/to/repository"
          />
        </label>
        <div className="form-grid">
          <label>
            Base
            <input required value={base} onChange={(e) => setBase(e.target.value)} />
          </label>
          <ArrowRight size={18} />
          <label>
            Head
            <input required value={head} onChange={(e) => setHead(e.target.value)} />
          </label>
        </div>
        <label>
          比较方式
          <select value={mode} onChange={(e) => setMode(e.target.value as Mode)}>
            <option value="direct">直接比较 · base → head</option>
            <option value="pr">PR 比较 · merge-base → head</option>
          </select>
        </label>
        <label>
          关注的问题（可选）
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="例如：哪些调用方可能受影响，需要验证哪些边界？"
          />
        </label>
        <label className="agent-toggle">
          <input type="checkbox" checked={agent} onChange={(e) => setAgent(e.target.checked)} />
          <span>启用模型补查（可选）</span>
        </label>
        <p className="muted">
          默认仅进行结构分析。模型补查根据问题查找证据；服务端未配置模型时会保留基础报告并明确降级。
        </p>
        <label className="agent-toggle">
          <input
            type="checkbox"
            checked={allowTests}
            onChange={(e) => setAllowTests(e.target.checked)}
          />
          <span>分析时执行登记测试（Docker）</span>
        </label>
        <p className="muted">
          使用已登记的执行配置，最多进行一次 Base / Head
          对照，结果可能仍为部分验证。关闭模型补查时由固定流程验证；开启后由模型在预算内选择是否验证。
        </p>
        <div className="form-actions">
          <button type="button" onClick={onBack}>
            返回
          </button>
          <button className="primary" disabled={busy}>
            {busy ? "正在创建…" : "开始分析"}
            <ArrowRight size={16} />
          </button>
        </div>
      </form>
    </section>
  );
}
