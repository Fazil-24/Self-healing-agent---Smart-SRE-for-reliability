import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { BarChart3, Loader2, PanelRight } from "lucide-react";
import { GrafanaLinks } from "./LiveBar.jsx";
import { currentStep } from "../hooks/useAgentStream.js";
import Stepper from "./Stepper.jsx";
import { Badge, Dot } from "./ui.jsx";
import { ScenarioCards } from "./ScenarioPicker.jsx";
import DetectStep from "./steps/DetectStep.jsx";
import RecallStep from "./steps/RecallStep.jsx";
import InvestigateStep from "./steps/InvestigateStep.jsx";
import DecideStep from "./steps/DecideStep.jsx";
import FixStep from "./steps/FixStep.jsx";
import LearnStep from "./steps/LearnStep.jsx";

function Elapsed({ incident }) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    if (incident.endedAt) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 200);
    return () => clearInterval(t);
  }, [incident.endedAt]);
  return <span className="tabular-nums">{Math.max(0, (incident.endedAt ?? now) - incident.startedAt).toFixed(1)}s</span>;
}

function StatusBadge({ incident }) {
  if (incident.outcome === "resolved") return <Badge tone="ok">Resolved</Badge>;
  if (incident.outcome === "failed") return <Badge tone="bad">Escalated</Badge>;
  if (incident.outcome === "rejected") return <Badge tone="bad">Rejected</Badge>;
  if (incident.approval)
    return (
      <Badge tone="warn">
        <Dot tone="warn" pulse /> Needs approval
      </Badge>
    );
  return (
    <Badge tone="accent">
      <Dot tone="accent" pulse /> Healing
    </Badge>
  );
}

const VIEWS = { detect: DetectStep, recall: RecallStep, investigate: InvestigateStep, decide: DecideStep, fix: FixStep, learn: LearnStep };

function Welcome({ scenarios, onPick, busy, live, pendingFault, dataSource }) {
  if (live) {
    const cooldown = dataSource?.cooldown_sec;
    return (
      <div className="mx-auto max-w-5xl px-6 py-14">
        <div className="max-w-2xl">
          <Badge tone="bad">
            <Dot tone="bad" pulse /> Live
          </Badge>
          <h1 className="mt-3 text-4xl font-semibold tracking-tight">Watching a real service.</h1>
          <p className="mt-3 text-[15px] leading-relaxed text-fg-2">
            payment-api runs in Docker and sends real logs, metrics and traces to Grafana's LGTM stack. The agent evaluates alert rules against Prometheus
            every 5 seconds. Break the service below: nobody tells the agent, it gets paged by the alert, investigates through the real Loki, Prometheus
            and Tempo APIs, and fixes the container.
          </p>
        </div>
        {pendingFault ? (
          <div className="card mt-10 flex items-center gap-4 p-5">
            <Loader2 className="h-5 w-5 animate-spin text-warn" />
            <div>
              <div className="text-[15px] font-semibold">{pendingFault.title}: fault injected</div>
              <div className="text-[13px] text-fg-2">Waiting for Prometheus to cross an alert threshold. This takes 10 to 30 seconds of real traffic.</div>
            </div>
          </div>
        ) : (
          <>
            <div className="eyebrow mb-3 mt-10">Break something</div>
            <ScenarioCards scenarios={scenarios} onPick={onPick} disabled={busy} />
          </>
        )}
        {cooldown > 0 && !pendingFault && (
          <p className="mt-4 text-[13px] text-fg-3">Alert paging is paused for {cooldown}s after the last incident.</p>
        )}
      </div>
    );
  }
  return (
    <div className="mx-auto max-w-5xl py-14">
      <div className="max-w-2xl">
        <h1 className="text-4xl font-semibold tracking-tight">An SRE agent that remembers.</h1>
        <p className="mt-3 text-[15px] leading-relaxed text-fg-2">
          It reads your logs, metrics and traces, recalls past incidents (including the fixes that failed), investigates with its own tools, and fixes
          the problem. Risky changes wait for your approval. Every outcome becomes memory.
        </p>
      </div>
      <div className="eyebrow mb-3 mt-10">Start a demo incident</div>
      <ScenarioCards scenarios={scenarios} onPick={onPick} disabled={busy} />
    </div>
  );
}

export default function IncidentView({
  incident,
  scenarios,
  onPick,
  busy,
  live,
  dataSource,
  pendingFault,
  onApprove,
  onReject,
  onInspect,
  onOpenMemory,
  onOpenGrafana,
}) {
  const liveStep = currentStep(incident);
  const [pinned, setPinned] = useState(null);
  useEffect(() => setPinned(null), [incident?.id]);
  // Follow the agent, except jump to Decide whenever it needs a human.
  useEffect(() => {
    if (incident?.approval) setPinned(null);
  }, [incident?.approval]);

  const showWelcome = !incident || (live && !incident.live && incident.outcome !== "running") || (live && pendingFault && incident.outcome !== "running");
  if (showWelcome) return <Welcome scenarios={scenarios} onPick={onPick} busy={busy} live={live} pendingFault={pendingFault} dataSource={dataSource} />;

  const selected = pinned ?? liveStep;
  const View = VIEWS[selected];
  return (
    <div className="mx-auto max-w-[1400px] px-6 py-6">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge incident={incident} />
        <h1 className="text-[17px] font-semibold">{incident.alert.service}</h1>
        <span className="text-sm text-fg-3">
          {incident.id} · <Elapsed incident={incident} />
          {incident.detectedAfter != null && ` · paged ${Math.round(incident.detectedAfter)}s after the fault`}
        </span>
        {incident.live && (
          <Badge tone="bad">
            <Dot tone="bad" /> Live
          </Badge>
        )}
        <div className="ml-auto" />
        {incident.live && (
          <>
            <GrafanaLinks links={dataSource?.links} compact />
            <button
              onClick={onOpenGrafana}
              className="flex items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-fg-2 hover:text-fg"
            >
              <BarChart3 className="h-4 w-4" /> Grafana
            </button>
          </>
        )}
        <button
          onClick={onInspect}
          className="flex items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-fg-2 hover:text-fg"
        >
          <PanelRight className="h-4 w-4" /> Inspect
        </button>
      </div>

      <div className="card mt-5 px-4 py-3">
        <Stepper incident={incident} selected={selected} onSelect={(k) => setPinned(k === liveStep ? null : k)} />
      </div>

      {pinned && pinned !== liveStep && incident.outcome === "running" && (
        <button onClick={() => setPinned(null)} className="mt-3 text-[13px] font-medium text-accent hover:underline">
          ← Follow the live step
        </button>
      )}

      <AnimatePresence mode="wait">
        <motion.div
          key={selected}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.18 }}
          className="card mt-4 min-h-[420px] p-8"
        >
          <View incident={incident} onApprove={onApprove} onReject={onReject} onOpenMemory={onOpenMemory} />
        </motion.div>
      </AnimatePresence>
    </div>
  );
}
