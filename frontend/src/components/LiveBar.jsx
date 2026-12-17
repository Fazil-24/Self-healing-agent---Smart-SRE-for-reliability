import { ExternalLink } from "lucide-react";
import { Dot } from "./ui.jsx";

const SIGNALS = [
  { key: "http_5xx_rate", label: "5xx", fmt: (v) => `${(v * 100).toFixed(1)}%`, bad: (v) => v > 0.02 },
  { key: "latency_p99_ms", label: "p99", fmt: (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`), bad: (v) => v > 500 },
  { key: "heap_used_pct", label: "heap", fmt: (v) => `${Math.round(v)}%`, bad: (v) => v > 75 },
  { key: "db_pool_in_use", label: "db pool", fmt: (v) => `${Math.round(v)}/20`, bad: (v) => v >= 17 },
  { key: "request_rate_rps", label: "traffic", fmt: (v) => `${v.toFixed(1)} rps`, bad: (v) => v < 1 },
];

export function GrafanaLinks({ links, compact = false }) {
  if (!links) return null;
  const items = [
    ["Dashboard", links.dashboard],
    ["Logs", links.logs],
    ["Metrics", links.metrics],
    ["Traces", links.traces],
  ];
  return (
    <div className="flex items-center gap-1">
      {!compact && <span className="mr-1 text-xs text-fg-3">Grafana</span>}
      {items.map(([label, href]) => (
        <a
          key={label}
          href={href}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-fg-2 transition hover:bg-surface-2 hover:text-fg"
        >
          {label} <ExternalLink className="h-3 w-3 opacity-60" />
        </a>
      ))}
    </div>
  );
}

/** A thin strip under the header in Live mode: the real service's golden signals, polled from Prometheus by the backend's alert watcher. */
export default function LiveBar({ dataSource, pendingFault }) {
  const status = dataSource?.status;
  const values = status?.values ?? {};
  const firing = status?.firing ?? [];
  const state = !status ? "connecting" : !status.available ? "down" : firing.length ? "firing" : "healthy";
  const tone = { connecting: "neutral", down: "bad", firing: "bad", healthy: "ok" }[state];
  const label = {
    connecting: "Connecting to Prometheus",
    down: "Live stack unreachable",
    firing: `Alert firing: ${firing[0]?.alertname}`,
    healthy: pendingFault ? `Fault injected: ${pendingFault.title}. Waiting for an alert to fire` : "payment-api healthy",
  }[state];

  return (
    <div className="border-b border-line bg-surface/60">
      <div className="mx-auto flex h-10 max-w-[1400px] items-center gap-5 px-6 text-[12.5px]">
        <span className="flex items-center gap-2 font-medium text-fg">
          <Dot tone={pendingFault && state === "healthy" ? "warn" : tone} pulse={state !== "connecting"} />
          {label}
        </span>
        <div className="hidden items-center gap-4 text-fg-3 md:flex">
          {SIGNALS.map((s) =>
            values[s.key] == null ? null : (
              <span key={s.key} className="tabular-nums">
                {s.label} <span className={s.bad(values[s.key]) ? "font-semibold text-bad" : "text-fg-2"}>{s.fmt(values[s.key])}</span>
              </span>
            )
          )}
        </div>
        <div className="ml-auto">
          <GrafanaLinks links={dataSource?.links} />
        </div>
      </div>
    </div>
  );
}
