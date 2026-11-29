import type { Report } from "./types";
import { Badge } from "./ui";

type ProgressEvent = { event_id: string; state: string; message: string };

export function TracePanel({ events, report }: { events: ProgressEvent[]; report?: Report }) {
  return (
    <details className="panel trace">
      <summary>
        分析过程与工具详情 <span className="muted">{events.length} 条进度事件</span>
      </summary>
      {events.length ? (
        events.map((event, i) => (
          <div key={`${event.event_id}-${i}`}>
            <Badge status={event.state} />
            <span>{event.message}</span>
          </div>
        ))
      ) : (
        <p className="muted">暂无进度事件</p>
      )}
      {report && <pre>报告完整度：{JSON.stringify(report.completeness, null, 2)}</pre>}
    </details>
  );
}
