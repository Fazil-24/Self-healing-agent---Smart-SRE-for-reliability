import { Activity, FileText, Waypoints } from "lucide-react";
import { fmtMetric, prettyMetric } from "../ui.jsx";

function Tile({ icon: Icon, title, source, children }) {
  return (
    <div className="rounded-xl border border-line p-4">
      <div className="mb-3 flex items-center gap-2">
        <Icon className="h-4 w-4 text-fg-3" />
        <span className="text-[13px] font-medium">{title}</span>
        <span className="ml-auto text-[11px] text-fg-3">{source}</span>
      </div>
      {children}
    </div>
  );
}

export default function DetectStep({ incident }) {
  const sig = incident.signature?.highlights;
  const sweep = incident.tools.filter((t) => t.phase === "sweep");
  const sweepMs = sweep.length ? Math.max(...sweep.map((t) => t.latency_ms)) : null;
  return (
    <div>
      <div className="eyebrow">Alert from Alertmanager</div>
      <h2 className="mt-1 text-2xl font-semibold tracking-tight">{incident.alert.summary}</h2>
      <div className="mt-1 text-sm text-fg-3">
        {incident.alert.alertname} · {incident.alert.namespace}/{incident.alert.service}
        {sweepMs != null && ` · signals collected over MCP in ${sweepMs}ms (${sweep.length} parallel queries)`}
      </div>

      {!sig ? (
        <div className="mt-6 grid gap-4 md:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-40 animate-pulse rounded-xl bg-surface-2" />
          ))}
        </div>
      ) : (
        <div className="mt-6 grid gap-4 md:grid-cols-3">
          <Tile icon={FileText} title="Logs" source="Loki">
            <div className="text-2xl font-semibold tabular-nums text-bad">{sig.error_count.toLocaleString()}</div>
            <div className="text-xs text-fg-3">errors in the last 15 minutes</div>
            <div className="mt-3 space-y-1.5">
              {sig.log_patterns.slice(0, 2).map((p, i) => (
                <div key={i} className="line-clamp-2 font-mono text-[11.5px] leading-snug text-fg-2" title={p.pattern}>
                  {p.pattern}
                </div>
              ))}
            </div>
          </Tile>
          <Tile icon={Activity} title="Metrics" source="Mimir">
            <div className="space-y-2.5">
              {sig.metric_anomalies.slice(0, 4).map((m) => (
                <div key={m.name} className="flex items-baseline justify-between gap-2 text-[13px]">
                  <span className="truncate text-fg-2">{prettyMetric(m.name)}</span>
                  <span className="shrink-0 tabular-nums">
                    <span className="font-semibold text-warn">{fmtMetric(m.current, m.unit)}</span>
                    <span className="ml-1 text-xs text-fg-3">vs {fmtMetric(m.baseline, m.unit)}</span>
                  </span>
                </div>
              ))}
            </div>
          </Tile>
          <Tile icon={Waypoints} title="Traces" source="Tempo">
            <div className="font-mono text-[13px] font-medium">{sig.trace_root}</div>
            <div className="text-xs text-fg-3">{Math.round(sig.error_ratio * 100)}% of requests failing</div>
            <div className="mt-3 space-y-1">
              {sig.trace_spans.map((s) => (
                <div key={s} className="flex items-center gap-2 text-[12px] text-fg-2">
                  <span className={`h-1.5 w-1.5 rounded-full ${s.endsWith("error") ? "bg-bad" : "bg-warn"}`} />
                  {s}
                </div>
              ))}
            </div>
          </Tile>
        </div>
      )}
    </div>
  );
}
