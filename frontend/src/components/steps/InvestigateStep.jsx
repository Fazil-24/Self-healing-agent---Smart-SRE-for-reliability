import { motion } from "framer-motion";
import { Activity, FileText, GitCommitHorizontal, Network, Waypoints, Wrench } from "lucide-react";

const TOOL = {
  loki_query_logs: { label: "Read logs", icon: FileText },
  mimir_get_metrics: { label: "Read metrics", icon: Activity },
  tempo_get_traces: { label: "Read traces", icon: Waypoints },
  deploy_list_recent_changes: { label: "Check recent changes", icon: GitCommitHorizontal },
  topology_get_dependencies: { label: "Check dependencies", icon: Network },
};

function firstSentence(text, max = 220) {
  const t = text.replace(/\s+/g, " ").trim();
  if (!t) return "";
  const m = t.match(/^.{20,}?[.!?](\s|$)/);
  const s = m ? m[0] : t;
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

function Turn({ turn, live, isLast }) {
  const said = turn.narration.replace(/\[.*?\]\n?/g, "").trim();
  const system = (turn.narration.match(/\[(.*?)\]/) || [])[1];
  const text = said || firstSentence(turn.reasoning);
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="relative flex gap-4 pb-6">
      {!isLast && <div className="absolute left-[13px] top-8 bottom-0 w-px bg-line" />}
      <div className={`relative z-10 grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 text-[11px] font-semibold ${live ? "border-accent text-accent" : "border-line text-fg-3"}`}>
        {turn.turn}
      </div>
      <div className="min-w-0 flex-1 pt-0.5">
        <div className={`text-[14px] leading-relaxed ${said ? "text-fg" : "italic text-fg-2"} ${live ? "cursor-blink" : ""}`}>
          {text || (live ? "Thinking" : "Decided on the next step.")}
        </div>
        {system && <div className="mt-1 text-xs text-warn">{system}</div>}
        {turn.tools.length > 0 && (
          <div className="mt-2.5 space-y-2">
            {turn.tools.map((t) => {
              const meta = TOOL[t.tool] ?? { label: t.tool, icon: Wrench };
              const Icon = meta.icon;
              const target = t.request.params.arguments.service;
              return (
                <div key={t.id} className="flex items-center gap-3 rounded-lg bg-surface-2 px-3 py-2">
                  <Icon className="h-4 w-4 shrink-0 text-accent" />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-medium">
                      {meta.label} <span className="font-normal text-fg-3">· {target}</span>
                    </div>
                    <div className="truncate text-xs text-fg-2">{t.summary}</div>
                  </div>
                  <span className="shrink-0 text-[11px] tabular-nums text-fg-3">{t.latency_ms}ms</span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </motion.div>
  );
}

export default function InvestigateStep({ incident }) {
  const running = incident.stages.investigate?.status === "active";
  const meta = incident.rcaMeta;
  const attempts = [...new Set(incident.turns.map((t) => t.attempt))];
  const fails = incident.failedVerifications;
  return (
    <div>
      <div className="eyebrow">Investigation agent</div>
      <h2 className="mt-1 text-2xl font-semibold tracking-tight">{running ? "Working out what's wrong" : "How the agent reached its conclusion"}</h2>
      <div className="mt-1 text-sm text-fg-3">
        The model decides which tools to call and when it has enough evidence.
        {meta && ` ${meta.engine === "groq" ? meta.model.replace("openai/", "") : "Offline agent"} · ${meta.tool_calls} tool calls · ${(meta.latency_ms / 1000).toFixed(1)}s`}
      </div>

      <div className="mt-6">
        {incident.turns.length === 0 && <div className="text-sm text-fg-3">Starting…</div>}
        {attempts.map((a) => {
          const turns = incident.turns.filter((t) => t.attempt === a);
          const failed = fails[a - 2];
          return (
            <div key={a}>
              {a > 1 && (
                <div className="mb-4 rounded-xl border border-bad/25 bg-bad/5 px-4 py-3 text-[13px]">
                  <span className="font-semibold text-bad">Attempt {a - 1} didn't fix it.</span>{" "}
                  <span className="text-fg-2">{failed?.output?.slice(1).join(" ") || "Errors persisted after the fix."} Investigating again with that knowledge.</span>
                </div>
              )}
              {turns.map((t, i) => (
                <Turn key={`${a}-${t.turn}`} turn={t} live={running && a === attempts.at(-1) && i === turns.length - 1} isLast={i === turns.length - 1} />
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
