import { Background, Controls, MarkerType, ReactFlow } from "@xyflow/react";
import type { Impact } from "./types";

export function PathGraph({ impact, impacts }: { impact: Impact; impacts: Impact[] }) {
  const symbols = new Map(impacts.map((item) => [item.symbol.symbol_id, item.symbol]));
  const label = (id: string) => symbols.get(id)?.qualname || (symbols.has(id) ? "<module>" : id);
  const relations = impact.path.slice(0, 12);
  const ids = [...new Set(relations.flatMap((r) => [r.source_id, r.target_id]))];
  if (!ids.length) return <div className="empty">此条目为直接变更，暂无依赖路径。</div>;
  return (
    <>
      <div className="graph">
        <ReactFlow
          nodes={ids.map((id, i) => ({
            id,
            position: { x: (i % 3) * 250, y: Math.floor(i / 3) * 140 },
            data: { label: label(id) },
            style: { width: 210, fontSize: 12 },
          }))}
          edges={relations.map((r, i) => ({
            id: String(i),
            source: r.source_id,
            target: r.target_id,
            label: r.relation_type,
            markerEnd: { type: MarkerType.ArrowClosed },
            style: {
              strokeDasharray: r.resolution && r.resolution !== "resolved" ? "5 4" : undefined,
            },
          }))}
          fitView
          nodesDraggable={false}
        >
          <Background />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <ol className="path-text">
        {relations.map((r, i) => (
          <li key={i}>
            <code title={r.source_id}>{label(r.source_id)}</code>
            <strong>
              {r.relation_type} · {r.resolution || "静态关系"}
            </strong>
            <code title={r.target_id}>{label(r.target_id)}</code>
            {(r.path || symbols.get(r.source_id)?.path) && (
              <small>
                {r.path || symbols.get(r.source_id)?.path}:{r.line}
              </small>
            )}
          </li>
        ))}
      </ol>
      {impact.path.length > 12 && <p className="muted">当前展示前 12 条关系；完整路径见 JSON 导出。</p>}
    </>
  );
}
