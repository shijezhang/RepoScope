import { FileCode2, Search } from "lucide-react";
import { PathGraph } from "./PathGraph";
import type { Evidence, Impact, Report } from "./types";
import { Badge } from "./ui";

export function ImpactPanel({
  report,
  filter,
  setFilter,
  selected,
  setSelected,
  tab,
  setTab,
  evidence,
  evidenceError,
  evidenceLoading,
}: {
  report: Report;
  filter: string;
  setFilter: (value: string) => void;
  selected: Impact | null;
  setSelected: (value: Impact) => void;
  tab: string;
  setTab: (value: string) => void;
  evidence: Evidence | null;
  evidenceError: string;
  evidenceLoading: boolean;
}) {
  return (
    <div className="analysis-grid">
      <section className="panel impact-panel">
        <h2>
          影响列表 <span className="count">{report.impacts.length}</span>
        </h2>
        <label className="search">
          <Search size={15} />
          <input
            aria-label="筛选影响"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="搜索符号或文件…"
          />
        </label>
        <div className="impact-list">
          {report.impacts
            .filter((x) =>
              `${x.symbol.qualname} ${x.symbol.path}`.toLowerCase().includes(filter.toLowerCase()),
            )
            .map((item) => (
              <button
                className={`impact ${selected?.symbol.symbol_id === item.symbol.symbol_id ? "selected" : ""}`}
                key={item.symbol.symbol_id}
                onClick={() => setSelected(item)}
              >
                <strong>
                  <FileCode2 size={15} />
                  {item.symbol.qualname || "<module>"}
                </strong>
                <small>{item.symbol.path}</small>
                <span>
                  {item.distance === 0 ? "直接变更" : `${item.distance} 层关联`} ·{" "}
                  {item.symbol.snapshot_id === report.base.snapshot_id ? "base" : "head"}
                </span>
              </button>
            ))}
          {!report.impacts.length && (
            <p className="empty">未发现静态影响候选。请结合分析边界判断，不代表没有风险。</p>
          )}
        </div>
      </section>
      <section className="panel detail-panel">
        <div className="tabs" role="tablist">
          {[
            ["source", "源码证据"],
            ["path", "依赖路径"],
            ["diff", "变更文件"],
          ].map(([id, label]) => (
            <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}>
              {label}
            </button>
          ))}
        </div>
        {tab === "source" ? (
          evidenceLoading ? (
            <p className="empty">正在读取固定快照源码…</p>
          ) : evidenceError ? (
            <p className="error">{evidenceError}</p>
          ) : evidence ? (
            <>
              <div className="source-meta">
                <Badge status={evidence.snapshot_id === report.base.snapshot_id ? "base" : "head"} />
                <strong>
                  {evidence.path}:{evidence.start}–{evidence.end}
                </strong>
                <small title={evidence.snapshot_id}>快照 {evidence.snapshot_id.slice(0, 16)}</small>
              </div>
              <pre className="source">
                {evidence.source.split("\n").map((line, i) => (
                  <div key={i}>
                    <span>{evidence.start + i}</span>
                    <code>{line || " "}</code>
                  </div>
                ))}
              </pre>
            </>
          ) : (
            <div className="empty">
              <FileCode2 size={28} />
              <p>选择左侧影响条目或结论中的证据，核对对应快照的源码。</p>
            </div>
          )
        ) : tab === "path" ? (
          selected ? (
            <PathGraph impact={selected} impacts={report.impacts} />
          ) : (
            <p className="empty">选择一个影响条目查看关联路径。</p>
          )
        ) : (
          <div className="files">
            {report.changes.map((file, i) => (
              <details key={i}>
                <summary>
                  <Badge status={file.status} />
                  <span>
                    {file.old_path ? `${file.old_path} → ` : ""}
                    {file.path}
                  </span>
                </summary>
                <pre>
                  {file.hunks.length ? JSON.stringify(file.hunks, null, 2) : "无文本差异块（可能为二进制文件或纯重命名）"}
                </pre>
              </details>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
