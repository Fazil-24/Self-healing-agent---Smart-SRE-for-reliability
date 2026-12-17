import { useCallback, useEffect, useState } from "react";
import Header from "./components/Header.jsx";
import IncidentView from "./components/IncidentView.jsx";
import MemoryView from "./components/MemoryView.jsx";
import InspectDrawer from "./components/InspectDrawer.jsx";
import ScenarioModal from "./components/ScenarioPicker.jsx";
import LiveBar from "./components/LiveBar.jsx";
import GrafanaView from "./components/GrafanaView.jsx";
import { useAgentStream } from "./hooks/useAgentStream.js";
import { api } from "./lib/api.js";

function useTheme() {
  const [theme, setTheme] = useState(
    () => localStorage.getItem("theme") ?? (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
  );
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem("theme", theme);
  }, [theme]);
  return [theme, () => setTheme((t) => (t === "dark" ? "light" : "dark"))];
}

export default function App() {
  const { connected, incident, lastEncoded, memoryVersion, pendingFault } = useAgentStream();
  const [theme, toggleTheme] = useTheme();
  const [view, setView] = useState("incident");
  const [health, setHealth] = useState(null);
  const [scenarios, setScenarios] = useState([]);
  const [memories, setMemories] = useState([]);
  const [picker, setPicker] = useState(false);
  const [inspect, setInspect] = useState(false);
  const [toast, setToast] = useState(null);

  const flash = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast(null), 4500);
  }, []);

  const dataSource = health?.data_source;
  const mode = dataSource?.mode ?? "simulated";
  const live = mode === "live";

  useEffect(() => {
    api.scenarios().then(setScenarios).catch(() => {});
  }, [connected, mode]);
  useEffect(() => {
    api.memories().then(setMemories).catch(() => {});
  }, [memoryVersion, connected, mode]);
  const pollHealth = useCallback(() => api.health().then(setHealth).catch(() => setHealth(null)), []);
  useEffect(() => {
    pollHealth();
    const t = setInterval(pollHealth, 2500);
    return () => clearInterval(t);
  }, [pollHealth]);
  useEffect(() => {
    if (!live && view === "grafana") setView("incident");
  }, [live, view]);

  const busy = Boolean(health?.busy || incident?.outcome === "running");
  const start = (key) => {
    setView("incident");
    if (live) {
      api
        .injectFault(key)
        .then(() => flash("Fault injected into payment-api. The agent will be paged when the Prometheus alert fires."))
        .catch((e) => flash(e.message));
    } else {
      api.simulate(key).catch((e) => flash(e.message));
    }
  };
  const reset = () => api.resetMemories().then(() => api.memories().then(setMemories)).catch((e) => flash(e.message));
  const switchMode = (m) =>
    api
      .setMode(m)
      .then(() => {
        setView("incident");
        pollHealth();
        flash(m === "live" ? "Live mode: the agent now works against the real Grafana LGTM stack." : "Simulated mode.");
      })
      .catch((e) => flash(e.message));

  return (
    <div className="min-h-full">
      <Header
        view={view}
        setView={setView}
        memoryCount={memories.length}
        health={health}
        connected={connected}
        theme={theme}
        toggleTheme={toggleTheme}
        onNewIncident={() => setPicker(true)}
        canStart={!busy}
        onMode={switchMode}
      />
      {live && <LiveBar dataSource={dataSource} pendingFault={pendingFault} />}
      {view === "incident" && (
        <IncidentView
          incident={incident}
          scenarios={scenarios}
          onPick={start}
          busy={busy}
          live={live}
          dataSource={dataSource}
          pendingFault={pendingFault}
          onApprove={(cmd) => api.approve(incident.id, cmd).catch((e) => flash(e.message))}
          onReject={() => api.reject(incident.id, "rejected from the console").catch((e) => flash(e.message))}
          onInspect={() => setInspect(true)}
          onOpenMemory={() => setView("memory")}
          onOpenGrafana={() => setView("grafana")}
        />
      )}
      {view === "memory" && <MemoryView memories={memories} lastEncoded={lastEncoded} onReset={reset} busy={busy} live={live} />}
      {view === "grafana" && <GrafanaView dataSource={dataSource} theme={theme} />}
      <ScenarioModal
        open={picker}
        onClose={() => setPicker(false)}
        scenarios={scenarios}
        onPick={start}
        live={live}
        onRestore={() => {
          setPicker(false);
          api
            .resetLive()
            .then(() => flash("payment-api restored to its healthy configuration."))
            .catch((e) => flash(e.message));
        }}
        onReset={() => {
          setPicker(false);
          reset();
        }}
      />
      <InspectDrawer open={inspect} onClose={() => setInspect(false)} incident={incident} />
      {toast && <div className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 rounded-full bg-fg px-4 py-2 text-sm text-bg shadow-lg">{toast}</div>}
    </div>
  );
}
