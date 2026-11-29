import { Activity, ChevronRight, GitBranch, Plus, RefreshCw } from "lucide-react";
import { statusLabel, type Repository, type Run } from "./types";

export function Sidebar({
  repositories,
  runs,
  runId,
  loaded,
  onNew,
  onOpen,
  onRefresh,
  onSelectRepo,
}: {
  repositories: Repository[];
  runs: Run[];
  runId: string;
  loaded: boolean;
  onNew: () => void;
  onOpen: (id: string) => void;
  onRefresh: () => void;
  onSelectRepo: (repo: Repository) => void;
}) {
  return (
    <aside className="sidebar">
      <a className="brand" href="/" aria-label="RepoScope 首页">
        <span className="brand-icon">
          <GitBranch size={21} />
        </span>
        RepoScope<span className="version">V1</span>
      </a>
      <div className="workspace-label">代码变更工作台</div>
      <button className="primary new" onClick={onNew}>
        <Plus size={17} />
        新建分析
      </button>
      <div className="nav-title">
        已登记仓库 <span>{repositories.length}</span>
      </div>
      {repositories.map((repo) => (
        <button
          className="repo"
          key={repo.repo_id}
          onClick={() => onSelectRepo(repo)}
          title={repo.path}
        >
          <GitBranch size={16} />
          <span>{repo.name || repo.path.split("/").pop()}</span>
          <ChevronRight size={14} />
        </button>
      ))}
      {loaded && !repositories.length && <p className="muted side-empty">添加本地 Git 仓库，开始比较两个提交。</p>}
      <div className="nav-title">
        分析历史{" "}
        <button className="icon-button" onClick={onRefresh} aria-label="刷新历史">
          <RefreshCw size={14} />
        </button>
      </div>
      <div className="history">
        {runs.map((item) => (
          <button
            key={item.run_id}
            className={`history-item ${runId === item.run_id ? "active" : ""}`}
            onClick={() => onOpen(item.run_id)}
          >
            <span>
              <Activity size={14} />
              {item.run_id.slice(0, 12)}
            </span>
            <small>
              {statusLabel(item.status)}
              {item.created ? ` · ${new Date(item.created * 1000).toLocaleDateString()}` : ""}
            </small>
          </button>
        ))}
        {loaded && !runs.length && <p className="muted side-empty">暂无分析记录</p>}
      </div>
      <div className="sidebar-foot">
        <span className="dot" />
        固定快照 · 可核查证据
      </div>
    </aside>
  );
}
