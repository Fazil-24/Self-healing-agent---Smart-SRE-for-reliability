import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Moon, Plus, ShieldCheck, Sun, Zap } from "lucide-react";
import { Dot } from "./ui.jsx";

const LIVE_BACKEND = {
  Loki: "Loki :3100",
  Mimir: "Prometheus :9090",
  Tempo: "Tempo :3200",
  Grafana: "Grafana :3000",
  Deploys: "payment-api change log",
  Topology: "payment-api ops API",
};

function SystemsPopover({ health, connected }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    const close = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const groq = health?.groq;
  const servers = health?.mcp?.servers ?? {};
  const degraded = !connected || !health || !groq?.online;
  const label = !connected ? "Reconnecting" : !health ? "Backend offline" : groq?.online ? "All systems live" : "Offline engine";

  const rows = health
    ? [
        {
          name: "Groq",
          detail: `${groq.rca_model.replace("openai/", "")} · ${groq.mode}`,
          value: groq.online ? (groq.last_latency_ms ? `${(groq.last_latency_ms / 1000).toFixed(1)}s last run` : "ready") : "no API key",
          tone: groq.online ? "ok" : "warn",
          note: groq.rate_limited ? `waited out ${groq.rate_limited} rate limit${groq.rate_limited > 1 ? "s" : ""}` : null,
        },
        ...["Loki", "Mimir", "Tempo", "Grafana", "Deploys", "Topology"].map((n) => ({
          name: `${n} MCP`,
          detail: `${health.mcp.transport} → ${health.data_source?.mode === "live" ? (LIVE_BACKEND[n] ?? "real API") : "simulator"}`,
          value: servers[n] ? `${servers[n].calls} calls` : "—",
          tone: servers[n]?.ok ? "ok" : "neutral",
        })),
        { name: "Episodic memory", detail: `chroma · ${health.memory.embedding}`, value: `${health.memory.count} episodes`, tone: "ok" },
      ]
    : [];

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1.5 text-[13px] text-fg-2 transition hover:text-fg"
      >
        <Dot tone={degraded ? "warn" : "ok"} pulse={!degraded} />
        {label}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.12 }}
            className="card absolute right-0 top-10 z-50 w-80 p-2"
          >
            <div className="eyebrow px-2 pb-1 pt-1.5">Connected systems</div>
            {rows.map((r) => (
              <div key={r.name} className="flex items-center gap-3 rounded-lg px-2 py-2">
                <Dot tone={r.tone} />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium text-fg">{r.name}</div>
                  <div className="truncate text-xs text-fg-3">{r.note ?? r.detail}</div>
                </div>
                <div className="text-xs tabular-nums text-fg-2">{r.value}</div>
              </div>
            ))}
            {!health && <div className="px-2 py-3 text-sm text-fg-3">Can't reach the backend on :8000.</div>}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function ModeSwitch({ health, busy, onMode }) {
  const ds = health?.data_source;
  const mode = ds?.mode ?? "simulated";
  const options = [
    { key: "simulated", label: "Simulated", enabled: true, title: "Built-in simulator: scripted telemetry, instant fixes" },
    {
      key: "live",
      label: "Live",
      enabled: Boolean(ds?.live_available),
      title: ds?.live_available ? "Real Grafana LGTM stack and a real service in Docker" : ds?.live_hint || "Live stack not reachable",
    },
  ];
  return (
    <div className="flex items-center rounded-full border border-line bg-surface p-0.5 text-[12px] font-medium">
      {options.map((o) => {
        const active = mode === o.key;
        return (
          <button
            key={o.key}
            title={busy && !active ? "Finish the current incident first" : o.title}
            disabled={active || !o.enabled || busy}
            onClick={() => onMode(o.key)}
            className={`flex items-center gap-1.5 rounded-full px-3 py-1 transition ${
              active ? (o.key === "live" ? "bg-bad/15 text-bad" : "bg-surface-2 text-fg") : "text-fg-3 enabled:hover:text-fg disabled:cursor-not-allowed"
            }`}
          >
            {o.key === "live" && <Dot tone={active ? "bad" : o.enabled ? "ok" : "neutral"} pulse={active} />}
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

export default function Header({ view, setView, memoryCount, health, connected, theme, toggleTheme, onNewIncident, canStart, onMode }) {
  const live = health?.data_source?.mode === "live";
  const tabs = [
    { key: "incident", label: "Incident" },
    { key: "memory", label: live ? "Live memory" : "Memory", count: memoryCount },
    ...(live ? [{ key: "grafana", label: "Grafana" }] : []),
  ];
  return (
    <header className="sticky top-0 z-40 border-b border-line bg-bg/85 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-[1400px] items-center gap-6 px-6">
        <div className="flex items-center gap-2.5">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-accent/15 text-accent">
            <ShieldCheck className="h-4.5 w-4.5" />
          </div>
          <div className="text-[15px] font-semibold tracking-tight">Self-Healing SRE</div>
        </div>

        <nav className="flex items-center gap-1">
          {tabs.map((t) => (
            <button
              key={t.key}
              onClick={() => setView(t.key)}
              className={`rounded-lg px-3 py-1.5 text-[13px] font-medium transition ${view === t.key ? "bg-surface-2 text-fg" : "text-fg-3 hover:text-fg"}`}
            >
              {t.label}
              {t.count != null && <span className="ml-1.5 text-fg-3">{t.count}</span>}
            </button>
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-3">
          <ModeSwitch health={health} busy={!canStart} onMode={onMode} />
          <SystemsPopover health={health} connected={connected} />
          <button
            onClick={toggleTheme}
            aria-label="Toggle theme"
            className="grid h-8 w-8 place-items-center rounded-full border border-line bg-surface text-fg-2 transition hover:text-fg"
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
          <button
            onClick={onNewIncident}
            disabled={!canStart}
            className="flex items-center gap-1.5 rounded-full bg-fg px-4 py-1.5 text-[13px] font-medium text-bg transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {live ? <Zap className="h-4 w-4" /> : <Plus className="h-4 w-4" />} {live ? "Break something" : "Simulate incident"}
          </button>
        </div>
      </div>
    </header>
  );
}
